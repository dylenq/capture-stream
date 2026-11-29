# Phase 3: Client reliability - Context

**Gathered:** 2026-11-29
**Status:** Ready for planning

<domain>
## Phase Boundary

The macOS client's video pipeline becomes race-free and bounded, the client notices a silent server within about three seconds, and it reconnects on its own without fighting a takeover. Only files under `client/` change, plus making the ThreadSanitizer CI step blocking. No server change, no wire-format change, no pacing or copy reduction (Phase 4), no visual redesign.

</domain>

<decisions>
## Implementation Decisions

### Queue confinement (CLI-01)
- **D-01:** `VideoPipeline` owns one serial queue: `let queue = DispatchQueue(label: "video", qos: .userInteractive)`. `UDPReceiver.init` gains a `queue: DispatchQueue? = nil` parameter and uses it for its read source when given; `StreamClient` passes `video.queue` for the video receiver. The audio receiver keeps its own queue.
- **D-02:** Everything that touches `assembler`, `session`, `jpegFormat`, `size`, `hardwareFailures` or `useSoftwareDecoder` runs on that queue. `reset(width:height:)` becomes `queue.async { ... }` for that state; the display-layer flush stays where it is called.
- **D-03:** `VTDecompressionSessionDecodeFrame` stays synchronous (no async flag) so its output handler runs on the video queue. `dispatchPrecondition(condition: .onQueue(queue))` goes at the top of `handle`, the reset body and the decode output handler.
- **D-04:** Each `reset` increments a generation number held on the queue. Work that finishes later on another thread (the Metal completion handler from `Upscaler`) captures the generation and drops its frame if a reset happened since, so a frame from the previous session can never appear after a reconnect.
- **D-05:** `StreamStats` and `AudioPlayer` keep their own locks; replacing the stored `os_unfair_lock` in `StreamStats` with `OSAllocatedUnfairLock` is in scope because the stored form is undefined behaviour in Swift and ThreadSanitizer flags it. `AudioPlayer`'s render-thread lock is out of scope (v2, WIFI-07).

### Bounded reassembly (CLI-02, CLI-03)
- **D-06:** `FrameAssembler` rejects a packet whose `count` is 0 or greater than 4096, and a packet whose `count` differs from the count already stored for that frame ID (this also removes the out-of-range trap noted in the Phase 1 review, WR-01).
- **D-07:** At most 8 partial frames are kept. When a new frame ID would exceed that, the lowest frame IDs are evicted first. Evicted and superseded partial frames are counted and returned to the caller as `incomplete` on the next completed frame, so Phase 4 can show them (the overlay change itself is Phase 4, WIFI-05).
- **D-08:** Frame-ID restart: a packet whose frame ID is more than 600 below `lastShown` (ten seconds at 60 fps) means the server's counter restarted or wrapped. The assembler clears its partials and accepts the new numbering. The comparison uses wrapping arithmetic so the 2^32 wrap takes the same path. — **Reversibility:** reversible — the threshold is one constant, `FrameAssembler.restartGap`.
- **D-09:** These are behaviour changes covered by new `FrameAssemblerTests` cases; the Phase 1 tests that pinned the old unbounded behaviour are updated in the same commit.

### Connection state machine (CLI-04 to CLI-07, CLI-09)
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

### Upscaler back-pressure (CLI-08)
- **D-22:** `Upscaler` counts command buffers in flight. `upscale` returns `false` when 2 are already pending, so `VideoPipeline.present` shows that frame without upscaling. The count is decremented in the completed handler for every status, including errors. Nothing waits; the video queue is never blocked.

### Views
- **D-23:** `ContentView` shows the stream view for `.streaming` and `.reconnecting`. The reconnect banner uses the existing `Banner` view with `Color.gray`. No other visual change. The Stream menu's Disconnect stays enabled while reconnecting.
- **D-24:** The in-app shortcut hint and settings are untouched.

### Tests and CI
- **D-25:** `ConnectionMachineTests` cover: happy path; watchdog fires at 3 s and not before; handshake timeout at 25 s; the full retry schedule and the 30 s give-up; no reconnect after user disconnect, `stopped`, fatal error, or failure before first `ok`; a stale token is ignored; the window restarts only after 10 s of streaming; a user connect during reconnect cancels the retry.
- **D-26:** `FrameAssemblerTests` gain: count 0 and count over 4096 rejected; count mismatch rejected without trapping; no more than 8 partials however many frames are started; eviction order; restart after a backwards jump over 600; wrap at 2^32; `incomplete` counts.
- **D-27:** A stress test drives `VideoPipeline`'s assembler path from a concurrent queue against repeated `reset` calls, and runs under `swift test --sanitize=thread`. It must not need a GPU or a decoder: give `VideoPipeline` an internal initialiser or seam that lets the test replace the decode step with a no-op.
- **D-28:** In `.github/workflows/ci.yml`, remove `continue-on-error: true` and the comment above it from the ThreadSanitizer step, so a data race fails CI.
- **D-29:** No test opens a socket, starts a timer that it waits on in real time, or sleeps.

### Claude's Discretion
- Names of events, effects and helper methods beyond those fixed above.
- Whether the retry schedule is an array constant or a function.
- Exact banner wording other than "Reconnecting…".

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Scope and requirements
- `.planning/ROADMAP.md` § Phase 3 — goal and six success criteria
- `.planning/REQUIREMENTS.md` — CLI-01 to CLI-09
- `.planning/PROJECT.md` § Constraints and Key Decisions

### Research
- `.planning/research/ARCHITECTURE.md` — client threading model after the change, connection state machine, generation tokens
- `.planning/research/PITFALLS.md` — reset behind queued packets, `DispatchSource` cancel ordering, main-run-loop `Timer` stalls, stale Network.framework callbacks, reconnect storms
- `.planning/research/STACK.md` — `OSAllocatedUnfairLock`, bounding Metal work, ThreadSanitizer with SwiftPM

### Code
- `client/Sources/CaptureStream/StreamClient.swift`, `VideoPipeline.swift`, `FrameAssembler.swift`, `UDPReceiver.swift`, `Upscaler.swift`, `StreamStats.swift`, `Views.swift`, `CaptureStreamApp.swift`
- `client/Sources/CaptureStream/ControllerLink.swift` — the existing retry-every-3-s pattern for the controller, for consistency of style
- `client/Tests/CaptureStreamTests/` — existing tests and how fixtures load
- `.planning/codebase/ARCHITECTURE.md` § Threading Model

### Server contract this phase relies on
- `.planning/phases/02-server-reliability/02-CONTEXT.md` D-07, D-08, D-15 to D-17 — `"fatal": true` on `error`, counters that survive an ffmpeg restart, `stopped` reserved for takeover
- `server/capture-streamd.py` `PING_TIMEOUT` (3 s) and the hook timeout (15 s)

### Phase 1 record
- `.planning/phases/01-test-and-ci-foundations/01-REVIEW.md` WR-01 — the count-mismatch trap in `FrameAssembler`
- `.planning/phases/01-test-and-ci-foundations/01-01-SUMMARY.md`

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `FrameAssembler`: already a pure struct with tests; bounds and restart handling are added to it.
- `Banner` view in `Views.swift`: reused for the reconnect notice.
- `StreamStats.frameShown(captureMicros:at:)` and `snapshot(now:)`: time is already injectable.
- `ControllerLink`'s `DispatchWorkItem` retry: the same cancel-and-reschedule shape fits the reconnect retry.

### Established Patterns
- `StreamClient` is `@MainActor` and `ObservableObject`; views read `state`, `warning`, `snapshot`.
- UDP receive runs on a `DispatchSourceRead` with a private high-priority queue per socket.
- Control messages are JSON lines; unknown types and keys are ignored (`default: break`).
- `connect` calls `disconnect` first and recreates both UDP receivers; that must change so receivers survive a reconnect.

### Integration Points
- `StreamClient.connect`, `disconnect`, `fail`, `controlStateChanged`, `tick`, `receive`, `handle(_:_:)`
- `VideoPipeline.handle`, `reset`, `decodeAndShow`, `present`
- `UDPReceiver.init`
- `Upscaler.upscale` and its completed handler
- `ContentView` body (`client.state == .streaming`) and `streamView` overlays
- `CaptureStreamApp` menu item enablement (`client.state != .streaming`)

</code_context>

<specifics>
## Specific Ideas

- The approved plan gave the handshake 5 s; research showed the server's `pre_start` hook can hold `hello` for 15 s, so the handshake timeout is 25 s.
- The approved plan's retry schedule (0.5 s, 1 s, 2 s, then every 3 s, for 30 s) and 3 s watchdog are kept.
- Manual check on this Mac with the demo server: kill the server while streaming, expect "Reconnecting…" within about 3 s and the picture back within a few seconds of restarting the server; connect `tools/probe.py` while the app is streaming, expect "another client connected" and no reconnect.

</specifics>

<deferred>
## Deferred Ideas

- "Frames lost to missing packets" in the stats overlay and `--log-stats`: Phase 4 (WIFI-05). This phase only produces the count.
- Assembling each frame into one buffer: Phase 4 (WIFI-04).
- Round-trip time in the overlay: suggested by research, not in the requirements.
- A manual "Reconnect" button after the 30 s give-up: the connect form already serves that purpose.
- Audio render-thread lock (WIFI-07) and sender-address filtering (SEC-02): v2.

</deferred>

---

*Phase: 3-Client reliability*
*Context gathered: 2026-11-29*
