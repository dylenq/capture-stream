---
phase: 04-wi-fi-stream-quality
plan: 01
subsystem: server
tags: [pacing, udp, sendmsg, config, tests]
requires: []
provides:
  - "Video pacer: reader -> one-frame slot -> pacer -> gathering sendmsg (pace, pace_fraction, pace_burst)"
  - "tools/probe.py video packet spread line; SMOKE_TOML_EXTRA in tools/smoke.sh; server/tests/pace_evidence.py"
affects: [04-03]
tech-stack:
  added: []
  patterns: ["injectable clock, sleep and yield seams on Streamer", "newest-wins one-frame slot with a wake event"]
key-files:
  created:
    - server/tests/test_pacer.py
    - server/tests/test_pacer_child.py
    - server/tests/pace_evidence.py
  modified:
    - server/capture-streamd.py
    - server/tests/control_harness.py
    - server/tests/test_config.py
    - server/tests/test_streamer_loops.py
    - server/tests/test_wire_golden.py
    - tools/probe.py
    - tools/smoke.sh
key-decisions:
  - "MIN_PACE_GAP = 0.001 s; pace_burst is the smallest group size and groups grow evenly when closer than 1 ms"
  - "The slot owns the wake event: put and close set it, take clears it, and the pacer's default sleep is slot.wake.wait, so a new frame or a stop ends a wait between groups (plan check amendment 3)"
  - "Pass bands kept as planned after a report-only run: paced spread 3.3 to 5.7 ms, unpaced under 1.5 ms, start-up allowance 25 frames"
requirements-completed: [WIFI-01, WIFI-02, WIFI-03]
status: complete
commits: 4
plan_head_before: e39a84d
plan_head_after: 880d8a3802ae861289186ac139822044754311c8
estimate_note: "commits counts only this plan's four commits; the range e39a84d..HEAD also holds plan 04-02's commits from the shared tree"
actuals:
  tokens: 16300
  tasks: 3
  commits: 4
---

# Phase 4 Plan 01: Server pacer Summary

Each video frame's datagrams now leave a pacer thread in groups of at least 1 ms apart over a quarter of the frame interval, sent with one gathering `sendmsg`, switchable with `pace = false`, with wire format v1 unchanged.

## What was built

- `server/capture-streamd.py`: `MIN_PACE_GAP`, `PACE_SPIN`, `pace_plan`, `FrameSlot`, `Streamer._send_datagrams/_frame_sent/_wait_until/_pace_loop`, the reader branch, three `validate_config` checks, and the stop log line `stopped after N frames, M dropped by the pacer` (clause only with pacing on).
- The reader splits frames, assigns the frame ID, stamps the capture time and calls `slot.put`; it never calls the clock, the wait or the yield (`ReaderNeverWaitsTest` swaps those for functions that raise). With `pace = false` it sends each frame itself with the stamp taken at send time and no pacer thread starts.
- A late frame is finished without gaps when a newer one is waiting (the put wakes the pacer), or was dropped whole by the slot. Nothing is queued.
- Tests: 51 new (suite went from 138 to 189), including `test_pacer.py` (layout rows, 3000-input invariant test, slot, injected-clock pacer, gather bytes, pace-false), `test_pacer_child.py` (stop mid-frame looped 30 times, empty slot, fourth thread start failing, `pace = false` thread count, send error with a real child, restart mid-frame), `PaceConfigTest`. Stand-in modes `big`, `one`, `die-mid-frame` added.
- `tools/probe.py` prints `video packet spread (first to last packet of a frame)`; `tools/smoke.sh` takes `SMOKE_TOML_EXTRA`.

WIFI-03 note: the gathering `sendmsg` saves about 0.1 microsecond per datagram (research: about 10 us per large frame, under 1 percent of the send time). It meets the requirement and is not claimed as a speedup.

## Measurements (this Mac, demo source, free loopback ports, 12 s per run, Python 3.12)

Final scripted run of `server/tests/pace_evidence.py` (exit 0):

| mode | pacing | complete | incomplete | fps | Mbps | datagrams/frame | spread median / p90 | delay median | pacer-dropped |
|---|---|---|---|---|---|---|---|---|---|
| 720p60 | on | 725 | 16 | 60.4 | 26.2 | 38.7 | 4.20 / 4.20 ms | 4.3 ms | 16 |
| 720p60 | off | 738 | 0 | 61.5 | 26.6 | 38.6 | 0.50 / 0.70 ms | 0.7 ms | - |
| 1080p60 | on | 722 | 17 | 60.2 | 44.1 | 65.4 | 4.20 / 4.30 ms | 4.3 ms | 17 |
| 1080p60 | off | 739 | 0 | 61.6 | 45.1 | 65.4 | 0.60 / 0.90 ms | 0.7 ms | - |

(An earlier report-only run gave 720 and 740 complete, 17 and 20 pacer drops, spread 4.20 and 0.50 ms.) Datagrams per frame is derived from Mbps and fps, not counted.

- Planned spread is 4.17 ms; paced 4.20 ms. Unpaced 0.5 to 0.6 ms.
- Start-up drops: 16 to 20 frames over four runs, identical in the stop line (`N dropped by the pacer`) and the probe's incomplete count. They are the demo ffmpeg's first-100 ms burst of 20 to 27 frames; the newest-wins slot keeps the last. The unpaced run completes 13 to 20 more frames and runs at about 61.5 fps against 60.2 steady, the same burst. Steady state is 60 fps in both.
- Stop lines: paced runs log `stopped after 722 frames, 17 dropped by the pacer` style lines; unpaced runs have no pacer clause.
- smoke.sh: default config (pacing on) 301 complete, 20 incomplete, spread 4.2 ms, delay 4.4 ms; `SMOKE_TOML_EXTRA='pace = false'` 319 complete, 0 incomplete, spread 0.5 ms, delay 0.7 ms. Both exit 0.
- Added video delay from pacing: about 3.6 to 3.8 ms on loopback (4.3 against 0.7), the spread minus what an unpaced send already spends.
- Pacer CPU: the script's own estimate (server plus ffmpeg CPU, on minus off) was +2.5, +2.1 and -6.3 percent across runs, which is noise. A direct measurement is better: a scratch script ran `_pace_loop` in a thread fed one frame every 1/60 s for 6 s on real clocks and read `time.thread_time()` for that thread. Result: 10.5 percent of one core at 55 KB frames (720p60), 14.3 percent at 92 KB (1080p60), and the same with `pace_burst = 8` (10.0 and 14.6 percent). That is above the 10 percent flag. With the 1 ms minimum gap the thread no longer spins for a whole fraction of the frame interval as research found at 0.1 ms, but each group still ends with a 0.3 ms yield loop and the sends themselves take about 0.3 ms per frame. `pace = false` removes it. The scratch feeder sometimes bunched frames (0 to 4 slot drops in 6 s); that is the feeder, not the server.
- Pass bands: set to the planned values after seeing the numbers, since they held: paced median spread between 0.8 times the planned spread and planned plus 1.5 ms (3.3 to 5.7 ms); unpaced under 1.5 ms and under half the paced; paced complete count within 25 of unpaced; pacer drops at most 25 and at least probe's incomplete minus 3; no pacer clause when off. Observed margins: 16 to 20 drops against 25.

## Mutation checks (each reverted; `git status --short` showed no source changes afterwards)

| Mutation | Failing tests |
|---|---|
| slot keeps a second frame (a queue) | `FrameSlotTest.test_second_put_replaces_the_first_and_is_counted`, `ReaderNeverWaitsTest` (both tests), `RestartMidFrameTest` |
| reader waits on the pacer (`pace_sleep` after `put`) | `ReaderNeverWaitsTest.test_with_pace_on_the_reader_never_calls_the_wait_the_clock_or_the_yield`, tracer test, 20 rounds of `test_stop_with_the_pacer_mid_frame_and_a_frame_waiting` |
| `put` no longer sets the wake | `FrameSlotTest.test_put_ends_a_wait_on_wake`, `test_wake_is_set_by_put_and_close_and_cleared_by_take`, `PacerLoopTest.test_a_new_frame_wakes_a_waiting_pacer_for_real` |
| `_wait_until` ignores a waiting frame | `PacerLoopTest.test_a_frame_arriving_mid_send_makes_the_rest_of_the_old_frame_go_out_at_once`, `test_a_new_frame_wakes_a_waiting_pacer_for_real` |
| `pace = false` starts a pacer | `StartTest.test_pace_false_starts_no_pacer_thread` |

The first version of the real-wake test passed with the wake removed (the pending check rescued it after 1.3 s); the mode was changed to a 100 s frame interval so the first gap (6.4 s) is past the poll bound, and the mutation then failed it (commit dcc7c88).

## Verification

- Full suite, three runs in a row, `python3 -X dev -W error -m unittest discover -s server/tests -t server`: 189 tests, OK each time, no skips.
- Phase 1 `GoldenFixtureTest` cases pass unmodified; `GatherTest` joins each `sendmsg` call's two buffers and equals the old header-plus-slice bytes for sizes 1, 1379, 1380, 1381, 2760, 150000 and a seeded random size; `PayloadSizeTest` asserts the literal 1380.
- `tools/smoke.sh` passes with the default config and with `pace = false`. `pace_evidence.py` exits 0. No process of mine is left (the script printed each pid it started and stopped them by pid).
- Not run here: Python 3.11 and 3.13 (only 3.12 installed); the real card and Wi-Fi (owner's UAT, per 04-CONTEXT D-25).

## Deviations from Plan

1. **[Rule 3 - ordering] The three `validate_config` checks landed in the Task 1 commit (4ce1699)**, not Task 2, because `DEFAULT_CONFIG` gained the keys there and the validation belongs with them. Task 2 added the tests.
2. **[Plan amendment 3] The wake**: `FrameSlot` carries a `wake` Event (set by `put` and `close`, cleared by `take`) and `Streamer.pace_sleep` defaults to `slot.wake.wait` instead of `stopping.wait`. `_release` still calls `slot.close()` right after `stopping.set()`, so stop wakes the pacer. In the stop-mid-frame real-child test the sleep seam is a wrapper that waits on `stopping` only, so the state under test is held, not raced.
3. **Test placement**: the exit-status-2 check for `pace_fraction = 1.5` is in `test_config.py` (`PaceConfigTest.test_script_exits_2_with_one_line_naming_the_key`) because `test_startup_config.py` is not in this plan's file list.
4. **`test_pacer_child.py` defines its own child-case helpers** (it does not import `ChildCase`) because that class binds a different module instance of the server than the one the stand-in patches.
5. **Amendment 1**: no test asserts `stop()` duration or elapsed time. The real-wake test uses a bounded poll.
6. The extra commit dcc7c88 fixes a test written in Task 2 so it discriminates; `commits` is 4, counting only my own.

## Known Stubs

None.

## Threat Flags

None. T-04-01 to T-04-04 are covered by the tests above (one-frame slot, reader never waits, validation, thread and descriptor leak tests).

## Self-Check: PASSED

Files found: `server/tests/test_pacer.py`, `server/tests/test_pacer_child.py`, `server/tests/pace_evidence.py`; commits 4ce1699, 9e2eb32, dcc7c88, 880d8a3 present.
