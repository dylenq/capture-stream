# Phase 4: Wi-Fi stream quality - Research

**Researched:** 2026-11-29
**Domain:** Python 3.11+ stdlib UDP pacing (threads, `sendmsg`), Swift single-buffer frame assembly, loss counters
**Confidence:** HIGH for everything measured here on macOS loopback (all prototypes were run); MEDIUM for Linux behaviour (not measurable here, see Assumptions)

Scratch copy with every prototype, test and benchmark named below: `/private/tmp/claude-501/-Users-dylenquyn-Documents-capture-stream/b0153d37-5db9-4dbe-8441-1172c32d408b/scratchpad/phase4` (`server/`, `client/`, `tools/`, and `exp/` with the scripts). The repo was not touched.

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

**Pacing shape (WIFI-01)**
- **D-01:** The thread that reads ffmpeg's stdout never sleeps. It splits frames, stamps each with its capture time and frame ID, and hands it to a separate pacer thread through a one-frame slot. Sleeping in the reader would stop it draining ffmpeg's pipe and build delay where nobody can see it.
- **D-02:** The slot holds at most one waiting frame and the newest wins. If a frame is still waiting when the next one arrives, the waiting frame is dropped whole and counted. A frame is never queued behind another.
- **D-03:** If the pacer is still sending frame N when frame N+1 arrives, it sends the rest of N at once with no further gaps, then starts N+1. So a slow frame costs its own pacing, never the next frame's.
- **D-04:** Frame IDs and capture timestamps are assigned by the reader when the frame is split, not when it is sent. A frame the pacer drops therefore shows up on the client as a skipped frame ID, and the time spent pacing shows up in the client's video delay figure instead of being hidden.
- **D-05:** The schedule is a pure function, `pace_plan(count, frame_interval, fraction, burst) -> list of (first_index, last_index_exclusive, offset_seconds)`: datagrams go out in groups of `burst`, the groups evenly spread so the last group starts no later than `fraction * frame_interval` after the first. A frame of `burst` datagrams or fewer is one group at offset 0.
- **D-06:** Defaults: `fraction = 0.25` and `burst = 4`. At 60 fps that spreads a frame over at most about 4.2 ms. These are the approved plan's figures; research suggested up to 0.4. — **Reversibility:** reversible — both are config values.
- **D-07:** The pacer waits for each group's time with an absolute deadline on `time.perf_counter()`: sleep until about 0.3 ms before the deadline, then yield in a short loop. It never sleeps per datagram and never accumulates drift from one group to the next. If it wakes late it sends the overdue groups immediately.
- **D-08:** Audio is not paced: it is 200 small datagrams a second already evenly spaced.
- **D-09:** Stopping: `Streamer.stop` wakes the pacer through the slot so it exits promptly; the pacer is joined before the socket closes, like the other threads (Phase 2 D-20). The pacer thread is the only video sender.

**Configuration (WIFI-02)**
- **D-10:** Config key `pace` (boolean, default `true`). With `pace = false` the reader sends each frame itself, back to back, exactly as before this phase, and no pacer thread is started.
- **D-11:** Two optional tuning keys, `pace_fraction` (number above 0 and at most 0.9, default 0.25) and `pace_burst` (whole number from 1 to 64, default 4). `validate_config` checks all three and exits with status 2 and one line on a bad value, like the other keys.
- **D-12:** `server/config.example.toml` documents the three keys, and the README gets a short "Wi-Fi" note: what pacing does, that it adds up to a quarter of a frame interval of delay to reduce whole-frame loss, how to turn it off, and how to compare with `tools/probe.py`.

**Fewer copies on the server (WIFI-03)**
- **D-13:** Each datagram is sent with `socket.sendmsg([header, payload_view], [], 0, address)` where `payload_view` is a `memoryview` slice of the frame. No `header + payload` concatenation and no per-datagram `bytes` slice.
- **D-14:** The golden-bytes tests from Phase 1 must still pass: the bytes on the wire are identical. A test with a recording fake socket asserts the concatenation of each `sendmsg` call's buffers equals what `sendto(header + payload)` produced before.
- **D-15:** `split_frames` keeps returning `bytes` per frame (one copy out of the read buffer, which is needed because the buffer is reused). Removing that copy is not in scope.

**Fewer copies on the client (WIFI-04)**
- **D-16:** `FrameAssembler` assembles each frame into one buffer: on a frame's first packet it allocates `Data(count: count * Wire.videoPayloadSize)` and each slice is copied to `index * Wire.videoPayloadSize`; the frame's length is trimmed to the real total when the last slice is known. `Wire.videoPayloadSize` is a new constant, 1380 (the 1400-byte datagram cap minus the 20-byte header), with a comment tying it to the server's `VIDEO_PAYLOAD`.
- **D-17:** That layout requires every slice except the last to be exactly 1380 bytes, which this server always produces but wire format v1 does not promise. A frame that breaks the rule (a short slice that is not the last, or a slice longer than 1380) falls back to the existing per-slice path, so any conforming v1 sender still works. Both paths are tested, and the bounds from Phase 3 (8 partials, 4096 packets, count mismatch, restart gap) hold on both.
- **D-18:** The golden-bytes test gains a check that the server's `VIDEO_PAYLOAD` and the client's `Wire.videoPayloadSize` agree (the Python side asserts 1380; the Swift side asserts 1380).
- **D-19:** The copy into the decoder's `CMBlockBuffer` stays. Handing the assembled buffer to VideoToolbox without a copy needs a custom block source and is not worth the risk in this phase.

**Loss reporting (WIFI-05)**
- **D-20:** `StreamStats` gains `incompleteLastSecond` and `incompleteTotal`, fed from `FrameAssembler`'s `incomplete` count (frames of which some packets arrived but not all), kept separate from the existing dropped count (frame IDs never shown, which also includes frames lost whole and frames the server's pacer dropped).
- **D-21:** The stats overlay line becomes `dropped N/s, M total · incomplete N/s, M total`, and the `--log-stats` line gains `incomplete %d (%d total)` after the dropped figures. The existing fields keep their order so the Phase 3 scripts that parse `fps` and `video` keep working; `client/scripts/delay-compare.sh` and `e2e-reconnect.sh` are run again at the end of the phase.
- **D-22:** The server logs, when a stream stops, how many frames it sent and how many the pacer dropped, so an operator can tell server-side drops from network loss.
- **D-23:** `tools/probe.py` already reports complete and incomplete frames; it gains nothing except, if cheap, the median spread between a frame's first and last packet arrival, which makes pacing visible from the receive side. Its exit status and existing output lines do not change.

**Measurement**
- **D-24:** On this Mac, with the demo source: `tools/smoke.sh` passes with pacing on and off; `tools/probe.py` at 1080p60 shows the same complete-frame count either way on loopback; `client/scripts/delay-compare.sh` between `pace = false` and `pace = true` reports the added delay, which is expected to be a few milliseconds and is recorded, not gated.
- **D-25:** Whether pacing actually reduces lost frames can only be measured on the owner's Wi-Fi with the real card. The phase ends with a written procedure for the owner (two `tools/probe.py --mode 1080p60 --seconds 60` runs, pacing on and off, and what to compare) as a UAT item. The approved plan's rule stands: if pacing adds more than 3 ms of video delay on the real link and does not reduce incomplete frames, the owner sets `pace = false`, and the default is reconsidered.

**Tests**
- **D-26:** Python: `pace_plan` (group sizes, offsets, a frame smaller than one burst, fraction and burst limits); the slot (newest wins, dropped count, wake on stop); the pacer with an injected clock and sleep so no test waits in real time (late wake sends overdue groups at once; a new frame makes the rest of the current one go out without gaps); `pace = false` sends exactly as before; `sendmsg` gather equals the old bytes; config validation for the three keys; stop with a frame in the slot and a pacer mid-frame leaves no thread and no descriptor (real-child test under the leak guard).
- **D-27:** Swift: single-buffer assembly equals per-slice assembly byte for byte for in-order, out-of-order and duplicate packets; the fallback path for a non-conforming frame; `StreamStats` incomplete counters; the log line format.
- **D-28:** After every plan: the full Python suite, `tools/smoke.sh`, and `cd client && swift build -c release && swift test && swift test --sanitize=thread`.

### Claude's Discretion
- Names of the slot and pacer helpers, and whether the pacer is a method of `Streamer` or a small class.
- The exact spin-versus-sleep threshold in D-07, within "about 0.3 ms".
- Wording of the README note and log lines.

### Deferred Ideas (OUT OF SCOPE)
- FEC or retransmits (v2, WIFI-06; needs wire format v2).
- Kernel pacing (`SO_TXTIME`, `fq` qdisc): not reachable from the standard library on a default Ubuntu qdisc.
- A packet-loss option on the demo source (v2, WIFI-08), which would let loss handling be tested without Wi-Fi.
- Zero-copy hand-off of the assembled frame to VideoToolbox.
- Round-trip time and jitter in the overlay.
- Adaptive spread based on observed loss.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| WIFI-01 | Server spreads each frame's packets over part of the frame interval; a late frame is dropped or sent unpaced, not queued | `pace_plan`, `FrameSlot`, `_pace_loop` prototype: measured sender spread 4.17-4.18 ms against a planned 4.167 ms at 40, 67, 100 and 218 datagrams, 0 slot drops at steady state; 154 Python tests pass under `-X dev -W error` |
| WIFI-02 | `pace` config key turns it off | `validate_config` additions with verified error lines; reader-sends path shares `_send_datagrams`; no pacer thread when `pace = false` |
| WIFI-03 | No header+payload copy per packet | `sendmsg([header, memoryview slice], (), 0, addr)`: wire bytes identical for 11 frame sizes; saving is real but tiny (0.1 us per datagram) |
| WIFI-04 | Client assembles a frame into one buffer | Prototype on the current `FrameAssembler`: 110 Swift tests (1 opt-in benchmark skipped) pass, release build and TSan clean; 100-slice frame 161.6 us (today) to 16.5 us. Most of the gain is removing a copy-on-write of the slice array, not the join |
| WIFI-05 | Overlay and `--log-stats` show frames lost to missing packets | `StreamStats` fields, `Snapshot.lossText` and `Snapshot.logLine`; both scripts' parsing lines quoted and shown unaffected |
</phase_requirements>

## Summary

The design in CONTEXT.md works as written. Every decision was prototyped in a scratch copy and none had to be reopened. Four findings change what the planner should write down, and one measurement contradicts a CONTEXT claim.

First, **the pacer is a spin loop at the defaults, not a sleeper.** At 1080p60 the demo gives 67 datagrams, so `burst = 4` gives 17 groups and a gap of 260 us, which is under the 300 us lead of D-07. The pacer therefore never sleeps and yields for the whole 4.2 ms spread: its thread uses 25.0 percent of a core (the fraction itself), against 3.5 percent for the whole unpaced process. At 720p60 (40 datagrams, gap 463 us) it sleeps once per gap and uses about 16 to 18 percent. That is the cost of D-07 and is acceptable on a Linux box, but it must be stated in the README note and the UAT item. The yield must be `time.sleep(0)`, which releases the GIL: a pure `pass` spin made the reader thread wait up to 12 ms to wake, `time.sleep(0)` kept it under 70 us.

Second, **the loop D-07 describes can hang a test.** A `while remaining > lead: sleep(remaining - lead)` loop never finishes under an injected clock whose sleep cannot advance a float (it hung my first test run). The shape to use is: sleep at most once, then yield in a loop until the deadline, checking stop and the slot each turn (`_wait_until` below).

Third, **D-24's "same complete-frame count either way" is false with the demo ffmpeg as written.** The demo ffmpeg (`-re`, lavfi) emits about 20 frames within the first 100 ms and then paces normally (62 fps average over 10 s). The unpaced server forwards all of them; the pacer, by D-02, keeps the newest and drops 12 to 18. Probe counts those as "incomplete" because it measures the frame-ID range. Steady state has zero drops. With a steady source the counts match exactly (598 against 598). The check must either ignore the first second or compare with a tolerance, see Open Questions.

Fourth, **the single-buffer client change is worth far more than its description suggests.** The current `add` copies the `Partial` out of the dictionary, mutates it, and stores it back, so each packet copies the whole `[Data?]` array (copy-on-write on a second reference). A 100-slice frame costs 161.6 us and a 220-slice frame 706 us, which is quadratic. Mutating the partial in place through `partials[id, default:]` and one flat buffer brings those to 16.5 us and 35.3 us. The same in-place mutation is mandatory for the flat buffer: copying a `Partial` out of the dictionary would copy 138 KB per packet.

CONTEXT.md says 1080p60 with the demo is "around 100 or more" datagrams; measured, the demo gives 62 to 70 (median 67, 44.5 Mbps). 100 datagrams is a 138 KB frame (66 Mbps) and 220 is a 300 KB frame (146 Mbps); which one a real card produces depends on the card's own MJPEG quality. The planner should not size anything on either number; `pace_plan` handles all of them.

**Primary recommendation:** Build the server in one plan from the prototype code below (reader, `FrameSlot`, pacer, `_send_datagrams`, validation), build the client in a second plan by mutating `Partial` in place with a flat buffer plus a per-slice fallback, run the two concurrently only if no other agent is editing `client/`, and finish with a third plan for docs, scripts and the owner's UAT.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Frame splitting, frame ID and capture stamp | Server reader thread | none | D-01, D-04: the stamp is taken where the frame appears, so pacing delay is visible to the client |
| Spreading datagrams in time | Server pacer thread | none | Only the sender can shape its own traffic; no kernel qdisc available (deferred) |
| Dropping a late frame | Server slot (newest wins) | Client assembler (evicts partials) | Server drops whole frames cheaply; client drops what the network broke |
| Wire bytes | Server `_send_datagrams` | `tools/probe.py`, client `Wire` | Wire format v1 unchanged; header layout stays mirrored in three places |
| Single-buffer reassembly | Client video queue (`FrameAssembler`) | none | Confined to the video queue, no lock (Phase 3 rule) |
| Loss counters | Client `StreamStats` (lock-protected) | `StatsOverlay`, `--log-stats` | Fed on the video queue, read once a second on the main actor |
| Pacing visibility | `tools/probe.py` | none | Receive-side spread is the only way to see pacing without the app |

## Standard Stack

No new dependencies. Server stays Python 3.11+ standard library; client stays free of third-party packages.

### Core
| Library / API | Version | Purpose | Why standard |
|---------------|---------|---------|--------------|
| `socket.socket.sendmsg` | stdlib | One syscall gathering header and payload slice | [CITED: docs.python.org/3/library/socket.html] "gathering the non-ancillary data from a series of buffers and concatenating it into a single message"; "Availability: Unix, not WASI"; added in 3.3 |
| `memoryview` | stdlib | Zero-copy payload slices; used as a context manager | Verified here: wire bytes identical to `sendto(header + payload)` |
| `threading.Condition` | stdlib | The one-frame slot | Wake on put and on close |
| `threading.Event.wait(timeout)` | stdlib | The one sleep per group, doubles as the stop wake-up | Measured equal to `time.sleep` (table below) |
| `time.perf_counter` | stdlib | Absolute deadlines | [CITED: docs.python.org/3/library/time.html] same clock as `time.monotonic()` on CPython; no relation to wall time |
| `time.sleep(0)` | stdlib | The yield in the spin; releases the GIL | Measured below |
| Swift `Data(count:)`, `withUnsafeMutableBytes` | Swift 5.10 tools | Flat frame buffer | Prototype passes 110 tests (1 skipped) and TSan |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| `Event.wait` for the sleep | `time.sleep` | Identical accuracy (table); `Event.wait` is interrupted by stop, `time.sleep` is not. Use `Event.wait` |
| `time.sleep(0)` yield | `while clock() < d: pass` | Starves the reader of the GIL for up to the 5 ms switch interval (measured 12 ms worst case). Never use |
| 0.3 ms lead | 0.1 ms lead | Cuts pacer CPU from 25 percent to 16 percent at 100 datagrams on this Mac (measured), but Linux sleep overshoot is not measurable here. Keep 0.3 ms; revisit after the owner's Linux measurement |
| A packed-slice cap (`maxPackedSlices`) | none | Measured not needed, see the client section |

**Installation:** none. **Version verification:** Python 3.12.14 and ffmpeg 9.0.2 on this Mac; Python 3.11 and 3.13 are not installed here, so CI's two Linux interpreters are untested by me (Assumption A3).

## Package Legitimacy Audit

No external packages are installed or recommended by this phase (standard library and system frameworks only). Nothing to audit.

**Packages removed due to [SLOP] verdict:** none
**Packages flagged as suspicious [SUS]:** none

## Project Constraints (from CLAUDE.md)

- Wire format is version 1 and must stay compatible; new server events are safe, header changes are not.
- Never add a queue to the video path: a frame is shown when complete or dropped. The slot is one frame, newest wins, which is the allowed shape.
- Server: Python 3.11+, standard library only. Client: no third-party Swift packages, macOS 14+, swift-tools 5.10.
- The packet header layout is defined three times (`server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`); this phase adds a fourth tie, `VIDEO_PAYLOAD` against `Wire.videoPayloadSize`.
- The server answers `hello` only after `pre_start` finishes (up to 15 s); the server drops a client after 3 s without a ping.
- Client threading: `VideoPipeline.handle` runs on the video receive queue; reassembly and decoder state belong to that queue only. `FrameAssembler` stays lock-free.
- Real capture-card and Wi-Fi behaviour can only be checked on the owner's Linux box; `--demo` on a Mac covers everything else.
- CI: `macos-15`, `ubuntu-24.04`; the Python job runs `python -X dev -W error -m unittest discover -s server/tests -t server` on 3.11 and 3.13, then `bash tools/smoke.sh`.
- Work on a branch, commit as `dylenq`, no Claude attribution.

## Server: measured evidence (items 1 to 7)

### How the numbers were taken, and one trap

All server numbers come from `exp/bench_pacer.py` (the scratch `Streamer` started for real, with a recording wrapper around its socket that timestamps every `sendmsg` with `perf_counter`, forwarding to a loopback sink that is not read), and from the real server plus `tools/probe.py` on free loopback ports (`exp/probe_run.sh`). Two sources were used: the real demo ffmpeg, and `exp/steady_source.py`, a stand-in that writes one JPEG-shaped frame of a chosen size every 1/60 s (so frame sizes of a real card can be reproduced exactly).

**Trap for whoever repeats this:** for the first part of this session timers on this Mac were throttled (`time.sleep(100 us)` returned after 6 ms, `sleep(1 ms)` after 51 ms, `kevent` timers were exact), probably load from other agents' builds. Every number taken then was wrong and was discarded. It cleared on its own; `taskpolicy` and QoS calls did nothing. Before trusting any timing run, run `exp/overshoot2.py` first and check that `time.sleep` overshoot is under about 30 percent of the request. All tables below were taken after it cleared and re-run with the final code.

### Datagrams per frame (the "about 100" against "about 220" disagreement)

Datagrams per frame is `ceil(frame_bytes / 1380)` (`VIDEO_PAYLOAD`). It depends only on the frame size. [VERIFIED: Read capture-streamd.py:33-36] `VIDEO_HEADER = struct.Struct("!2sBBIHHQ")  # 20 bytes`, `MAX_DATAGRAM = 1400`, `VIDEO_PAYLOAD = MAX_DATAGRAM - VIDEO_HEADER.size`, so 1400 - 20 = 1380.

| Source | Frame size | Datagrams | Rate (probe) |
|--------|-----------:|----------:|-------------:|
| Demo ffmpeg 720p60 (`testsrc2`, `-q:v 4`) | about 55 KB | 37 to 42, median 40 | 26.6 Mbps |
| Demo ffmpeg 1080p60 | about 92 KB | 62 to 70, median 67 | 44.5 Mbps |
| "about 100" in the project notes | 138 KB | 100 | 66 Mbps |
| "about 220" in PITFALLS.md | 300 KB | 218 to 220 | 146 Mbps (matches its "145 Mbps") |

Neither project figure is the demo's. The notes disagree because they assume different card bitrates, and PITFALLS.md's 220 is what a card at about 145 Mbps would give. A real UVC capture card's MJPEG size is set by the card's own encoder and the picture, so the planner must treat 40 to 220 as the range and size nothing on one number. [VERIFIED: measured here; sizes from `exp/bench_pacer.py` and `tools/probe.py`]

### Pacer prototype

Reader to slot to pacer to `sendmsg`. Full code (this is the scratch `server/capture-streamd.py`, diff against the repo; everything not shown is unchanged):

```python
PACE_MIN_GAP = 0.0001  # no gap between two datagram groups may be shorter than this (100 us)
PACE_SPIN = 0.0003  # sleep until this long before a group's deadline, then yield until it

DEFAULT_CONFIG = {  # ... existing keys ...
    "pace": True,
    "pace_fraction": 0.25,
    "pace_burst": 4,
}

def pace_plan(count, frame_interval, fraction, burst):
    """When to send each datagram of one frame: a list of (first_index, last_index_exclusive, offset_seconds).

    Datagrams go out in groups of `burst`; group k starts k * gap after the first, and the last group
    starts exactly fraction * frame_interval after it. A frame of `burst` datagrams or fewer is one group
    at offset 0. If that gap would be shorter than PACE_MIN_GAP the groups get bigger (fewer, evenly
    spaced) rather than the gaps shorter, since a wait that short cannot be honoured."""
    if count <= 0:
        return []
    spread = fraction * frame_interval
    size = burst
    groups = -(-count // size)
    if groups > 1 and spread / (groups - 1) < PACE_MIN_GAP * (1 - 1e-9):
        most = int(spread / PACE_MIN_GAP * (1 + 1e-9)) + 1  # most groups whose gaps all reach PACE_MIN_GAP
        size = -(-count // max(most, 1))
        groups = -(-count // size)
    if groups == 1:
        return [(0, count, 0.0)]
    gap = spread / (groups - 1)
    return [(k * size, min((k + 1) * size, count), k * gap) for k in range(groups)]


class FrameSlot:
    """Room for one frame waiting for the pacer. The newest wins: a frame still waiting when the next one
    arrives is dropped whole and counted. close() wakes a blocked take()."""

    def __init__(self):
        self._cond = threading.Condition()
        self._item = None
        self._closed = False
        self.dropped = 0

    @property
    def pending(self):
        """True while a frame waits. A plain read: the pacer polls it between groups, so it takes no lock."""
        return self._item is not None

    def put(self, item):
        with self._cond:
            if self._closed:
                return
            if self._item is not None:
                self.dropped += 1
            self._item = item
            self._cond.notify()

    def take(self):
        """Block for the waiting frame; None once closed."""
        with self._cond:
            while self._item is None and not self._closed:
                self._cond.wait()
            if self._closed:
                return None
            item, self._item = self._item, None
            return item

    def close(self):
        with self._cond:
            self._closed = True
            self._item = None
            self._cond.notify_all()
```

`Streamer` changes:

```python
# __init__, after self._warned:
        self.pace = config.get("pace", DEFAULT_CONFIG["pace"])
        self.slot = FrameSlot()
        # Test seams for the pacer: a clock, a wait that stop can interrupt, and a yield.
        self.clock = time.perf_counter
        self.pace_sleep = self.stopping.wait
        self.pace_yield = lambda: time.sleep(0)

# start(), after the loop that starts the three reader threads, inside the same try:
            if self.pace:
                t = threading.Thread(target=self._pace_loop, daemon=True)
                t.start()
                self.threads.append(t)

# _release():
        self.stopping.set()
        self.slot.close()  # wake the pacer now; it must not send another datagram while ffmpeg is being ended
        self._terminate()
        for t in self.threads:
            t.join(timeout=2)
        self.sock.close()

# stop():
        log.info("stopped after %d frames, %d dropped by the pacer", self.frames_sent, self.slot.dropped)

    def _send_datagrams(self, frame_id, view, captured, count, first, last):
        """Send datagrams first..last-1 of one frame; False after a send error (the rest is abandoned)."""
        for index in range(first, last):
            header = VIDEO_HEADER.pack(b"CV", PROTOCOL_VERSION, 0, frame_id, index, count, captured)
            try:
                self.sock.sendmsg([header, view[index * VIDEO_PAYLOAD:(index + 1) * VIDEO_PAYLOAD]], (),
                                  0, self.video_addr)
            except Exception as e:
                self._warn_once("video send", "video send failed: %s", e)
                return False
        return True

    def _send_frame(self, frame_id, frame, captured=None):
        """Send one whole frame back to back (the unpaced path)."""
        if captured is None:
            captured = now_us()
        count = (len(frame) + VIDEO_PAYLOAD - 1) // VIDEO_PAYLOAD
        with memoryview(frame) as view:
            if self._send_datagrams(frame_id, view, captured, count, 0, count):
                self._frame_sent()

    def _frame_sent(self):
        self.frames_sent += 1
        self.last_frame_time = time.monotonic()

    def _wait_until(self, deadline):
        """Wait for a group's time: one sleep to just short of it, then yield until it passes. Returns early
        when stop is set or a newer frame is waiting (the rest of this frame then goes out at once)."""
        if self.slot.pending or self.stopping.is_set():
            return
        remaining = deadline - self.clock()
        if remaining > PACE_SPIN:
            self.pace_sleep(remaining - PACE_SPIN)  # at most once, so a sleep that cannot advance a clock cannot loop
        while self.clock() < deadline:
            if self.slot.pending or self.stopping.is_set():
                return
            self.pace_yield()

    def _pace_loop(self):
        interval = 1.0 / self.mode["fps"]
        fraction = self.config.get("pace_fraction", DEFAULT_CONFIG["pace_fraction"])
        burst = self.config.get("pace_burst", DEFAULT_CONFIG["pace_burst"])
        try:
            while not self.stopping.is_set():
                item = self.slot.take()
                if item is None:
                    break
                frame_id, captured, frame = item
                count = (len(frame) + VIDEO_PAYLOAD - 1) // VIDEO_PAYLOAD
                start = self.clock()
                sent = True
                with memoryview(frame) as view:  # the pacer holds the frame until its last datagram is out
                    for first, last, offset in pace_plan(count, interval, fraction, burst):
                        if offset:
                            self._wait_until(start + offset)
                        if self.stopping.is_set() or not self._send_datagrams(
                                frame_id, view, captured, count, first, last):
                            sent = False
                            break
                if sent:
                    self._frame_sent()
        except Exception as e:
            log.warning("video pacer failed: %s", e)

# _video_loop(), replacing the single _send_frame call inside the split loop (D-10: the one branch):
                for frame in split_frames(buf):
                    self.counters.frame_id = (self.counters.frame_id + 1) & 0xFFFFFFFF
                    if self.pace:
                        self.slot.put((self.counters.frame_id, now_us(), frame))
                    else:
                        self._send_frame(self.counters.frame_id, frame)
```

Design points the planner must carry:

- **The `pace = false` branch** lives in `_video_loop` only. Both paths call `_send_datagrams`, so there is one place that builds a header and one that calls `sendmsg`. With `pace = false` the reader calls `_send_frame(frame_id, frame)` with no `captured`, so the capture stamp is taken at send time exactly as today; no pacer thread is started (`len(s.threads) == 3`, tested). The only behavioural difference from today is `sendmsg` instead of `sendto`, proved byte-identical below. [VERIFIED: scratch tests `GatherTest`, `test_pace_false_starts_no_pacer_thread`]
- **`self.pace_sleep = self.stopping.wait`** means stop interrupts a sleeping pacer. The yield loop checks `stopping` every turn. A pacer sleeping inside `slot.take()` is woken by `slot.close()`. `_release` calls `slot.close()` right after `stopping.set()` and before `_terminate()`, so the pacer stops sending before ffmpeg's up-to-3 s termination, not after.
- **Join order in `_release`:** unchanged in shape. `self.threads` gets the pacer appended after the three readers; the loop `for t in self.threads: t.join(timeout=2)` joins all four, then `self.sock.close()`. The pacer is the only thread that can be inside `sendmsg` at that moment (the reader no longer sends when `pace = true`), so joining it before the close keeps the Phase 2 rule. The pacer is appended last so an existing test that fails the second `Thread.start` still means "audio reader"; a new test fails the fourth.
- **`last_frame_time`** is set by `_frame_sent`, i.e. when a frame's last datagram leaves, so `Server.check_frames` (frozen-card warning) keeps its meaning. If the plan prefers "frames arriving from the card", set it in the reader instead; either works.
- **Frames abandoned mid-send** (stop, or a send error) are neither `frames_sent` nor `slot.dropped`. That is correct and matters for the restart test: `frames_sent + dropped <= frame_id`.
- **The restart creates a new `Streamer`**, hence a new `FrameSlot`, pacer and `slot.dropped`; `Counters.frame_id` is shared across restarts. The stop log therefore reports per-streamer figures, as `frames_sent` already does.

### Measured: sender-side spread and lateness (steady source, final code)

Planned last-group offset at 60 fps and `fraction = 0.25`: 4.167 ms. "late" is the start time of a group minus (first datagram of the frame plus its planned offset), taken at the socket wrapper.

| Frame | Datagrams | Unpaced spread (median) | Paced spread (median / p90 / max) | Group lateness median / p99 / max | Groups > 300 us | Slot drops in 6 s | Pacer thread CPU | Whole process CPU (paced vs unpaced) |
|-------|----------:|------------------------:|----------------------------------:|----------------------------------:|----------------:|------------------:|-----------------:|--------------------------------------:|
| 55 KB (720p) | 40 | 0.26 ms | 4.185 / 4.187 / 4.92 ms | -2 / -1 / 71 us | 0.0 % | 0 | 15.9 % | 16.5 % vs 2.2 % |
| 92 KB (1080p demo size) | 67 | 0.42 ms | 4.178 / 4.179 / 4.23 ms | -3 / -2 / 286 us | 0.0 % | 0 | 25.0 % | 25.9 % vs 3.5 % |
| 138 KB | 100 | 0.63 ms | 4.181 / 4.183 / 4.19 ms | -4 / -2 / 468 us | 0.0 % | 0 | 25.1 % | 26.4 % vs 5.1 % |
| 300 KB | 218 (37 groups of 6 after merge) | 1.32 ms | 4.168 / 4.172 / 4.20 ms | -5 / -3 / 1888 us | 0.2 % | 0 | 25.0 % | 27.9 % vs 10.6 % |

With the real demo ffmpeg (one run each, 8 s): 720p60 spread 4.183 ms, lateness median -4 us, 0.2 % of groups over 300 us, 18.2 % pacer CPU; 1080p60 spread 4.177 ms, 0.5 % over 300 us, 25.0 % pacer CPU. [VERIFIED: measured, `exp/bench_pacer.py`]

Reading the table:

- The achieved spread matches the plan to within 0.02 ms at every size, including the merged 218-datagram case. Negative lateness medians are the time the first `sendmsg` itself takes (the plan's t0 is taken just before it).
- The occasional 0.3 to 1.9 ms late group is a descheduled thread. Late groups are sent at once and later groups are not pushed back (deadlines are absolute), so a late group never delays the next frame.
- **The pacer thread CPU equals `fraction` of one core whenever the gap is under `PACE_SPIN`**: from 57 datagrams up (`4.167 ms / 16 groups = 260 us`). Below that it sleeps for part of each gap. This is not a bug; it is D-07 with 4-datagram groups. A Pi-class server should know. **The lever is `pace_burst`**: larger groups mean fewer, wider gaps, and a gap wider than the lead is mostly slept, not spun. Measured at 92 KB (67 datagrams, one 6 s run each, spread always 4.18 to 4.20 ms, no group over 300 us late, no drops): `pace_burst = 4` 25.0 percent pacer CPU (gap 260 us, pure spin), `8` 12.8 percent (gap 595 us), `16` 2.6 percent (gap 1.04 ms); at 40 datagrams (720p) `8` gives 1.8 percent. The price is bigger micro-bursts on the air (8 datagrams is 11 KB, 16 is 22 KB), which is the thing pacing exists to avoid, so the default stays at D-06's 4 and the README names `pace_burst = 8` as the first thing to try on a small server. Lowering `pace_fraction` also lowers the spin (it is `fraction` of a core at burst 4).
- At 218 datagrams unpaced sending already takes 1.3 ms on this Mac, so pacing still has room. (An earlier run during the throttle showed 6 ms and a "second floor"; that was the throttle, discarded.)

### Measured: what the receiver sees (`tools/probe.py`, loopback, 10 s)

| Run | Complete / incomplete | capture to receive median / p90 | Packet spread median / p90 | Server stop line |
|-----|----------------------:|--------------------------------:|---------------------------:|------------------|
| steady 92 KB, 1080p60, `pace = false` | 598 / 0 | 0.5 / 0.5 ms | 0.4 / 0.4 ms | 0 dropped |
| steady 92 KB, 1080p60, `pace = true` | 598 / 0 | 4.3 / 4.3 ms | 4.2 / 4.2 ms | 0 dropped |
| steady 138 KB, 1080p60, off | 598 / 0 | 0.6 / 0.7 ms | 0.6 / 0.6 ms | 0 dropped |
| steady 138 KB, 1080p60, on | 598 / 0 | 4.3 / 4.3 ms | 4.2 / 4.2 ms | 0 dropped |
| demo ffmpeg 720p60, off | 619 / 0 | 0.6 / 0.8 ms | 0.5 / 0.6 ms | 0 dropped |
| demo ffmpeg 720p60, on | 604 / 14 | 4.3 / 4.3 ms | 4.2 / 4.2 ms | 14 dropped by the pacer |
| demo ffmpeg 1080p60, off | 620 / 0 | 0.6 / 0.7 ms | 0.5 / 0.6 ms | 0 dropped |
| demo ffmpeg 1080p60, on | 603 / 15 | 4.3 / 4.3 ms | 4.2 / 4.2 ms | 15 dropped by the pacer |

- The delay rises by the spread minus what unpaced sending already spends (4.3 - 0.5 = 3.8 ms at 92 KB), not by the full spread. On a real NIC the unpaced send time is smaller, so expect the rise to be closer to the spread. D-04 holds: the stamp is taken by the reader, so the rise is visible.
- **Demo-source startup burst.** `exp/demo_cadence.py` shows the demo ffmpeg writing 20 to 27 frames inside the first 50 to 100 ms (gaps of 0.1 to 5 ms), then 16.6 ms gaps (p5 10 ms, p95 22 ms); average 62 fps. The slot keeps the newest of the burst. Drops over 3 s: 17; over 15 s: 18. So steady-state drops are zero and the 12 to 18 drops happen once at start. Probe counts them as "incomplete" because it measures the frame-ID range (a pacer drop is a skipped ID, not a partial frame). The client will show them as `dropped`, not `incomplete`.
- `tools/smoke.sh` (720p60, 5 s, default config) passes both ways. With pacing on it reported 299 complete, 19 incomplete over 5 s, again the startup burst.

### Item 2: the wait primitive

Per-wait overshoot (time the wait returned after its deadline), 200 independent waits per cell, Python 3.12 on macOS, after the throttle cleared (`exp/overshoot2.py`). Median and p99 in microseconds.

| Primitive | 100 us gap | 200 us | 500 us | 1 ms |
|-----------|-----------:|-------:|-------:|-----:|
| `time.sleep` to the deadline | 26 / 39 | 53 / 65 | 139 / 151 | 266 / 277 |
| `Event.wait(timeout)` | 32 / 46 | 57 / 63 | 140 / 178 | 271 / 309 |
| yield loop (`time.sleep(0)`) | 0 / 4 | 0 / 0 | 0 / 0 | 0 / 1 |
| busy loop (`pass`) | 0 / 0 | 0 / 0 | 0 / 2 | 0 / 0 |
| `time.sleep` for the gap minus 300 us, then yield | 0 / 0 | 0 / 0 | 0 / 0 | 0 / 1 |
| `Event.wait` for the gap minus 300 us, then yield | 0 / 0 | 0 / 0 | 0 / 1 | 0 / 1 |

- `time.sleep` and `Event.wait` are equivalent for this purpose; use `Event.wait` (`self.stopping.wait`) because it doubles as the stop wake-up.
- On this Mac the sleep overshoots by about 26 percent of the request (macOS timer leeway). A 300 us lead absorbs that for waits up to about 1.4 ms. Pacing gaps are 77 to 460 us at 60 fps, so the sleep is short or absent.
- **GIL.** With the pacer in a `time.sleep(0)` loop, a thread blocked in `os.read` wakes in a median of 5 us (max 69 us) at the default 5 ms switch interval. With a `pass` loop the same thread wakes in a median of 12 us but p90 6.0 ms and max 12 ms at 5 ms, and a median of 757 us at 0.5 ms (`exp/gil.py`). A thread blocked in `os.read` has released the GIL, but needs it back on return, and a pure-Python spinner only gives it up at the switch interval. `time.sleep(0)` releases it on every iteration. Conclusion: the yield must release the GIL and `sys.setswitchinterval` must not be touched. [VERIFIED: measured]
- **Linux expectation.** [CITED: man7.org/linux/man-pages/man2/PR_SET_TIMERSLACK.2const.html] timer slack is 50 us for init and inherited, applies to `nanosleep`, `clock_nanosleep`, `select`, `futex` and library functions built on them, and is not applied to real-time threads. [CITED: docs.python.org/3/library/time.html] since 3.11 `time.sleep` uses `clock_nanosleep()` where available ("resolution: 1 nanosecond") and "may be longer than requested by an arbitrary amount, because of the scheduling of other activity". Python's own timed wait on a `Condition` or `Event` is built on a timed lock acquire that the same kernel mechanisms serve [ASSUMED]. `perf_counter` is `CLOCK_MONOTONIC` on Linux [ASSUMED; the docs only say it is the same clock as `time.monotonic()` on CPython], so deadlines are absolute and immune to wall-clock steps. The slack is an absolute 50 us (not a percentage as on macOS), so a sleep of 163 us lands at about 220 to 320 us; typical wake-up latency of 60 to 150 us with worse tails under load is from STACK.md and is [ASSUMED]. A 300 us lead is therefore three times the expected overshoot, with the spin as the safety net. If the owner's box shows lateness above 300 us in the UAT (probe spread above 4.5 ms at 60 fps), raise `PACE_SPIN`, not the config.
- **Recommended shape and constant:** `PACE_SPIN = 0.0003`; one `pace_sleep` per group at most, then yield. Keep `PACE_MIN_GAP = 0.0001` (merging groups below 100 us), which at 60 fps and `fraction = 0.25` only triggers from 43 groups, i.e. 169 or more datagrams at `burst = 4` (the 218-datagram row).

### Item 3: `pace_plan` arithmetic and the table of cases

Let `spread = fraction * frame_interval`, `size = burst`, `groups = ceil(count / size)`.

1. `count <= 0`: `[]` (the caller never passes it; return empty rather than raise).
2. If `groups > 1` and `spread / (groups - 1) < PACE_MIN_GAP`: merge. `most = floor(spread / PACE_MIN_GAP) + 1` is the most groups whose gaps all reach `PACE_MIN_GAP` (the `1e-9` factors keep float error from dropping a group at an exact boundary). `size = ceil(count / most)`; recompute `groups = ceil(count / size)`, which is at most `most`, so the gap only grows.
3. `groups == 1`: `[(0, count, 0.0)]`.
4. Otherwise `gap = spread / (groups - 1)` and group k is `(k * size, min((k + 1) * size, count), k * gap)`. The last group starts at exactly `spread`.

Invariants (checked by the property test over 3000 random inputs): groups are contiguous from 0 to `count`; offsets start at 0.0, never decrease, and the last equals `spread` when there is more than one group; every gap is at least `PACE_MIN_GAP`.

| Case (fps 60, fraction 0.25, burst 4 unless noted) | Expected |
|-----|----------|
| count 0 | `[]` |
| count 1, 3, 4 | `[(0, count, 0.0)]` |
| count 5 | `[(0, 4, 0.0), (4, 5, 0.004166...)]` |
| count 9 | groups `(0,4) (4,8) (8,9)` at `0, spread/2, spread` |
| count 100 | 25 groups of 4, gap 173.6 us |
| count 220 | merged: 37 groups of 6, first gap 115.7 us (55 groups of 4 would be 77 us apart) |
| count 50, fps 240, fraction 0.01 | spread 41.7 us is under one gap: single group `(0, 50, 0.0)` |
| burst 1, count 3 | three groups of one |
| burst 64, fraction 0.9, count 5 | single group |

Note a 5-datagram frame is two groups 4.2 ms apart (one group of 4 and one of 1). That is what D-05 says; it is harmless because small frames are rare.

### Item 4: stop and failure behaviour (real child)

`control_harness.STAND_IN` gets three modes, `big`, `one` and `die-mid-frame` (additive; the existing modes are untouched). The `big` mode is shown first in the listing below:

```python
if mode == "big":  # 20 KB frames (15 datagrams), so a paced frame takes real time to send
    frame = b"\xff\xd8\xff" + b"\1" * 20000 + b"\xff\xd9"
    while True:
        os.write(audio_fd, b"\0" * 960)
        os.write(1, frame)
        time.sleep(0.01)
if mode == "one":  # a single 20 KB frame, then silence until killed
    os.write(1, b"\xff\xd8\xff" + b"\1" * 20000 + b"\xff\xd9")
    time.sleep(60)
if mode == "die-mid-frame":  # three whole frames, the last with half of a fourth right behind it, then death
    frame = b"\xff\xd8\xff" + b"\1" * 20000 + b"\xff\xd9"
    for _ in range(2):
        os.write(1, frame)
        time.sleep(0.01)
    os.write(1, frame + frame[:10000])
    sys.stderr.write("fake ffmpeg: died\n")
    sys.exit(1)
```

(Both go after the `audio_fd = ...` and "started" lines inside the f-string, with doubled backslashes as the file already does.) New file `server/tests/test_pacer_child.py` (scratch copy, 6 tests, ran 3 times in a row, about 8 s each, all under `-X dev -W error`):

| Test | What it proves |
|------|----------------|
| `test_stop_with_the_pacer_mid_frame_and_a_frame_waiting` | Looped 30 times. Stand-in mode `one` writes a single 20 KB frame and then goes silent; the streamer is the 1 fps mode with `pace_fraction = 0.9`, `pace_burst = 1`, so group 1 is 64 ms after group 0. The test replaces `pace_sleep` with a wrapper that sets an event and then calls `stopping.wait`, waits for the event (the pacer sent group 0 and is asleep mid-frame), puts a second frame in the slot by hand (`slot.pending` is True), then calls `stop()`. Asserts: `stop()` under 2 s; no thread alive; socket closed; `(frames_sent, slot.dropped) == (0, 0)` (cut off mid-frame, neither); the waiting frame discarded (`pending` False); exactly one `CV` datagram reached the receiver (group 0), none after the stop; `fd_listing()` and `threading.enumerate()` back to before; no child. With a continuous source this state is only transient, because D-03 rushes the old frame as soon as the next one arrives, so it must be set up by hand like this |
| `test_stop_when_the_slot_is_empty_and_the_pacer_blocked_in_take` | 100-byte frames (one datagram, nothing to pace): the pacer sits in `slot.take()`; `stop()` wakes it |
| `test_a_third_start_failure_after_the_pacer_started_releases_everything` | the fourth `Thread.start` fails (video, audio, stderr, pacer): `_release` closes the slot, joins the three running threads, closes the socket, no descriptor left |
| `test_pace_false_starts_no_pacer_thread` | `len(s.threads) == 3`, datagrams still arrive, `slot.dropped == 0` |
| `test_a_send_error_in_the_pacer_with_a_real_child_costs_one_frame_and_no_thread` | the real stand-in child (`big` mode) with a socket wrapper whose third `sendmsg` raises `OSError`: one warning `video send failed`, `frames_sent` still reaches 3 (the pacer went on), `stop()` leaves no descriptor or child |
| `RestartMidFrameTest` | real `Server` and `Streamer` around `die-mid-frame` (two frames 10 ms apart, then a third frame immediately followed by half of a fourth and exit, so the pacer is usually still inside the third frame's 4 ms spread when the child dies; the test cannot force that instant, it proves a reader cut mid-frame plus restart with the pacer and slot rebuilt) with `RESTART_DELAYS = (0, 0, 0)`: four streamers are made (start plus three restarts), each with its own `FrameSlot` object, all sharing one `Counters` whose `frame_id` ends at 12 (3 frames per run, numbering continued across restarts); `frames_sent + slot.dropped <= 12` (the cut-off frame is neither); every thread of every streamer dead; `fd_settled` back to before; no child. asyncio's own `asyncio_N` `to_thread` worker is ignored by name when comparing thread sets |

The unit-level failure cases are in `test_pacer.py` (injected clock, no waiting): stop is checked between groups (8 datagrams sent, then stop, the next group never starts, `frames_sent == 0`); a send error on the third datagram abandons that frame, warns once, and the pacer goes on to the next frame (`frames_sent == 1`, 2 datagrams of frame 5 and all 20 of frame 6 on the wire). The same error is also exercised against the real child in the table above.

**Existing tests that break and must be edited (three, found by running the old suite against the prototype):**

1. `test_streamer_loops.py::BufferCapTest::test_normal_frame_split_across_reads_completes` and `SendErrorTest::test_send_errors_drop_datagram_and_warn_once`: these drive `_video_loop` or `_send_frame` with `srv.DEFAULT_CONFIG`, which is now `pace = true`, so the reader hands frames to a slot nobody reads and `frames_sent` stays 0. Fix: `make()` builds `dict(srv.DEFAULT_CONFIG, pace=False)`, and `Recorder` gains a `sendmsg(self, buffers, ancdata, flags, addr)` that raises from the same `errors` list and appends `b"".join(bytes(b) for b in buffers)` to `sent`. `Recorder.sendto` stays for the audio tests.
2. `test_wire_golden.py::SendFrameCallSiteTest::test_send_frame_header_fields`: its `Recorder` only has `sendto`. Replace with `sendmsg(self, buffers, ancdata, flags, addr)` appending `(b"".join(bytes(b) for b in buffers), addr)`.

After those edits the whole suite is 155 tests (138 plus 17 new) and passes under `python3 -X dev -W error -m unittest discover -s server/tests -t server` (the CI form) and under `-t .`. [VERIFIED: ran]

### Item 5: `sendmsg`, `memoryview` lifetime, and the recording fake socket

- `socket.sendmsg([header, memoryview_slice], [], 0, addr)` on a UDP socket on macOS returned 1400 and the receiver got one 1400-byte datagram; three buffers also gather into one datagram. `os.sysconf("SC_IOV_MAX")` is 1024 here; two buffers are far under any limit. Linux: [CITED: docs.python.org/3/library/socket.html] "Availability: Unix, not WASI. Most Unix platforms", "the operating system may set a limit (`SC_IOV_MAX`) on the number of buffers", and since 3.5 an interrupted call retries (PEP 475). `address` is accepted on an unconnected UDP socket. Python 3.11 and 3.13 not run here (A3).
- **Time per frame**, interleaved, 150 frames, 1080p-sized, loopback (`exp/sendmsg_bench.py`): 92 KB (67 datagrams) `sendto` 0.301 ms, `sendmsg` 0.300 ms; 300 KB (218 datagrams) 0.980 ms against 0.983 ms. The syscall is 4.5 us per datagram either way. Building headers and payloads without a syscall: 12 us against 8 us per 67-datagram frame, 36 us against 26 us per 218. So WIFI-03 removes about 10 us of copying per large frame, under 1 percent of the send time. It satisfies the requirement and is not measurable in end-to-end delay; say so in the summary rather than claiming a speedup.
- **Recording-fake-socket test** (`test_pacer.py::GatherTest`): for frame sizes 1, 1379, 1380, 1381, 2760, 150000 and a random one, a fake socket with only `sendmsg` joins each call's buffers; the expected value is built the old way, `VIDEO_HEADER.pack(b"CV", 1, 0, frame_id, i, count, captured) + frame[i*P:(i+1)*P]`. Equal for every size. A separate script ran the unmodified repo `Streamer._send_frame` against `sendto` recording and the new one against `sendmsg` recording on 11 sizes (including 1, 1379, 1380, 1381, 2760, 137999, 138000, 300000): identical bytes and addresses, `frames_sent == 1` each.
- **`memoryview` lifetime.** `bytes` is immutable and the slot holds a reference to the frame until `take()` hands it over; the pacer's local `frame` and `with memoryview(frame) as view:` hold it for the whole of the frame, so the last datagram's slice is always valid. Verified under `-X dev -W error`: `view.release()` succeeds while a sub-slice is alive (the slice keeps the buffer), and a view keeps the bytes alive after the last tuple reference is dropped and `gc.collect()` runs. `slot.close()` drops the waiting frame (`_item = None`), which is right on stop. The `with` form gives a deterministic release, so a later change that stores a slice cannot silently extend a frame's life.

### Item 7: config validation (D-11)

Added at the end of `validate_config` (after the `default_mode` check), in the file's style (one line, `ConfigError`, status 2 through `run()`):

```python
    if type(config.get("pace")) is not bool:
        raise ConfigError("pace must be true or false")
    fraction = config.get("pace_fraction")
    if type(fraction) not in (int, float) or not (0 < fraction <= 0.9):  # nan fails both comparisons
        raise ConfigError("pace_fraction must be a number above 0 and at most 0.9")
    burst = config.get("pace_burst")
    if not is_int(burst) or not 1 <= burst <= 64:
        raise ConfigError("pace_burst must be a whole number from 1 to 64")
```

`type(x) is bool` and `type(x) not in (int, float)` reject `True` (a bool is an int subclass, the file's `is_int` rejects it for the same reason). Verified outputs: `pace` rejects `"yes"`, `1`, `0`, `None`; `pace_fraction` rejects `0`, `0.95`, `1`, `nan`, `inf`, `-0.1`, `True`, `"0.25"`, `None`, accepts `0.9`, `0.01`, `0.5`; `pace_burst` rejects `0`, `65`, `4.0`, `True`, `"4"`, `-1`, `None`, accepts `1`, `64`. A real start with `pace_fraction = 1.5` in the TOML prints `capture-streamd: pace_fraction must be a number above 0 and at most 0.9` and exits 2. `load_config` needs no change: its shallow `dict(DEFAULT_CONFIG)` copy picks up the three new defaults and `config.update(loaded)` overrides them. The tuning keys are read only by the pacer, so a bad `pace_burst` with `pace = false` is still rejected (validation does not look at `pace`), consistent with "all three checked".

## Item 10: `tools/probe.py` spread figure (D-23)

Yes, cheap, and it changes neither existing output lines nor the exit status. Scratch diff (4 lines of logic):

```python
    complete, video_bytes, video_delays, spreads = [], 0, [], []                 # was: ... video_delays = [], 0, []
        f = frames.setdefault(fid, [count, {}, cap, time.perf_counter()])        # last item: first packet's arrival
            spreads.append((time.perf_counter() - f[3]) * 1000)                  # after complete.append(fid)
    # after the loop that prints the two "capture->receive delay" lines, before the "audio:" line:
    if spreads:
        spreads.sort()
        print(f"video packet spread (first to last packet of a frame): median {statistics.median(spreads):.1f} ms, "
              f"p90 {spreads[int(len(spreads) * 0.9)]:.1f} ms")
```

It prints `video packet spread (first to last packet of a frame): median 4.2 ms, p90 4.2 ms` with pacing on and `0.5 ms / 0.6 ms` with it off (table above). The `frames` dict comment in `probe.py` already says "first_seen" is a field; the existing list only had three. The new line is printed only when a frame completed, and `ok` is computed from the same variables as before. `e2e-reconnect.sh` runs the probe and logs its output without parsing it (checked: `probe.log` is written at line 251 and never read).

## Client: single-buffer assembly (item 8, D-16 to D-19)

**Rebase note.** While this research ran, another agent committed to `client/` (`FrameAssembler.swift` went from sha1 `d6bcd7a...` to `409f3a96ee845a3b9cc6ed66e2e571c086ba5468`, adding `lateResyncFrames`, `maxReportedSkip`, `farAhead`, `evicted`, `touched` and the eviction order; `ConnectionMachine`, `StreamClient`, `VideoPipeline`, `Views`, and `scripts/delay-compare.sh` also changed). The prototype was re-based onto the 409f3a96 version and re-tested: baseline 94 tests, then 110 with the prototype (11 packed-assembly, 3 stats, 1 real-decode, 1 benchmark). The final re-read of the repo's `FrameAssembler.swift` just before this file was finished still showed `409f3a96`. The plan must apply the change below to whatever the file is when it runs. It is written as a change to **one private type and the three lines of `add` that touch it**, with invariants, not line numbers.

### The storage change

Replace `Partial.slices: [Data?]` plus `received` with:

```swift
/// A frame being received. While every slice so far has the length a conforming sender uses (all but the
/// last exactly `Wire.videoPayloadSize` bytes, the last 1...`Wire.videoPayloadSize`), the slices are copied
/// straight into `packed`, slice i at i * `Wire.videoPayloadSize`. The first slice that breaks that rule
/// moves the frame, for good, to one `Data` per slice in `slices`.
private struct Partial {
    let count: Int
    let captureMicros: UInt64
    /// `count * Wire.videoPayloadSize` bytes, or nil once the frame has fallen back to `slices`.
    var packed: Data?
    /// Empty while `packed` is in use.
    var slices: [Data?] = []
    /// Which slice indexes have arrived; the one record of that in both layouts.
    var have: [Bool]
    var received = 0
    /// Length of slice `count - 1` once it has arrived (packed layout only).
    var lastLength = 0
    /// Value of `clock` when a slice last arrived; the smallest is the longest idle.   (existing field, kept)
    var touched: UInt64 = 0

    init(count: Int, captureMicros: UInt64, firstIndex: Int, firstLength: Int) {
        self.count = count
        self.captureMicros = captureMicros
        have = Array(repeating: false, count: count)
        if Self.fits(index: firstIndex, count: count, length: firstLength) {
            packed = Data(count: count * Wire.videoPayloadSize)
        } else {
            slices = Array(repeating: nil, count: count)
        }
    }

    private static func fits(index: Int, count: Int, length: Int) -> Bool {
        index == count - 1 ? (1...Wire.videoPayloadSize).contains(length) : length == Wire.videoPayloadSize
    }

    /// Stores one slice; false for a duplicate (nothing changes).
    mutating func store(index: Int, payload: UnsafeRawBufferPointer) -> Bool {
        guard !have[index] else { return false }
        if packed != nil, Self.fits(index: index, count: count, length: payload.count) {
            let offset = index * Wire.videoPayloadSize
            packed!.withUnsafeMutableBytes {
                $0.baseAddress!.advanced(by: offset).copyMemory(from: payload.baseAddress!, byteCount: payload.count)
            }
            if index == count - 1 { lastLength = payload.count }
        } else {
            unpack()
            slices[index] = Data(payload)
        }
        have[index] = true
        received += 1
        return true
    }

    /// Leaves the packed layout, keeping every slice already copied.
    private mutating func unpack() {
        guard let flat = packed else { return }
        slices = Array(repeating: nil, count: count)
        for i in 0..<count where have[i] {
            let start = i * Wire.videoPayloadSize
            slices[i] = flat.subdata(in: start..<(start + (i == count - 1 ? lastLength : Wire.videoPayloadSize)))
        }
        packed = nil
    }

    /// The finished JPEG. Call only when every slice has arrived.
    func joined() -> Data {
        if let flat = packed { return flat.prefix((count - 1) * Wire.videoPayloadSize + lastLength) }
        var jpeg = Data(capacity: slices.reduce(0) { $0 + ($1?.count ?? 0) })
        slices.forEach { jpeg.append($0!) }
        return jpeg
    }
}
```

and, in `add`, replace the block from `var frame = partials[packet.frameID] ?? Partial(...)` to the `guard frame.received == ...` with:

```swift
// The stored count must equal this packet's (WR-01, keep this comment's reason).
if let stored = partials[packet.frameID]?.count, stored != packet.count { return nil }
// Mutate the partial where it lives. Copying it out first would leave two references to its buffer and
// make the next write copy the whole frame, once per packet.
let accepted = partials[packet.frameID, default: Partial(
    count: packet.count, captureMicros: packet.captureMicros,
    firstIndex: packet.index, firstLength: packet.payload.count)].store(index: packet.index, payload: packet.payload)
guard accepted else { return nil }
clock &+= 1
partials[packet.frameID]!.touched = clock
guard partials[packet.frameID]!.received == packet.count else {
    evictExcess(keeping: packet.frameID)
    return nil
}
let frame = partials.removeValue(forKey: packet.frameID)!   // moves it out: the only reference
```

(delete the old `partials.removeValue(forKey: packet.frameID)` line after the "Complete." comment), and the end of `add` becomes `return Completed(jpeg: frame.joined(), captureMicros: frame.captureMicros, skipped: skipped, incomplete: lost)`. Everything else (restart gap, late resync, evicted memory, `evictExcess`, `reset`) is unchanged and keeps working because it only touches `partials`' keys and `Partial.touched`.

`Protocol.swift` gains, inside `enum Wire` after `videoHeaderSize`:

```swift
/// Bytes of JPEG in every video datagram but a frame's last: the server's 1400-byte datagram cap minus
/// the 20-byte header (`VIDEO_PAYLOAD` in server/capture-streamd.py). `FrameAssembler` relies on it.
static let videoPayloadSize = 1380
```

### Invariants the plan's tests must hold

1. **How the total is known when the last slice arrives before others.** It is not needed until completion. The buffer is allocated at its full claimed size on the first packet; the last slice is copied to `(count - 1) * 1380` and its own length is recorded in `lastLength`; the real total is `(count - 1) * 1380 + lastLength`, read only when `received == count`, and the result is `packed.prefix(total)` (no copy, `startIndex` stays 0). Tested: last slice first, then the rest.
2. **Duplicates** are detected by `have[index]`, because a flat buffer has no `nil` to test. The first copy wins (unchanged behaviour).
3. **Fallback rule.** A slice conforms if it is not the last and is exactly 1380 bytes, or is the last and is 1 to 1380 bytes. If the first packet does not conform the frame starts on the per-slice path and never allocates the flat buffer. If a later packet does not conform, `unpack()` moves every slice already copied into `slices` (copying each out of the flat buffer once; the flat buffer is released), then stores the new slice as is, and the frame stays on the per-slice path. Slices already received are therefore never lost and never re-requested. Tested: indexes 0 and 3 (last) copied, then a 1000-byte index 2 arrives: result equals `s0 + s1 + broken + s3` once 1 arrives.
4. **Phase 3 bounds hold unchanged on both paths:** `maxPartials = 8` eviction (new test with full-size slices, `incomplete == 12`, `skipped == 12`), `maxSlices = 4096` (a frame claiming 4096 conforming slices assembled last-slice-first), count mismatch (a packet disagreeing with the stored count is ignored before `store` runs), restart gap, late resync, evicted memory. All 94 existing tests pass untouched; because they use tiny payloads they exercise the per-slice fallback, so the new tests carry the packed path.
5. **The `packet.payload` pointer is only valid during `add`.** `store` copies it (`copyMemory` or `Data(payload)`) before returning, as the old code did.
6. **Concurrency:** everything stays on the video queue; `swift build -c release`, `swift test` and `swift test --sanitize=thread` were all run on the final scratch state: 110 tests, 1 skipped (the env-guarded benchmark), 0 failures, no ThreadSanitizer warning.

### Tests (scratch `FrameAssemblerPackedTests.swift`, 11 tests; `PackedFrameDecodeTests.swift`, 1 test; plus `StreamStatsTests` additions below)

In-order packed frame trimmed to `2 * 1380 + 100`; last slice first; last slice exactly 1380; duplicate ignored and first copy wins; short non-last first slice; slice longer than 1380 (and last slice 1381); the mid-frame break above; count mismatch and bad index on a packed frame; eight-partials bound with full-size slices; a 4096-slice frame in reverse order; and the property test: 400 random frames of 1 to 40 slices, one in four with one broken length, shuffled with 0 to 5 duplicates (the duplicate carries different bytes so "first wins" is checked), compared byte for byte with `slices.flatMap { $0 }` (the per-slice oracle). A fixed-seed `SplitMix64` makes failures reproducible. The 400-frame test runs in about 1 s.

**The packed buffer reaches both decoders.** `joined()` returns `flat.prefix(total)`, a `Data` slice of a larger allocation. [VERIFIED: Read VideoPipeline.swift:161-199 and 328-342] `decodeAndShow` passes it to `sampleBuffer`, which uses `data.count` for the block length and `data.withUnsafeBytes { CMBlockBufferReplaceDataBytes(with: $0.baseAddress!, ..., dataLength: data.count) }` (a copy, so the slice's extra capacity is never exposed), and to `softwareDecode`, which does `CGImageSourceCreateWithData(jpeg as CFData, nil)`. Nothing assumes a whole allocation. To prove it, `PackedFrameDecodeTests` makes a noisy 320x240 JPEG (more than 10 slices, last slice short), splits it at 1380 bytes, feeds the slices to `VideoPipeline.handle` last-to-first, and asserts the hardware path shows one frame; then a pipeline whose decode call fails three times (the existing fall-back rule) moves to ImageIO and the fourth packed frame is shown too. It passed (not skipped) on this Mac; on a machine without a VideoToolbox JPEG decoder it skips like the existing real-decode test.

### Benchmark (item 8, release build, `FRAME_BENCH=1 swift test -c release -Xswiftc -enable-testing --filter FrameAssemblerBenchmark`)

Median time to assemble one frame from in-order packets, 3000 frames after a 200-frame warm-up, including all `add` bookkeeping:

| Slices x bytes | Legacy (repo today) | New, per-slice fallback (1379 B slices) | New, packed single buffer |
|----------------|--------------------:|-----------------------------------------:|--------------------------:|
| 40 x 1380 | 33.3 us | 14.9 us | 6.6 us |
| 100 x 1380 | 161.6 us | 34.1 us | 16.5 us |
| 220 x 1380 | 706.0 us | 74.5 us | 35.3 us |

Per packet that is 832, 1616 and 3209 ns for the legacy path, which grows with frame size (quadratic), against a flat 160 to 165 ns for the packed path. The legacy path copies the `[Data?]` array on every packet because `var frame = partials[id]` takes a second reference and the next mutation copies on write; mutating through the dictionary subscript removes that, and the flat buffer then removes the per-slice allocations and the join. **The planner should state the WIFI-04 outcome as "single-buffer assembly and no per-packet array copy"; the join alone was not the cost.** A frame of 100 slices at 60 fps cost 1 percent of a core before and 0.1 percent after; this is a CPU and cache-pressure improvement, not a delay one.

### Memory bound

D-16 allocates `count * 1380` on the first packet, so the bound moves from "bytes received" to "bytes claimed". Worst case, eight forged partials each claiming 4096 slices, is 8 x 5.65 MB = 45 MB of address space. Measured: eight first packets each claiming 4096 slices cost 15.8 us in total (220 slices: 9.5 us), because `Data(count:)` is a zero-fill that does not touch pages until they are written. The legacy bound is the same 45 MB if an attacker actually sends every slice. A forged first packet therefore makes the assembler reserve address space, not resident memory, and costs microseconds. I prototyped a `maxPackedSlices = 1024` cap that sends larger claims down the per-slice path and found no measured reason for it, so it is not in the recommended change. If the plan's reviewers want a hard resident bound anyway, the cap is a one-line `if count <= ... , Self.fits(...)` in `Partial.init` and one extra test; it does not conflict with D-17 because it uses the same fallback.

## Item 9: loss counters (D-20, D-21)

- **The line being replaced** [VERIFIED: Read StreamClient.swift:265-269]: `print(String(format: "fps %.1f  mbps %.1f  dropped %d (%d total)  video %@  audio %@  gaps %d  skips %d",` with arguments `s.fps, s.mbps, s.droppedLastSecond, s.droppedTotal, ...`.
- **Where `incomplete` reaches `StreamStats`:** `VideoPipeline.handle` runs on the video queue and already does `stats.addDroppedFrames(done.skipped)` after `assembler.add(packet)` returns a `Completed`; add `stats.addIncompleteFrames(done.incomplete)` on the next line. [VERIFIED: Read VideoPipeline.swift:119-127, `guard let done = assembler.add(packet) else { return }` then `stats.addDroppedFrames(done.skipped)`] Two consequences to document: `incomplete` is only reported when a later frame completes (the assembler accumulates it and clears it on return), so during a total outage the counter does not move; and `FrameAssembler.reset()` (called from `VideoPipeline.reset` on connect and mode change) zeroes the accumulator without reporting, which is correct.
- **Snapshot fields:** `incompleteLastSecond`, `incompleteTotal` (Ints, default 0) beside `droppedLastSecond` and `droppedTotal`; private counters `incomplete` and `incompleteTotal`; `addIncompleteFrames(_:)` identical in shape to `addDroppedFrames` (`guard n > 0`); `reset` clears both; `snapshot()` clears `incomplete` (the per-second one) and keeps the total. An incomplete frame's ID is normally also counted as skipped later, so the overlay shows both and the README says "incomplete is the part of dropped where some packets arrived". That is not an invariant to assert: the restart path in `add` adds `partials.count` to `incomplete` while that completion reports `skipped` 0, so tests must not assert `incomplete <= dropped`.
- **Testable formatting.** The overlay text and the log line are built in `extension StreamStats.Snapshot` so tests can call them:

```swift
extension StreamStats.Snapshot {
    var lossText: String {
        "dropped \(droppedLastSecond)/s, \(droppedTotal) total \u{00B7} incomplete \(incompleteLastSecond)/s, \(incompleteTotal) total"
    }

    var logLine: String {
        String(format: "fps %.1f  mbps %.1f  dropped %d (%d total)  incomplete %d (%d total)  video %@  audio %@  gaps %d  skips %d",
               fps, mbps, droppedLastSecond, droppedTotal, incompleteLastSecond, incompleteTotal,
               videoDelayMs.map { String(format: "%.0fms", $0) } ?? "-",
               audioDelayMs.map { String(format: "%.0fms", $0) } ?? "-",
               audioGaps, audioSkips)
    }
}
```

  `StatsOverlay` replaces `Text("dropped \(snapshot.droppedLastSecond)/s, \(snapshot.droppedTotal) total")` with `Text(snapshot.lossText)` [VERIFIED: Read Views.swift:161 is exactly that `Text("dropped ...")`]; `StreamClient.refreshStats` replaces the inline `String(format:)` at lines 265 to 269 with `print(s.logLine + (video.upscaleStatus.map { "  metalfx \($0)" } ?? ""))` [VERIFIED: Read StreamClient.swift:263-272]. Note the `refreshStats` snapshot adds the audio queue delay to `audioDelayMs` before the line is built; `logLine` therefore reads `self`, so keep the call after that statement as it is today. The overlay line is wider (about 50 characters at 12 pt monospaced); check it fits beside the other lines in the 60 percent black box.
- **Tests (scratch, passing):** per-interval and total counters kept separate from dropped, cleared on reset; `lossText` equals `dropped 3/s, 120 total · incomplete 2/s, 80 total`; `logLine` equals `fps 59.9  mbps 44.5  dropped 3 (120 total)  incomplete 2 (80 total)  video 5ms  audio -  gaps 1  skips 0`.
- **The two scripts' parsing, quoted, and why the insertion is safe.** Neither mentions `dropped` or `incomplete` (grep over `client/scripts/*.sh` returns nothing for either word).
  - `client/scripts/delay-compare.sh:145`: `RUN_MEDIAN=$(sed -n 's/.* video \(-\{0,1\}[0-9][0-9]*\)ms.*/\1/p' "$tmp/run.log" | median)`. It needs ` video ` followed by digits and `ms`. The new text sits before it and contains none of that. Run on the new line the sed prints `5`. [VERIFIED: Read, and ran the sed on a sample line]
  - `client/scripts/e2e-reconnect.sh:173`: `p_frames() { awk '/^state: streaming/ {s = 1} s && $1 == "fps" && $2 + 0 > 0 {f = 1} END {exit !f}'; }`. It reads field 1 and 2, which stay `fps` and the number. [VERIFIED: Read, ran the awk on a sample line]
  - A Swift test (`testLogLineKeepsTheFieldsTheScriptsParse`) pins both: a regex equal to the sed's, the first field `fps`, and the order dropped, incomplete, video. If someone later reorders the line, that test fails before the scripts do.

## Item 11: measurement (D-24, D-25)

### Pacing on versus off with `client/scripts/delay-compare.sh`

Today it takes two client binaries and starts a demo server per run with a config of exactly `listen` and `control_port` (`printf 'listen = "127.0.0.1"\ncontrol_port = %s\n'` in `run_one`). For pacing the client is the same and only the server config differs. A backward-compatible patch (scratch copy, `bash -n` clean, diff against the current repo script is 6 lines of logic):

- `run_one BINARY SETTING [EXTRA_TOML_LINE]` appends `$3` to `$tmp/server.toml` when given: `[ -n "${3:-}" ] && printf '%s\n' "$3" >>"$tmp/server.toml"`.
- `measure` passes `"${BASE_TOML_EXTRA:-}"` for the baseline runs and `"${NEW_TOML_EXTRA:-}"` for the new runs.
- `REPORT_ONLY=1` stops a difference above the margin from setting `exit_code=1` (`[ -z "${REPORT_ONLY:-}" ] && exit_code=1`), because D-24 says the added delay is recorded, not gated.
- Header comment documents the three variables. With none set, behaviour is unchanged.

Invocation (the same binary twice, release build of the Phase 4 client): 

```bash
REPORT_ONLY=1 BASE_TOML_EXTRA='pace = false' NEW_TOML_EXTRA='pace = true' \
  bash client/scripts/delay-compare.sh client/.build/release/CaptureStream client/.build/release/CaptureStream
```

Expect "new" higher by about 3 to 4 ms at 720p60 loopback (note the script then sees a difference above its 3 ms margin and runs the full repeat of that setting, so the run takes up to twice as long; `REPORT_ONLY` only keeps the exit status at 0) (4.2 ms planned spread minus the 0.4 ms an unpaced send already spends), with the script's own 3 ms margin saying "slower" and `REPORT_ONLY` keeping exit 0. Say that in the summary so nobody reads the verdict column as a failure. The margin logic needs at least two rounds; keep `ROUNDS=3`. The script's `upscale on` rows are irrelevant here and add 6 runs; each setting is 6 runs of about 30 s (about 3 minutes), so the two rows take about 6 minutes; the `on` row only matters if MetalFX shows up in the stats, otherwise the script reports it as not measured.

**I could not run it.** Another copy of `Capture Stream.app` holds UDP 47101 and 47102 on this Mac, and the script exits 77 ("UDP 47101 or 47102 is already in use") by design; I was told not to run the scripts. It must be run at the end of the phase when the ports are free, and a 77 must be reported as skipped, not passed. `bash -n` on the patched copy passes.

### `tools/smoke.sh` with pacing on and off

`smoke.sh` writes its own two-line config, so `pace = false` cannot be set. A one-line, backward-compatible change (scratch, ran three times): the heredoc gains a line `${SMOKE_TOML_EXTRA:-}` after `control_port = $control_port`, and a header comment explains it. `SMOKE_TOML_EXTRA='pace = false' bash tools/smoke.sh` and `SMOKE_TOML_EXTRA='pace = true' bash tools/smoke.sh` both pass with the demo (complete frames and audio arrived); a bad value (`pace = maybe`) makes the server exit 2 on the config and smoke prints its log and fails. CI needs no change (the default is pacing on).

### Probe check (the D-24 "same complete-frame count")

With the steady source the counts match exactly (598 and 598 over 10 s, both sizes). With the demo ffmpeg they differ by 12 to 18 frames, all from the first 100 ms. See Open Questions for the recommended wording.

### Written procedure for the owner (D-25), to go into the README "Wi-Fi" note and the UAT item

1. On the Linux box leave the config at the defaults (`pace = true`), restart the service. On the Mac, with the same access point position and no other heavy traffic, run `python3 tools/probe.py <server> --mode 1080p60 --seconds 60` and keep the whole output.
2. Set `pace = false` in `~/.config/capture-stream/config.toml`, restart the service, repeat the same command from the same place. Do the pair twice (on, off, on, off) because Wi-Fi varies minute to minute.
3. Compare, per pair: `video:` line complete and incomplete counts (incomplete is where pacing is expected to help); `video capture->receive delay: median` (expected to rise by up to about 4 ms with pacing); `video packet spread` (about 4.2 ms on, under 1 ms off at 60 fps; a spread well above 4.5 ms on means the pacer is being delayed, see the 0.3 ms lead above); server log line `stopped after N frames, M dropped by the pacer` (M should be 0 or the startup handful; large M means the card delivers frames in clumps).
4. Rule (D-25): if pacing adds more than 3 ms of delay on the real link and the incomplete count is not lower, set `pace = false`. Also watch the app overlay: `incomplete` is the figure to compare, `dropped` includes the pacer's own drops.
5. Report the card's frame size: `video:` Mbps divided by fps gives bytes per frame; datagrams per frame is that over 1380. This settles the "100 or 220" question for the real card.

## Item 12: plan split

Server files (`server/`, `tools/`, `README.md`) and client files (`client/Sources`, `client/Tests`) are disjoint, with two shared files to assign deliberately: `server/tests/test_wire_golden.py` (needs the Recorder fix in the server plan and the cross-language check in the last plan) and `CLAUDE.md`/README (last plan only).

| Plan | Scope | Files | Needs | Ends with |
|------|-------|-------|-------|-----------|
| 04-01 Server pacing and gather send (WIFI-01, 02, 03) | `pace_plan`, `FrameSlot`, `_send_datagrams`, `_wait_until`, `_pace_loop`, reader branch, `_release`, config keys and `validate_config`, stop log line; `probe.py` spread; `smoke.sh` `SMOKE_TOML_EXTRA`; test edits (3 existing, 2 new files, harness stand-in modes); `config.example.toml` | `server/capture-streamd.py`, `server/config.example.toml`, `server/tests/*`, `tools/probe.py`, `tools/smoke.sh` | nothing | full Python suite under `-X dev -W error`, `tools/smoke.sh` both ways, probe pace on/off against the steady stand-in |
| 04-02 Client single buffer and loss counters (WIFI-04, 05) | `Wire.videoPayloadSize`, `FrameAssembler.Partial`, `StreamStats` fields and `Snapshot` extension, `VideoPipeline.handle` line, `Views.swift` text, `StreamClient` log line, tests | `client/Sources/CaptureStream/{Protocol,FrameAssembler,StreamStats,VideoPipeline,Views,StreamClient}.swift`, `client/Tests/...` | the other agent's Phase 3 edits to these files to be committed first (see below) | `swift build -c release && swift test && swift test --sanitize=thread` |
| 04-03 Scripts, docs, measurement, UAT (WIFI-02 docs, D-12, D-24, D-25) | `delay-compare.sh` patch; cross-language 1380 check; README "Wi-Fi" note and tuning docs; CLAUDE.md gotchas (pacer thread, threads, probe spread); run both scripts when UDP 47101/47102 are free; write UAT item | `client/scripts/delay-compare.sh`, `server/tests/test_wire_golden.py`, `README.md`, `CLAUDE.md`, `.planning/...` | 04-01 and 04-02 merged | both scripts run or reported skipped (77), UAT written |

**Concurrency.** 04-01 can run at any time and alongside anything: a half-written Python file breaks only Python runs, and the client agent does not run them. 04-02 should **not** run while another agent is editing `FrameAssembler.swift`, `VideoPipeline.swift`, `Views.swift` or `StreamClient.swift` in the same tree, because a half-written Swift file breaks the other agent's `swift build`; and it must re-read those four files when it starts (they moved during this research). Inside 04-02 keep the tree compiling between commits: task 1 is additive (`Wire.videoPayloadSize`, `StreamStats` fields and `Snapshot` extension, tests), task 2 is the `FrameAssembler` change, task 3 wires `VideoPipeline`, `Views` and `StreamClient` to the new extension (those three edits touch one line each). So: wave 1 is 04-01, and 04-02 in parallel only if no other agent has uncommitted client edits; wave 2 is 04-03. The cross-language 1380 check goes in 04-03 because it reads `Protocol.swift`: `re.search(r"static let videoPayloadSize = (\d+)", (ROOT / "client/Sources/CaptureStream/Protocol.swift").read_text())` and asserts it equals `srv.VIDEO_PAYLOAD == 1380`; 04-01 should assert the literal `1380` on the Python side only so it does not depend on 04-02.

## Architecture Patterns

### System architecture (video path, `pace = true`)

```
 capture card / demo ffmpeg
        | MJPEG bytes on a pipe
        v
 [reader thread]  os.read -> split_frames (bytes copy) -> frame_id, capture_us stamped here (D-04)
        |  slot.put((frame_id, capture_us, frame))        never sleeps, never blocks (D-01)
        v
 [FrameSlot]  one place; a waiting frame is replaced by the newer one and counted in `dropped` (D-02)
        |  slot.take()  (blocks; slot.close() wakes it)
        v
 [pacer thread]  pace_plan(count, 1/fps, fraction, burst) -> groups at offsets
        |  per group: _wait_until(start + offset)   one Event.wait, then time.sleep(0) yield loop
        |            newer frame pending, or stop set  -> no wait, send the rest at once (D-03)
        |            _send_datagrams: header pack + sendmsg([header, memoryview slice], (), 0, addr)
        v
 UDP socket (shared with the audio sender thread; sendmsg and sendto are both thread-safe)
        |
        v   Wi-Fi
 client UDPReceiver -> VideoPipeline.handle -> FrameAssembler (single buffer / per-slice fallback)
        |  Completed(jpeg, skipped, incomplete)
        v
 StreamStats.addDroppedFrames(skipped) + addIncompleteFrames(incomplete) -> overlay, --log-stats

 pace = false:  reader -> _send_frame -> _send_datagrams -> socket     (no slot use, no pacer thread)
```

### Recommended structure

No new files in the product. Everything in `server/capture-streamd.py` (single-file server rule), `client/Sources/CaptureStream/` existing files, and in `server/tests/`: `test_pacer.py` (pure and injected-clock tests), `test_pacer_child.py` (real child), edits to `control_harness.py`, `test_streamer_loops.py`, `test_wire_golden.py`; in `client/Tests/CaptureStreamTests/`: `FrameAssemblerPackedTests.swift`, additions to `StreamStatsTests.swift`, and optionally the env-guarded `FrameAssemblerBenchmark.swift` (needs a copy of the old assembler to compare, so keep it out of the repo unless the planner wants the comparison to live on; the numbers above are enough).

### Pattern: test seams as injectable attributes with real defaults

The file's pattern (`Server.sleep`). The pacer's seams are `Streamer.clock`, `Streamer.pace_sleep` and `Streamer.pace_yield`, set after construction in tests. The fake clock in the scratch test advances only when the pacer waits or sends; a late wake-up is `FakeTime(overshoot=0.002)`. Start the fake clock at a large number (1000.0) on purpose: it keeps the regression test for the "sleep that cannot advance a float" hang honest.

### Anti-patterns to avoid

- **A sleeping reader or a second queue.** Both break the Core Value; the slot is the only hand-off.
- **Spinning without releasing the GIL** (`while clock() < d: pass`): measured to delay the reader by up to 12 ms.
- **Looping on `sleep(remaining - lead)`** until the deadline: unbounded under a test clock and fragile under a real one. Sleep once, then yield.
- **Copying a value type with a large buffer out of a dictionary to mutate it** (Swift): copy-on-write copies the buffer on every write. Mutate through `dict[key, default:]` or `removeValue` then reinsert.
- **Counting a frame as sent when only part left:** `frames_sent` and `last_frame_time` move only when the last datagram went out.

## Don't Hand-Roll

| Problem | Don't build | Use instead | Why |
|---------|-------------|-------------|-----|
| Sub-millisecond sleeping | A calibrated busy-wait with `sched_yield` or ctypes tricks | one `Event.wait` plus a `time.sleep(0)` loop | Measured accurate to under 5 us here; `SO_TXTIME`, `SCHED_FIFO`, `prctl` are deferred or platform-specific |
| Rate limiting | A token bucket or a bandwidth estimate | `pace_plan` per frame | The requirement is per-frame spread, and a bucket would queue frames across intervals (forbidden) |
| Gathering header and payload | Manual buffer reuse (`pack_into` on a shared bytearray) | `sendmsg([header, view_slice], ...)` | A fresh 20-byte header per datagram costs 0.1 us; sharing a mutable header across sends is a bug magnet |
| Frame assembly bookkeeping | A custom ring or pool | `Data(count:)` per frame in the dictionary | Measured 16.5 us per 100-slice frame; pools add lifetime rules for no measured gain |
| Wi-Fi loss measurement on this Mac | Anything | the owner's UAT procedure | Loopback never drops; WIFI-08 (packet-loss demo option) is deferred |

## Common Pitfalls

### Pitfall 1: A wait loop that cannot terminate under an injected clock
**What goes wrong:** `while remaining > lead: sleep(remaining - lead)` with a fake clock near 1000.0: after a few iterations `remaining - lead` is 1e-16, adding it to the clock changes nothing, and the test hangs the whole CI job (it hung mine for 100 s, twice).
**How to avoid:** the `_wait_until` shape above (one sleep, then a yield loop whose yield always advances the clock); run every new pacer test with a timeout (`timeout 60`) while developing.

### Pitfall 2: Existing tests that drive `_video_loop` now send nothing
**What goes wrong:** `DEFAULT_CONFIG` is `pace = true`, so `_video_loop` puts frames in a slot with no pacer; `frames_sent` stays 0 and the recorder is empty. Three existing tests fail, listed under Item 4.
**How to avoid:** build those streamers with `dict(srv.DEFAULT_CONFIG, pace=False)`, give recorders a `sendmsg`.

### Pitfall 3: The pacer's CPU is by design
**What goes wrong:** an operator sees one Python thread at 25 percent of a core during streaming and reports a bug.
**How to avoid:** README note and UAT wording: the thread spins for `pace_fraction` of each frame interval whenever the gap between groups is under 0.3 ms (measured 25 percent of a core at defaults and 67 datagrams); a larger `pace_burst` (8 gave 12.8 percent, 16 gave 2.6 percent) or a lower `pace_fraction` lowers it; `pace = false` removes it.

### Pitfall 4: Startup burst from the demo ffmpeg looks like loss
**What goes wrong:** probe prints 12 to 18 "incomplete" frames with pacing on; the server log says the same number dropped by the pacer; the client counts them as `dropped`, not `incomplete`.
**How to avoid:** do not assert equal complete-frame counts against the demo ffmpeg; use the steady stand-in or ignore the first second.

### Pitfall 5: `incomplete` is reported late
**What goes wrong:** the counter in the overlay does not change during a total outage, and jumps when the stream returns.
**How to avoid:** say so in the README sentence about the overlay; it is the Phase 3 assembler's contract and changing it is out of scope.

### Pitfall 6: Throttled timers on this Mac
**What goes wrong:** timing results are off by 10 to 50 times (the trap described above), and ffmpeg's `-re` produces clumped frames.
**How to avoid:** run `exp/overshoot2.py` first; if `time.sleep` overshoot is more than a few hundred percent, wait and retry before measuring or concluding anything.

### Pitfall 7: Mutating a `Partial` taken out of the dictionary
**What goes wrong:** `var frame = partials[id]` then `frame.packed![...] = ...` copies the flat buffer per packet (138 KB, 100 times per frame); results stay correct, performance collapses, and no functional test notices.
**How to avoid:** mutate through the dictionary; keep the code comment; keep the benchmark in the plan's verification (or a loose timing assertion in release only).

## Code Examples

Everything above is verified code from the scratch copy. Two additional shapes:

```python
# tests: injected-clock pacer (server/tests/test_pacer.py, abridged)
class FakeTime:
    def __init__(self, overshoot=0.0):
        self.now, self.overshoot, self.sleeps, self.yields = 1000.0, overshoot, [], 0
    def clock(self): return self.now
    def sleep(self, seconds):
        self.sleeps.append(seconds); self.now += seconds + self.overshoot; return False
    def yield_(self):
        self.yields += 1; self.now += 10e-6

# a Streamer under test:  s.clock, s.pace_sleep, s.pace_yield = ft.clock, ft.sleep, ft.yield_
# run synchronously: put the frame(s), have the fake socket close the slot after the expected number of
# datagrams, then call s._pace_loop() on the test thread.
```

```swift
// tests: packed and fallback give identical bytes (FrameAssemblerPackedTests, abridged)
XCTAssertNil(add(&a, 1, 0, 4, s0))           // packed: 1380 bytes
XCTAssertNil(add(&a, 1, 3, 4, s3))           // packed: last slice (50 bytes) arrives early
XCTAssertNil(add(&a, 1, 2, 4, broken))       // 1000 bytes, not last: falls back, 0 and 3 re-homed
XCTAssertEqual(add(&a, 1, 1, 4, s1)?.jpeg, Data(s0 + s1 + broken + s3))
```

## State of the Art

| Old approach | Current approach | Impact |
|--------------|------------------|--------|
| `sendto(header + payload)` per datagram | `sendmsg([header, memoryview])` | Same syscall cost, about 0.1 us less per datagram; removes one `bytes` slice and one concatenation |
| `time.sleep` coarse on Python before 3.11 | `clock_nanosleep` since 3.11 [CITED: docs.python.org/3/library/time.html] | Sub-millisecond sleeps are meaningful on Linux 3.11 and 3.13 (the project's minimum is 3.11 already) |
| One `Data` per slice and a join | One `Data` per frame, trimmed by `prefix` | See benchmark |

## Assumptions Log

| # | Claim | Section | Risk if wrong |
|---|-------|---------|---------------|
| A1 | On Linux a `time.sleep` or `Event.wait` of about 100 to 300 us returns 60 to 150 us late (50 us timer slack plus wake-up), with worse tails under load. Not measurable here; the slack figure itself is [CITED] but the typical wake-up latency comes from STACK.md | Item 2 | If real overshoot is above 300 us the pacer's groups are late and the spread grows past 4.2 ms; fix is raising `PACE_SPIN` (a constant), no design change. The owner's probe spread line shows it |
| A2 | The owner's real card produces frames between about 60 KB and 300 KB at 1080p60 | Datagrams per frame | Only changes group counts; `pace_plan` merges groups from 169 datagrams at burst 4 |
| A3 | Python 3.11 and 3.13 on Linux behave as 3.12 on macOS for `sendmsg` with a `memoryview`, `memoryview` as a context manager, `Event.wait`, and `-X dev -W error` | all server items | CI would show it on the first run; no known difference. I could not run either interpreter here |
| A4 | A timed `Condition`/`Event` wait on Linux uses the same timer mechanism and slack as `clock_nanosleep` | Item 2 | Overshoot differs from `time.sleep`; the measured equality on macOS suggests not, and the spin absorbs a difference |
| A5 | The 10 to 50 times sleep overshoot seen early in the session was transient load on this Mac, not the sandbox or a QoS clamp | Trap note | If it returns, all timing results in this file would not reproduce here; nothing else depends on it |
| A6 | A pacer thread using about 25 percent of one core is acceptable on the owner's Linux box | Pacer CPU | On a very small board it could starve the readers; the fix is `pace_fraction` lower or `pace = false`, both config |
| A7 | macOS 15 CI runner timer behaviour is normal (no throttle) so the existing Swift tests are unaffected; no Swift test in this phase depends on wall-clock timing except the opt-in benchmark | Client | None for correctness |

## Open Questions (RESOLVED)

1. **How should D-24's "same complete-frame count either way" be written, given the demo ffmpeg's startup burst?**
   - What we know: steady source 598 and 598; demo ffmpeg 619 against 604 (+14 incomplete) at 720p and 620 against 603 (+15) at 1080p; the difference is the first 100 ms (20 to 27 frames written at once), and drops stop after that (17 in 3 s, 18 in 15 s).
   - RESOLVED: record both runs side by side and require (a) with the steady stand-in (`FRAME_BYTES` stand-in, as in the scratch `exp/steady_source.py`, or the existing `STAND_IN` in `control_harness.py` driven through a real server) the complete counts are equal within 1 frame; (b) with the demo ffmpeg the paced complete count is within 25 frames of the unpaced one over 10 s (measured 12 to 18 with ffmpeg 9.0.2; the burst size is a property of this ffmpeg build and of the CI runner's apt ffmpeg, so treat 25 as [ASSUMED] and widen it if CI's ffmpeg shows more) and the server log's `dropped by the pacer` equals the probe's incomplete count; (c) say in the plan summary that the startup burst is the cause. Do not change D-02 or add a "send the burst" path.

2. **Is a pacer thread spinning at `pace_fraction` of one core acceptable (D-07)?**
   - What we know: 25.0 percent of a core at 1080p, 16 to 18 percent at 720p, measured; it follows from gaps under the 0.3 ms lead; a lead of 0.1 ms cut it to 16 percent at 100 datagrams on macOS; `pace_burst = 8` cut it to 12.8 percent and `16` to 2.6 percent at 67 datagrams with the same achieved spread.
   - RESOLVED: keep 0.3 ms (D-07 says "about 0.3 ms") and the default burst of 4 (D-06). State the cost in the README note and in the UAT item, and name `pace_burst = 8` as the CPU knob. Revisit the constant only after the owner reports lateness or CPU from the real box (the probe spread line is the signal).

3. **Do real cards deliver bursts that the newest-wins slot will drop?**
   - What we know: only the demo source was available; a UVC card's isochronous transfers are evenly timed, but a descheduled reader on the Linux box can return two frames from one `os.read`.
   - RESOLVED: keep D-02. The cost is visible (the stop log line, the client's `dropped` counter) and the UAT asks the owner to report the `dropped by the pacer` figure. If it is large on the real card, that is evidence for a revised D-02, not a reason to change it now.

4. **Should `FrameAssembler` cap the slices it packs (hard resident bound)?**
   - What we know: allocation is lazy zero-fill, 15.8 us for eight 4096-slice claims; worst case 45 MB equals the legacy worst case when an attacker sends every slice.
   - RESOLVED: no cap. Documented above with the one-line option if reviewers insist.

5. **Which interpreter differences could appear on CI (3.11, 3.13)?**
   - What we know: nothing found in the docs for the APIs used; 3.12.14 is the only interpreter here.
   - RESOLVED: the first CI run is the check. The plan's last task reads the CI result; if a version-specific failure appears it is fixed in a follow-up, no design change.

6. **How does plan 04-02 coexist with another agent's edits to `client/`?**
   - What we know: four of the files this phase touches changed under this research (`FrameAssembler`, `VideoPipeline`, `Views`, `StreamClient`) plus `delay-compare.sh`.
   - RESOLVED: 04-02 starts by re-reading those files and rebasing the described change; it runs only when the tree has no uncommitted client edits from another agent. 04-01 has no such constraint.

7. **The two scripts cannot run while another copy of the app holds UDP 47101 and 47102.**
   - What we know: both exit 77 by design in that case.
   - RESOLVED: 04-03 runs them at the end and records a 77 as "skipped, ports in use" in the summary and the UAT list rather than as a pass; the Swift tests that pin the parsed fields (`testLogLineKeepsTheFieldsTheScriptsParse`) carry the compatibility claim meanwhile.

8. **Stop log wording with `pace = false`.**
   - What we know: `stopped after 616 frames, 0 dropped by the pacer` reads oddly when no pacer exists.
   - RESOLVED: print the clause only when `self.pace` is true (`"stopped after %d frames"` plus `", %d dropped by the pacer"`); one test each way. This satisfies D-22 where pacing exists.

## Environment Availability

| Dependency | Required by | Available | Version | Fallback |
|------------|-------------|-----------|---------|----------|
| Python 3.12 | all server tests and prototypes | yes | 3.12.14 | none needed |
| Python 3.11, 3.13 | CI matrix | no (not installed here) | n/a | GitHub CI on Ubuntu 24.04; A3 |
| ffmpeg | demo source, `tools/smoke.sh` | yes | 9.0.2 | stand-in script (control_harness `STAND_IN`) |
| Swift toolchain | client build and tests | yes | Apple Swift 6.4.2, tools 5.10 package | CI uses Xcode 16.4 (Swift 6.1) on macos-15; I did not run that toolchain |
| UDP 47101 and 47102 | both client scripts | no (held by another app copy) | n/a | scripts exit 77; probe and server tests use free ports |
| A Linux box with a capture card | real timing, Wi-Fi | no | n/a | the owner's UAT; A1 |
| Free ports for probe | `tools/probe.py --video-port --audio-port` | yes | n/a | none needed |

**Missing with no fallback:** real Wi-Fi and Linux timing (owner's UAT by design).

No process started by this research is left running (the stray ffmpeg and python children from three aborted benchmark runs were stopped by pid; a final `ps` over the scratch path showed none). `pkill -f` was used once to stop my own hung `unittest` child; nothing else was killed.

## Validation Architecture

Skipped: `workflow.nyquist_validation` is `false` in `.planning/config.json`. The per-requirement tests are listed in the sections above and in D-26 to D-28; the commands are D-28's.

## Security Domain

`security_enforcement` is on (ASVS level 1, block on high). This phase adds no authentication, secrets or network surface; it changes how bytes already sent are timed and assembled.

### Applicable ASVS categories

| ASVS category | Applies | Standard control |
|---------------|---------|------------------|
| V5 Input validation | yes | `validate_config` for the three new keys (types, ranges, bool and nan rejected); client assembler bounds (`maxSlices`, `maxPartials`, count mismatch) kept on the new storage |
| V2, V3, V4, V6 | no | no authentication, sessions, access control or cryptography here; the project defers security work |
| V8 Data protection / V12 Files | no | nothing stored |
| V13 API and web service / DoS | yes (availability) | the pacer cannot queue (one slot) and sleeps are bounded by the frame interval; forged UDP packets are bounded as described |

### Known threat patterns

| Pattern | STRIDE | Standard mitigation |
|---------|--------|---------------------|
| Forged video packets claiming large counts to exhaust memory | Denial of service | First packet allocation is lazy zero-fill; worst case 45 MB virtual, same as before; eviction order unchanged |
| A forged packet whose length breaks the layout to corrupt a frame | Tampering | `fits` gate plus `unpack`; the flat buffer is only written inside its own bounds (`index < count`, length at most 1380 and at the last slice, 1 to 1380) |
| Out-of-bounds write in `copyMemory` | Tampering | offset is `index * 1380` with `index < count` checked before; length is exactly 1380 or the last slice's checked 1 to 1380, so the write ends inside `count * 1380` bytes |
| Config values making the pacer sleep too long | Denial of service | `pace_fraction <= 0.9`, so a frame's sends finish within 0.9 of its interval |

## Sources

### Primary (HIGH confidence)
- This session's prototypes and measurements in the scratch directory above (all tables).
- `server/capture-streamd.py` (read in full), `server/tests/control_harness.py`, `loader.py`, `test_streamer_child.py`, `test_wire_golden.py`, `test_streamer_loops.py`, `test_supervised_child.py`.
- `client/Sources/CaptureStream/FrameAssembler.swift` (re-read twice, sha1 409f3a96...), `Protocol.swift:10-13`, `StreamStats.swift`, `VideoPipeline.swift:85-145`, `Views.swift:140-185`, `StreamClient.swift:250-280`, `client/Tests/CaptureStreamTests/FrameAssemblerTests.swift`.
- `client/scripts/delay-compare.sh:143-146`, `client/scripts/e2e-reconnect.sh:173`, `tools/probe.py`, `tools/smoke.sh`, `.github/workflows/ci.yml`.
- [docs.python.org/3/library/socket.html](https://docs.python.org/3/library/socket.html) (`sendmsg`), [docs.python.org/3/library/time.html](https://docs.python.org/3/library/time.html) (`sleep`, `perf_counter`, `thread_time`), [docs.python.org/3/library/sys.html](https://docs.python.org/3/library/sys.html) (`setswitchinterval`), [man7.org PR_SET_TIMERSLACK](https://man7.org/linux/man-pages/man2/PR_SET_TIMERSLACK.2const.html).

### Secondary (MEDIUM confidence)
- `.planning/research/STACK.md`, `PITFALLS.md`, `FEATURES.md`, `SUMMARY.md` (Linux wake-up latency, frame-size figures), `.planning/phases/03-client-reliability/03-03-SUMMARY.md` (delay comparison method).

### Tertiary (LOW confidence)
- None used for recommendations; Linux latencies are tagged A1.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, standard library only, nothing to choose.
- Architecture: HIGH, prototyped and tested end to end on loopback, including real-child stop and restart.
- Pitfalls: HIGH for the ones found by running into them; MEDIUM for Linux timing.

**Research date:** 2026-11-29
**Valid until:** 2026-12-29 for the Swift file-level guidance (the client files were moving), longer for the server design.

