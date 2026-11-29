---
phase: 03-client-reliability
reviewed: 2026-11-29T19:30:00Z
depth: deep
files_reviewed: 17
files_reviewed_list:
  - client/Sources/CaptureStream/StreamClient.swift
  - client/Sources/CaptureStream/ConnectionMachine.swift
  - client/Sources/CaptureStream/VideoPipeline.swift
  - client/Sources/CaptureStream/FrameAssembler.swift
  - client/Sources/CaptureStream/UDPReceiver.swift
  - client/Sources/CaptureStream/Upscaler.swift
  - client/Sources/CaptureStream/StreamStats.swift
  - client/Sources/CaptureStream/Views.swift
  - client/Sources/CaptureStream/CaptureStreamApp.swift
  - client/Tests/CaptureStreamTests/ConnectionMachineTests.swift
  - client/Tests/CaptureStreamTests/FrameAssemblerTests.swift
  - client/Tests/CaptureStreamTests/StreamStatsTests.swift
  - client/Tests/CaptureStreamTests/UpscalerGateTests.swift
  - client/Tests/CaptureStreamTests/VideoPipelineTests.swift
  - client/scripts/e2e-reconnect.sh
  - client/scripts/delay-compare.sh
  - .github/workflows/ci.yml
findings:
  critical: 1
  warning: 6
  info: 7
  total: 14
status: issues_found
---

# Phase 3: Code Review Report

**Reviewed:** 2026-11-29
**Depth:** deep
**Files Reviewed:** 17
**Status:** issues_found

## Summary

I read the full diff `1ae48fa..HEAD` plus the unchanged code it depends on: `Protocol.swift`, `AudioPlayer.swift`, `VideoSettings.swift` and the server's session and control code. I built the package and ran `swift test` and `swift test --sanitize=thread` in a copy under the scratchpad. Both passed (77 tests, no ThreadSanitizer report, no compiler warnings, local toolchain Swift 6.4.2 on macOS 27). I did not build with Xcode 16.4, and I did not run the app or the shell scripts.

**What is sound.** I looked for a break in each of these and found none.
- The queue confinement of `VideoPipeline`.
- The locked VideoToolbox result box.
- The generation and sequence checks.
- The fps-cap state.
- The `UDPReceiver` cancel handler. The fd is closed once, after the in-flight handler, and `buffer` is not freed while a handler can still run.
- The `Upscaler` in-flight count on every exit path.
- The `dispatchPrecondition` placements. Only `UDPReceiver` on `video.queue` calls `handle`, so none can trap in production.
- The `ConnectionMachine` transitions and token handling. I traced every event against every state.

**What is not.** One frame-assembler defect lets any host on the LAN freeze the picture for the rest of the session with 8 UDP packets. That is the main finding, and I reproduced it. There are also gaps in the reconnect logic around a takeover during an outage, a hello rejection, and a session that stays open while the picture is dead. The 1 to 2 ms delay question is answered at the end.

## Critical Issues

### CR-01: Eight forged UDP packets freeze the video for the rest of the session (reproduced)

**File:** `client/Sources/CaptureStream/FrameAssembler.swift:48-53` (with `:84-90` and `:70-73`)

**Issue:** The "straggler" rule drops any packet for a new frame ID that is lower than every kept partial once 8 partials are held. Eviction removes the lowest frame ID first. Frame IDs far ahead of `lastShown` are accepted as "newer" (`ahead` below 2^31). A partial that is far ahead is never superseded, because supersession only happens when a higher frame completes. It also never completes, because its other slices never come. So 8 such partials make every real frame look like a straggler.

**Failure scenario (reproduced in a scratch XCTest, not committed):**
1. The stream is running at `lastShown = 5`.
2. Any LAN host sends 8 UDP packets to port 47101 with a valid `CV` header: `frame_id = 5 + 0x4000_0000 + k` for k in 0..7, `index = 0`, `count = 2`, any payload.
3. Every real frame has an offset of 1 or more, below the forged offset of about 2^30, so `FrameAssembler.add` returns nil for each real packet.
4. Result: `REAL FRAMES SHOWN AFTER 8 FORGED PACKETS: 0 of 1995`.
5. `lastShown` never moves, so the restart rule (which only fires for IDs *behind* `lastShown`) never triggers.
6. The picture freezes for about 2^30 frames, which is effectively until the user reconnects (`reset()` zeroes the assembler).
7. Nothing notices. The TCP control channel is healthy, so the pong watchdog is quiet. The server's `check_frames` looks at its own capture, not at what the client shows. The UI stays in `.streaming` showing a frozen frame.

The old code was not exposed to this particular freeze. An unbounded partial could not block real frames. So this is a regression introduced by D-07 combined with the straggler guard.

A related abuse of the same restart and ahead logic, also reproduced: one forged `count = 1` packet at `frame_id = lastShown + 600` completes immediately and sets `lastShown` 600 ahead. Real frames are then 600 or fewer behind, so they are dropped as late. Output: `first shown after 600 dropped`. That is 10 s of frozen video at 60 fps and 20 s at 30 fps, repeatable with one packet every few seconds. The same packet adds a bogus 600 to `droppedTotal`. A forged `+0x7FFF_FFFF` frame adds about 2^31 to the dropped counter through `Int(packet.frameID &- lastShown &- 1)` (`:71`). The picture recovers in that case, because the restart rule fires.

The `restartGap` value of 600 means a forged packet can freeze the picture for up to 10 s (at 60 fps). A client cannot tell this apart from a late packet. The 8-partial case is unbounded.

**Fix:**
1. Replace the straggler and lowest-ID eviction rule with recency. Give each `Partial` a `lastTouched` counter (a per-assembler counter incremented per accepted packet; no clock needed). When over the cap, evict the partial with the smallest `lastTouched`. Idle forged partials go first and live frames are never starved. The straggler `return nil` can then be removed. A late slice of an evicted frame re-creates a partial that is evicted again, which costs nothing and stays bounded at 8.
2. Bound how far ahead a not-yet-complete frame may be before it can influence `lastShown`. Honest gaps are bursts of lost frames, so for example accept a *completing* frame only when `ahead <= 4096`. For a larger jump, require two distinct frame IDs in the new range before adopting it, or treat it as a restart candidate. Do not let a single packet move `lastShown`.
3. Optional hardening: have the video `UDPReceiver` ignore datagrams whose source IP differs from the control connection's peer. This is cheap and removes casual abuse, but it does not stop a spoofing host. The server sends from the same host as the TCP peer on a single-homed box, but check a multi-homed server before relying on it.

Add tests that feed 8 far-ahead index-0 partials and then assert a real frame still completes. Add one that sends a forged `+600` single-slice frame and asserts the next real frame is not dropped.

## Warnings

### WR-01: A hello the server rejects ends as "The server did not answer." after 25 s, and the real reason is lost (reasoned, server code verified)

**File:** `client/Sources/CaptureStream/ConnectionMachine.swift:124-130`, `StreamClient.swift:318-320`, and `server/capture-streamd.py:685`

**Issue:** The server answers a bad `hello` (unknown mode, custom width or height or fps out of range) with a non-fatal `{"type":"error","message":...,"modes":[...]}` and keeps the connection open (`continue`). The machine treats any non-fatal `error` as a warning, so state stays `.connecting`. The warning is only rendered inside `streamView`, and `connectView` shows only `.failed`. Per D-14 the handshake times out after 25 s, so the user sees a disabled "Connecting…" button for 25 s and then "The server did not answer." The server's actual message, for example the custom mode bounds, is never shown.

**Failure scenario:** Settings has a custom mode of 5000x3000 at 60 and the user picks "Custom". Result: 25 s of "Connecting…" followed by a wrong diagnosis. Before the phase it was an infinite hang, so this is better but still wrong.

**Fix:** In `.connecting` (no `ok` yet), treat a non-fatal `error` as ending the attempt: `terminate(.failed(message), bye: true)`. Reconnecting attempts could do the same, because a server that refuses the hello will not accept it later. Alternatively use the server's `modes` field as the marker for "hello rejected". Add a machine test.

### WR-02: Automatic reconnect can take the stream back from a client that legitimately took over during the outage (reasoned)

**File:** `client/Sources/CaptureStream/ConnectionMachine.swift:174-183` and `StreamClient.swift:127`/`:75` (clock source)

**Issue:** `stopped` is only delivered when the old client's TCP is still open. If client A's link is down for more than the server's 3 s `PING_TIMEOUT`, the server drops A silently, and client B connects without any takeover message to A. A then reconnects with a normal `hello`, takes the session, and B receives `stopped` ("another client connected"). The goal says "reconnects on its own without fighting a takeover", and this is the one case where it does.

The worst variant is a lid-close. A sleeps mid-stream and B connects. Everything is timed with `ProcessInfo.systemUptime`, which stops during sleep. On wake the watchdog sees at most 3 s of awake time. A therefore keeps reconnecting inside a 30 s window that began at wake, however long the machine slept, and can steal the stream hours later. I could not test sleep. If `systemUptime` did count sleep, the give-up window would instead fire immediately at wake for the same inputs.

**Fix:** Decide the policy explicitly. Options: end the session, with no retry, when a tick gap shows a sleep (compare `systemUptime` deltas against `clock_gettime_nsec_np(CLOCK_MONOTONIC)` deltas, or observe `NSWorkspace.didWakeNotification`), so the user presses Connect. Or let the first reconnect after a wake pass through a confirmation. Document the 3 s-to-30 s outage case in `ConnectionMachine`.

### WR-03: A dead video session is never detected, so a frozen picture stays "streaming" (reasoned, partly pre-existing)

**File:** `client/Sources/CaptureStream/VideoPipeline.swift:165-169`

**Issue:** The return value of `VTDecompressionSessionDecodeFrame` is ignored. When the call fails outright (for example `kVTInvalidSessionErr` after the system sleeps and wakes, or a GPU or display switch), the output handler is never called. `result` stays nil and the guard on `:169` returns silently. Nothing is counted: `hardwareFailures` is not incremented, so the ImageIO fallback never triggers, `session` is never recreated (it is only rebuilt when nil), and `addDroppedFrames` is not called. Every later frame fails the same way, and the stream is black or frozen until the user reconnects. The old code had the same flaw, but this phase added the explicit `else { return }` path and also made sleep and wake reconnection a headline feature.

**Failure scenario:** Wake from sleep. The TCP link recovers and the machine reconnects, but the retained VT session is invalid. `reset` keeps the session when the size is unchanged (`:100`), so the new session shows nothing.

**Fix:** Capture the status and treat a non-`noErr` return or an empty box as a failure:
```swift
let rc = VTDecompressionSessionDecodeFrame(...)
guard rc == noErr, let (status, image) = result.withLockUnchecked({ $0 }) else {
    VTDecompressionSessionInvalidate(session); self.session = nil
    hardwareFailures += 1
    if hardwareFailures >= 3 { useSoftwareDecoder = true }
    decodeInSoftware(jpeg, captureMicros: captureMicros); return
}
```
Also invalidate the session on every `reset`, not only on a size change, so a reconnect starts with a fresh decoder.

### WR-04: No test covers the `StreamClient` shell, where most of the state-machine risk now lives (reasoned)

**File:** `client/Sources/CaptureStream/StreamClient.swift:78-86`, `:195-206`, `:271-291`

**Issue:** All 27 machine tests are pure. The shell that performs effects is untested: the `receive` re-arm and token checks, the `perform` ordering, the `startTimer(machine.token)` use of the token after the fact, and the failure path where a failing effect aborts the rest of a batch. These are the parts that could leak a timer, a connection or the display-sleep assertion. I found no such leak by reading (every path to `.idle`/`.failed` goes through `terminate`), but nothing pins it. D-29 forbids sockets and real timers in tests, so a small fake `NWConnection` seam is the only way.

**Fix:** Inject a `Transport` protocol (open, send, cancel, timer) into `StreamClient` and test: user connect during reconnecting, disconnect during connecting, two quick connects, `localFailure` mid-batch.

### WR-05: The e2e step 2 deadline can fail on a healthy build (reasoned from the timing)

**File:** `client/scripts/e2e-reconnect.sh:219`

**Issue:** The watchdog needs 3 s since the last pong and is only evaluated on a 1 s tick. If the server is stopped just after a pong, detection happens at the 4th tick after the last pong, which is up to about 3.99 s after SIGSTOP. `wait_until 4` allows exactly 4.0 s of 0.2 s polls plus process start-up time. A few percent of runs will print `FAIL: step 2` on a correct client.

**Fix:** Allow 6 s, or assert on `state: reconnecting` being logged within 3 s + 1 tick + slack of 2 s.

### WR-06: While waiting to connect the user has no way to cancel (reasoned)

**File:** `client/Sources/CaptureStream/Views.swift:89-91` and `CaptureStreamApp.swift:27-29`

**Issue:** `connectView` disables Connect while `.connecting` and has no Cancel. The Stream menu's Disconnect is enabled only for `showsStream`. With the new 10 s connect and 25 s handshake limits the user waits up to 25 s, or about 35 s with a slow `pre_start`, with no escape except quitting the app. D-23 asked only for reconnecting. The window was unbounded before, so this is not a regression, but it is now a bounded and visible wait.

**Fix:** Show the Disconnect or Cancel action in `.connecting` too (enable the menu item for `.connecting`).

## Info

### IN-01: Stats-hop adds one queue wait on the upscaled path (reasoned)

**File:** `client/Sources/CaptureStream/VideoPipeline.swift:200-207`

The Metal completion now hops to the video queue before `show` and `frameShown`. If the queue is inside the read source's drain loop doing the next frame's decode, the finished upscaled frame waits for it. At 60 fps the next frame is about 16 ms behind, so the typical added wait is tens of microseconds, and the worst case is one decode (1 to 3 ms). This is real, bounded added latency. It is a single frame wait and does not queue video. It is the cost of the ruling that `enqueue` stays on the video queue. No change is needed.

### IN-02: `e2e-reconnect.sh` has dead code, and the delay gate cannot see the consistent offset

**File:** `client/scripts/e2e-reconnect.sh:128-135`, `client/scripts/delay-compare.sh:172-181`

`start_server` supports an alternate control port that no call uses, so the `server-other.toml` branch is dead. `delay-compare.sh` flags only a difference above `max(3 ms, baseline spread)`, so the consistent 1 to 2 ms rise in every round, which is informative, is invisible to it. Consider also reporting how many rounds the new build is above the baseline (a sign count). Both scripts otherwise meet the brief: bash 3.2 syntax (`local -a`, process substitution, no associative arrays or `mapfile`), pid-only process handling (the `ps -o ppid=` guard before killing a recorded child), a deadline on every wait, and cleanup on EXIT, INT and TERM.

### IN-03: `state:` lines now appear in the `--log-stats` output

**File:** `client/Sources/CaptureStream/StreamClient.swift:98-105`

`--log-stats` is documented in the README as printing the stats line each second. It now also prints `state: ...` lines on every state change. The two scripts depend on that. Anything else that parses the output (including `delay-compare.sh`'s sed, which is safe) sees extra lines. Mention it in the README.

### IN-04: Comment and style drift

**Files:** `ConnectionMachine.swift:28`, `StreamClient.swift:166` and `:175`, `CaptureStreamApp.swift:49-52`

- The comment on `Event.pong` says "`now` is when the pong arrived", but the event has no `now` parameter (it comes in through `handle(_:now:)`).
- Two lines in `bindReceivers` exceed the project's 120-character guideline. The `applyLaunchArguments` doc comment also exceeds the guideline, but that line is not from this phase.
- `StreamClient.perform(.startTimer)` reads `machine.token` at perform time, while `openConnection` takes the token in the effect payload. Put the token in the effect (`startTimer(token:)`) so the two cannot diverge.

### IN-05: Closures that run off the main actor are declared main-actor-isolated

**File:** `client/Sources/CaptureStream/StreamClient.swift:186-190`, `:225-233`, `:272-290`

The state handler, timer handler and receive completion are closure literals written inside a `@MainActor` class, so under Swift 5 language mode they are inferred as main-actor-isolated even though they run on `controlQueue`. They only touch `Self.uptime()`, `Date()` and `DispatchQueue.main.async`, so there is no race today (ThreadSanitizer is clean). Under Swift 6 language mode the runtime isolation check would trap on the first callback. Mark them `@Sendable` so the compiler enforces that they stay free of main-actor members.

### IN-06: The Upscaler gate is tested only through the counter, not through `upscale`

**File:** `client/Tests/CaptureStreamTests/UpscalerGateTests.swift`

The tests prove `InFlightCounter` behaves. They do not prove that `Upscaler.upscale` calls `enter` only on the committed path and `leave` for every status, which is what "in-flight counting on every exit path" means. I verified it by reading (`Upscaler.swift:138-149`: no early return after `enter()`, the handler runs for every command buffer status), but a GPU-free test cannot pin it. `testAssemblerPathAndResetFromManyThreads` asserts only `completed > 0`. It is a ThreadSanitizer vehicle, which is its purpose, but it would pass if resets dropped most frames.

### IN-07: The new blocking ThreadSanitizer CI step has only been run on one local toolchain

**File:** `.github/workflows/ci.yml:45-48`

`continue-on-error` was removed. I ran `swift test --sanitize=thread` clean on Swift 6.4.2 and macOS 27, not on `macos-15` with Xcode 16.4. `testRealDecodeReachesDisplay` creates a real VideoToolbox session and display layer. It skips when no JPEG decoder session can be created, but if the session exists and a decode fails it takes the ImageIO path and still passes, so a virtualised runner should be fine. Watch the first CI run. The code uses nothing newer than Swift 5.10 / macOS 14 as far as I can see (`OSAllocatedUnfairLock` is macOS 13, `sampleBufferRenderer` is macOS 14, `MainActor.assumeIsolated` is macOS 14 with Swift 5.9), but I could not confirm it with the old compiler.

## The 1 to 2 ms question: measurement change, not added display latency

I did not run the apps, so this is argued from the code and not measured.

1. **Same sign and size with upscaling off.** With upscaling off the per-frame display path is the same as before. `present` is unchanged apart from a sequence number increment and a closure that is never called (`VideoPipeline.swift:192-247`). The decode result goes through a lock box instead of being used inside the VideoToolbox handler, which costs one thread wake-up of tens of microseconds. There is no Metal hop on that path. The offset between builds is still 2 ms (0 versus 2), as large as the upscaled one (4 versus 5). A common offset on both paths points at the clock offset, not at the display path.
2. **The clock offset is now computed from an earlier timestamp.** Old code (`git show 1ae48fa:.../StreamClient.swift`, `handle` "pong") took `let now = Date().timeIntervalSince1970` after the hop to the main actor. New code takes `wall` in the receive completion on `controlQueue` before any hop (`StreamClient.swift:272-274`) and uses it at `:313-316`. The offset is `server - (sent + wall) / 2`. On loopback the true offset is 0, so the printed offset *is* the error, and it equals `(forward latency - return latency) / 2`. The old return leg included the wait for the main queue and the `Task` hop, `h`. A larger return leg lowers the estimated offset by `h/2`, which lowers the reported delay (`StreamStats.delayMs` adds the offset). Removing `h` raises the reported delay by `h/2`. The direction matches what you saw: new higher, every round.
3. **Magnitude.** A min-RTT filter picks the sample with the smallest `h`, so I would expect the old bias to be sub-millisecond on a quiet main thread and a few milliseconds when the main thread is busy rendering. The figures are printed in whole milliseconds (median of integers), so 0 versus 2 can be 0.4 versus 1.6 true. I cannot rule out a few hundred microseconds of real added latency from the box wake-up (about 0.1 ms) and, when upscaling, the queue hop (IN-01, tens of microseconds typical). That is below the resolution of the figure.
4. **A one-run check.** Add the estimated offset in microseconds to the `--log-stats` line (or print it once), and run both builds on loopback. If the new build's offset is about 1 to 2 ms larger, which is the old build's bias, the difference is all measurement. A stronger check: on loopback client and server share a clock, so force the offset to 0 in a scratch build of each version. If the gap disappears, there is no latency difference.

**Should anything change?** No code change for latency. The new timestamp is the more correct one. Keep it, and do not move `wall` back behind the hop. Fix the *gate*: log the offset and report a per-round sign count, as in IN-02, so a consistent 1 to 2 ms difference is not hidden inside the 3 ms margin. Neither `delay-compare.sh` nor the 3 ms margin can distinguish "4 ms versus 5 ms because of the hop" from the offset change.

---

_Reviewed: 2026-11-29_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: deep_
