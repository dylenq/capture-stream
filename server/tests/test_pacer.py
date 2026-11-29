"""The video pacer: reader to one-frame slot to pacer to gathering sendmsg.

The pacer is only ever tested through an injected clock, sleep and yield, so no test waits for
real time or asserts on how long anything took.
"""
import math
import os
import random
import threading
import time

from loader import StrictTestCase, load_module

srv = load_module("capture_streamd_pacer", "server/capture-streamd.py")

MODE = srv.DEFAULT_CONFIG["modes"]["720p60"]
INTERVAL = 1 / 60


class FakeTime:
    """A clock that only moves when the pacer sleeps or yields. It starts at 1000.0 on purpose: near
    that value a tiny sleep cannot move a float clock, which is how a naive wait loop hangs."""

    def __init__(self, overshoot=0.0, yield_step=10e-6):
        self.now = 1000.0
        self.overshoot = overshoot
        self.yield_step = yield_step
        self.sleeps = []
        self.yields = 0
        self.calls = 0
        self.on_sleep = None  # called after the sleep is recorded, before the clock moves

    def clock(self):
        self.calls += 1
        return self.now

    def sleep(self, seconds):
        self.calls += 1
        self.sleeps.append(seconds)
        if self.on_sleep:
            self.on_sleep(len(self.sleeps))
        self.now += seconds + self.overshoot

    def yield_(self):
        self.calls += 1
        self.yields += 1
        if self.yields > 100000:
            raise AssertionError("the wait did not end: 100000 yields")
        self.now += self.yield_step

    def install(self, streamer):
        streamer.clock = self.clock
        streamer.pace_sleep = self.sleep
        streamer.pace_yield = self.yield_
        return self


class RecordingSocket:
    """Only sendmsg, like the pacer's use of it; closes the slot after `limit` datagrams so the pacer
    loop ends on the test thread."""

    def __init__(self, fake, slot=None, limit=None):
        self.fake = fake
        self.slot = slot
        self.limit = limit
        self.sent = []  # (time on the fake clock, joined bytes, address); None for a failed call
        self.errors = {}  # 1-based datagram number to the exception to raise
        self.before = None  # called with the 1-based number at the start of every call
        self.calls = []  # (buffer count, ancdata, flags) of each call

    def sendmsg(self, buffers, ancdata, flags, addr):
        n = len(self.sent) + 1
        self.calls.append((len(buffers), ancdata, flags))
        if self.before:
            self.before(n)
        if n in self.errors:
            self.sent.append(None)
            raise self.errors[n]
        self.sent.append((self.fake.now if self.fake else None, b"".join(bytes(b) for b in buffers), addr))
        if self.limit is not None and n >= self.limit:
            self.slot.close()
        return sum(len(b) for b in buffers)


def jpeg(size):
    return srv.SOI + b"\x01" * (size - 5) + srv.EOI


def old_datagrams(frame_id, frame, captured):
    """What the pre-pacing code put on the wire: header + payload, one concatenation per datagram."""
    count = (len(frame) + srv.VIDEO_PAYLOAD - 1) // srv.VIDEO_PAYLOAD
    return [srv.VIDEO_HEADER.pack(b"CV", 1, 0, frame_id, i, count, captured)
            + frame[i * srv.VIDEO_PAYLOAD:(i + 1) * srv.VIDEO_PAYLOAD] for i in range(count)]


class PacerCase(StrictTestCase):
    def streamer(self, **config):
        s = srv.Streamer({**srv.DEFAULT_CONFIG, "pace": True, **config}, MODE, "127.0.0.1", 47101, 47102)
        self.addCleanup(s.sock.close)
        return s


class TracerTest(PacerCase):
    def test_one_frame_from_the_reader_through_slot_and_pacer_to_sendmsg(self):
        s = self.streamer()
        fake = FakeTime().install(s)
        rec = s.sock = RecordingSocket(fake, s.slot)
        frame = jpeg(60000)
        count = (len(frame) + 1379) // 1380
        rec.limit = count
        stamp = 0x1112131415161718
        orig = srv.now_us
        srv.now_us = lambda: stamp
        self.addCleanup(setattr, srv, "now_us", orig)

        r, w = os.pipe()
        stream = os.fdopen(r, "rb", buffering=0)
        t = threading.Thread(target=s._video_loop, args=(stream,), daemon=True)
        t.start()
        with os.fdopen(w, "wb", buffering=0) as out:
            out.write(frame)
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(fake.calls, 0)  # the reader never touched the clock, the wait or the yield
        self.assertEqual(rec.sent, [])  # and sent nothing itself
        self.assertTrue(s.slot.pending)

        s._pace_loop()  # the slot was closed by the recorder after the last datagram

        self.assertEqual([d[1] for d in rec.sent], old_datagrams(1, frame, stamp))
        self.assertTrue(all(d[2] == ("127.0.0.1", 47101) for d in rec.sent))
        self.assertEqual(len(rec.sent), count)
        plan = srv.pace_plan(count, INTERVAL, 0.25, 4)
        self.assertGreater(len(plan), 1)
        for first, _last, offset in plan:
            at = rec.sent[first][0] - 1000.0
            self.assertGreaterEqual(at, offset)
            self.assertLess(at, offset + 11e-6)
        self.assertEqual(s.frames_sent, 1)


class StopLogTest(PacerCase):
    def test_default_config_logs_the_pacer_drop_count(self):
        s = self.streamer()
        with self.assertLogs(srv.log, "INFO") as logs:
            s.stop()
        self.assertIn("stopped after 0 frames, 0 dropped by the pacer", logs.output[-1])

    def test_pace_off_has_no_pacer_clause(self):
        s = self.streamer(pace=False)
        with self.assertLogs(srv.log, "INFO") as logs:
            s.stop()
        self.assertTrue(logs.output[-1].endswith("stopped after 0 frames"))


def groups(count, fps=60, fraction=0.25, burst=4):
    return srv.pace_plan(count, 1 / fps, fraction, burst)


def sizes(plan):
    return [last - first for first, last, _ in plan]


class PacePlanTest(StrictTestCase):
    SPREAD60 = 0.25 / 60

    def assert_offsets(self, plan, offsets):
        self.assertEqual(len(plan), len(offsets))
        for (_, _, got), want in zip(plan, offsets):
            self.assertAlmostEqual(got, want, delta=1e-12)

    def even(self, plan, spread):
        self.assert_offsets(plan, [k * spread / (len(plan) - 1) for k in range(len(plan))])

    def test_count_zero_is_empty(self):
        self.assertEqual(groups(0), [])
        self.assertEqual(groups(-3), [])

    def test_counts_1_3_4_are_one_group(self):
        for count in (1, 3, 4):
            self.assertEqual(groups(count), [(0, count, 0.0)])

    def test_count_5(self):
        plan = groups(5)
        self.assertEqual([g[:2] for g in plan], [(0, 4), (4, 5)])
        self.assert_offsets(plan, [0.0, self.SPREAD60])

    def test_count_9(self):
        plan = groups(9)
        self.assertEqual([g[:2] for g in plan], [(0, 4), (4, 8), (8, 9)])
        self.assert_offsets(plan, [0.0, self.SPREAD60 / 2, self.SPREAD60])

    def test_count_17_is_the_largest_plain_burst_4_layout(self):
        plan = groups(17)
        self.assertEqual(sizes(plan), [4, 4, 4, 4, 1])
        self.even(plan, self.SPREAD60)
        self.assertAlmostEqual(plan[1][2] - plan[0][2], 0.0010417, places=7)

    def test_count_21_merges_to_five_groups_of_5(self):
        plan = groups(21)
        self.assertEqual([g[:2] for g in plan], [(0, 5), (5, 10), (10, 15), (15, 20), (20, 21)])
        self.even(plan, self.SPREAD60)

    def test_counts_40_67_100_218_at_60_fps_are_five_groups(self):
        for count, want in ((40, [8] * 5), (67, [14, 14, 14, 14, 11]), (100, [20] * 5),
                            (218, [44, 44, 44, 44, 42])):
            with self.subTest(count=count):
                plan = groups(count)
                self.assertEqual(sizes(plan), want)
                self.even(plan, self.SPREAD60)

    def test_30_fps_rows(self):
        spread = 0.25 / 30
        for count, want in ((40, [5] * 8), (67, [8] * 8 + [3]), (100, [12] * 8 + [4]), (218, [25] * 8 + [18])):
            with self.subTest(count=count):
                plan = groups(count, fps=30)
                self.assertEqual(sizes(plan), want)
                self.even(plan, spread)
        self.assertAlmostEqual(groups(40, fps=30)[1][2], 0.0011905, places=7)
        self.assertAlmostEqual(groups(67, fps=30)[1][2], 0.0010417, places=7)

    def test_240_fps_small_fraction_is_one_group(self):
        self.assertEqual(groups(50, fps=240, fraction=0.01), [(0, 50, 0.0)])

    def test_burst_1_at_60_fps(self):
        plan = groups(3, burst=1)
        self.assertEqual(sizes(plan), [1, 1, 1])
        self.assertAlmostEqual(plan[1][2], 0.0020833, places=7)

    def test_burst_64_fraction_0_9_is_one_group(self):
        self.assertEqual(groups(5, fraction=0.9, burst=64), [(0, 5, 0.0)])

    def test_invariants_over_seeded_random_inputs(self):
        rng = random.Random(20261129)
        cases = 3000
        for _ in range(cases):
            count = rng.randint(1, 3000)
            fps = rng.choice((1, 5, 24, 25, 30, 50, 60, 120, 144, 240))
            fraction = rng.choice((0.01, 0.1, 0.25, 0.5, 0.9, rng.uniform(0.001, 0.9)))
            burst = rng.randint(1, 64)
            spread = fraction / fps
            plan = srv.pace_plan(count, 1 / fps, fraction, burst)
            where = (count, fps, fraction, burst)
            self.assertEqual(plan[0][0], 0, where)
            self.assertEqual(plan[-1][1], count, where)
            for a, b in zip(plan, plan[1:]):
                self.assertEqual(a[1], b[0], where)
                self.assertGreaterEqual(b[2], a[2], where)
                self.assertGreaterEqual(b[2] - a[2], srv.MIN_PACE_GAP * (1 - 1e-9), where)
            self.assertEqual(plan[0][2], 0.0, where)
            if len(plan) > 1:
                self.assertTrue(math.isclose(plan[-1][2], spread, rel_tol=1e-9), where)
            self.assertLessEqual(len(plan), int(spread / srv.MIN_PACE_GAP * (1 + 1e-9)) + 1, where)
            self.assertTrue(all(last > first for first, last, _ in plan), where)


class FrameSlotTest(StrictTestCase):
    def blocked_take(self, slot):
        out = []
        entered = threading.Event()

        def work():
            entered.set()
            out.append(slot.take())

        t = threading.Thread(target=work, daemon=True)
        t.start()
        entered.wait(5)
        time.sleep(0.05)  # let it reach the wait; the test is correct whenever it does or not
        return t, out

    def test_second_put_replaces_the_first_and_is_counted(self):
        slot = srv.FrameSlot()
        slot.put("a")
        slot.put("b")
        self.assertEqual(slot.dropped, 1)
        self.assertEqual(slot.take(), "b")
        self.assertFalse(slot.pending)
        slot.put("c")
        slot.put("d")
        slot.put("e")
        self.assertEqual((slot.take(), slot.dropped), ("e", 3))

    def test_take_blocks_until_put(self):
        slot = srv.FrameSlot()
        t, out = self.blocked_take(slot)
        self.assertEqual(out, [])
        self.assertTrue(t.is_alive())
        slot.put("x")
        t.join(5)
        self.assertEqual(out, ["x"])

    def test_close_wakes_a_blocked_take_which_returns_none(self):
        slot = srv.FrameSlot()
        t, out = self.blocked_take(slot)
        slot.close()
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(out, [None])

    def test_put_after_close_is_ignored(self):
        slot = srv.FrameSlot()
        slot.close()
        slot.put("late")
        self.assertFalse(slot.pending)
        self.assertEqual(slot.dropped, 0)
        self.assertIsNone(slot.take())

    def test_close_discards_a_waiting_frame(self):
        slot = srv.FrameSlot()
        slot.put("a")
        slot.close()
        self.assertFalse(slot.pending)
        self.assertIsNone(slot.take())

    def test_pending_reflects_a_waiting_frame(self):
        slot = srv.FrameSlot()
        self.assertFalse(slot.pending)
        slot.put("a")
        self.assertTrue(slot.pending)
        slot.take()
        self.assertFalse(slot.pending)

    def test_wake_is_set_by_put_and_close_and_cleared_by_take(self):
        slot = srv.FrameSlot()
        self.assertFalse(slot.wake.is_set())
        slot.put("a")
        self.assertTrue(slot.wake.is_set())
        slot.take()
        self.assertFalse(slot.wake.is_set())
        slot.close()
        self.assertTrue(slot.wake.is_set())

    def test_wake_is_set_and_cleared_only_while_the_lock_is_held(self):
        # A set after the lock is released can land after the pacer's take has cleared the flag, leaving a
        # wake with no frame waiting. Record whether the slot's lock was held at every set and clear.
        slot = srv.FrameSlot()
        held = []

        class Recording(threading.Event):
            def set(self):
                held.append(("set", slot._cond._is_owned()))
                super().set()

            def clear(self):
                held.append(("clear", slot._cond._is_owned()))
                super().clear()

        slot.wake = Recording()
        slot.put("a")
        slot.take()
        slot.put("b")
        slot.clear_stale_wake()
        slot.close()
        self.assertEqual([name for name, _ in held], ["set", "clear", "set", "set"])
        self.assertTrue(all(owned for _, owned in held), held)

    def test_clear_stale_wake_clears_only_a_wake_with_nothing_waiting(self):
        slot = srv.FrameSlot()
        self.assertFalse(slot.clear_stale_wake())  # not set
        slot.wake.set()
        self.assertTrue(slot.clear_stale_wake())  # set with nothing waiting: stale
        self.assertFalse(slot.wake.is_set())
        slot.put("a")
        self.assertFalse(slot.clear_stale_wake())  # a frame is waiting: the wake is owed
        self.assertTrue(slot.wake.is_set())
        slot.close()
        self.assertFalse(slot.clear_stale_wake())  # closed: the wake is a stop
        self.assertTrue(slot.wake.is_set())

    def test_put_ends_a_wait_on_wake(self):
        slot = srv.FrameSlot()
        out = []
        entered = threading.Event()

        def pacer():
            entered.set()
            out.append(slot.wake.wait(30))  # the pacer's sleep between groups

        t = threading.Thread(target=pacer, daemon=True)
        t.start()
        entered.wait(5)
        slot.put("next")
        t.join(5)
        self.assertEqual(out, [True])


class PacerCaseWithFrames(PacerCase):
    """A streamer on a fake clock whose recorder closes the slot after `limit` datagrams."""

    def pacer(self, limit, overshoot=0.0, **config):
        s = self.streamer(**config)
        fake = FakeTime(overshoot).install(s)
        rec = s.sock = RecordingSocket(fake, s.slot, limit)
        return s, fake, rec

    def put(self, s, frame_id, frame, captured=7):
        s.slot.put((frame_id, captured, frame))


class PacerLoopTest(PacerCaseWithFrames):
    def test_a_late_wake_sends_overdue_groups_at_once_and_later_ones_keep_their_deadlines(self):
        s, fake, rec = self.pacer(40)
        frame = jpeg(55000)  # 40 datagrams, five groups of 8 at 0, 1.04, 2.08, 3.12, 4.17 ms
        self.assertEqual(sizes(srv.pace_plan(40, INTERVAL, 0.25, 4)), [8] * 5)
        fake.overshoot = 0.002

        def only_the_first_sleep_overshoots(n):
            if n > 1:
                fake.overshoot = 0.0

        fake.on_sleep = only_the_first_sleep_overshoots
        self.put(s, 1, frame)
        s._pace_loop()
        at = [rec.sent[g * 8][0] - 1000.0 for g in range(5)]
        spread = 0.25 / 60
        self.assertAlmostEqual(at[0], 0.0, delta=1e-9)
        self.assertGreater(at[1], 0.002)  # woke 2 ms late
        self.assertEqual(at[2], at[1])  # the overdue group went out at once, without a wait
        for k in (3, 4):  # the rest kept their absolute deadlines
            self.assertGreaterEqual(at[k], k * spread / 4)
            self.assertLess(at[k], k * spread / 4 + 11e-6)
        self.assertEqual(len(fake.sleeps), 3)  # no sleep for the overdue group

    def test_each_deadline_is_slept_for_at_most_once(self):
        s, fake, rec = self.pacer(67)
        self.put(s, 1, jpeg(92000))
        s._pace_loop()
        self.assertLessEqual(len(fake.sleeps), len(srv.pace_plan(67, INTERVAL, 0.25, 4)) - 1)

    def test_a_sleep_that_cannot_move_the_clock_still_ends(self):
        s, fake, rec = self.pacer(67)
        slept = []
        s.pace_sleep = slept.append  # does nothing, like a sleep too short for a float clock near 1000
        self.put(s, 1, jpeg(92000))
        s._pace_loop()
        self.assertEqual(len(rec.sent), 67)
        self.assertLessEqual(len(slept), 4)
        self.assertGreater(fake.yields, 0)

    def test_a_frame_arriving_mid_send_makes_the_rest_of_the_old_frame_go_out_at_once(self):
        s, fake, rec = self.pacer(80)
        first, second = jpeg(55000), jpeg(55000)  # 40 datagrams each, five groups
        frame_two_sleeps = []

        def during_sleep(n):
            if n == 2:  # the pacer is waiting for group 2 of frame 1: frame 2 arrives and wakes it
                self.put(s, 2, second, captured=8)
            if n > 2:
                frame_two_sleeps.append(n)

        fake.on_sleep = during_sleep
        self.put(s, 1, first, captured=7)
        s._pace_loop()
        self.assertEqual(len(rec.sent), 80)
        ids = [srv.VIDEO_HEADER.unpack_from(d[1])[3] for d in rec.sent]
        self.assertEqual(ids, [1] * 40 + [2] * 40)
        times = [d[0] for d in rec.sent]
        self.assertEqual(len(set(times[16:40])), 1)  # groups 2, 3, 4 of frame 1: one instant, no waits
        self.assertEqual(sum(1 for t in times[:40] if t == times[16]), 24)
        self.assertEqual(len(fake.sleeps), 2 + 4)  # frame 1 slept for groups 1 and 2; frame 2 for its 4 later groups
        # frame 2 starts paced: its later groups are spread over the plan, not all at once
        start2 = times[40]
        for k in range(1, 5):
            self.assertGreaterEqual(times[40 + k * 8] - start2, k * (0.25 / 60) / 4 - 1e-9)
        self.assertEqual(s.slot.dropped, 0)
        self.assertEqual(s.frames_sent, 2)

    def test_stop_between_groups_sends_nothing_more_and_does_not_count_the_frame(self):
        s, fake, rec = self.pacer(None)
        rec.before = lambda n: s.stopping.set() if n == 8 else None
        self.put(s, 1, jpeg(55000))
        s._pace_loop()
        self.assertEqual(len(rec.sent), 8)
        self.assertEqual((s.frames_sent, s.slot.dropped), (0, 0))

    def test_a_send_error_abandons_that_frame_warns_once_and_the_next_frame_is_whole(self):
        s, fake, rec = self.pacer(3 + 40)
        rec.errors = {3: OSError("boom")}
        rec.before = lambda n: self.put(s, 6, jpeg(55000)) if n == 3 else None
        self.put(s, 5, jpeg(55000))
        with self.assertLogs(srv.log, "WARNING") as logs:
            s._pace_loop()
        self.assertEqual(sum("video send failed" in m for m in logs.output), 1)
        ids = [srv.VIDEO_HEADER.unpack_from(d[1])[3] for d in rec.sent if d]
        self.assertEqual(ids, [5, 5] + [6] * 40)
        self.assertEqual(s.frames_sent, 1)

    def test_a_stale_wake_does_not_turn_the_wait_into_a_spin_and_the_frame_is_still_paced(self):
        s, fake, rec = self.pacer(40)
        frame = jpeg(55000)  # 40 datagrams, five groups of 8 at 0, 1.04, 2.08, 3.12, 4.17 ms
        slept = []

        def sleep(seconds):
            # What Event.wait does on the fake clock: a set flag returns at once, time not moved.
            if s.slot.wake.is_set():
                return True
            slept.append(seconds)
            fake.now += seconds
            return False

        s.pace_sleep = sleep
        # The pacer has taken the frame (take cleared the flag); a late set now leaves it set with nothing waiting.
        rec.before = lambda n: s.slot.wake.set() if n == 1 else None
        self.put(s, 1, frame)
        s._pace_loop()
        self.assertEqual(len(rec.sent), 40)
        spread = 0.25 / 60
        for g in range(1, 5):  # every group waited for its own time, none went out early
            at = rec.sent[g * 8][0] - 1000.0
            self.assertGreaterEqual(at, g * spread / 4)
            self.assertLess(at, g * spread / 4 + 11e-6)
        self.assertEqual(len(slept), 4)  # the stale wake cost no sleep, and each group still slept
        self.assertLessEqual(fake.yields, 4 * 6)  # only the last PACE_SPIN of each wait is yielded
        self.assertGreater(slept[0], 0.0009)  # the first group's wait was the sleep, not a 1 ms spin

    def test_a_frame_of_one_datagram_needs_no_wait(self):
        s, fake, rec = self.pacer(1)
        self.put(s, 1, jpeg(100))
        s._pace_loop()
        self.assertEqual((len(rec.sent), fake.sleeps, fake.yields, s.frames_sent), (1, [], 0, 1))

    def test_a_new_frame_wakes_a_waiting_pacer_for_real(self):
        # Real wake primitive, real clock: a mode so slow (100 s per frame) that without the wake the
        # second datagram would be 6.4 s away, past the bounded poll below, which only has to see the
        # frame finish early.
        s = self.streamer(pace_fraction=0.9, pace_burst=1)
        s.mode = {"width": 1280, "height": 720, "fps": 0.01}
        rec = s.sock = RecordingSocket(None)
        self.assertEqual(s.pace_sleep, s.slot.wake.wait)
        entered = threading.Event()
        real_sleep = s.pace_sleep

        def sleep(seconds):
            entered.set()
            return real_sleep(seconds)

        s.pace_sleep = sleep
        t = threading.Thread(target=s._pace_loop, daemon=True)
        t.start()
        self.addCleanup(t.join, 5)
        self.addCleanup(s.slot.close)
        self.addCleanup(s.stopping.set)
        self.put(s, 1, jpeg(20000))  # 15 datagrams, 15 groups of one
        self.assertTrue(entered.wait(5))
        self.put(s, 2, jpeg(100))
        for _ in range(500):
            if s.frames_sent == 2:
                break
            time.sleep(0.01)
        self.assertEqual(s.frames_sent, 2)
        self.assertEqual(len(rec.sent), 16)


class ReaderNeverWaitsTest(PacerCase):
    def run_reader(self, s, data):
        r, w = os.pipe()
        stream = os.fdopen(r, "rb", buffering=0)
        t = threading.Thread(target=s._video_loop, args=(stream,), daemon=True)
        t.start()
        with os.fdopen(w, "wb", buffering=0) as out:
            out.write(data)
        t.join(5)
        self.assertFalse(t.is_alive())

    def test_with_pace_on_the_reader_never_calls_the_wait_the_clock_or_the_yield(self):
        s = self.streamer()

        def boom(*args):
            raise AssertionError("the reader touched the pacer's wait, clock or yield")

        s.clock, s.pace_sleep, s.pace_yield = boom, boom, boom
        s.sock = RecordingSocket(None)
        with self.assertNoLogs(srv.log, "WARNING"):
            self.run_reader(s, jpeg(30000) * 3)
        self.assertEqual(s.counters.frame_id, 3)
        self.assertEqual(s.slot.dropped, 2)  # nothing took the first two: newest wins, never a queue
        self.assertTrue(s.slot.pending)
        self.assertEqual(s.sock.sent, [])  # the reader sent nothing itself
        item = s.slot.take()
        self.assertEqual(item[0], 3)

    def test_with_pace_on_a_frame_dropped_by_the_slot_is_a_skipped_frame_id(self):
        s = self.streamer()
        s.sock = RecordingSocket(None)
        self.run_reader(s, jpeg(3000) * 2)
        self.assertEqual(s.slot.take()[0], 2)  # id 1 was replaced and is never sent
        self.assertEqual(s.slot.dropped, 1)


class PaceFalseTest(PacerCase):
    def test_the_reader_sends_each_frame_itself_and_stamps_at_send_time(self):
        s = self.streamer(pace=False)
        events = []
        rec = s.sock = RecordingSocket(None)
        rec.before = lambda n: events.append(("send", n))
        counter = iter(range(1, 100))

        def stamp():
            value = next(counter)
            events.append(("stamp", value))
            return value

        orig = srv.now_us
        srv.now_us = stamp
        self.addCleanup(setattr, srv, "now_us", orig)
        frame = jpeg(3000)  # 3 datagrams
        r, w = os.pipe()
        stream = os.fdopen(r, "rb", buffering=0)
        t = threading.Thread(target=s._video_loop, args=(stream,), daemon=True)
        t.start()
        with os.fdopen(w, "wb", buffering=0) as out:
            out.write(frame * 2)
        t.join(5)
        self.assertFalse(t.is_alive())
        self.assertEqual(events, [("stamp", 1), ("send", 1), ("send", 2), ("send", 3),
                                  ("stamp", 2), ("send", 4), ("send", 5), ("send", 6)])
        self.assertEqual([d[1] for d in rec.sent], old_datagrams(1, frame, 1) + old_datagrams(2, frame, 2))
        self.assertFalse(s.slot.pending)
        self.assertEqual((s.frames_sent, s.slot.dropped), (2, 0))


class GatherTest(PacerCase):
    def test_bytes_on_the_wire_equal_the_old_header_plus_slice(self):
        rng = random.Random(7)
        stamp = 0x0102030405060708
        orig = srv.now_us
        srv.now_us = lambda: stamp
        self.addCleanup(setattr, srv, "now_us", orig)
        for size in (1, 1379, 1380, 1381, 2760, 150000, rng.randint(1, 400000)):
            with self.subTest(size=size):
                s = self.streamer(pace=False)
                rec = s.sock = RecordingSocket(None)
                frame = rng.randbytes(size)
                s._send_frame(0xFFFFFFFE, frame)
                self.assertEqual([d[1] for d in rec.sent], old_datagrams(0xFFFFFFFE, frame, stamp))
                self.assertTrue(all(d[2] == ("127.0.0.1", 47101) for d in rec.sent))
                self.assertTrue(all(call == (2, (), 0) for call in rec.calls))
                self.assertEqual(s.frames_sent, 1)
