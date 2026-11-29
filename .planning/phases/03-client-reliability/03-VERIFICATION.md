---
phase: 03-client-reliability
verified: 2026-11-29T20:05:00Z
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
  - "client/Tests/CaptureStreamTests/ConnectionMachineTests.swift"
  - "client/Tests/CaptureStreamTests/FrameAssemblerTests.swift"
  - "client/Tests/CaptureStreamTests/StreamStatsTests.swift"
  - "client/Tests/CaptureStreamTests/UpscalerGateTests.swift"
  - "client/Tests/CaptureStreamTests/VideoPipelineTests.swift"
  - "client/scripts/delay-compare.sh"
  - "client/scripts/e2e-reconnect.sh"
covered_digest: "v2:sha256:b6f1f17ccaa668b770a2b0f8f5affd8c6c3a91c209bd17241ff064fe623c734e"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: passed
  previous_score: 6/6
  gaps_closed: []
  gaps_remaining: []
  regressions: []
gaps: []
---

# Phase 3: Client reliability Verification Report

**Phase Goal:** The client video pipeline is race-free and bounded, notices a silent server, and recovers on its own without fighting a takeover.
**Verified:** 2026-11-29, at HEAD `c983461` (branch `reliability-wifi-tests`)
**Status:** passed
**Re-verification:** Yes. The earlier report predated the fix round (386f9a8, bee7409, 06086d3, 413b4f7, a432cf2, b257862) and is replaced. Every claim was re-checked against the code and against fresh runs.

One caveat first: the end-to-end script could not be re-run at HEAD (see Commands run). Its last pass was on `1ef1634`. The behaviour the fix round changed lives in the pure types (`FrameAssembler`, `ConnectionMachine`), which I drove directly (below). The `StreamClient` shell changed only in its clock source.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Repeated connect/disconnect under TSan gives no report; incomplete-frame memory bounded | VERIFIED | `swift test --sanitize=thread`: 94 tests, 0 failures, 0 skips, 0 "WARNING: ThreadSanitizer" lines, exit 0. Own experiment A1: 200,000 hostile packets, never more than 8 partials. |
| 2 | Video resumes when the frame counter restarts or wraps | VERIFIED | Own experiments A5 and A6 (below). |
| 3 | Silent server marked lost within about 3 s, also with a menu open or window resizing | VERIFIED for the 3 s rule (own experiment B1); the menu and resize case VERIFIED BY DESIGN, not observed | Machine goes to `reconnecting(1)` at exactly 3.0 s, not at 2.999 s. Mechanism read from `StreamClient.swift`; see "Criterion 3 mechanism". |
| 4 | Server back within 30 s resumes by itself; last frame and "Reconnecting..." shown; a 15 s `pre_start` does not make the client give up | VERIFIED (machine and views at HEAD; real-socket run last passed on `1ef1634`) | Experiments B3 and B7: retry schedule, 30 s give-up, an `ok` 15 s after `hello`, and an `ok` 37 s after the loss are not abandoned. Banner in `Views.swift`. Receivers stay bound (`bindReceivers` is idempotent; `releaseReceivers` only runs in `terminate`). |
| 5 | No reconnect after user disconnect or takeover; a late callback from an old connection cannot end a newer session | VERIFIED | Experiments B4 and B6. Token check is the first statement of `ConnectionMachine.handle`. Every callback site in `StreamClient` carries a token (list below). |
| 6 | When the GPU falls behind a frame is shown un-upscaled instead of queued | VERIFIED | `Upscaler.isBusy` gate in `VideoPipeline.present`; seam tests `testBusyUpscalerShowsRawFrameWithoutCallingIt` and `testOlderUpscaledFrameNeverReplacesNewerRawOne` pass in the 94. |

**Score:** 6/6 truths verified (0 present-but-behavior-unverified). Every behavior-dependent truth has a passing test or an experiment of mine that exercises the transition.

### Commands run

| Command | Result |
|---------|--------|
| `swift build -c release` | Build complete, no warnings or errors in the output |
| `swift test` | Executed 94 tests, 0 failures, 0 skipped, exit 0 |
| `swift test --sanitize=thread` | Executed 94 tests, 0 failures, 0 skipped, 0 "WARNING: ThreadSanitizer" lines, exit 0 |
| `lsof -nP -iUDP:47101 -iUDP:47102` | Both ports held by `CaptureSt` pid 15232 (the owner's app; not started by me, not touched) |
| `client/scripts/e2e-reconnect.sh` | NOT RUN. The held ports would make it exit 77. Last pass: commit `1ef1634`, before the fix round. See owner follow-ups. |
| `gh pr checks 1` | `client` pass (2m11s), `server (3.11)` pass, `server (3.13)` pass, run 46271390243 on head SHA `c983461` (= HEAD). The `client` job's steps Build, Test and "Test with ThreadSanitizer" all show success on `macos-15`. |

Per-class test counts at HEAD: ConnectionMachine 37, FrameAssembler 25, VideoPipeline 9, Wire 7, SplitHost 5, StreamStats 5, UpscalerGate 4, Link 2 (94 in all). Local toolchain is newer than CI's Xcode 16.4; CI is the evidence for the older toolchain.

### Independent experiments (scratch copy, repo untouched)

Scratch: `/private/tmp/claude-501/-Users-dylenquyn-Documents-capture-stream/b0153d37-5db9-4dbe-8441-1172c32d408b/scratchpad/verify3b/clientcopy/Tests/CaptureStreamTests/IndepAssemblerTests.swift` (5 tests) and `IndepMachineTests.swift` (7 tests). All 12 pass. My first run of the machine file had 4 failures; every one was a mistake in my test setup (no pongs fed before a tick, a pong fed before a gap, an `ok` placed after the 25 s handshake deadline). I corrected the tests, not the code, after reading the machine source to confirm each behaviour is the intended one.

**(a) FrameAssembler** (partial counts read through `Mirror`)

| Id | Experiment | Result |
|----|------------|--------|
| A1 | 200,000 packets over 100,000 distinct frames all claiming count 4096; then count 0, 65535, index beyond count (3 of 2, 70000 of 3, 4 of 5), count changing mid-frame (3, 5, 2 on one frame ID); then 200,000 fully random (frame, index, count) packets | No trap. Maximum 8 partials at any sampled point; 1 at the end. |
| A2 | The reviewer's attack: stream at `lastShown` 5, 8 forged index-0 partials at about 2^30 ahead, then 1995 real two-slice frames | 1995 of 1995 delivered, first one at once. |
| A3 | A forged complete frame at `lastShown + {600, 601, 1000, 2^30, 2^31-1}`, then 2000 real frames | +600 and +601: 29 real frames lost, then resumes (the late-resync rule). +1000, +2^30, +2^31-1: 0 lost (restart rule). The reported skip count is capped at 4096 (599, 600, 999, 4096, 4096). Worst case about 29 frames, under the 30 allowed. |
| A4a | 10,000 frames in order, 3 slices each, slice order shuffled within each frame | 10,000 delivered, 0 skipped, 0 incomplete. Each frame came back on the call that supplied its last slice, and its payload carried its own ID. |
| A4b | 20,000 frames of 5 slices, each slice dropped with probability 1% | 19,009 fully received, 19,009 delivered, identical ID sets, 0 late or mismatched returns, at most 3 partials held. |
| A5 | Counter restarts from 1 after 5000 frames | 100 of 100 delivered. |
| A5b | Counter restarts from 1 after only 400 frames (inside the 600 gap) | 71 of 100 delivered: the 29 frames lost are the late-resync cost, under 0.5 s at 60 fps. |
| A6 | Counter wraps through 2^32 (reached through 0x7FFFFFFF then 0xFFFFFFF0) | 100 of 100 delivered, 0 skipped. |

**(b) ConnectionMachine** (driven with `handle(event, now:)`)

| Id | Scenario | Result |
|----|----------|--------|
| B1 | Watchdog | Streaming at 2.999 s after the last pong, `reconnecting(1)` with `scheduleRetry(0.5)` at 3.0 s. |
| B2 | Timeouts | Connect timeout: still connecting at 9.99 s, failed at 10.0 s ("Can't reach the server: the connection timed out."). Handshake: still connecting at 25.49 s after `tcpReady`, failed at 25.5 s ("The server did not answer."). |
| B3 | Retry schedule and give-up | Delays 0.5, 1, 2, then 3 repeating; after fast-failing attempts the machine gives up with "Lost the connection to the server." at loss + 30.5 s. |
| B4 | No reconnect after | User disconnect (while streaming and while reconnecting), `stopped` (streaming and reconnecting), fatal `error`, `tcpFailed` before `ok`, `tcpClosed` before `ok`, and a 60 s tick gap: all end in idle or failed with no `scheduleRetry` and no `openConnection`. A retry or `tcpClosed` carrying the old token after a disconnect is a no-op. |
| B4b | Suspension rule | A gap of exactly 30.0 s reconnects; 30.5 s ends in failed; `tcpClosed` after a 180 s gap ends in failed; a gap while reconnecting ends in failed. |
| B5 | Errors | A non-fatal `error` after `tcpReady` and before `ok` ends the session with the server's own message and says `bye`. A non-fatal `error` while streaming only sets the warning and stays streaming; the warning clears once frames flow. A non-fatal `error` in a reconnect attempt before `ok` ends the session. |
| B6 | Stale token | After a loss, and after a second `userConnect`, all nine token-carrying event kinds from the old attempt return no effects and change no state. |
| B7 | Slow `pre_start` | `ok` arriving 15.2 s after `hello` (first connect) is accepted, with the ticks in between leaving it `connecting`. A reconnect attempt with a 15 s hook is accepted. An attempt that started at loss + 21.5 s and was answered at loss + 36.6 s (after the 30 s window) was not abandoned: the window is checked only between attempts. |

Note on B4: a tick gap while streaming, with a pong received just before the tick, stays streaming. That is correct: the pong proves the server still holds our session. The suspension rule applies when the watchdog also fires, or when `tcpClosed` or a failure arrives.

**(c) Token checks in `StreamClient.swift`** (read at HEAD)

1. `stateUpdateHandler` (line 191): token captured at creation, passed to `controlStateChanged`, then `tcpReady`, `tcpFailed(token:)`.
2. `connection.receive` completion (line 277): guard `machine.token == token && control === connection` before touching `lineBuffer`, re-checked after `processLines`, then `tcpClosed(token:)`.
3. `processLines` (line 299): loop condition `machine.token == token`.
4. `handle` (line 308): `ok`, `pong`, `error`, `stopped` feed events with that token.
5. 1 s `DispatchSourceTimer` (line 226): token passed to `startTimer`, feeds `.tick(token:)`.
6. Retry `DispatchWorkItem` (line 140): token from `.scheduleRetry(after:token:)`, feeds `.retryFired(token:)`; `.cancelRetry` and every new `.scheduleRetry` cancel the previous item.
7. `.openConnection(token:)` is minted by the machine; `startTimer(machine.token)` reads the token after `handle` returns, which equals the token that `openConnection` carries (the machine bumps it before emitting both; IN-04 in the review notes the coupling, not a defect).

The clock passed to the machine is `clock_gettime_nsec_np(CLOCK_MONOTONIC)`. `man clock_gettime` on this Mac states that `CLOCK_MONOTONIC` "will continue to increment while the system is asleep" (and that `CLOCK_UPTIME_RAW` does not). Every stamp site (state, timer, receive) and the default argument of `feed` use it. UDP receivers stay bound across a reconnect: `bindReceivers` returns at once when `videoReceiver != nil`; only `.releaseReceivers` stops them, and the machine emits that only from `terminate`.

**(d) VideoPipeline** (read at HEAD, plus the seam tests)

- The decode-call failure path (`rc != noErr`): `VTDecompressionSessionInvalidate(session)`, `self.session = nil`, `hardwareFailures += 1` (software decoder after 3), the frame counted as dropped, and `return`. No loop: each frame is handled once and a failure only schedules a rebuild by the next frame. No force unwrap or trap on the path. After three consecutive failures the software decoder takes over (a successful decode resets the count). `testFailedDecodeCallDropsTheSessionAndFallsBackAfterThree` passes: 3 drops, 3 distinct sessions, then a shown frame through ImageIO with no further decode call.
- `renderer.enqueue` appears once (`show`, line 325) and `renderer.flush` twice (`reset` block, line 115; `show`, line 323). `show` is reached only from `present` (video queue; `handle` has `dispatchPrecondition(.onQueue)`), from the `showLater` closure (wrapped in `self.queue.async`), and nowhere else. `reset` does its work inside `queue.async`. The VideoToolbox handler only stores into a locked box.
- Nothing was added that queues frames. The only extra dispatch is the existing hop of one upscaled frame from the Metal completion to the video queue, guarded by `generation` and `seq > shownSeq`. `git diff 1ef1634..HEAD` for `VideoPipeline.swift` shows the failed-call branch and the `decodeCall` seam only.

### Criterion 3 mechanism (menu open or window resize)

Verified by design, not observed from this session. In `StreamClient.swift`: the control `NWConnection` starts on the private `controlQueue` (line 197), the 1 s ping and watchdog tick is a `DispatchSource.makeTimerSource(queue: controlQueue)` (line 228), and the arrival time of the connection state, a received pong and each tick is stamped with `Self.clock()` inside the callback on that queue, before `DispatchQueue.main.async`. The machine keeps `lastPong = max(lastPong, now)` using that stamped time. A main thread frozen by menu tracking or a live resize cannot make a pong look late. Two plain caveats: the lost decision itself runs on the main actor, so a main thread blocked longer than the interval delays the decision but cannot create a false one; and ticks are 1 s apart, so detection falls between 3 and 4 s after the last pong.

### Plan and fix-round drift (informational, not gaps)

- The 03-01 truth "evicts lowest frame ID first" is superseded by the CR-01 fix: eviction is now far-ahead first, then least recently touched, and a frame given up on is remembered so its late slices do not displace a live one. Bound (8 partials), restart and wrap behaviour are unchanged and tested.
- Rulings from the brief are applied as stated: VideoToolbox handler on a VideoToolbox thread, 10 s connect timeout in addition to the 25 s handshake, a non-fatal `error` before the first `ok` now ends the attempt, no reconnect after a suspension over 30 s.
- Residual, not a gap: if client A's link is down for 3 to 30 s without a sleep and client B connects meanwhile, A's reconnect takes the stream back and B receives `stopped` and does not reconnect. Nothing fights in a loop. The machine comment documents only the suspension case; the policy is worth one sentence in its header.

### Required Artifacts

| Artifact | Status | Details |
|----------|--------|---------|
| `FrameAssembler.swift` | VERIFIED | Bounded, hardened, restart-aware, recency eviction; 25 tests and experiments A1 to A6 |
| `ConnectionMachine.swift` | VERIFIED | Pure reducer; 37 tests and experiments B1 to B7; wired through `StreamClient.feed` |
| `StreamClient.swift` | VERIFIED | Performs only machine effects; private control queue; token on every callback |
| `VideoPipeline.swift` | VERIFIED | `queue`, `generation`, `shownSeq`, VT result box, decode-call failure rebuild |
| `Upscaler.swift` | VERIFIED | `InFlightCounter`, cap 2, `isBusy` read in `present` |
| `UDPReceiver.swift` | VERIFIED | `queue:` parameter; `StreamClient` passes `video.queue` |
| `Views.swift` | VERIFIED | "Reconnecting..." banner; Cancel button (with `.cancelAction` shortcut) shown only while `.connecting` and calling `client.disconnect()` |
| `client/scripts/e2e-reconnect.sh`, `delay-compare.sh` | PRESENT, not re-run at HEAD | Step 2 deadline widened and per-round sign count added by b257862 (reviewed by reading only) |
| `.github/workflows/ci.yml` | VERIFIED | ThreadSanitizer step has no `continue-on-error`; passed on CI at HEAD |

### Requirements Coverage

| Requirement | Plan | Status | Evidence |
|-------------|------|--------|----------|
| CLI-01 | 03-01 | SATISFIED | Video state confined to `VideoPipeline.queue`; TSan clean locally and on CI |
| CLI-02 | 03-01 | SATISFIED | 8-partial cap, count 1...4096; A1, A2, A3 |
| CLI-03 | 03-01 | SATISFIED | Restart gap, late resync and wrap; A5, A5b, A6 |
| CLI-04 | 03-02, 03-03 | SATISFIED | 3 s watchdog (B1); private-queue stamping (by design for menu and resize) |
| CLI-05 | 03-02, 03-03 | SATISFIED | B3, B7; banner; receivers stay bound |
| CLI-06 | 03-02, 03-03 | SATISFIED | B4, B5 |
| CLI-07 | 03-02, 03-03 | SATISFIED | B6; token list above |
| CLI-08 | 03-01 | SATISFIED | In-flight cap 2; raw frame when busy; seam tests |
| CLI-09 | 03-02, 03-03 | SATISFIED | B2, B7 |

All nine IDs appear in the plans and in REQUIREMENTS.md, none orphaned. REQUIREMENTS.md still shows them as Pending and unchecked, and ROADMAP shows Phase 3 as "In Progress"; update both when the phase is closed.

### Anti-Patterns Found

Scanned `client/Sources` and `client/scripts` for `TBD`, `FIXME` and `XXX`: no matches.

| File | Severity | Note |
|------|----------|------|
| `.claude/CLAUDE.md` line 223 | Warning (docs) | Generated mirror still says the VideoToolbox handler "normally runs on the calling `video` queue". Root `CLAUDE.md` and `.planning/codebase/ARCHITECTURE.md` are correct. Known; regenerated at the end of the milestone. |

Review items not fixed, accepted as stated: WR-04 (no unit tests for the `StreamClient` shell; the e2e script covers it) and the info items IN-01 to IN-07.

### Open observations (not gaps)

- Loopback delay: the new client read 1 to 2 ms higher than the pre-phase client. The review's reading, from the code, is that the pong arrival stamp moved from after a main-actor hop to the receive callback, which raises the clock-offset estimate by half of the old hop time. I did not measure it. I found no queue on the video path (A4 shows frames returned on the call that completes them; `present` only re-dispatches one upscaled frame). The owner's real-link test settles it.
- TSan covers the pipeline stress test and the machine tests; the `StreamClient` shell with real sockets is not run under TSan.

### Human verification

None required to judge any success criterion.

### Owner follow-ups (not blocking)

1. Re-run `client/scripts/e2e-reconnect.sh` once UDP 47101 and 47102 are free (the owner's `Capture Stream.app`, pid 15232, holds them). It last passed on `1ef1634`, before the fix round; this is the one follow-up that matters.
2. Menu held open and window being resized: confirm the lost banner appears within about 4 s.
3. Sleep and wake: confirm that after a long sleep the client shows the failed message and waits for Connect, and that after a short one it reconnects.
4. Real capture card and real Wi-Fi: reconnect after a drop or roam; delay over the air against the baseline; compare the 1 to 2 ms loopback difference.
5. Window-size upscaling in a window larger than the frame, under GPU load.
6. Look at the Cancel button while connecting.

### Gaps Summary

No gaps. All six success criteria and all nine requirements hold at HEAD, backed by 94 passing tests (plain and ThreadSanitizer), a green CI run on HEAD, and 12 experiments of my own against the two pure types. The `StreamClient` shell with real sockets is the one part not re-run since the fix round.

---

_Verified: 2026-11-29_
_Verifier: Claude (gsd-verifier)_
