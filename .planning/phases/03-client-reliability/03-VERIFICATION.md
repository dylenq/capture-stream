---
phase: 03-client-reliability
verified: 2026-11-29T13:45:00Z
status: passed
score: 6/6 must-haves verified
covered_files:
  - ".github/workflows/ci.yml"
  - ".planning/phases/03-client-reliability/03-01-PLAN.md"
  - ".planning/phases/03-client-reliability/03-01-SUMMARY.md"
  - ".planning/phases/03-client-reliability/03-02-PLAN.md"
  - ".planning/phases/03-client-reliability/03-02-SUMMARY.md"
  - ".planning/phases/03-client-reliability/03-03-PLAN.md"
  - ".planning/phases/03-client-reliability/03-03-SUMMARY.md"
  - "CLAUDE.md"
  - "client/Sources/CaptureStream/ConnectionMachine.swift"
  - "client/Sources/CaptureStream/FrameAssembler.swift"
  - "client/Sources/CaptureStream/StreamClient.swift"
  - "client/Sources/CaptureStream/StreamStats.swift"
  - "client/Sources/CaptureStream/UDPReceiver.swift"
  - "client/Sources/CaptureStream/Upscaler.swift"
  - "client/Sources/CaptureStream/VideoPipeline.swift"
  - "client/Sources/CaptureStream/Views.swift"
  - "client/scripts/delay-compare.sh"
  - "client/scripts/e2e-reconnect.sh"
covered_digest: "v2:sha256:cd5300923e1f06b57be8280392e1c71478fec5a29837fd409b998264165fbb79"
behavior_unverified: 0
overrides_applied: 0
gaps: []
---

# Phase 3: Client reliability Verification Report

**Phase Goal:** The client video pipeline is race-free and bounded, notices a silent server, and recovers on its own without fighting a takeover.
**Verified:** 2026-11-29
**Status:** passed
**Re-verification:** No, initial verification

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Repeated connect/disconnect under TSan gives no report; incomplete-frame memory bounded | VERIFIED | `swift test --sanitize=thread`: 77 tests, 0 failures, 0 skips, zero "WARNING: ThreadSanitizer" lines. Own experiment (below): partials never exceed 8; hostile headers do not trap. |
| 2 | Video resumes when the frame counter restarts or wraps | VERIFIED | Own experiment: 5000-frame run then restart at 1 delivers; wrap through 0xFFFFFFFF to 0, 1 delivers; restart from 0xEE6B2800 delivers. Code: `FrameAssembler.restartGap` = 600, wrapping distance. |
| 3 | Silent server marked lost within about 3 s, also with a menu open or window resizing | VERIFIED (mechanism); menu case by design, not observed | Machine drops to `reconnecting(1)` at `now - lastPong >= 3`. Ticks and pongs are stamped on a private `DispatchSourceTimer` queue. e2e step 2 (SIGSTOPped server) logged `reconnecting(1)`. |
| 4 | Server back within 30 s resumes by itself; last frame and "Reconnecting..." shown; 15 s `pre_start` does not make the client give up | VERIFIED | e2e steps 1, 2b, 3 PASS; 25 s handshake timeout, 30 s window checked only between attempts; banner in `Views.swift:56-57`; no flush before next ok. |
| 5 | No reconnect after user disconnect or takeover; late callback from an old connection cannot end a newer session | VERIFIED | e2e step 4 PASS; token check is the first statement of `ConnectionMachine.handle`, and every callback site carries a token (list below). |
| 6 | When the GPU falls behind a frame is shown un-upscaled instead of queued | VERIFIED | `Upscaler.maxInFlight = 2`, `isBusy`; `VideoPipeline.present` shows the raw frame when busy; tests `testBusyUpscalerShowsRawFrameWithoutCallingIt`, `testOlderUpscaledFrameNeverReplacesNewerRawOne` pass. |

**Score:** 6/6 truths verified (0 present-but-behavior-unverified)

### Commands run

| Command | Result |
|---------|--------|
| `swift build -c release` | Build complete |
| `swift test` | Executed 77 tests, 0 failures, 0 skipped |
| `swift test --sanitize=thread` | Executed 77 tests, 0 failures, 0 skipped; 0 "WARNING: ThreadSanitizer" lines; exit 0 |
| `bash client/scripts/e2e-reconnect.sh` (once) | exit 0, see below |
| `gh pr checks 1` | client pass (1m21s), server 3.11 pass, server 3.13 pass, on run 46268477544 (current HEAD) |

Per-class test counts: ConnectionMachine 27, FrameAssembler 19, VideoPipeline 8, Wire 7, SplitHost 5, StreamStats 5, UpscalerGate 4, Link 2.

e2e output:

```
PASS: step 1: slow pre_start (12 s) survived, streaming after 12s with no reconnect or failure state, frames flowing
PASS: step 2: silent server (SIGSTOP) noticed: state: reconnecting(1)
PASS: step 2b: stream back after SIGCONT
PASS: step 3: frames flow again after the server restarted, same app pid 14258
PASS: step 4: takeover reported (state: failed(Streaming stopped: another client connected)), no state change for 6 s
cleanup: every recorded pid is gone
EXIT=0
```

UDP 47101/47102 were free before the run. After it, `lsof` shows both ports held by `client/build/Capture Stream.app` (pid 15232, parent pid 1, started 19:09:35 local, after the script had finished its own app). The script launches `.build/release/CaptureStream`, not the `build/` app bundle, and its pid 14258 is gone, so this is a foreign instance (most likely the owner's). It was left running; I did not start or kill it. No server, ffmpeg or probe process from the script remains.

### Independent experiments (scratch copy, repo untouched)

Scratch: `/private/tmp/claude-501/-Users-dylenquyn-Documents-capture-stream/b0153d37-5db9-4dbe-8441-1172c32d408b/scratchpad/verify3/clientcopy/Tests/CaptureStreamTests/IndepTests.swift` (3 tests, all pass).

(a) Bound: 200,000 packets of 100,000 distinct frames all claiming count 4096; then count 0, count 65535, index beyond count (index 3 of 2, 70000 of 3, 4 of 5), count changing mid-frame (3 then 5 then 2 on one frame ID); then 200,000 fully random (frame ID, index, count) packets. No trap. Partial table size at end of the random flood was 1, and exactly 8 after 1000 sequential one-of-three-slice frames. The cap is 8 partials, at most 4096 optional slice slots each, each slice one datagram (at most 1400 B on the wire), so memory is bounded in the hundreds of kB for headers plus at most a few tens of MB for payload under a hostile sender. Real streams are far below that.

(b) Restart and wrap: see criterion 2. One test-design note: a fresh assembler whose first packet has an ID within 600 below 2^32 is dropped, because the assembler starts at last-shown 0 and reads it as a late packet. The server counter starts at 1 per streamer, so this does not occur in practice.

(c) Token checks at every callback site in `StreamClient.swift`:
1. `stateUpdateHandler` (line 186): token captured at creation, passed to `controlStateChanged`, which feeds `tcpReady/tcpFailed(token:)`.
2. `connection.receive` completion (line 272): guard `machine.token == token && control === connection` before touching `lineBuffer`, re-checked after `processLines`, then `tcpClosed(token:)`.
3. `processLines` (line 294): loop condition `machine.token == token`.
4. `handle` (303): `ok`, `pong`, `error`, `stopped` all feed events with the token.
5. 1 s `DispatchSourceTimer` (line 225): token captured in `startTimer`, feeds `.tick(token:)`.
6. Retry `DispatchWorkItem` (line 135): token from `scheduleRetry`, feeds `.retryFired(token:)`, and `cancelRetry` cancels the item.
7. `.openConnection(token)` is minted by the machine.
Machine side: `handle` returns immediately if `event.token != token`; `token` is incremented on `userConnect`, `retryFired`, a loss that schedules a retry, and `terminate`. User and local events (`userConnect`, `userDisconnect`, `localFailure`) carry no token by design. Residual: `send` uses the current `control` (not token-stamped), but only to write; its completion is ignored.

(d) Criterion 6: `Upscaler.upscale` returns false when 2 buffers are in flight; `InFlightCounter.enter` is called only after every early return and just before `commit`; `leave` runs in the completed handler for every status (only the `completion` call is gated on `.completed`). `present` shows raw when `isBusy` and stamps `shownSeq`, so a late upscaled frame is dropped by `seq > shownSeq`; the Metal completion hops to the video queue and also checks `generation`. Seam tests pass in the 77.

### Criterion 3 mechanism (menu open / window resize)

Confirmed in code: the 1 s ping and watchdog tick is a `DispatchSource.makeTimerSource(queue: controlQueue)`; `NWConnection.start(queue: controlQueue)` so state and receive callbacks run on that queue; `Self.uptime()` is read in the callback before `DispatchQueue.main.async`; pong arrival time is passed as `at:` and the machine keeps `max(lastPong, now)`. A main thread that is busy therefore cannot make a pong look late. The menu-open and resize cases themselves are verified by design and are not observed from this session; they are listed as owner follow-ups. Two plain caveats: the lost decision (`feed`) still runs on the main actor, so a main thread blocked for longer than the interval delays the decision but cannot create a false one; and ticks are 1 s apart, so detection falls between 3 s and 4 s after the last pong (the e2e script allows 4 s).

### Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `FrameAssembler.swift` | VERIFIED | Bounded, hardened, restart-aware; exercised by 19 tests plus own experiment |
| `ConnectionMachine.swift` | VERIFIED | Pure reducer; 27 tests; wired through `StreamClient.feed` |
| `StreamClient.swift` | VERIFIED | Performs only machine effects; private control queue |
| `VideoPipeline.swift` | VERIFIED | `queue`, `generation`, `shownSeq`, VT result box; `reset` runs on the queue |
| `Upscaler.swift` | VERIFIED | `InFlightCounter`, cap 2 |
| `UDPReceiver.swift` | VERIFIED | `queue:` parameter; `StreamClient` passes `video.queue` |
| `Views.swift` | VERIFIED | Grey "Reconnecting..." banner on `.reconnecting` |
| `client/scripts/e2e-reconnect.sh`, `delay-compare.sh` | VERIFIED | e2e run and passed |
| `.github/workflows/ci.yml` | VERIFIED | ThreadSanitizer step has no failure tolerance |

### Requirements Coverage

| Requirement | Plan | Status | Evidence |
|-------------|------|--------|----------|
| CLI-01 | 03-01 | SATISFIED | Video state confined to `VideoPipeline.queue`; TSan run clean |
| CLI-02 | 03-01 | SATISFIED | 8 partial cap, count 1...4096; own experiment |
| CLI-03 | 03-01 | SATISFIED | Restart gap and wrap handling; own experiment |
| CLI-04 | 03-02, 03-03 | SATISFIED | 3 s watchdog; private-queue timer; e2e step 2 |
| CLI-05 | 03-02, 03-03 | SATISFIED | Retry schedule, 30 s window, banner; e2e steps 2b, 3 |
| CLI-06 | 03-02, 03-03 | SATISFIED | No reconnect after disconnect, stopped, fatal, failure before first ok; e2e step 4 |
| CLI-07 | 03-02, 03-03 | SATISFIED | Token on every callback site |
| CLI-08 | 03-01 | SATISFIED | In-flight cap 2, raw frame when busy |
| CLI-09 | 03-02, 03-03 | SATISFIED | 25 s handshake timeout; e2e step 1 (12 s hook); window not checked mid-attempt |

All nine IDs appear in PLAN frontmatter and in REQUIREMENTS.md; none is orphaned. REQUIREMENTS.md still shows them as "Pending" and unchecked; the tracker needs updating when the phase is closed.

### Anti-Patterns Found

None blocking. Scanned the phase's source files for TBD/FIXME/XXX: no unreferenced markers.

| File | Severity | Note |
|------|----------|------|
| `.claude/CLAUDE.md` line 223 | Warning (docs) | The generated mirror of the architecture still says the VideoToolbox handler "normally runs on the calling `video` queue". Root `CLAUDE.md` and `.planning/codebase/ARCHITECTURE.md` are corrected; this file was not in the plan's file list. Regenerate it. |

### Open observations (not gaps)

- Loopback delay: the new client reads 1 to 2 ms higher than the pre-phase client (upscaling off 0 to 2 ms, on 4 to 5 ms), inside the 3 ms margin, per the 03-03 summary. I found no queue on the video path: reassembly returns the frame immediately, the only re-dispatch is one decoded frame hopping from the Metal completion to the video queue, and a busy GPU shows the raw frame. The cause is not pinned down; the code review is still under way.
- TSan coverage is the pipeline stress test (20,000 concurrent packets and resets) and the machine tests. `StreamClient` itself (sockets, `NWConnection`) is not run under TSan; the e2e script uses a release build. It is `@MainActor` with a separate control queue whose hops are explicit.

### Human verification

None required to judge any success criterion.

### Owner follow-ups (UAT at milestone end, not blocking)

- Menu held open and window being resized: confirm the lost banner appears within about 4 s.
- Real capture card and real Wi-Fi: reconnect after a drop or roam; delay over the air against the baseline.
- Window-size upscaling in a window larger than the frame, under GPU load.
- Sleep and wake.
- Foreign Capture Stream.app instance (pid 15232) currently holds UDP 47101/47102.

### Gaps Summary

No gaps. All six success criteria and all nine requirements are backed by code and by commands I ran myself.

---

_Verified: 2026-11-29_
_Verifier: Claude (gsd-verifier)_
