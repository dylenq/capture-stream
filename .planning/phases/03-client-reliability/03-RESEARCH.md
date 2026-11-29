# Phase 3: Client reliability - Research

**Researched:** 2026-11-29
**Domain:** Swift 5-mode macOS client: queue confinement, bounded reassembly, a pure connection state machine, Network.framework reconnect, Metal back-pressure
**Confidence:** HIGH for everything compiled and run in the scratch copy; MEDIUM for anything that depends on the macos-15 runner (Xcode 16.4), which could not be run here

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

#### Queue confinement (CLI-01)
- **D-01:** `VideoPipeline` owns one serial queue: `let queue = DispatchQueue(label: "video", qos: .userInteractive)`. `UDPReceiver.init` gains a `queue: DispatchQueue? = nil` parameter and uses it for its read source when given; `StreamClient` passes `video.queue` for the video receiver. The audio receiver keeps its own queue.
- **D-02:** Everything that touches `assembler`, `session`, `jpegFormat`, `size`, `hardwareFailures` or `useSoftwareDecoder` runs on that queue. `reset(width:height:)` becomes `queue.async { ... }` for that state; the display-layer flush stays where it is called.
- **D-03:** `VTDecompressionSessionDecodeFrame` stays synchronous (no async flag) so its output handler runs on the video queue. `dispatchPrecondition(condition: .onQueue(queue))` goes at the top of `handle`, the reset body and the decode output handler.
- **D-04:** Each `reset` increments a generation number held on the queue. Work that finishes later on another thread (the Metal completion handler from `Upscaler`) captures the generation and drops its frame if a reset happened since, so a frame from the previous session can never appear after a reconnect.
- **D-05:** `StreamStats` and `AudioPlayer` keep their own locks; replacing the stored `os_unfair_lock` in `StreamStats` with `OSAllocatedUnfairLock` is in scope because the stored form is undefined behaviour in Swift and ThreadSanitizer flags it. `AudioPlayer`'s render-thread lock is out of scope (v2, WIFI-07).

#### Bounded reassembly (CLI-02, CLI-03)
- **D-06:** `FrameAssembler` rejects a packet whose `count` is 0 or greater than 4096, and a packet whose `count` differs from the count already stored for that frame ID (this also removes the out-of-range trap noted in the Phase 1 review, WR-01).
- **D-07:** At most 8 partial frames are kept. When a new frame ID would exceed that, the lowest frame IDs are evicted first. Evicted and superseded partial frames are counted and returned to the caller as `incomplete` on the next completed frame, so Phase 4 can show them (the overlay change itself is Phase 4, WIFI-05).
- **D-08:** Frame-ID restart: a packet whose frame ID is more than 600 below `lastShown` (ten seconds at 60 fps) means the server's counter restarted or wrapped. The assembler clears its partials and accepts the new numbering. The comparison uses wrapping arithmetic so the 2^32 wrap takes the same path. — **Reversibility:** reversible — the threshold is one constant, `FrameAssembler.restartGap`.
- **D-09:** These are behaviour changes covered by new `FrameAssemblerTests` cases; the Phase 1 tests that pinned the old unbounded behaviour are updated in the same commit.

#### Connection state machine (CLI-04 to CLI-07, CLI-09)
- **D-10:** The transitions move into a pure value type, `struct ConnectionMachine`, in a new file `ConnectionMachine.swift`: `mutating func handle(_ event: Event, now: TimeInterval) -> [Effect]`. `StreamClient` feeds it events and performs the effects. It is tested without sockets or timers.
- **D-11:** States: `idle`, `connecting`, `streaming`, `reconnecting(attempt:)`, `failed(String)`. `StreamClient.State` gains `.reconnecting(Int)`; views treat it like streaming with a banner.
- **D-12:** Events: user connect, user disconnect, TCP ready, TCP failed or closed, `ok`, `error` (with and without `"fatal": true`), `stopped`, pong, tick. Effects: open connection, send hello, close connection, reset pipeline, show or clear banner, schedule retry, fail with message.
- **D-13:** Watchdog: while streaming, no pong for 3.0 s means the link is lost. The first pong deadline starts at `ok`.
- **D-14:** Handshake: after TCP is ready, no `ok` and no `error` for 25 s means the attempt failed. The server answers `hello` only after its `pre_start` hook, which may take 15 s. TCP connect itself fails fast as today (`.waiting` and `.failed`).
- **D-15:** Reconnect only when a session that reached `streaming` is lost through the watchdog, a TCP failure, or the connection closing. Never after: the user disconnecting, `stopped` from the server (takeover), an `error` with `"fatal": true`, or a failure before the first `ok`.
- **D-16:** Schedule: retry after 0.5 s, 1 s, 2 s, then every 3 s, until 30 s have passed since the link was lost; then `failed("Lost the connection to the server.")`. The window restarts only after a reconnect has streamed for 10 s, so a flapping link cannot retry forever.
- **D-17:** While reconnecting: the last frame stays on screen (no `removingDisplayedImage` flush until the new `ok`), audio is stopped, the UDP receivers stay bound (no rebind race on 47101/47102), the stream view stays up, and a neutral banner reads "Reconnecting…". Display-sleep prevention stays on.
- **D-18:** A fatal `error` from the server (Phase 2's `"fatal": true`) ends the session with the server's message as the failure text. A non-fatal `error` shows the red warning banner as today, and the banner clears when the next frame is shown after it or after 5 s without a repeat, so a "capture restarted" notice does not stay forever.
- **D-19:** Every connection attempt carries a token (an incrementing integer). `stateUpdateHandler`, the receive loop and timer callbacks capture the token and return if it is no longer current, so a late callback from an old connection cannot end a newer session.
- **D-20:** Pings and the watchdog are driven by a `DispatchSourceTimer` on a private queue that hops to the main actor to do its work, and pong arrival times are recorded when the message is received. A `Timer` on the main run loop pauses during menu tracking and live resize, which would stop pings and make the server drop the session after 3 s.
- **D-21:** `connect(host:mode:)` remembers the host and mode for retries. A user `connect` or `disconnect` cancels any pending retry.

#### Upscaler back-pressure (CLI-08)
- **D-22:** `Upscaler` counts command buffers in flight. `upscale` returns `false` when 2 are already pending, so `VideoPipeline.present` shows that frame without upscaling. The count is decremented in the completed handler for every status, including errors. Nothing waits; the video queue is never blocked.

#### Views
- **D-23:** `ContentView` shows the stream view for `.streaming` and `.reconnecting`. The reconnect banner uses the existing `Banner` view with `Color.gray`. No other visual change. The Stream menu's Disconnect stays enabled while reconnecting.
- **D-24:** The in-app shortcut hint and settings are untouched.

#### Tests and CI
- **D-25:** `ConnectionMachineTests` cover: happy path; watchdog fires at 3 s and not before; handshake timeout at 25 s; the full retry schedule and the 30 s give-up; no reconnect after user disconnect, `stopped`, fatal error, or failure before first `ok`; a stale token is ignored; the window restarts only after 10 s of streaming; a user connect during reconnect cancels the retry.
- **D-26:** `FrameAssemblerTests` gain: count 0 and count over 4096 rejected; count mismatch rejected without trapping; no more than 8 partials however many frames are started; eviction order; restart after a backwards jump over 600; wrap at 2^32; `incomplete` counts.
- **D-27:** A stress test drives `VideoPipeline`'s assembler path from a concurrent queue against repeated `reset` calls, and runs under `swift test --sanitize=thread`. It must not need a GPU or a decoder: give `VideoPipeline` an internal initialiser or seam that lets the test replace the decode step with a no-op.
- **D-28:** In `.github/workflows/ci.yml`, remove `continue-on-error: true` and the comment above it from the ThreadSanitizer step, so a data race fails CI.
- **D-29:** No test opens a socket, starts a timer that it waits on in real time, or sleeps.

### Claude's Discretion
- Names of events, effects and helper methods beyond those fixed above.
- Whether the retry schedule is an array constant or a function.
- Exact banner wording other than "Reconnecting…".

### Deferred Ideas (OUT OF SCOPE)
- "Frames lost to missing packets" in the stats overlay and `--log-stats`: Phase 4 (WIFI-05). This phase only produces the count.
- Assembling each frame into one buffer: Phase 4 (WIFI-04).
- Round-trip time in the overlay: suggested by research, not in the requirements.
- A manual "Reconnect" button after the 30 s give-up: the connect form already serves that purpose.
- Audio render-thread lock (WIFI-07) and sender-address filtering (SEC-02): v2.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| CLI-01 | Reassembly and decoder state only touched on the video queue; repeated connect/disconnect gives no TSan report | Sections "Queue confinement" and "Stress test"; TSan reports the race on the old code and is silent on the new (below) |
| CLI-02 | Memory for incomplete frames bounded | `FrameAssembler` code: `maxSlices` 4096, `maxPartials` 8; worst case about 8 x 4096 x 1400 B = 46 MB payload bound [ASSUMED arithmetic from the 1400 B datagram cap in `.claude/CLAUDE.md`] |
| CLI-03 | Video resumes when the frame counter restarts or wraps | `restartGap` rule and wrapping comparison, 8 new tests pass |
| CLI-04 | Silent server noticed within about 3 s, also during menus and resize | `ConnectionMachine` watchdog plus `DispatchSourceTimer` on a private queue; ran end to end against a silent fake server: reconnecting 3.03 s after `ok` |
| CLI-05 | Stream resumes on its own within 30 s, last frame and banner meanwhile | Machine schedule, receivers stay bound, no flush until `ok`; end-to-end run resumed after the server came back |
| CLI-06 | No reconnect after user disconnect or takeover | Machine tests (D-25) pass |
| CLI-07 | Late callback from an old connection cannot end a newer session | Token on every connection-sourced event, checked in the reducer; tested |
| CLI-08 | GPU behind means skip upscaling, not queue | `Upscaler` in-flight cap of 2, compiled, exercised under TSan with a Metal burst |
| CLI-09 | Slow `pre_start` (up to 15 s) does not make the client give up | 25 s handshake deadline in the machine, tested |
</phase_requirements>

## Summary

Everything in the design compiles on this toolchain (Xcode 27.2, Swift 6.4.2, Swift 5 language mode from swift-tools 5.10). Final scratch tree: `swift build`, `swift build -c release` clean with zero warnings; `swift test` runs 54 tests with 0 failures; `swift test --sanitize=thread > log 2>&1` exits 0, `grep -c ThreadSanitizer log` prints 0, 54 tests, 0 failures [VERIFIED: run this session, full unfiltered output captured to a file]. The 54 are the 28 Phase 1 tests, 8 new assembler cases, 15 machine tests, 2 pipeline tests and 1 scratch-only Metal burst test that sleeps and must not be committed (D-29), so 53 are committed-shape. The scratch tree is a compiled reference at `/private/tmp/claude-501/-Users-dylenquyn-Documents/b0153d37-5db9-4dbe-8441-1172c32d408b/scratchpad/phase3/client` (may be cleared; the code is reproduced below). On the unchanged code, a throwaway stress test makes ThreadSanitizer print `WARNING: ThreadSanitizer: Swift access race` between `VideoPipeline.reset` and `FrameAssembler.add`; after the change the equivalent stress test is silent.

**Three deviations from the locked text need the user's confirmation before planning treats them as settled.**

1. **D-03 rests on a false premise (observed on macOS 27.2 with the remote hardware JPEG decoder).** `VTDecompressionSessionDecodeFrame` without async or temporal flags does return only after the output handler has run (the SDK header guarantees this, quoted under Pitfall 1), but the handler runs on a VideoToolbox thread (`vtdecoder-callback-queue-0x...`), not on the calling video queue. A `dispatchPrecondition(.onQueue(queue))` inside the handler, as D-03 says, traps (SIGTRAP, `_dispatch_assert_queue_fail`) on the first real decode. The compiled fix needs no hop and adds no delay: the handler drops its result in a small locked box, and the video queue processes it right after `DecodeFrame` returns. The same finding makes `CLAUDE.md` line 26 wrong (line 25 is correct); correct it when the phase lands. This was observed on one OS and decoder; the header guarantee is what the design relies on, the thread identity is not.
2. **D-02 and D-04 wording.** The display-layer flush has to run inside the queued reset block, after the generation bump, otherwise a late Metal frame can slip in between a main-thread flush and the bump. The Metal completion handler hops to the video queue (`queue.async`) before it checks the generation and enqueues, so `renderer.enqueue` and `renderer.flush` are only called from the video queue. Apple's docs do not state that `AVSampleBufferVideoRenderer.enqueue` and `flush` are safe from several threads, and a developer-forum report describes crashes from `flush` on a background queue, so single-queue access is the only defensible choice. This is the one remaining hop on the video path (Pitfall 6).
3. **D-14's premise "TCP connect itself fails fast" is false for a host that silently drops SYNs.** Measured: `NWConnection` to an unanswered address (192.0.2.1 and 10.255.255.1) stayed in `.preparing` for the full 12 s watched, with no `.waiting` and no `.failed`. Refused ports do fail fast (`.waiting`). Without a bound, a reconnect attempt against a powered-off or unreachable server hangs forever and the 30 s window never ends, which defeats CLI-05. The compiled machine adds a `connectTimeout` of 10 s per attempt (ticks start at `openConnection`, not at `tcpReady`); tested, and verified end to end (first connect to 192.0.2.1 fails 10.0 s after connect).

**Primary recommendation:** Three plans. Plan 01 (video queue, assembler bounds, stats lock, upscaler cap, blocking TSan CI) and Plan 02 (pure `ConnectionMachine` plus its tests) touch disjoint files and run in parallel; Plan 03 (`StreamClient` shell, views, app menu) runs last. Use the compiled code in this document as the starting point for every file.

**Provenance tags used below.** `[VERIFIED: ...]` means observed this session (a compiled build, a test run, an experiment, or a file opened with Read, quoted where a discrete value matters). `[CITED: ...]` is documentation read this session. `[ASSUMED]` is not verified; see the Assumptions Log. Statements in the compiled-code sections are `[VERIFIED: compiled and run in the scratch tree]` unless tagged otherwise; the scratch tree is on macOS 27.2 only.

## Roadmap success criteria mapped (ROADMAP.md Phase 3, read this session)

| # | Criterion (abridged) | Where this research covers it |
|---|----------------------|-------------------------------|
| 1 | Repeated connect/disconnect under `swift test --sanitize=thread` gives no report; incomplete-frame memory bounded | Queue confinement, stress test, FrameAssembler bounds. Note: no committed test exercises `StreamClient` (D-29 forbids sockets), so "repeated connect/disconnect" is covered by the video-path stress test (reset hammered against reassembly) plus the manual check |
| 2 | Video resumes when the counter restarts or wraps | `restartGap` rule, wrap tests |
| 3 | Silent server marked lost within about 3 s, also during a menu or resize | Watchdog, private-queue timer, stamped arrival times. Premise that a main-run-loop `Timer` stalls during menu tracking is `[ASSUMED]` from PITFALLS.md and D-20; the design does not depend on it because nothing time-critical runs on the main run loop |
| 4 | Server back within 30 s resumes with last frame and banner; slow `pre_start` tolerated | Schedule, kept receivers, no flush before `ok`, 25 s handshake, 10 s connect timeout |
| 5 | No reconnect after disconnect or takeover; late callbacks harmless | Machine terminal paths, tokens |
| 6 | GPU behind: show without upscaling | `Upscaler` cap, `isBusy`, sequence guard |

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Packet reassembly, decode state, display enqueue/flush | Video queue (`VideoPipeline.queue`) | — | Only one thread may touch mutable decoder state; every other thread hops here |
| Frame generation / stale-frame drop | Video queue | Metal and VideoToolbox threads (capture, then hop) | Generation is queue-owned; other threads capture it and compare after hopping |
| Connection transitions, watchdog, retry schedule | Pure `ConnectionMachine` value | `StreamClient` (main actor) performs effects | Testable without sockets or timers |
| Control-connection callbacks and the 1 s timer | Private `control` queue | Main actor (after stamping time) | A stalled main thread must not reorder or delay time stamps |
| UDP receive | Per-socket dispatch source (video one runs on `video.queue`) | — | Keeps parse and reassembly on one queue with no extra hop |
| Upscale back-pressure | `Upscaler` (counter under its own lock) | `VideoPipeline.present` decides what to show | GPU knows its own backlog; pipeline falls back to the raw frame |
| Banners and state shown to the user | Main actor (`StreamClient` published values) | SwiftUI views | Unchanged pattern |

## Project Constraints (from CLAUDE.md)

- Client: no third-party Swift packages, macOS 14+, swift-tools 5.10. Server stays untouched this phase.
- Wire format version 1 stays compatible; clients ignore unknown control message types and keys (so reading `"fatal"` with `as? Bool ?? false` is safe).
- "Never add a queue to the video path. A frame is shown when complete or dropped; a late frame is dropped, not delayed." The decode path now adds no hop at all. The only hop left is the Metal completion (only when upscaling is on); it reuses the existing video queue (no new queue). The planner should still include a manual `--log-stats` delay comparison, see Pitfall 6.
- The server answers `hello` only after `pre_start` finishes (up to 15 s); it drops a client after 3 s without a ping (`PING_TIMEOUT`).
- CI runners pinned to `macos-15` and `ubuntu-24.04`.
- Git: work on a branch, commit as `dylenq`, no Claude attribution.
- Project `CLAUDE.md` line 26 ("`VTDecompressionSessionDecodeFrame` is called without the async flag, so its callback runs on the calling (video) queue.") is wrong on macOS 27.2: the call returns after the callback, but the callback runs on a VideoToolbox thread. Line 25 (queue ownership) stays correct. Update line 26 as part of the phase (the global rule asks for CLAUDE.md upkeep; CONTEXT limits code changes to `client/`, so the planner decides whether that edit counts as in scope). The same claim appears in `.planning/codebase/ARCHITECTURE.md`'s threading table; that file was not opened this session (the wording was seen in the `.claude/CLAUDE.md` copy), so check it.
- Style: private by default, `///` on non-obvious properties, no emoji, no temporal language in comments.

## Standard Stack

No external packages are added, so no package legitimacy audit applies.

### Core (all system frameworks, already imported)
| Library | Version | Purpose | Why Standard |
|---------|---------|---------|--------------|
| Dispatch (`DispatchQueue`, `DispatchSourceTimer`, `dispatchPrecondition`) | system | Queue confinement, timers | Already the project's concurrency primitive; works in Swift 5 mode |
| `os.OSAllocatedUnfairLock` | macOS 13+ | Heap-allocated lock for `StreamStats`, `Upscaler` counter | Replaces the stored `os_unfair_lock`; compiled here. `withLockUnchecked` avoids the Sendable constraint of `withLock` |
| Network (`NWConnection`) | system | Control TCP | Unchanged; started on a private queue instead of `.main` |
| XCTest | system | Tests | Existing framework (28 tests existed) |

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| Metal completion hops to the video queue | A lock around "check generation + enqueue" | Lock avoids one queue hop but needs a second generation holder and contradicts D-04's "held on the queue"; use only if the manual delay check shows a regression |
| Locked box read after `DecodeFrame` returns (chosen) | `queue.async` hop from the VideoToolbox handler (also compiled and TSan-clean) | The hop adds a queue round trip per decoded frame and needs a generation re-check; use it only if a future change sets the async or temporal flag, because then the SDK no longer guarantees the handler ran before return |
| `Task { @MainActor }` to reach main | `DispatchQueue.main.async { MainActor.assumeIsolated { ... } }` | `Task` hops are not guaranteed FIFO across enqueues; `main.async` from one serial queue is. `assumeIsolated` already compiles on CI in this repo (`WebRTCBridge.swift:126`, `ControllerInput.swift:48`) |

**Version verification:** toolchain here is `swift-driver version: 1.168.6 Apple Swift version 6.4.2`, `Xcode 27.2`. CI uses Xcode 16.4 / Swift 6.1 at tools 5.10, which could not be run here. API floor used: `OSAllocatedUnfairLock` (macOS 13), `AVSampleBufferVideoRenderer` and `sampleBufferRenderer` (macOS 14, already used), `MainActor.assumeIsolated` (macOS 14, already used). `OSAllocatedUnfairLock.withLockUnchecked` on the `Void`-state lock is a macOS 13 API [ASSUMED present in the 16.4 SDK; it compiled on 27.2].

## Architecture Patterns

### System Architecture Diagram

```
UDP :47101 ──DispatchSourceRead on video.queue──► Wire.parseVideo ──► VideoPipeline.handle   (precondition: on video.queue)
                                                                           │ FrameAssembler.add (bounds, restart, incomplete)
                                                                           ▼ Completed? ── no ──► (partial kept / dropped)
                                                                           │ yes
                                                       frameHook (tests only) ◄── or ──► decodeAndShow
                                                                                              │ VTDecompressionSessionDecodeFrame (blocks caller)
                                       VideoToolbox thread: output handler stores result in a locked box;
                                       DecodeFrame returns; the video queue reads the box (no hop, no generation race)
                                                                                              ▼
                                                                                          present (video.queue)
                                                              Upscaler.upscale (cap 2) ── false/busy ──► show raw frame (seq stamped)
                                                                   │ true
                                              Metal thread: completed handler ──► queue.async { gen == generation && seq > shownSeq ? show }
                                                                                              ▼
                                                                         renderer.enqueue (video.queue ONLY) ──► AVSampleBufferDisplayLayer

main actor: StreamClient ◄── DispatchQueue.main.async(stamped time) ◄── control queue: NWConnection state, receive, 1 s timer
     │ feed(Event, at: stamp) ──► ConnectionMachine.handle ──► [Effect]
     │                                                          ├ bindReceivers / releaseReceivers (UDP kept across reconnect)
     │                                                          ├ openConnection(token) / closeConnection / sendHello / sendPing
     │                                                          ├ startTimer / stopTimer, scheduleRetry(after, token) / cancelRetry
     │                                                          ├ startAudio / stopAudio, prevent/allowDisplaySleep
     │                                                          ├ resetPipeline (on ok) ──► VideoPipeline.reset ──► queue.async {gen += 1; flush}
     │                                                          └ setWarning, refreshStats
     └ state mapped from machine.state ──► @Published ──► ContentView (stream view for .streaming and .reconnecting)
```

### Recommended Project Structure
```
client/Sources/CaptureStream/
├── ConnectionMachine.swift   # NEW, pure, Foundation only for TimeInterval
├── FrameAssembler.swift      # bounds, restart, incomplete
├── VideoPipeline.swift       # queue, generation, frameHook, hops
├── UDPReceiver.swift         # optional queue
├── Upscaler.swift            # in-flight cap
├── StreamStats.swift         # OSAllocatedUnfairLock, framesShownTotal
├── StreamClient.swift        # shell: performs effects
├── Views.swift, CaptureStreamApp.swift   # showsStream, banner
client/Tests/CaptureStreamTests/
├── ConnectionMachineTests.swift   # NEW
├── VideoPipelineTests.swift       # NEW (stress + real decode)
└── FrameAssemblerTests.swift      # +8 cases
```

### 1. Queue confinement (D-01 to D-04): ownership table and decisions

Stored properties of `VideoPipeline` after the change (the Phase 1 file lists them at `VideoPipeline.swift:12-33`; read this session):

| Property | Owner after the change | Notes |
|----------|-----------------------|-------|
| `displayLayer` (`let`) | Created and hosted on main (VideoView adds it as a sublayer); never touched by pipeline code except through `renderer` | Layer geometry stays main-only |
| `renderer` (new `let`, `displayLayer.sampleBufferRenderer` read once in `init`) | **video queue only** (`enqueue`, `flush`, `status`) | Fixes today's mix: `flush` from main in `reset`, `enqueue` from the video queue and from Metal's thread |
| `stats` (`let`) | Its own `OSAllocatedUnfairLock` | Any thread |
| `queue` (new `let`) | immutable | The same instance goes to `UDPReceiver` |
| `frameHook` (new `let`) | immutable | Seam for tests |
| `assembler`, `generation`, `presentedSeq`, `shownSeq` (new) | video queue | |
| `session`, `jpegFormat`, `size`, `hardwareFailures`, `useSoftwareDecoder` | video queue | `makeSession` is only called from `decodeAndShow` |
| `state` (`OSAllocatedUnfairLock<PictureState>`) | its own lock; written by main (`setViewPixelSize`, `loadSettings`), read on the video queue | unchanged |
| `upscaler` (`let`, failable `Upscaler()`) | immutable reference; internally locked | `upscale` is called from the video queue only now |
| `defaultsObserver` | main (set in `init`, removed in `deinit`, callback runs on `.main`) | `loadSettings` only touches `state` and `upscaler` |

**Compiled change set (diff against the Phase 1 files, scratch copy):**

```swift
// UDPReceiver.swift
init(port: UInt16, receiveBufferBytes: Int32, label: String, queue: DispatchQueue? = nil,
     onPacket: @escaping (UnsafeRawBufferPointer) -> Void) throws { ... }
        let queue = queue ?? DispatchQueue(label: label, qos: .userInteractive)
        source = DispatchSource.makeReadSource(fileDescriptor: fd, queue: queue)
```

```swift
// VideoPipeline.swift (new/changed parts)
let displayLayer = AVSampleBufferDisplayLayer()
private let renderer: AVSampleBufferVideoRenderer          // fetched once in init
let queue = DispatchQueue(label: "video", qos: .userInteractive)
private let frameHook: ((FrameAssembler.Completed) -> Void)?   // test seam
private var assembler = FrameAssembler()
private var generation: UInt64 = 0
private var presentedSeq: UInt64 = 0
private var shownSeq: UInt64 = 0

init(stats: StreamStats, frameHook: ((FrameAssembler.Completed) -> Void)? = nil) {
    self.stats = stats
    self.frameHook = frameHook
    self.renderer = displayLayer.sampleBufferRenderer
    ...
}

/// Callable from any thread; the work runs on the video queue, after packets already queued there.
func reset(width: Int, height: Int) {
    queue.async { [self] in
        dispatchPrecondition(condition: .onQueue(queue))
        generation &+= 1
        assembler.reset()
        hardwareFailures = 0
        useSoftwareDecoder = false
        if (width, height) != size {
            if let session { VTDecompressionSessionInvalidate(session) }
            session = nil
            size = (width, height)
        }
        renderer.flush(removingDisplayedImage: true, completionHandler: nil)   // after the bump, same block
    }
}

func handle(_ packet: Wire.VideoPacket) {
    dispatchPrecondition(condition: .onQueue(queue))
    stats.addVideoBytes(packet.payload.count + Wire.videoHeaderSize)
    guard let done = assembler.add(packet) else { return }
    stats.addDroppedFrames(done.skipped)
    if let frameHook { frameHook(done); return }
    decodeAndShow(done.jpeg, captureMicros: done.captureMicros)
}
```

Decode step (this is the D-03 deviation: no `dispatchPrecondition` in the handler, no hop, no generation check because nothing can interleave on the video queue between the call and the box read). Compiled, zero warnings, TSan clean, real-decode test passes:

```swift
// No async or temporal flag, so the header guarantees the output handler has run before
// DecodeFrame returns. It runs on a VideoToolbox thread, so it only drops the result in a box.
let result = OSAllocatedUnfairLock<(status: OSStatus, image: CVImageBuffer?)?>(uncheckedState: nil)
VTDecompressionSessionDecodeFrame(session, sampleBuffer: sample, flags: [],
                                  infoFlagsOut: nil) { status, _, image, _, _ in
    result.withLockUnchecked { $0 = (status, image) }
}
guard let (status, image) = result.withLockUnchecked({ $0 }) else { return }
guard status == noErr, let image else {
    hardwareFailures += 1
    if hardwareFailures >= 3 { useSoftwareDecoder = true }
    decodeInSoftware(jpeg, captureMicros: captureMicros)
    return
}
hardwareFailures = 0
present(image, captureMicros: captureMicros)
```
`init(uncheckedState:)` and `withLockUnchecked` are needed: with `init(initialState:)` the compiler warns `conformance of 'CVBuffer' to 'Sendable' is unavailable; this is an error in the Swift 6 language mode`. If `DecodeFrame` ever returned an error without calling the handler the box stays `nil` and the frame is dropped, which matches today's behaviour (the return status is not read today either). No generation check is needed here because `reset` runs as a block on the same serial queue and cannot run between the call and the box read; this also removes the per-decoded-frame hop of the earlier design. The generation is still needed for the Metal path below.

Metal path in `present` (the same closure serves `.metalFX` and `.nearest`; `show` and `stats.frameShown` run on the video queue):

```swift
let submitted = generation
presentedSeq &+= 1
let seq = presentedSeq
let showLater: (CVPixelBuffer) -> Void = { [weak self] output in
    guard let self else { return }
    self.queue.async {
        guard submitted == self.generation, seq > self.shownSeq else { return }
        self.shownSeq = seq
        self.show(output)
        self.stats.frameShown(captureMicros: captureMicros)
    }
}
// ... upscaler.upscale(image, width: outW, height: outH, method: ..., completion: showLater)
// every raw-frame exit: shownSeq = seq; show(image); stats.frameShown(...)
```

Why `seq`: with the cap, a raw frame N+1 is shown immediately while upscaled frame N is still on the GPU. Without the sequence check N would then replace N+1 (a visible one-frame step backwards). `seq > shownSeq` drops the late older frame; the stats do not count it. This is an addition to D-22 that D-22 itself does not mention; it is small and compiled.

`present` also needs a status tweak: when `upscale` returns `false` because `upscaler.isBusy`, the "can't upscale ..." status text would flicker; the compiled version shows the raw frame without touching `state.status` in that case:
`if upscaler.isBusy { show(image); shownSeq = seq; stats.frameShown(captureMicros: captureMicros); return }` placed right after the `started` check in the MetalFX branch.

**`reset` ordering note.** `reset` is called from `.ok` handling. The receivers are live before `ok`, so packets of the new session can be processed before the queued reset block runs, and packets of the old session can still arrive after it. This is why D-08's restart rule is required: after reset `lastShown` is 0, and an old-session packet with a large ID is accepted as "newer"; the new session's low IDs then arrive "more than 600 below" and trigger the restart path. The first frame or two of a session can be lost this way; that is acceptable (frames are dropped, never delayed).

**`AVSampleBufferDisplayLayer.sampleBufferRenderer` threading (item 1 question).** Apple's pages for `enqueue(_:)` and `AVQueuedSampleBufferRendering` give no thread-safety statement [CITED: developer.apple.com/documentation/avfoundation/avqueuedsamplebufferrendering/enqueue(_:)], and a forum thread reports an intermittent crash from `flush` on a background queue [CITED: developer.apple.com/forums/thread/727362]. Current code calls `flush` from main and `enqueue` from two threads. Not documented as safe: do not rely on it. The compiled design makes both calls from the video queue only. Under `-strict-concurrency=complete` the Xcode 27 SDK warns `main actor-isolated property 'sampleBufferRenderer' can not be referenced from a nonisolated context` (warning only, Swift 5 mode, and only at the single read in `init`; default builds show no warning).

### 2. FrameAssembler (D-06 to D-08), compiled and tested

Wrapping comparison, stated precisely. Let `ahead = packet.frameID &- lastShown` (UInt32 wrapping subtraction).
- `1 ..< 0x8000_0000`: newer than `lastShown`; normal path (this is also how the 2^32 wrap works, e.g. `lastShown = UInt32.max - 1`, `frameID = 1` gives `ahead = 3`).
- `ahead == 0` or `ahead >= 0x8000_0000`: not newer. Let `behind = lastShown &- frameID`. If `behind > restartGap` (600), the counter restarted: add `partials.count` to `incomplete`, clear partials, set `lastShown = frameID &- 1` so the packet takes the normal path with `skipped == 0`. Otherwise (`behind` 0 through 600) the packet is late and dropped. Exactly 600 behind is late; 601 behind restarts.

```swift
import Foundation

struct FrameAssembler {
    static let maxSlices = 4096
    static let maxPartials = 8
    static let restartGap: UInt32 = 600

    struct Completed {
        let jpeg: Data
        let captureMicros: UInt64
        let skipped: Int
        let incomplete: Int
    }
    private struct Partial {
        var slices: [Data?]
        var received = 0
        let captureMicros: UInt64
    }
    private var partials: [UInt32: Partial] = [:]
    private var lastShown: UInt32 = 0
    private var incomplete = 0

    mutating func add(_ packet: Wire.VideoPacket) -> Completed? {
        guard (1...Self.maxSlices).contains(packet.count), packet.index < packet.count else { return nil }

        let ahead = packet.frameID &- lastShown
        if ahead == 0 || ahead >= 0x8000_0000 {
            let behind = lastShown &- packet.frameID
            guard behind > Self.restartGap else { return nil }
            incomplete += partials.count
            partials.removeAll()
            lastShown = packet.frameID &- 1
        }

        // A slice of a frame that is older than every kept partial and not kept itself: it was evicted
        // (and counted) already, or it is a straggler. Do not re-create it.
        if partials[packet.frameID] == nil, partials.count >= Self.maxPartials,
           let oldest = partials.keys.map({ $0 &- lastShown }).min(), packet.frameID &- lastShown < oldest {
            return nil
        }

        var frame = partials[packet.frameID]
            ?? Partial(slices: Array(repeating: nil, count: packet.count), captureMicros: packet.captureMicros)
        guard frame.slices.count == packet.count, frame.slices[packet.index] == nil else { return nil }
        frame.slices[packet.index] = Data(packet.payload)
        frame.received += 1
        guard frame.received == frame.slices.count else {
            partials[packet.frameID] = frame
            evictOldest()
            return nil
        }

        partials.removeValue(forKey: packet.frameID)
        let skipped = Int(packet.frameID &- lastShown &- 1)
        let superseded = partials.keys.filter { $0 &- lastShown < packet.frameID &- lastShown }
        superseded.forEach { partials.removeValue(forKey: $0) }
        let lost = incomplete + superseded.count
        incomplete = 0
        lastShown = packet.frameID

        var jpeg = Data(capacity: frame.slices.reduce(0) { $0 + ($1?.count ?? 0) })
        frame.slices.forEach { jpeg.append($0!) }
        return Completed(jpeg: jpeg, captureMicros: frame.captureMicros, skipped: skipped, incomplete: lost)
    }

    private mutating func evictOldest() {
        while partials.count > Self.maxPartials {
            guard let oldest = partials.keys.min(by: { $0 &- lastShown < $1 &- lastShown }) else { return }
            partials.removeValue(forKey: oldest)
            incomplete += 1
        }
    }

    mutating func reset() {
        partials.removeAll()
        lastShown = 0
        incomplete = 0
    }
}
```

`incomplete` semantics (what the planner must test and Phase 4 will consume): it counts partial frames given up on since the last completed frame, from three sources: evicted by the cap, cleared by a restart, superseded when a newer frame completes. It is returned on `Completed.incomplete` and zeroed. Eviction picks the smallest `id &- lastShown` (wrapping order). A packet for a new frame ID that is older than all 8 kept partials, when 8 are kept, is dropped before insertion and not counted (its frame was evicted and counted already, or it is a straggler); otherwise the partial is inserted and eviction runs after, so the lowest ID is always the one given up on and never a newer frame. This closes a double-count found in review: without the early drop, a late slice of an evicted frame re-created and re-evicted it (the earlier compiled test asserted 24 for 20 started frames plus 12 late slices; the fixed version asserts 12). The count never feeds `skipped`, which keeps its meaning (frame IDs skipped). Partial memory bound: 8 partials, each at most 4096 slice slots (`Data?` is 16 bytes, 0.5 MB total) plus received payload (at most 8 x 4096 x 1400 B).

**Existing Phase 1 tests that change: none.** All ten original `FrameAssemblerTests` pass unchanged against the new assembler (`testInvalidIndexAndCountRejected` already expected `count 0` to give nil; the memberwise `Completed` initialiser is only used inside the assembler). D-09's "updated in the same commit" therefore means only adding the new cases. New cases, all passing (18 total in the file), appended inside `FrameAssemblerTests` using its existing `add(&a, id, index, count, bytes, micros:)` helper:

```swift
func testCountZeroAndOverLimitRejected() {
    var a = FrameAssembler()
    XCTAssertNil(add(&a, 1, 0, 0, [1]))
    XCTAssertNil(add(&a, 1, 0, 4097, [1]))
    XCTAssertNil(add(&a, 1, 0, 65535, [1]))
    XCTAssertNil(add(&a, 1, 4095, 4096, [1]))                  // 4096 is legal: accepted, still partial
    XCTAssertNil(add(&a, 1, 4095, 4096, [1]))                  // duplicate
}

func testCountMismatchRejectedWithoutTrapping() {
    var a = FrameAssembler()
    XCTAssertNil(add(&a, 1, 0, 2, [1]))
    XCTAssertNil(add(&a, 1, 5, 9, [9]))        // index 5 would trap against the stored 2 slices
    XCTAssertNil(add(&a, 1, 1, 3, [9]))        // different count, valid index
    XCTAssertEqual(add(&a, 1, 1, 2, [2])?.jpeg, Data([1, 2]))
}

func testAtMostEightPartialsAndEvictionOrder() {
    var a = FrameAssembler()
    for id in 1...20 { XCTAssertNil(add(&a, UInt32(id), 0, 2, [UInt8(id)])) }
    // Only the newest eight (13...20) can still complete.
    for id in 1...12 { XCTAssertNil(add(&a, UInt32(id), 1, 2, [0]), "frame \(id) should be evicted") }
    let done = add(&a, 13, 1, 2, [0])
    XCTAssertEqual(done?.jpeg, Data([13, 0]))
    XCTAssertEqual(done?.skipped, 12)
    // Only the 12 evictions count; the late slices of evicted frames were dropped, not re-counted.
    XCTAssertEqual(done?.incomplete, 12)
}

func testIncompleteCountsEvictedAndSuperseded() {
    var a = FrameAssembler()
    for id in 1...10 { _ = add(&a, UInt32(id), 0, 2, [1]) }   // 10 partials: 1 and 2 evicted
    let done = add(&a, 11, 0, 1, [1])                          // supersedes 3...10 (8 partials)
    XCTAssertEqual(done?.incomplete, 10)
    XCTAssertEqual(add(&a, 12, 0, 1, [1])?.incomplete, 0)      // counter was cleared on return
}

func testRestartAfterBackwardJumpOver600() {
    var a = FrameAssembler()
    XCTAssertNotNil(add(&a, 5000, 0, 1, [1]))
    XCTAssertNil(add(&a, 5000 - 600, 0, 1, [1]))               // exactly 600 behind: late, not a restart
    let done = add(&a, 5000 - 601, 0, 1, [1])                  // 601 behind: restart
    XCTAssertNotNil(done)
    XCTAssertEqual(done?.skipped, 0)
    XCTAssertNotNil(add(&a, 5000 - 600, 0, 1, [2]))            // numbering continues from the new base
}

func testRestartToLowIDsAndPartialsCleared() {
    var a = FrameAssembler()
    XCTAssertNotNil(add(&a, 10_000, 0, 1, [1]))
    XCTAssertNil(add(&a, 10_001, 0, 2, [1]))
    let done = add(&a, 1, 0, 1, [1])
    XCTAssertNotNil(done)
    XCTAssertEqual(done?.incomplete, 1)                        // the old numbering's partial
    XCTAssertNil(add(&a, 10_001, 1, 2, [2]))                   // the old partial is gone: this starts a new one
}

func testWrapAt2To32TakesNormalPath() {
    var a = FrameAssembler()
    XCTAssertNotNil(add(&a, 0x7FFF_FFFF, 0, 1, [1]))           // stepping stones: a fresh assembler
    XCTAssertNotNil(add(&a, UInt32.max - 1, 0, 1, [1]))        // starts at lastShown 0
    let across = add(&a, 1, 0, 1, [1])                         // max-1 -> 1 is +3 across the wrap
    XCTAssertEqual(across?.skipped, 2)
    XCTAssertNil(add(&a, UInt32.max, 0, 1, [1]))               // older than 1 across the wrap: late
}

func testRestartAcrossWrapBoundary() {
    var a = FrameAssembler()
    XCTAssertNotNil(add(&a, 3_000_000_000, 0, 1, [1]))
    XCTAssertNotNil(add(&a, 100, 0, 1, [1]))                   // far behind in the wrapping order: restart
}
```

Test-construction gotcha: a fresh assembler has `lastShown == 0`, so a first packet with ID `UInt32.max - 1` is "2 behind" and is dropped, not accepted. To test the 2^32 wrap, step there first (`0x7FFF_FFFF`, then `UInt32.max - 1`, then `1`). Same reason a stream whose first ID after `reset` is within 600 below 2^32 would be dropped, which is practically impossible.

### 3. StreamStats (D-05), compiled

```swift
private let lock = OSAllocatedUnfairLock()
...
private func locked<T>(_ body: () -> T) -> T {
    lock.withLockUnchecked { body() }
}
```
`withLock` would demand a `Sendable` closure and result; `withLockUnchecked` does not. All four existing `StreamStatsTests` pass unchanged. Also add (needed by Plan 03 for D-18): `private var shownTotal = 0`, incremented in `frameShown`, zeroed in `reset`, exposed as `var framesShownTotal: Int { locked { shownTotal } }` (the per-second `framesShown` is cleared by `snapshot`, so it cannot answer "was a frame shown since the warning"). Plan 01 owns this file entirely so Plan 03 does not edit it. Baseline note: ThreadSanitizer did not flag the stored `os_unfair_lock` in the existing 28 tests; D-05 stands on correctness grounds, not on a reproduced report.

### 4. ConnectionMachine (D-10 to D-21), compiled, 15 tests pass

Design choices and why:
- Every event that comes from a connection or timer carries `token:`; the reducer drops it when `token != self.token` (first statement of `handle`). That puts D-19 in the pure type where D-25 can test it, and the shell only needs to capture `machine.token` when it creates a callback.
- The machine increments `token` itself (new connection attempt, user connect/disconnect, loss, terminal). The shell reads `machine.token` after `handle`, and `openConnection(token:)` / `scheduleRetry(after:token:)` carry it explicitly.
- `now` is supplied by the caller and is when the thing happened (arrival time for `pong`, fire time for `tick`), not when the main actor got to it. This is the answer to "how is the pong time recorded so a stalled main thread cannot trigger a false watchdog": see section 6.
- D-12 lists a "fail with message" effect; it is redundant because the shell mirrors `machine.state` (`.failed(message)`) into `StreamClient.state` after every `handle`. The terminal teardown effects (`closeConnection`, `releaseReceivers`, `allowDisplaySleep`, `setWarning(nil)`) are emitted instead. Names are Claude's discretion per CONTEXT.

```swift
import Foundation

struct ConnectionMachine {
    enum State: Equatable {
        case idle
        case connecting
        case streaming
        case reconnecting(attempt: Int)
        case failed(String)
    }

    enum Event: Equatable {
        case userConnect
        case userDisconnect
        case localFailure(String)                       // receive ports or audio engine
        case tcpReady(token: Int)
        case tcpFailed(token: Int, message: String)
        case tcpClosed(token: Int)
        case ok(token: Int)
        case error(token: Int, message: String, fatal: Bool)
        case stopped(token: Int, reason: String)
        case pong(token: Int)
        case tick(token: Int, framesShown: Int)
        case retryFired(token: Int)
    }

    enum Effect: Equatable {
        case bindReceivers          // idempotent
        case releaseReceivers
        case openConnection(token: Int)
        case closeConnection(sayBye: Bool)
        case sendHello
        case sendPing
        case startTimer             // 1 s ticks while a connection is up
        case stopTimer
        case scheduleRetry(after: TimeInterval, token: Int)
        case cancelRetry
        case startAudio
        case stopAudio
        case preventDisplaySleep
        case allowDisplaySleep
        case resetPipeline          // on ok: new session, flush the display
        case refreshStats
        case setWarning(String?)
    }

    static let watchdog: TimeInterval = 3
    /// A host that drops our SYNs leaves NWConnection in `.preparing` indefinitely (no `.waiting`, no `.failed`).
    static let connectTimeout: TimeInterval = 10
    static let handshakeTimeout: TimeInterval = 25
    static let giveUpWindow: TimeInterval = 30
    static let stableStreaming: TimeInterval = 10
    static let warningLifetime: TimeInterval = 5
    static let retryDelays: [TimeInterval] = [0.5, 1, 2]
    static let steadyRetryDelay: TimeInterval = 3
    static let lostMessage = "Lost the connection to the server."

    private(set) var state = State.idle
    private(set) var token = 0
    private var linkUp = false                   // a connection exists (opened, not yet closed)
    private var tcpUp = false                    // it reached .ready
    private var connectDeadline: TimeInterval?
    private var handshakeDeadline: TimeInterval?
    private var lastPong: TimeInterval = 0
    private var streamingSince: TimeInterval?
    private var windowStart: TimeInterval?
    private var attempt = 0
    private var warning: (shownAt: TimeInterval, baseline: Int?)?

    mutating func handle(_ event: Event, now: TimeInterval) -> [Effect] {
        var out: [Effect] = []
        if let eventToken = event.token, eventToken != token { return out }

        switch event {
        case .userConnect:
            tearDown(&out, bye: true)
            token += 1
            state = .connecting
            windowStart = nil; attempt = 0; warning = nil
            linkUp = true
            connectDeadline = now + Self.connectTimeout
            out += [.setWarning(nil), .bindReceivers, .openConnection(token: token), .startTimer]
        case .userDisconnect:
            terminate(.idle, &out, bye: true)
        case .localFailure(let message):
            terminate(.failed(message), &out, bye: true)
        case .tcpReady:
            guard state == .connecting || isReconnecting, linkUp else { break }
            tcpUp = true
            connectDeadline = nil
            handshakeDeadline = now + Self.handshakeTimeout
            out += [.sendHello, .startAudio, .sendPing]
        case .tcpFailed(_, let message):
            connectionEnded(message, now, &out)
        case .tcpClosed:
            connectionEnded(Self.lostMessage, now, &out)
        case .ok:
            guard state == .connecting || isReconnecting else { break }
            state = .streaming
            handshakeDeadline = nil
            lastPong = now
            streamingSince = now
            warning = nil
            out += [.resetPipeline, .setWarning(nil), .preventDisplaySleep]
        case .error(_, let message, let fatal):
            if fatal { terminate(.failed(message), &out, bye: true) }
            else { warning = (now, nil); out.append(.setWarning(message)) }
        case .stopped(_, let reason):
            terminate(.failed("Streaming stopped: \(reason)"), &out, bye: false)
        case .pong:
            if state == .streaming { lastPong = max(lastPong, now) }
        case .tick(_, let framesShown):
            guard linkUp else { break }
            if tcpUp { out.append(.sendPing) }
            if let w = warning {
                if let baseline = w.baseline {
                    if framesShown > baseline || now - w.shownAt >= Self.warningLifetime {
                        warning = nil
                        out.append(.setWarning(nil))
                    }
                } else {
                    warning = (w.shownAt, framesShown)       // baseline = first tick after the error
                }
            }
            switch state {
            case .streaming:
                if now - lastPong >= Self.watchdog {
                    connectionEnded(Self.lostMessage, now, &out)
                    break
                }
                if windowStart != nil, let since = streamingSince, now - since >= Self.stableStreaming {
                    windowStart = nil; attempt = 0
                }
                out.append(.refreshStats)
            case .connecting, .reconnecting:
                if let deadline = connectDeadline, now >= deadline {
                    connectionEnded("Can't reach the server: the connection timed out.", now, &out)
                } else if let deadline = handshakeDeadline, now >= deadline {
                    connectionEnded("The server did not answer.", now, &out)
                }
            default: break
            }
        case .retryFired:
            guard isReconnecting, !linkUp else { break }
            if let start = windowStart, now - start >= Self.giveUpWindow {
                terminate(.failed(Self.lostMessage), &out, bye: false)
                break
            }
            token += 1
            linkUp = true
            connectDeadline = now + Self.connectTimeout
            out += [.openConnection(token: token), .startTimer]
        }
        return out
    }

    private var isReconnecting: Bool { if case .reconnecting = state { return true } else { return false } }

    private mutating func connectionEnded(_ message: String, _ now: TimeInterval, _ out: inout [Effect]) {
        switch state {
        case .streaming:
            tearDown(&out, bye: false); token += 1
            if windowStart == nil { windowStart = now; attempt = 0 }
            scheduleRetry(now, &out)
        case .reconnecting:
            tearDown(&out, bye: false); token += 1
            scheduleRetry(now, &out)
        case .connecting:
            terminate(.failed(message), &out, bye: false)
        case .idle, .failed: break
        }
    }

    private mutating func scheduleRetry(_ now: TimeInterval, _ out: inout [Effect]) {
        if let start = windowStart, now - start >= Self.giveUpWindow {
            terminate(.failed(Self.lostMessage), &out, bye: false); return
        }
        attempt += 1
        state = .reconnecting(attempt: attempt)
        let delay = attempt <= Self.retryDelays.count ? Self.retryDelays[attempt - 1] : Self.steadyRetryDelay
        out.append(.scheduleRetry(after: delay, token: token))
    }

    /// Closes the connection, timer and audio; keeps receivers, display and sleep prevention.
    private mutating func tearDown(_ out: inout [Effect], bye: Bool) {
        if linkUp { out.append(.closeConnection(sayBye: bye)) }
        out += [.stopTimer, .cancelRetry, .stopAudio]
        linkUp = false; tcpUp = false; connectDeadline = nil; handshakeDeadline = nil; streamingSince = nil
    }

    /// Ends the session for good.
    private mutating func terminate(_ end: State, _ out: inout [Effect], bye: Bool) {
        tearDown(&out, bye: bye)
        token += 1
        out += [.allowDisplaySleep, .releaseReceivers, .setWarning(nil)]
        state = end
        windowStart = nil; attempt = 0; warning = nil
    }
}

private extension ConnectionMachine.Event {
    var token: Int? {
        switch self {
        case .userConnect, .userDisconnect, .localFailure: return nil
        case .tcpReady(let t), .tcpFailed(let t, _), .tcpClosed(let t), .ok(let t), .error(let t, _, _),
             .stopped(let t, _), .pong(let t), .tick(let t, _), .retryFired(let t): return t
        }
    }
}
```

Behaviours the tests pin (all passing, 15 tests, no sleeps, no sockets; full test file is inlined further down):
- Happy path effects: `userConnect` ends with `[.setWarning(nil), .bindReceivers, .openConnection(token:), .startTimer]` (the timer starts at open, not at `tcpReady`, so the connect deadline is enforced); `tcpReady` gives `[.sendHello, .startAudio, .sendPing]`; `ok` gives `[.resetPipeline, .setWarning(nil), .preventDisplaySleep]`. `.sendPing` is only emitted once TCP is ready.
- Connect timeout: a tick at 9.9 s after `userConnect` leaves `connecting`; at 10 s it is `failed("Can't reach the server: the connection timed out.")`. A reconnect attempt that never connects schedules the next retry at 10 s (`reconnecting(attempt: 2)`).
- Watchdog `now - lastPong >= 3`: tick at `lastPong + 2.99` does nothing, at `+3` the machine goes to `reconnecting(attempt: 1)` with `closeConnection(sayBye: false)`, `stopAudio`, `scheduleRetry(after: 0.5, ...)` and with no `allowDisplaySleep` and no `releaseReceivers`. First deadline starts at `ok` (tick at ok+2.9 is fine, ok+3 fires).
- Handshake: `tcpReady` at 1, tick at 25.9 still `connecting`, tick at 26 gives `failed("The server did not answer.")`.
- Schedule: repeated immediate refusals produce delays `0.5, 1, 2, 3, 3, ...` and `failed("Lost the connection to the server.")` once 30 s have passed since the first loss (the test finishes between 30 and 34 s because the check runs when a retry fires or an attempt fails).
- Terminal paths: user disconnect gives `idle`; `stopped` gives `failed("Streaming stopped: another client connected")`; fatal error gives `failed(<message>)`; TCP failure before `ok` gives `failed(<message>)`; TCP close after `tcpReady` but before `ok` gives `failed`. None schedules a retry.
- Stale token: after a loss the old token's `tcpFailed`, `stopped`, `tick`, and a late `tcpClosed` after the new session is up all return `[]` and leave the state alone.
- Window restart: a loss, a reconnect that streams only 5 s, and another loss continue the schedule (`reconnecting(attempt: 2)`, same window). A reconnect that streams 10 s and then drops restarts it (`reconnecting(attempt: 1)`).
- User connect (and user disconnect) during `reconnecting` emits `cancelRetry`, and a `retryFired` carrying the old token is ignored.
- Non-fatal `error`: effect `[.setWarning(message)]`, state unchanged. It clears on the second tick after the error if `framesShown` rose (the first tick only records the baseline, so a frame shown before the error cannot clear it), or at the first tick at least 5 s after the error (test asserts the 5th one-second tick).
- A TCP failure while already `reconnecting` schedules the next retry (so a refused connection while the server is still down keeps retrying until the window ends).

Semantics worth stating to the planner:
- Failure before the first `ok` is terminal even when it follows a `userConnect` issued while a reconnect was pending, because `userConnect` resets the lineage to `connecting`.
- A reconnect attempt can overshoot the 30 s window by one handshake (up to 25 s) when TCP connects but the server's hook is slow: the window is checked when an attempt fails or a retry fires, not mid-attempt. This is deliberate; cutting off a healthy handshake would reintroduce the CLI-09 failure.
- `userConnect` and `userDisconnect` both call `tearDown` first, which emits `stopTimer/cancelRetry/stopAudio` even when idle; all effects are idempotent in the shell.

### 5. StreamClient mapping (shell), compiled

Shape (full compiled file in the scratch tree; every point below was exercised):

```swift
@MainActor final class StreamClient: ObservableObject {
    enum State: Equatable {
        case idle, connecting, streaming, reconnecting(Int), failed(String)
        var showsStream: Bool { switch self { case .streaming, .reconnecting: return true; default: return false } }
    }
    private var machine = ConnectionMachine()
    private var host = "", mode = ""                                   // D-21
    private let controlQueue = DispatchQueue(label: "control", qos: .userInitiated)
    private var timer: DispatchSourceTimer?
    private var retry: DispatchWorkItem?
    private var sessionInfo = (width: 1280, height: 720)               // from the last "ok"

    func connect(host: String, mode: String) {
        let host = host.trimmingCharacters(in: .whitespaces)
        guard !host.isEmpty else { feed(.userDisconnect); return }      // same as today: empty host leaves idle
        self.host = host; self.mode = mode
        stats.reset()
        feed(.userConnect)
    }
    func disconnect() { feed(.userDisconnect) }

    private nonisolated static func uptime() -> TimeInterval { ProcessInfo.processInfo.systemUptime }

    private func feed(_ event: ConnectionMachine.Event, at now: TimeInterval = StreamClient.uptime()) {
        let effects = machine.handle(event, now: now)
        var failure: String?
        for effect in effects { if let message = perform(effect) { failure = message; break } }
        state = Self.publicState(machine.state)
        if let failure { feed(.localFailure(failure)) }                // bind/audio errors abort the rest
    }
}
```

`static func uptime()` must be `nonisolated`: on a `@MainActor` class a plain static is main-actor-isolated and calling it from the `NWConnection`/timer closure is a hard compile error in Swift 5 mode ("call to main actor-isolated static method ... in a synchronous nonisolated context", seen and fixed).

How each effect maps:
- `bindReceivers`: `guard videoReceiver == nil`; create `UDPReceiver(port: Wire.videoPort, receiveBufferBytes: 1 << 20, label: "video", queue: video.queue) { if let p = Wire.parseVideo($0) { video.handle(p) } }` and the audio receiver as today (own queue). On throw: stop and nil the video receiver, return the "Couldn't open the receive ports ..." message so `feed` ends the session through `.localFailure`.
- `releaseReceivers`: stop and nil both.
- `openConnection(token)`: `bestRTT = .infinity`, `lineBuffer.removeAll()`, `NWConnection(host:port:using: .tcp)`, handler `{ [weak self] s in let at = Self.uptime(); DispatchQueue.main.async { MainActor.assumeIsolated { self?.controlStateChanged(s, token, at) } } }`, `start(queue: controlQueue)` (not `.main`).
- `closeConnection(sayBye)`: optional `send(["type": "bye"])`, `control?.cancel()`, `control = nil`, `lineBuffer.removeAll()`. The machine bumps the token before the shell cancels, so the `.cancelled` state update that follows is both ignored by the `default:` branch and token-stale.
- `sendHello`: build hello as today (including the `custom` mode keys), `send`, then `receive(machine.token)` (the receive loop starts after the connection is ready, as today).
- `sendPing`: `send(["type": "ping", "t": Date().timeIntervalSince1970])`.
- `startTimer/stopTimer`, `scheduleRetry/cancelRetry`: section 6.
- `startAudio`: `try audio.start()` at `tcpReady` (today it starts before TCP connects; engine start moves a few ms later, still before any media arrives); a throw returns "Couldn't start audio: ...". `stopAudio`: `audio.stop()`.
- `resetPipeline`: `video.reset(width: sessionInfo.width, height: sessionInfo.height)`; `handle("ok")` stores `modes` and `sessionInfo` before feeding `.ok`.
- `refreshStats`: the old `tick()` body (snapshot, audio delay, `--log-stats` print).
- `setWarning(message)`: `warning = message`. The "Reconnecting…" banner is not an effect: the view derives it from `state`.

Where the token is checked: in the reducer (all connection and timer events carry it). The shell additionally guards the receive loop with `self.machine.token == token, self.control === connection` before touching `lineBuffer`, so a late receive callback cannot append bytes to a newer connection's buffer.

Receive loop and arrival stamps: the receive completion runs on `controlQueue`; it captures `Self.uptime()` and `Date().timeIntervalSince1970` immediately, then `DispatchQueue.main.async { MainActor.assumeIsolated { ... } }`. `processLines(token, uptime, wall)` feeds each parsed message with the chunk's `uptime` as `now`, and the pong clock-offset maths uses the chunk's `wall` time (so a stalled main thread no longer inflates RTT either). EOF or error feeds `.tcpClosed(token)`.

`NWConnection.State` mapping: `.ready` gives `.tcpReady`; `.failed(e)` gives `.tcpFailed("Connection failed: ...")`; `.waiting(e)` gives `.tcpFailed("Can't reach the server: ...")` (the machine, not the shell, decides whether that ends the session or schedules a retry); everything else (`.setup`, `.preparing`, `.cancelled`) is ignored.

What `disconnect()` must and must not tear down:

| Situation | Close TCP | Timer | Retry | Audio | Receivers | Display sleep | Display image | `lineBuffer` |
|-----------|-----------|-------|-------|-------|-----------|---------------|---------------|--------------|
| User disconnect, failure, takeover, give-up (terminal) | yes (bye only for user/fatal/local) | stop | cancel | stop | release | allow | untouched (view is replaced; next `ok` flushes) | clear |
| Loss that leads to reconnect | yes, no bye | stop | (re)schedule | stop | **keep** | **keep** | **keep, no flush** | clear |
| New user connect while streaming/reconnecting | yes, with bye | stop | cancel | stop | keep (bind is idempotent) | keep | untouched | clear |

Last frame stays on screen because nothing flushes the renderer until `resetPipeline` on the next `ok`; `ContentView` keeps showing `streamView` for `.reconnecting`.

Cross-session housekeeping: `bestRTT` reset on each `openConnection` (so the clock offset re-syncs against the new connection). `stats.reset()` is called on user connect only, so dropped totals and the shown counter survive a reconnect.

### 6. Timer (D-20), compiled, ran end to end

```swift
case .startTimer:
    let token = machine.token
    let source = DispatchSource.makeTimerSource(queue: controlQueue)
    source.schedule(deadline: .now() + 1, repeating: 1, leeway: .milliseconds(20))
    source.setEventHandler { [weak self] in
        let at = Self.uptime()
        DispatchQueue.main.async { MainActor.assumeIsolated { self?.timerFired(token, at) } }
    }
    source.resume()
    timer = source
case .stopTimer:
    timer?.cancel()
    timer = nil
case .scheduleRetry(let delay, let token):
    retry?.cancel()
    let item = DispatchWorkItem { [weak self] in
        MainActor.assumeIsolated { self?.feed(.retryFired(token: token)) }
    }
    retry = item
    DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: item)
```
- No retain cycle: the event handler holds `self` weakly; `self` holds the timer; `cancel()` then `nil` releases it. The source is resumed immediately after creation (a source released while suspended crashes libdispatch, so never create-then-drop without resume).
- The timer starts at `openConnection` (so the 10 s connect deadline is enforced while TCP is still `.preparing`); `.sendPing` is only emitted after `tcpReady`. The first ping is not delayed to the first timer fire: `tcpReady` itself emits `.sendPing`, matching today's immediate `tick()`.
- The timer's stamped time and the receive callback's stamped time both come from `controlQueue`, a serial queue, and both hop to main with `DispatchQueue.main.async` from that one queue, so they reach the main actor in the order they happened. After a 5 s main-thread stall the main actor sees `pong(now: 104.5)` before `tick(now: 105)`; the machine uses `lastPong = max(lastPong, now)` and tests this exact case (`testPongTimeIsArrivalTimeNotProcessingTime`). Arrival time is therefore recorded when the bytes are received (on `controlQueue`), not when the main actor processes them. This only works because the connection is started on `controlQueue` instead of `.main`; if it stayed on `.main` the stamp would be taken after the stall.
- `ProcessInfo.systemUptime` is monotonic and does not advance during system sleep (like the dispatch timer clock). After a wake, the first tick sees at most the pre-sleep gap, so a sleep does not produce an instant false watchdog; the stale TCP connection then fails or times out on its own and the reconnect path runs. [ASSUMED: sleep/wake behaviour of `systemUptime`; not tested here]
- Swift 5 mode: builds with zero warnings. Under `-strict-concurrency=complete` on the 27.2 toolchain there are only Sendable warnings in the touched files (`capture of 'self' with non-Sendable type 'VideoPipeline' in a '@Sendable' closure`, `capture of 'inTex' ... CVMetalTexture`, `reference to captured var 'self'`), none are errors in Swift 5 mode. Not run on Xcode 16.4.

End-to-end run against a throwaway Python fake control server (scratch only; D-29 forbids this in committed tests), ThreadSanitizer on, no report:
- Server accepts, answers `hello` with `ok`, pongs, then closes after 3 s, goes away for 2.5 s, comes back: `connecting 0.25 s`, `streaming 0.32`, `reconnecting(1) 3.32` (EOF detected at once), `reconnecting(2) 3.85`, `reconnecting(3) 4.86` (two refused attempts), `streaming 6.88`, and when that second connection later closes, `reconnecting(4) 12.90` (the schedule continued because 10 s of stable streaming had not passed).
- Server that stays connected but never pongs: `streaming 0.14`, `reconnecting(1) 3.17`, i.e. 3.03 s after `ok`; it then reconnects.
- Connecting to a port with nothing listening: `failed("Can't reach the server: ... (Network.NWError error 61 - Connection refused)")` after 0.14 s.

### 7. Network.framework behaviour (item 7)

Measured with a standalone Swift program against loopback (scratch, not in the repo):

| Case | Observed |
|------|----------|
| Silent host (`192.0.2.1`, and `10.255.255.1`), 12 s each | `preparing` at 0.008 s, then nothing: no `waiting`, no `failed`, until our `cancel()` produced `cancelled`. **A blackholed host never fails by itself within 12 s** |
| Closed port (`127.0.0.1:59999`) | `preparing`, then `waiting(POSIXErrorCode(rawValue: 61): Connection refused)` at 0.009 s; it stays `waiting` for the 3 s watched and **never** became `.failed`; framework keeps retrying until cancelled |
| `cancel()` on a waiting connection | exactly one `cancelled` update, immediately |
| `cancel()` on a ready connection | exactly one `cancelled`; a second `cancel()` adds no update |
| Peer closes the socket after `ready` | the state handler does **not** fire (stays `ready`); only the pending `receive` completes, with `data = nil`, `isComplete = true`, `error = nil` |

Consequences for the plan: (0) because a silent host never reports failure, the machine bounds each attempt itself with `connectTimeout` (10 s); a powered-off server on another subnet looks exactly like this. A powered-off host on the same subnet may instead fail ARP and report `.waiting` (not measured). (1) `.waiting` must fail fast for the attempt, both on first connect (as today) and during reconnect, because a refused connection otherwise sits `waiting` forever and no retry would ever run; the machine turns it into the next scheduled retry when reconnecting. (2) The receive loop is the only signal for a peer close, so it must be running whenever the connection is ready, and `isComplete` with no error is the normal shape of "server closed". (3) `.cancelled` always arrives after our own `cancel()` and must be ignored. (4) A `.waiting` during streaming (network path change) is treated as loss and enters the reconnect path. [ASSUMED] The macOS 15 Local Network privacy prompt can leave the first connection in `.waiting` while the prompt shows; this is existing behaviour (today's code also fails on `.waiting`) and was not tested.

### 8. Upscaler in-flight cap (D-22), compiled

```swift
private let inFlight = OSAllocatedUnfairLock(initialState: 0)
static let maxInFlight = 2

var isBusy: Bool { inFlight.withLock { $0 >= Self.maxInFlight } }

func upscale(...) -> Bool {
    lock.lock()
    defer { lock.unlock() }
    if isBusy { return false }                    // first statement after taking the lock
    ... all existing guards and encoding ...
    CVBufferPropagateAttachments(input, output)
    inFlight.withLock { $0 += 1 }                 // immediately before the handler is added
    commands.addCompletedHandler { [inFlight] buffer in
        inFlight.withLock { $0 -= 1 }             // every status, errors included
        withExtendedLifetime((inTex, outTex)) {
            if buffer.status == .completed { completion(output) }
        }
    }
    commands.commit()
    return true
}
```
Counter location: a separate `OSAllocatedUnfairLock<Int>`, not the existing `NSLock`. `upscale` holds the `NSLock` for the whole encode, so the completed handler (Metal thread) would block behind it if it had to take the same lock. The check (top of `upscale`) and the increment (just before commit) are both inside the `NSLock`, so concurrent `upscale` calls cannot both pass the check; decrements only lower the count, so a stale read can only be conservative.

Early returns that must not leak a count: every `return false` in `upscale` is before the increment: `isBusy`, `method == .nearest, nearest == nil`, `configure` failure (`failedConfig` set), the big `guard let inputPool, outputPool, input, output, inTex, outTex, inMTL, outMTL, commands` (`bgraInput` conversion failure, no pool buffer, no texture, no command buffer), `.nearest` with no pipeline or no encoder, `.metalFX` with no scaler or scratch, and `makeBlitCommandEncoder` failure. With the increment placed after all of them and the handler added in the same breath, there is no path from "counted" to "not committed". The handler runs for `.completed` and `.error` alike (the decrement is unconditional); if a command buffer never completed (device lost) the cap would stay full and upscaling would stop being attempted, which degrades to showing raw frames, the intended fallback.

Exercised: with `upscale` set in `UserDefaults` and a view size, a 60-frame burst plus a mid-burst `reset` ran under ThreadSanitizer, ended with status `64×48 → 256×192`, and no report (scratch-only test; it uses a 0.5 s sleep so it must not be committed under D-29).

### 9. Views (D-23), exact conditions

Read this session (`Views.swift`, `CaptureStreamApp.swift`):
- `Views.swift:16` `if client.state == .streaming {` → `if client.state.showsStream {` (streamView for streaming and reconnecting, connectView otherwise).
- `Views.swift:55-62` bottom overlay `VStack`: add as the first child `if case .reconnecting = client.state { Banner(text: "Reconnecting…", color: .gray) }`, above the existing `if let warning = client.warning { Banner(text: warning, color: .red) }` and the controller banner. `Banner` is `private struct Banner` in the same file at line 131; no change needed.
- `Views.swift:86` `Button(client.state == .connecting ? "Connecting…" : "Connect", ...)` and `:88` `.disabled(host.isEmpty || client.state == .connecting)`: unchanged. The connect view is not shown while `.reconnecting`. `Views.swift:89` `if case .failed(let message) = client.state` unchanged (it shows the give-up text).
- `CaptureStreamApp.swift:29` `.disabled(client.state != .streaming)` → `.disabled(!client.state.showsStream)` (Disconnect stays enabled while reconnecting). `:15` `client.disconnect()` in the terminate observer and `:67` `client.connect(host:mode:)` in `applyLaunchArguments` are unchanged.
- The hover "Disconnect" button inside `streamView` (`Views.swift:50`) calls `client.disconnect()` and works for reconnecting with no change.
- `WebRTCBridge.swift:175-182` and `ControllerLink.swift` use their own `.failed`/`.connecting` enums, not `StreamClient.State`; no change.
Scratch build with these edits: `swift build` and `swift build -c release` clean.

### Anti-Patterns to Avoid
- **`dispatchPrecondition` in the VideoToolbox output handler:** it traps on real hardware decode (shown below). Put it at the top of `handle` and inside the reset block, nowhere in a VT or Metal callback.
- **Flushing the display layer from the main thread inside `reset`:** a Metal frame can enqueue between that flush and the queued generation bump.
- **Starting `NWConnection` on `.main`:** timestamps are then taken after a stall and the watchdog fires falsely.
- **`Task { @MainActor in }` to hop from a callback queue:** ordering between a pong and the next tick is not guaranteed.
- **Counting an in-flight buffer before the guards:** every early return would leak.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Lock for shared counters | stored `os_unfair_lock` | `OSAllocatedUnfairLock` | Swift can move a stored struct; the class form is heap-allocated |
| Reconnect timing | ad hoc `Timer` and flags in the view model | the pure `ConnectionMachine` with injected `now` | Every transition testable without a clock |
| Periodic work off the main run loop | `Timer` in a run-loop mode | `DispatchSourceTimer` on a private queue | Keeps firing during menu tracking and live resize |
| Race detection | manual review | `swift test --sanitize=thread` as a blocking CI step | Reproduced the race on the old code |
| Stale callback guard | per-callback `weak` and identity checks scattered around | one token compared in the reducer | One place, one test |

**Key insight:** the two races this phase fixes (reset against reassembly, stale callbacks against a new session) are both "work finishing later on another thread". The same two tools cover them: confine state to one queue and stamp deferred work with a generation or token that is checked where the work lands.

## Common Pitfalls

### Pitfall 1: The VideoToolbox handler does not run on the video queue
**What goes wrong:** `dispatchPrecondition(.onQueue(queue))` in the output handler (D-03) crashes the first test that really decodes. Observed: `EXC_BREAKPOINT` in `_dispatch_assert_queue_fail`, queue `vtdecoder-callback-queue-0x104099af0`, called from `vtDecompressionDuctEmitDecodedFrame`.
**Why it happens:** `VTDecompressionSessionDecodeFrame` without the async flag blocks the caller until the handler has run (measured: handler fired 1.29 ms after the call started, `DecodeFrame` returned at 1.43 ms) but the handler is delivered from VT's own thread.
**The documented guarantee** [CITED: `VTDecompressionSession.h` in the macOS SDK, read this session via `grep -n -B2 -A8 EnableAsynchronousDecompression`]: "If both flags are clear, the decompression shall complete and your output callback function will be called before VTDecompressionSessionDecodeFrame returns." and "If either flag is set, VTDecompressionSessionDecodeFrame may return before the output callback function is called." The header says nothing about which thread runs the callback.
**How to avoid:** do not assert a queue in the handler. Store the result in a locked box and process it on the video queue after `DecodeFrame` returns (compiled code above). If anyone ever sets the async or temporal flag, the box is empty on return and frames silently vanish; add a comment next to `flags: []` saying so, or switch to the hop variant at that point.
**Warning signs:** SIGTRAP in a test that decodes; ThreadSanitizer reports on `hardwareFailures`.

### Pitfall 2: A stale frame sneaks in between flush and generation bump
**What goes wrong:** flush on main, generation bump later on the queue, Metal frame lands in between.
**How to avoid:** bump then flush inside the same queued block; the Metal completion re-checks the generation on the queue.

### Pitfall 3: Fresh assembler cannot accept a high first ID
**What goes wrong:** with `lastShown == 0`, a first packet whose ID is within 600 below 2^32 is "late". Tests that start at `UInt32.max - 1` fail.
**How to avoid:** step up in halves in tests (`0x7FFF_FFFF`, then `UInt32.max - 1`, then `1`). In production a new session starts near 1 and never hits this.

### Pitfall 4: `@MainActor` class statics are main-actor-isolated
**What goes wrong:** `Self.uptime()` called from an `NWConnection` or timer closure is a compile error (Swift 5 mode).
**How to avoid:** declare helpers used off the main actor `nonisolated static`.

### Pitfall 5: Forgetting that closed-by-peer never shows in the state handler
**What goes wrong:** relying on `.failed` to detect the server closing; the state stays `ready`.
**How to avoid:** keep the receive loop; treat `isComplete` as close. Verified experimentally.

### Pitfall 6: Added hops and the "no queue on the video path" rule
**What goes wrong:** with upscaling on, the Metal completion now waits behind whatever is already on the video queue (a burst drained by the read source is one event-handler run). The decode path adds no hop (box variant), so with upscaling off the pipeline's timing is unchanged apart from the cheap lock.
**How to avoid / verify:** the hop reuses the existing queue, but it is the one place the phase could add measurable delay against the project's top constraint. The plan should include a manual `--connect ... --log-stats` check on this Mac against `--demo` with upscaling on, comparing the median video delay before and after (expect no visible change at 720p60). If it regresses, the fallback is a lock-guarded "check generation and enqueue" in the Metal completion, with the lock also taken around the generation bump and flush in `reset`. [ASSUMED: the added delay is small; not measured here.]

### Pitfall 7: Receiver teardown and rebind
**What goes wrong:** `UDPReceiver.stop()` cancels the source and the fd is closed later in the cancel handler. A quick terminal teardown followed by a new user connect binds the same ports while the old fd may still be open; `SO_REUSEADDR` lets the bind succeed but two sockets then share the port.
**How to avoid:** this is existing behaviour and out of scope; the reconnect path no longer rebinds at all (D-17), which is the part that mattered. Do not add synchronous waits on the video queue.

### Pitfall 8: Forward jump after `reset`
**What goes wrong:** after `reset`, `lastShown == 0`; if the server's frame counter is already high (a counter that continues across sessions), the first frame reports a huge `skipped`, inflating `droppedTotal`. This is pre-existing and not part of CLI-02/03; the restart rule does not cover forward jumps. See Open Questions.

## Code Examples

### Stress test (D-27), compiled; passes under `swift test --sanitize=thread` with no report

```swift
import XCTest
import os
@testable import CaptureStream

final class VideoPipelineTests: XCTestCase {
    func testAssemblerPathAndResetFromManyThreads() {
        let completed = OSAllocatedUnfairLock(initialState: 0)
        let pipeline = VideoPipeline(stats: StreamStats()) { _ in completed.withLock { $0 += 1 } }
        let payload = [UInt8](repeating: 7, count: 8)
        DispatchQueue.concurrentPerform(iterations: 20_000) { i in
            if i % 50 == 0 {
                pipeline.reset(width: 0, height: 0)            // hops to the video queue itself
            } else {
                pipeline.queue.async {                          // what UDPReceiver does
                    payload.withUnsafeBytes { raw in
                        pipeline.handle(Wire.VideoPacket(frameID: UInt32(i / 2 + 1), index: i % 2, count: 2,
                                                         captureMicros: 1, payload: raw))
                    }
                }
            }
        }
        pipeline.queue.sync {}      // drain (test thread blocking on the queue is fine)
        XCTAssertGreaterThan(completed.withLock { $0 }, 0)
    }
}
```
Design notes: the seam is one optional init parameter, `frameHook`, called instead of `decodeAndShow` (smallest change; production passes nothing). `reset(width: 0, height: 0)` also keeps `makeSession` from ever running. The test calls `handle` through `pipeline.queue.async` because `handle` now asserts the queue; calling it from a concurrent thread directly would trap, which is the intended confinement check. `VideoPipeline.init` still builds an `AVSampleBufferDisplayLayer` and a failable `Upscaler()` (Metal device). It ran fine here; on a GPU-less `macos-15` runner `Upscaler()` returns nil (it is `init?`), so the test should not need a GPU, but this was not run on the runner [ASSUMED]. If the runner objects, the cheapest guard is to skip creating the `Upscaler` when `frameHook != nil`.

Real decode test (also passes, TSan clean): builds a 64x48 JPEG with ImageIO, calls `pipeline.reset(width: 64, height: 48)`, hands the bytes to `handle` on `pipeline.queue`, drains with `pipeline.queue.sync {}`, asserts `stats.snapshot().fps > 0`. It is what caught Pitfall 1, and it passes for the box variant too. Commit it only with a guard: `makeSession` failing means no frame at all (there is no ImageIO fallback on that path, see A3), and the CI runner is a VM whose decoder availability is unknown. Recommended guard: at the top of the test create a `VTDecompressionSession` for the same JPEG format description and `throw XCTSkip` if creation fails. No sleeps, sockets or timers (D-29).

Before/after evidence for item 2 (ThreadSanitizer, same stress shape against the unchanged `VideoPipeline`, scratch only, with `pipeline.handle` on a private serial queue and `reset(width: 0, height: 0)` from `DispatchQueue.global()`):
```
WARNING: ThreadSanitizer: Swift access race (pid=79194)
    #0 VideoPipeline.reset(width:height:) VideoPipeline.swift
  Previous modifying access of Swift variable at 0x00010df0dfa0 by thread T2:
    #0 FrameAssembler.add(_:) FrameAssembler.swift:31
    #1 VideoPipeline.handle(_:) VideoPipeline.swift:84
SUMMARY: ThreadSanitizer: Swift access race VideoPipeline.swift in VideoPipeline.reset(width:height:)
```
and a second report between `FrameAssembler.reset()` (called from `reset`, `VideoPipeline.swift:70`) and `FrameAssembler.add`. After the change the same shape (through the queue-confined API) is silent: final tree, `swift test --sanitize=thread > log 2>&1` exited 0 and `grep -c ThreadSanitizer log` printed 0 over 54 tests (earlier full-suite runs were also captured whole: 0, 0, 0). The unchanged code's own 28 tests pass under `--sanitize=thread` with no report (no test exercised the pipeline). Caveat: the "before" run used an equivalent test written against the old API (`handle` on a private serial queue, `reset` from the global queue); the committed test cannot be run against the old code because the `frameHook` and `queue` do not exist there.

### CI change (D-28)
`.github/workflows/ci.yml` as read this session:
```yaml
      # Phase 3 (CLI-01) removes continue-on-error and makes this step blocking.
      - name: Test with ThreadSanitizer
        run: swift test --sanitize=thread
        continue-on-error: true
```
becomes
```yaml
      - name: Test with ThreadSanitizer
        run: swift test --sanitize=thread
```
(delete the comment line and `continue-on-error: true`). Do this as the last task of Plan 01, after the TSan run is green locally. It could not be validated on Xcode 16.4 here.

## State of the Art

| Old Approach | Current Approach | Impact |
|--------------|------------------|--------|
| `var lock = os_unfair_lock()` stored | `OSAllocatedUnfairLock` | Defined behaviour, TSan-friendly |
| `Timer.scheduledTimer` on main run loop | `DispatchSourceTimer` on a private queue | Survives menu tracking and live resize |
| Fail on `.waiting` and stop | Fail the attempt, let the machine retry | A refused connection stays `.waiting` forever otherwise |

**Deprecated/outdated:** the claim in CONTEXT D-03 and `CLAUDE.md` line 26 that the VT output handler runs on the calling queue. The threading table in `.planning/codebase/ARCHITECTURE.md` was seen only through the copy embedded in `.claude/CLAUDE.md` (it says the handler "normally runs on the calling `"video"` queue" and to "treat it as possibly another thread if flags are ever changed"); open that file and correct it.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | `OSAllocatedUnfairLock.withLockUnchecked` (Void state) exists in the Xcode 16.4 SDK | Standard Stack, StreamStats | CI build fails on `macos-15`; fallback `withLock` with `@Sendable`-free closure via `nonisolated(unsafe)` or a class-based lock |
| A2 | The stress test works on a GPU-less runner (`Upscaler()` returns nil, display layer constructs) | Stress test | Test fails on CI only; fallback is skipping the `Upscaler` when `frameHook != nil` |
| A3 | On a runner where `VTDecompressionSessionCreate` fails, the current code shows no frame at all (`if session == nil, !makeSession() { return }` has no ImageIO fallback; the fallback only runs after a decode callback reports failure) | Real decode test | The committed real-decode test would fail on CI. Guard it: probe whether a decompression session can be created for the test JPEG and `XCTSkip` if not, or keep it scratch-only |
| A4 | The single Metal-completion hop adds negligible delay | Pitfall 6 | Visible delay regression with upscaling; use the lock-guarded alternative |
| A10 | A main-run-loop `Timer` stalls during menu tracking and live resize (D-20's premise, from PITFALLS.md) | Roadmap criterion 3 | None for the design (nothing time-critical stays on the main run loop); only the stated reason would be wrong. Not tested here |
| A11 | The first user-visible effect of a 10 s `connectTimeout` is acceptable for a first connect to a slow WAN host | Summary deviation 3 | A slow-but-working host could be cut off; raise the constant (it is one `static let`) |
| A12 | The `AudioPlayer` ring (bounded, `priming` flag, `clear()` on `start()`) tolerates receiving packets on the audio queue while the engine is stopped during a reconnect | Shell section | Seen in `AudioPlayer.swift:30-69` read this session (`start()` clears then starts the engine, `stop()` stops it and clears); the ring is bounded by its capacity. Not run with the engine stopped |
| A5 | `systemUptime` and the dispatch timer pause during system sleep, so no instant false watchdog after wake | Timer | A false reconnect after wake; harmless, it just reconnects |
| A6 | `NWConnection.cancel()` flushes a queued `bye` before closing | Shell | Server only sees EOF instead of `bye`; same as today's behaviour |
| A7 | The macOS Local Network permission prompt can leave the first connect in `.waiting` | Network.framework | Existing behaviour; unchanged |
| A8 | Worst-case reassembly payload bound of about 46 MB uses the 1400 B datagram cap from project docs | Requirements table | Only changes the quoted number |
| A9 | The Phase 2 server resets frame IDs per session (counter starts near 1 on a new `hello`) | Pitfall 8 | A large `skipped` on the first frame of a session; cosmetic in stats |

## Open Questions (RESOLVED)

1. **D-03 says the VT output handler runs on the video queue and gets a `dispatchPrecondition`; on macOS 27.2 it does not.**
   - RESOLVED: Do not put the precondition in the handler. Use the box variant (decode is synchronous per the SDK header; result read on the video queue). Needs user confirmation as a deviation from D-03; update `CLAUDE.md` line 26 and check `.planning/codebase/ARCHITECTURE.md`.
2. **D-02 says the flush "stays where it is called"; D-04 says the generation is "held on the queue".**
   - RESOLVED: The flush moves into the queued reset block, after the generation bump, and the Metal completion hops to the queue to check the generation. Same intent, closes a real window.
3. **Is it safe to call `enqueue` from the video queue and Metal's thread?**
   - RESOLVED: Not documented as safe, so it is not done; both `enqueue` and `flush` run on the video queue only.
4. **Frames shown out of order with the cap (older upscaled frame after a newer raw one).**
   - RESOLVED: sequence number per `present`; a completion drops itself when `seq <= shownSeq`.
5. **How does `.waiting` behave during a reconnect (server not up yet)?**
   - RESOLVED: refused gives `.waiting(ECONNREFUSED)` and stays there; fail the attempt immediately and let the machine schedule the next retry. Verified.
6. **Where is the pong time recorded?**
   - RESOLVED: on `controlQueue` at receive time; the connection starts on `controlQueue`, not `.main`.
7. **How should the "banner clears when the next frame is shown" (D-18) be observed without a per-frame hop to main?**
   - RESOLVED: `StreamStats.framesShownTotal` read at each tick and passed in `.tick(framesShown:)`; baseline recorded on the first tick after the error. Granularity is one tick (about 1 s).
8. **Frame-ID forward jump after `reset` (Pitfall 8) inflating `skipped`.**
   - RESOLVED: out of scope for this phase (pre-existing, cosmetic); leave as is. If it shows in manual testing, treat the first packet after `reset` as the base (`lastShown = id &- 1`) in a later change.
9. **Should a non-fatal `error` before the first `ok` fail the attempt?**
   - RESOLVED: no change from today; it only sets the warning, and the 25 s handshake deadline ends a hello the server never answers.
10. **Does a reconnect attempt have to finish within the 30 s window?**
    - RESOLVED: no; the window is checked when an attempt fails or a retry fires, so a slow `pre_start` hook is never cut off (CLI-09).
11. **A silent host never fails (D-14's "fails fast" is false for it).**
    - RESOLVED: `ConnectionMachine.connectTimeout = 10` s per attempt, timer started at `openConnection`, `.sendPing` only after `tcpReady`. Needs user confirmation (new constant, not in CONTEXT). Tested (`testConnectTimeoutWhenSynsAreDropped`, `testConnectTimeoutDuringReconnectSchedulesNextRetry`) and run end to end against 192.0.2.1.
12. **A `userDisconnect` while `.failed` clears the failure message (today `disconnect()` keeps it).**
    - RESOLVED: acceptable; no UI path calls disconnect in `.failed` except an empty-host connect, which the disabled button prevents.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| Swift toolchain | build and tests | yes (here) | Swift 6.4.2, Xcode 27.2 | CI uses Xcode 16.4 / Swift 6.1, not runnable here |
| ThreadSanitizer (`--sanitize=thread`) | CLI-01 tests | yes | works on this host | — |
| Metal GPU | upscaler scratch test | yes | — | CI runner may lack it; committed tests do not need it |
| Hardware JPEG decoder | real-decode test | yes | — | CI may fall back to ImageIO |
| Python 3 | scratch fake server only | yes | — | not used by committed tests |
| `server/` / demo server | manual check | not touched | — | the manual check in CONTEXT needs `--demo`, outside this research |

**Missing dependencies with no fallback:** none.

## Validation Architecture

### Test Framework
| Property | Value |
|----------|-------|
| Framework | XCTest (SwiftPM `testTarget`, `@testable import CaptureStream`) |
| Config file | `client/Package.swift` (tools 5.10, macOS 14, resources `Fixtures`) |
| Quick run command | `cd client && swift test --filter ConnectionMachineTests` (about 0.01 s once built) |
| Full suite command | `cd client && swift test && swift test --sanitize=thread` |

### Phase Requirements to Test Map
| Req ID | Behavior | Test Type | Automated Command | File Exists? |
|--------|----------|-----------|-------------------|-------------|
| CLI-01 | Pipeline state confined; no TSan report | stress + real decode under TSan | `swift test --sanitize=thread --filter VideoPipelineTests` | Wave 0 (new file) |
| CLI-02 | At most 8 partials, count bounds, mismatch | unit | `swift test --filter FrameAssemblerTests` | exists, +8 cases |
| CLI-03 | Restart and wrap | unit | `swift test --filter FrameAssemblerTests` | exists, +8 cases |
| CLI-04 | Watchdog at 3 s | unit (machine) | `swift test --filter ConnectionMachineTests/testWatchdog` | Wave 0 |
| CLI-05 | Retry schedule, give-up, receivers kept | unit (machine) | `swift test --filter ConnectionMachineTests/testRetrySchedule` | Wave 0 |
| CLI-06 | No reconnect after disconnect/stopped/fatal/early failure | unit (machine) | `swift test --filter ConnectionMachineTests/testNoReconnect` | Wave 0 |
| CLI-07 | Stale token ignored | unit (machine) | `swift test --filter ConnectionMachineTests/testStaleToken` | Wave 0 |
| CLI-08 | Cap of 2, decrement on every status | not unit-testable without a GPU; manual and the scratch Metal burst | manual (see below) | — |
| CLI-09 | 25 s handshake | unit (machine) | `swift test --filter ConnectionMachineTests/testHandshake` | Wave 0 |

### Sampling Rate
- **Per task commit:** `swift test` for the touched file's tests.
- **Per wave merge:** `swift test && swift test --sanitize=thread`.
- **Phase gate:** both green, `swift build -c release` green, then manual checks.

### Wave 0 Gaps
- [ ] `client/Tests/CaptureStreamTests/ConnectionMachineTests.swift` (CLI-04 to CLI-07, CLI-09)
- [ ] `client/Tests/CaptureStreamTests/VideoPipelineTests.swift` (CLI-01)
- [ ] New cases in `FrameAssemblerTests.swift` (CLI-02, CLI-03) and `StreamStatsTests.swift` (add one for `framesShownTotal`)
- None needed for framework install.

Manual checks (owner or this Mac with `--demo`; outside what this research could run): kill the demo server while streaming, expect "Reconnecting…" within about 3 s and the picture back after restart; connect `tools/probe.py` from another client, expect "Streaming stopped: another client connected" and no reconnect; with MetalFX on, watch `--log-stats` for upscale status and delay; open a menu or drag-resize the window during streaming and confirm the session is not dropped.

Committed-test hygiene (D-29): the committed `VideoPipelineTests` must not include the scratch Metal-burst test (it sleeps), and none of the machine tests sleep or open sockets (verified: they pass in 0.002 s).

## Security Domain

### Applicable ASVS Categories

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2 Authentication | no | none (LAN tool; sender filtering is SEC-02, v2) |
| V3 Session Management | partly | one session lineage per attempt token; stale callbacks ignored |
| V4 Access Control | no | — |
| V5 Input Validation | yes | `FrameAssembler` bounds: `count` 1...4096, `index < count`, count equality per frame, 8 partials; machine ignores unknown message types (`default: break`) |
| V6 Cryptography | no | — |

### Known Threat Patterns for this stack

| Pattern | STRIDE | Standard Mitigation |
|---------|--------|---------------------|
| Memory exhaustion by a flood of partial frames or a huge `count` | Denial of service | the new bounds (CLI-02) |
| Trap on a hostile `count`/`index` mismatch (the WR-01 crash) | Denial of service | count equality guard, no out-of-range subscripts |
| A late callback from an old connection ending a new session | Tampering / DoS | token check in the reducer |
| Reconnect storm against a server that keeps dropping us | DoS | backoff 0.5/1/2/3 s with a 30 s window that restarts only after 10 s of stable streaming |

## Plan Split (item 10)

| Plan | Files | Depends on | Content |
|------|-------|------------|---------|
| 03-01 | `UDPReceiver.swift`, `VideoPipeline.swift`, `FrameAssembler.swift`, `StreamStats.swift`, `Upscaler.swift`, `FrameAssemblerTests.swift`, `StreamStatsTests.swift`, new `VideoPipelineTests.swift`, `.github/workflows/ci.yml` | none | CLI-01, CLI-02, CLI-03, CLI-08, D-01 to D-09, D-22, D-26 to D-28. Order inside: assembler and its tests, stats, upscaler, pipeline with the seam and stress test, `UDPReceiver` queue, CI step last. Does not change `StreamClient`: the `queue:` parameter defaults to nil and `reset` now being asynchronous keeps the old call site compiling |
| 03-02 | new `ConnectionMachine.swift`, new `ConnectionMachineTests.swift` | none | CLI-04 to CLI-07, CLI-09 logic, D-10 to D-16 (plus the 10 s connect timeout), D-18, D-19, D-21, D-25 |
| 03-03 | `StreamClient.swift`, `Views.swift`, `CaptureStreamApp.swift` (and the CLAUDE.md and codebase-doc corrections if in scope) | 03-01 and 03-02 | D-17, D-19 to D-21 shell, D-23, wiring `video.queue`, `framesShownTotal`, manual verification checklist |

Plans 01 and 02 have no file overlap and can run in parallel (wave 1); plan 03 is wave 2. `StreamStats.swift` is edited only in plan 01 (lock and `framesShownTotal`) so plan 03 does not touch it.

## Appendix: compiled `ConnectionMachineTests.swift` (15 tests, 0.002 s, no sleeps or sockets)

```swift
import XCTest
@testable import CaptureStream

final class ConnectionMachineTests: XCTestCase {
    typealias M = ConnectionMachine

    /// Connects and streams from t = 100; returns the machine.
    private func streaming(at t: TimeInterval = 100) -> M {
        var m = M()
        _ = m.handle(.userConnect, now: t - 2)
        _ = m.handle(.tcpReady(token: m.token), now: t - 1)
        _ = m.handle(.ok(token: m.token), now: t)
        XCTAssertEqual(m.state, .streaming)
        return m
    }

    /// Drives a lost connection at `t`; the machine is then reconnecting with a retry scheduled.
    private func lose(_ m: inout M, at t: TimeInterval) {
        _ = m.handle(.tcpClosed(token: m.token), now: t)
    }

    func testHappyPath() {
        var m = M()
        var fx = m.handle(.userConnect, now: 0)
        XCTAssertEqual(m.state, .connecting)
        XCTAssertEqual(Array(fx.suffix(4)), [.setWarning(nil), .bindReceivers, .openConnection(token: m.token), .startTimer])
        fx = m.handle(.tcpReady(token: m.token), now: 0.1)
        XCTAssertEqual(fx, [.sendHello, .startAudio, .sendPing])
        fx = m.handle(.ok(token: m.token), now: 0.2)
        XCTAssertEqual(m.state, .streaming)
        XCTAssertEqual(fx, [.resetPipeline, .setWarning(nil), .preventDisplaySleep])
        XCTAssertEqual(m.handle(.userDisconnect, now: 5).contains(.closeConnection(sayBye: true)), true)
        XCTAssertEqual(m.state, .idle)
    }

    func testWatchdogFiresAtThreeSecondsNotBefore() {
        var m = streaming(at: 100)
        _ = m.handle(.pong(token: m.token), now: 101)
        XCTAssertFalse(m.handle(.tick(token: m.token, framesShown: 0), now: 103.99).contains(.stopAudio))
        XCTAssertEqual(m.state, .streaming)
        let fx = m.handle(.tick(token: m.token, framesShown: 0), now: 104)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))
        XCTAssertTrue(fx.contains(.closeConnection(sayBye: false)))
        XCTAssertTrue(fx.contains(.stopAudio))
        XCTAssertFalse(fx.contains(.allowDisplaySleep))
        XCTAssertFalse(fx.contains(.releaseReceivers))
        XCTAssertTrue(fx.contains(.scheduleRetry(after: 0.5, token: m.token)))
    }

    func testFirstPongDeadlineStartsAtOk() {
        var m = streaming(at: 100)
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 102.9)
        XCTAssertEqual(m.state, .streaming)
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 103)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))
    }

    func testPongTimeIsArrivalTimeNotProcessingTime() {
        // The main thread stalled. Events reach the machine in the order they happened, each with
        // its own time: the pong stamped 104.5 is processed before the tick stamped 105.
        var m = streaming(at: 100)
        _ = m.handle(.pong(token: m.token), now: 104.5)
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 105)
        XCTAssertEqual(m.state, .streaming)
    }

    func testHandshakeTimeoutAt25Seconds() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        _ = m.handle(.tcpReady(token: m.token), now: 1)
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 25.9)
        XCTAssertEqual(m.state, .connecting)
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 26)
        XCTAssertEqual(m.state, .failed("The server did not answer."))
    }

    func testRetryScheduleAndGiveUpAfter30Seconds() {
        var m = streaming()
        var t = 200.0
        lose(&m, at: t)
        var delays: [TimeInterval] = []
        var fx: [M.Effect] = [.scheduleRetry(after: 0.5, token: m.token)]
        while case .reconnecting = m.state {
            guard case .scheduleRetry(let after, let tok)? = fx.last(where: {
                if case .scheduleRetry = $0 { return true } else { return false } }) else { XCTFail(); return }
            delays.append(after)
            t += after
            fx = m.handle(.retryFired(token: tok), now: t)
            if case .failed = m.state { break }
            XCTAssertEqual(fx, [.openConnection(token: m.token), .startTimer])
            fx = m.handle(.tcpFailed(token: m.token, message: "refused"), now: t)   // refused at once
        }
        XCTAssertEqual(Array(delays.prefix(5)), [0.5, 1, 2, 3, 3])
        XCTAssertEqual(m.state, .failed("Lost the connection to the server."))
        XCTAssertGreaterThanOrEqual(t - 200, 30)
        XCTAssertLessThan(t - 200, 34)
        XCTAssertTrue(fx.contains(.releaseReceivers))
        XCTAssertTrue(fx.contains(.allowDisplaySleep))
    }

    func testNoReconnectAfterUserDisconnectStoppedFatalOrEarlyFailure() {
        var m = streaming()
        _ = m.handle(.userDisconnect, now: 110)
        XCTAssertEqual(m.state, .idle)

        m = streaming()
        _ = m.handle(.stopped(token: m.token, reason: "another client connected"), now: 110)
        XCTAssertEqual(m.state, .failed("Streaming stopped: another client connected"))

        m = streaming()
        _ = m.handle(.error(token: m.token, message: "ffmpeg exited", fatal: true), now: 110)
        XCTAssertEqual(m.state, .failed("ffmpeg exited"))

        m = M()
        _ = m.handle(.userConnect, now: 0)
        _ = m.handle(.tcpFailed(token: m.token, message: "Can't reach the server"), now: 1)
        XCTAssertEqual(m.state, .failed("Can't reach the server"))

        m = M()
        _ = m.handle(.userConnect, now: 0)
        _ = m.handle(.tcpReady(token: m.token), now: 1)
        _ = m.handle(.tcpClosed(token: m.token), now: 2)     // closed before the first ok
        XCTAssertEqual(m.state, .failed(M.lostMessage))
    }

    func testStaleTokenIsIgnored() {
        var m = streaming()
        let old = m.token
        lose(&m, at: 150)                                     // token moves on
        let before = m.state
        XCTAssertEqual(m.handle(.tcpFailed(token: old, message: "late"), now: 151), [])
        XCTAssertEqual(m.handle(.stopped(token: old, reason: "late"), now: 151), [])
        XCTAssertEqual(m.handle(.tick(token: old, framesShown: 0), now: 152), [])
        XCTAssertEqual(m.state, before)
        // A late failure from the old connection cannot end the new session either.
        _ = m.handle(.retryFired(token: m.token), now: 151)
        _ = m.handle(.tcpReady(token: m.token), now: 151.1)
        _ = m.handle(.ok(token: m.token), now: 151.2)
        XCTAssertEqual(m.handle(.tcpClosed(token: old), now: 152), [])
        XCTAssertEqual(m.state, .streaming)
    }

    func testWindowRestartsOnlyAfterTenSecondsOfStreaming() {
        var m = streaming()
        var t = 200.0
        lose(&m, at: t)                                       // window starts at 200, attempt 1
        func reconnect(after delay: TimeInterval) {
            t += delay
            _ = m.handle(.retryFired(token: m.token), now: t)
            _ = m.handle(.tcpReady(token: m.token), now: t)
            _ = m.handle(.ok(token: m.token), now: t)
            XCTAssertEqual(m.state, .streaming)
        }
        reconnect(after: 0.5)
        t += 5                                                // streamed 5 s: not stable yet
        _ = m.handle(.pong(token: m.token), now: t)
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: t)
        lose(&m, at: t)
        XCTAssertEqual(m.state, .reconnecting(attempt: 2))   // schedule continues, window kept
        reconnect(after: 1)
        for _ in 0..<10 {                                     // stream 10 s with pongs
            t += 1
            _ = m.handle(.pong(token: m.token), now: t)
            _ = m.handle(.tick(token: m.token, framesShown: 0), now: t)
        }
        lose(&m, at: t)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))   // fresh window, first delay again
    }

    func testUserConnectDuringReconnectCancelsRetry() {
        var m = streaming()
        lose(&m, at: 200)
        let pending = m.token
        let fx = m.handle(.userConnect, now: 201)
        XCTAssertTrue(fx.contains(.cancelRetry))
        XCTAssertEqual(m.state, .connecting)
        XCTAssertEqual(m.handle(.retryFired(token: pending), now: 201.5), [])
        XCTAssertEqual(m.state, .connecting)
    }

    func testUserDisconnectDuringReconnectCancelsRetry() {
        var m = streaming()
        lose(&m, at: 200)
        let pending = m.token
        XCTAssertTrue(m.handle(.userDisconnect, now: 201).contains(.cancelRetry))
        XCTAssertEqual(m.handle(.retryFired(token: pending), now: 201.5), [])
        XCTAssertEqual(m.state, .idle)
    }

    func testNonFatalErrorBannerClearsOnNextFrameOrAfterFiveSeconds() {
        var m = streaming()
        XCTAssertEqual(m.handle(.error(token: m.token, message: "capture restarted", fatal: false), now: 101),
                       [.setWarning("capture restarted")])
        XCTAssertEqual(m.state, .streaming)
        _ = m.handle(.pong(token: m.token), now: 101.9)
        XCTAssertFalse(m.handle(.tick(token: m.token, framesShown: 50), now: 102).contains(.setWarning(nil)))
        _ = m.handle(.pong(token: m.token), now: 102.9)
        XCTAssertTrue(m.handle(.tick(token: m.token, framesShown: 51), now: 103).contains(.setWarning(nil)))
        // No frames: clears after 5 s.
        _ = m.handle(.error(token: m.token, message: "frozen", fatal: false), now: 110)
        var cleared = false
        for s in 1...8 {
            let t = 110 + Double(s)
            _ = m.handle(.pong(token: m.token), now: t)
            if m.handle(.tick(token: m.token, framesShown: 51), now: t).contains(.setWarning(nil)) {
                cleared = true
                XCTAssertEqual(s, 5)
                break
            }
        }
        XCTAssertTrue(cleared)
    }

    func testConnectTimeoutWhenSynsAreDropped() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        XCTAssertFalse(m.handle(.tick(token: m.token, framesShown: 0), now: 5).contains(.sendPing))   // not connected yet
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 9.9)
        XCTAssertEqual(m.state, .connecting)
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 10)
        XCTAssertEqual(m.state, .failed("Can't reach the server: the connection timed out."))
    }

    func testConnectTimeoutDuringReconnectSchedulesNextRetry() {
        var m = streaming()
        lose(&m, at: 200)
        _ = m.handle(.retryFired(token: m.token), now: 200.5)
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 210.5)
        XCTAssertEqual(m.state, .reconnecting(attempt: 2))
    }

    func testFailureWhileReconnectingKeepsRetrying() {
        var m = streaming()
        lose(&m, at: 200)
        _ = m.handle(.retryFired(token: m.token), now: 200.5)
        let fx = m.handle(.tcpFailed(token: m.token, message: "refused"), now: 200.6)
        XCTAssertEqual(m.state, .reconnecting(attempt: 2))
        XCTAssertTrue(fx.contains(.scheduleRetry(after: 1, token: m.token)))
    }
}
```

## Sources

### Primary (HIGH confidence)
- This session's compiled and executed scratch copy (`swift build`, `swift build -c release`, `swift test`, `swift test --sanitize=thread`, standalone Network.framework program, fake-server end-to-end runs) on Xcode 27.2 / Swift 6.4.2
- Repository files read this session: `StreamClient.swift`, `VideoPipeline.swift`, `FrameAssembler.swift`, `UDPReceiver.swift`, `StreamStats.swift`, `Upscaler.swift`, `Views.swift`, `CaptureStreamApp.swift`, `Protocol.swift`, `VideoSettings.swift`, `ControllerLink.swift` (retry shape), `FrameAssemblerTests.swift`, `StreamStatsTests.swift`, `Package.swift`, `.github/workflows/ci.yml`, `03-CONTEXT.md`, project `CLAUDE.md`
- `.planning/phases/02-server-reliability/02-CONTEXT.md` lines 25-26 (`"fatal": true` on `error`) and 39 (`stopped` reserved for takeover)

### Secondary (MEDIUM confidence)
- developer.apple.com: `enqueue(_:)` and `AVQueuedSampleBufferRendering` pages (no threading statement); forum thread 727362 (flush from background queue crash report). Surfaced by WebSearch; not authoritative on thread safety
- `.planning/research/PITFALLS.md` (Pitfalls 9 to 12) and `STACK.md` (`OSAllocatedUnfairLock`, in-flight cap) for the design lineage

### Tertiary (LOW confidence)
- None relied on for decisions

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH, only system frameworks; compiled
- Architecture: HIGH for behaviour on Xcode 27.2; MEDIUM for Xcode 16.4 (not runnable here)
- Pitfalls: HIGH where reproduced (VT callback queue, `.waiting`, peer close, TSan race), MEDIUM where assumed (A1 to A9)

**Research date:** 2026-11-29
**Valid until:** 2026-12-29 (toolchain-bound; recheck if the CI Xcode image changes)
