---
last_mapped_commit: 88830dc4d94b660e01c61e5b40a5941a3bb0e533
last_mapped_at: 2026-11-29
---
<!-- refreshed: 2026-11-29 -->

# Architecture

**Analysis Date:** 2026-11-29

## System Overview

```text
 Linux host                                              macOS 14+ app (SwiftPM)
┌───────────────────────────────────────┐              ┌──────────────────────────────────────────────┐
│ `server/capture-streamd.py`           │              │ `client/Sources/CaptureStream/`              │
│  asyncio loop: Server (control TCP)   │◀── TCP 47100 │  StreamClient (@MainActor, NWConnection)     │
│  Streamer: ffmpeg + 2 sender threads  │  JSON lines ─▶│   hello/ping/bye <-> ok/pong/error/stopped   │
│   video thread  -> MJPEG slices       │── UDP 47101 ─▶│  UDPReceiver "video" queue -> VideoPipeline  │
│   audio thread  -> 5 ms PCM chunks    │── UDP 47102 ─▶│  UDPReceiver "audio" queue -> AudioPlayer    │
└───────────────┬───────────────────────┘              │  VideoPipeline -> VT decode -> Upscaler(GPU) │
                │ stdout pipe + extra fd               │     -> AVSampleBufferDisplayLayer            │
                ▼                                      │  AudioPlayer ring -> AVAudioSourceNode       │
        ffmpeg (v4l2 + pulse | lavfi demo)             │  ControllerLink -> WebRTCBridge (WKWebView)  │
                                                       │     -> PS4 Control4Free (HTTP + WebRTC)      │
 `tools/probe.py`: headless client (same protocol)     └──────────────────────────────────────────────┘
 `docs/`: static GitHub Pages site (no runtime link)
```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| `Server` | TCP control loop, one active session, hooks, client ping timeout | `server/capture-streamd.py` |
| `Streamer` | One ffmpeg process, parses JPEG frames, slices and sends UDP | `server/capture-streamd.py` |
| `Wire` | Packet header layout and parsing (mirror of server constants) | `client/Sources/CaptureStream/Protocol.swift` |
| `ConnectionMachine` | Pure reconnect state machine: events and time in, effects out (watchdog, retries, terminal states) | `client/Sources/CaptureStream/ConnectionMachine.swift` |
| `StreamClient` | Shell around `ConnectionMachine`: performs its effects (control connection, timer, receivers, audio), ping/clock offset, stats snapshot | `client/Sources/CaptureStream/StreamClient.swift` |
| `UDPReceiver` | BSD UDP socket drained by a `DispatchSourceRead` | `client/Sources/CaptureStream/UDPReceiver.swift` |
| `VideoPipeline` | Frame reassembly, VideoToolbox JPEG decode, ImageIO fallback, display | `client/Sources/CaptureStream/VideoPipeline.swift` |
| `Upscaler` | MetalFX spatial scale, CAS sharpen, nearest-neighbour | `client/Sources/CaptureStream/Upscaler.swift` |
| `AudioPlayer` | Bounded PCM ring buffer, CoreAudio render callback | `client/Sources/CaptureStream/AudioPlayer.swift` |
| `StreamStats` | Lock-protected counters and delay medians | `client/Sources/CaptureStream/StreamStats.swift` |
| `VideoSettings` | UserDefaults-backed picture and custom-mode settings | `client/Sources/CaptureStream/VideoSettings.swift` |
| `ControllerLink` | Control4Free protocol state machine (pad claim, input, keepalive) | `client/Sources/CaptureStream/ControllerLink.swift` |
| `ControllerInput` | GameController to `PadState`, rumble, light bar | `client/Sources/CaptureStream/ControllerInput.swift` |
| `WebRTCBridge` | Hidden WKWebView running the RTCPeerConnection; `postOffer` HTTP | `client/Sources/CaptureStream/WebRTCBridge.swift` |
| Views | SwiftUI scenes, `VideoView` layer host, stats overlay | `client/Sources/CaptureStream/Views.swift`, `SettingsView.swift`, `CaptureStreamApp.swift` |
| Probe | Test client that reports loss, fps, delay | `tools/probe.py` |

## Pattern Overview

**Overall:** Two-process, low-latency pipeline with a TCP control plane and two UDP data planes. No re-encode on the server (MJPEG passthrough); the client decodes once and presents immediately.

**Key Characteristics:**
- No playback clock and no frame queue on the client: incomplete or out-of-order frames are dropped (`VideoPipeline.handle`, `guard packet.frameID > lastShown`).
- Audio is the only buffered path, bounded to 60 ms with a 20 ms target (`AudioPlayer.maxBufferedFrames`).
- Server holds at most one session; a new `hello` replaces the old owner (`Server.stop_session(replaced_by=...)`).
- Liveness is client-driven: client pings every 1 s, server drops the session after `PING_TIMEOUT = 3.0` s of silence.
- Wire constants are duplicated by hand in `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift` and `tools/probe.py`; change all three together.

## Layers

**Server control plane:**
- Purpose: accept clients, validate mode, start/stop sessions.
- Location: `server/capture-streamd.py` (`Server`, `custom_mode`, `send`, `main`)
- Depends on: `Streamer`, config dict from `load_config`.

**Server data plane:**
- Purpose: supervise ffmpeg and push datagrams.
- Location: `server/capture-streamd.py` (`Streamer`)
- Depends on: `ffmpeg` binary, one UDP socket shared by both sender threads.

**Client transport:** `StreamClient` (TCP via `NWConnection`) and `UDPReceiver` (BSD sockets).

**Client media:** `VideoPipeline`, `Upscaler`, `AudioPlayer`, `StreamStats`.

**Client UI/state:** `@MainActor` `ObservableObject`s (`StreamClient`, `ControllerLink`, `ControllerInput`) observed by SwiftUI in `Views.swift`.

**Controller side channel (independent of the stream):** `ControllerLink` + `ControllerInput` + `WebRTCBridge`, talking directly to a PS4, not to the server.

## Data Flow

### Primary Request Path (connect and stream)

1. User connects (`ContentView.connect` in `Views.swift`, or `--connect` in `CaptureStreamApp.applyLaunchArguments`) -> `StreamClient.connect(host:mode:)`.
2. Client binds UDP 47101/47102 (`UDPReceiver`) BEFORE the TCP connect (`bindReceivers`); the receivers stay bound across a reconnect and are released only when the session ends for good.
3. On `.ready` (`.tcpReady`), the machine emits `sendHello`, `startAudio`, `sendPing`; the hello is `{"type":"hello","mode","video_port","audio_port"}` (+ `width/height/fps` for `custom`).
4. Server `Server.start_session`: validates mode, stops any old session, runs `pre_start` hook, `asyncio.to_thread(streamer.start)`, registers session, replies `{"type":"ok", ...mode}`.
5. ffmpeg stdout (MJPEG) -> `Streamer._video_loop` splits on SOI/EOI, slices into `VIDEO_PAYLOAD` (1380 B) datagrams `CV` header + slice (`_send_frame`). ffmpeg extra fd -> `_audio_loop` sends 960-byte (5 ms) `CA` packets.
6. Client `"video"` queue: `Wire.parseVideo` -> `VideoPipeline.handle` reassembles slices by `frameID`, counts drops, builds the JPEG `Data`.
7. `decodeAndShow`: fps cap (`passesFpsCap`) -> `VTDecompressionSessionDecodeFrame` (hardware) -> `present` -> optional `Upscaler.upscale` -> `show` enqueues a `CMSampleBuffer` with `DisplayImmediately` on `displayLayer.sampleBufferRenderer`.
8. Client `"audio"` queue: `AudioPlayer.handle` copies PCM into the ring; the CoreAudio render callback drains it.
9. Every 1 s a `DispatchSourceTimer` on the control queue feeds `.tick` to `ConnectionMachine`, which emits `sendPing` and `refreshStats` (publishes `StreamStats.snapshot()`) and enforces the 3 s watchdog. `pong` updates clock offset from the lowest-RTT sample (`bestRTT`).

### Failure and teardown flows

- Client `bye`, EOF, or 3 s ping silence -> `Server.handle` `finally` -> `stop_session(owner=writer)` -> `Streamer.stop` (SIGTERM process group, SIGKILL after 3 s) -> `post_stop` hook.
- Frozen card: `Server.check_frames` runs on each ping and sends `{"type":"error"}`; client shows it as `StreamClient.warning` (banner), stream stays up.
- Another client connecting: old owner gets `{"type":"stopped"}`; the machine ends in `.failed("Streaming stopped: ...")` and does not reconnect.
- Client loses a running stream (EOF, TCP failure, 3 s without a pong): `ConnectionMachine` enters `.reconnecting`, keeps receivers, last frame and display-sleep prevention, stops audio and retries at 0.5, 1, 2 s then every 3 s for up to 30 s; the view shows a grey "Reconnecting…" banner. A user disconnect, takeover, fatal server error or a failure before the first `ok` never reconnects.

### Controller flow (PS4, optional)

1. `ContentView.updateController` -> `ControllerLink.start(host:)` -> `WebRTCBridge.start()` (JS `RTCPeerConnection`).
2. JS posts `offer` -> `ControllerLink.handle(.offer)` -> `postOffer` (raw HTTP over `NWConnection` on a global queue) -> `bridge.answer`.
3. Both data channels open -> `claimPad` (control channel `status`, `claim`), `ControllerInput.onChange` -> `sendInput` on the unordered `input` channel; keepalive every 250 ms, RTT probe every 2 s.
4. Failures call `scheduleReconnect` (3 s retry via `DispatchWorkItem`).

**State Management:**
- Server: `Server.session` tuple `(writer, Streamer)` guarded by `asyncio.Lock`; `Streamer.stopping` is a `threading.Event`.
- Client: published state on `@MainActor` objects; media state lives in non-isolated classes with their own locks (see below).
- Persistent settings in `UserDefaults` (`host`, `mode`, `consoleHost`, `controllerEnabled`, plus `VideoSettings.Key` values).

## Threading Model

### Server (`server/capture-streamd.py`)

| Execution context | Touches |
|---|---|
| asyncio event loop (main thread, `asyncio.run(main())`) | All `Server` methods, `Server.session`, TCP reader/writer, `check_frames` (reads `Streamer.last_frame_time`, `started_at`, `alive()`), hooks via `create_subprocess_shell` |
| Worker thread from `asyncio.to_thread` | `Streamer.start` (spawns ffmpeg, creates threads) and `Streamer.stop` (kill, `join(timeout=2)`, `sock.close()`); keeps blocking `wait`/`join` off the loop |
| `Streamer._video_loop` daemon thread | Blocking `os.read` on ffmpeg stdout, `sock.sendto` to `video_addr`, writes `frames_sent`, `last_frame_time` |
| `Streamer._audio_loop` daemon thread | Blocking `os.read` on the audio pipe, `sock.sendto` to `audio_addr`, closes its read fd on exit |
| ffmpeg child (own session via `start_new_session=True`) | Capture; killed as a group with `os.killpg` |

Rules:
- Only the event loop mutates `Server.session`; never touch it from sender threads.
- Sender threads share one UDP socket (`Streamer.sock`); `sendto` on a datagram socket is safe across the two threads.
- `frames_sent` / `last_frame_time` are plain attributes written by the video thread and read by the loop without a lock; reads are advisory only (health check), keep them that way (single writer, float/int assignment).
- Shutdown is cooperative: `stopping.set()`, then ffmpeg dies, `os.read` returns empty, loops exit. `join(timeout=2)` can time out and `sock.close()` then races a thread still in `sendto` (caught by `except OSError`).

### Client (`client/Sources/CaptureStream/`)

| Execution context | Touches |
|---|---|
| Main actor / main queue | `StreamClient` (all state and effects; connection callbacks, timer ticks and receive completions hop here with `DispatchQueue.main.async` plus `MainActor.assumeIsolated`), the retry `DispatchWorkItem`, `ControllerLink`, `ControllerInput` (GameController handlers delivered on main, wrapped in `MainActor.assumeIsolated`), `WebRTCBridge` (WKWebView callbacks), SwiftUI views, `VideoView.layout` -> `VideoPipeline.setViewPixelSize`, `UserDefaults.didChangeNotification` observer (`queue: .main`) -> `VideoPipeline.loadSettings`, `VideoPipeline.reset` (called from `StreamClient` on `resetPipeline`; it runs its work on the video queue) |
| `"control"` DispatchQueue (serial, `.userInitiated`, owned by `StreamClient`) | The `NWConnection` (started on it), its state and receive callbacks, and the 1 s `DispatchSourceTimer`; each callback stamps `ProcessInfo.systemUptime` here and then hops to main, so a stalled main thread cannot cause a false watchdog |
| `VideoPipeline.queue` (`"video"`, serial, `.userInteractive`, shared with the video `UDPReceiver`'s read source) | `Wire.parseVideo`, `VideoPipeline.handle`, `VideoPipeline.reset`'s work, and all pipeline state: the frame assembler, `session`, `jpegFormat`, `size`, `hardwareFailures`, `useSoftwareDecoder`, `generation`, `shownSeq`; also calls `decodeAndShow`, renderer `enqueue` and `flush`, `stats.*` |
| `"audio"` DispatchQueue (serial, `.userInteractive`) | `Wire.parseAudio`, `AudioPlayer.handle` (writes ring under `os_unfair_lock`), `stats.audioReceived/addAudioGap/addAudioSkip` |
| VideoToolbox output handler | `VTDecompressionSessionDecodeFrame` is called with no async or temporal flag, so it returns after the handler has run, but the handler runs on a VideoToolbox thread, not on the video queue. It only stores its result in a locked box that the video queue reads right after the call; it touches no pipeline state |
| Metal completion handler (`MTLCommandBuffer.addCompletedHandler`, Metal-owned thread) | `Upscaler` completion closure hops back with `VideoPipeline.queue.async`, which checks the generation and sequence number before `show` enqueues to the display layer and calls `stats.frameShown`; it decrements the `Upscaler` in-flight counter first |
| CoreAudio real-time render thread (`AVAudioSourceNode` block) | `AudioPlayer.render` takes the same `os_unfair_lock` as `handle`; never allocate or block here beyond that lock |
| Global queue (`.userInitiated`) | `postOffer` `NWConnection` callbacks; `Atomic` guard makes the continuation resume once |
| WebKit web content process | JS `RTCPeerConnection`; messages hop to main via `WKScriptMessageHandler` |

Synchronisation primitives (add new shared state under the matching one):
- `VideoPipeline.state` (`OSAllocatedUnfairLock<PictureState>`): `settings`, `viewPixels`, `status`, `nextDue` (fps cap). Written from main, read on decode path.
- `Upscaler.lock` (`NSLock`): serialises `upscale(...)` calls and its pools/scaler/scratch/`config`; GPU command order guarantees output order.
- `AudioPlayer.lock` (`os_unfair_lock`): ring buffer indices, `buffered`, `priming`, `lastSequence`. Main reads `queuedMs` under it; `start()/stop()` (main) call `clear()` under it. Lock order is ring lock then `StreamStats` lock (`addAudioGap`, `addAudioSkip` inside `handle`); never take the ring lock while holding the stats lock.
- `StreamStats.lock` (`os_unfair_lock`): all counters; called from video queue, Metal thread, audio queue and main.

No unsynchronised crossings remain in the video path: `VideoPipeline.reset` runs on the video queue like `handle`. `ConnectionMachine` is a value owned by `StreamClient` and only touched on the main actor.

## Key Abstractions

**Frame reassembly (`VideoPipeline.Partial`):**
- Purpose: collects `count` slices per `frameID`; completes only when all arrive.
- Pattern: drop-on-loss; older partials are discarded when a newer frame completes; `frameID` is a wrapping UInt32 (server increments mod 2^32).

**Session tuple (`Server.session`):**
- Purpose: single-owner stream; ownership compared by writer identity (`is`).

**`PadState` (`ControllerInput.swift`):** immutable snapshot of buttons/sticks/touches in Control4Free units; `ControllerInput.onChange` emits only on change.

**`VideoSettings`:** value type loaded from `UserDefaults`; `Key` enum is the single list of defaults keys shared by `SettingsView` (`@AppStorage`) and the pipeline.

## Entry Points

**Server:**
- Location: `server/capture-streamd.py` (`main()`, run as `python3 capture-streamd.py [--config PATH] [--demo]`)
- Triggers: systemd user unit `server/capture-streamd.service` (installed by `server/install.sh`) or manual run.

**Client:**
- Location: `client/Sources/CaptureStream/CaptureStreamApp.swift` (`@main CaptureStreamApp`)
- Triggers: app launch; launch flags `--connect <host> [--mode m]`, `--controller <ip>`, `--upscale`/`--no-upscale`, `--show-stats`, `--log-stats` parsed in `applyLaunchArguments`.

**Probe:** `tools/probe.py <host> [--mode] [--seconds] [--save-frame]`.

**Build:** `client/make-app.sh` (release build, bundle with `client/Info.plist`, ad-hoc codesign into `client/build/`).

## Architectural Constraints

- **Threading:** see Threading Model. Server is asyncio + 2 daemon threads per session; client media runs off the main actor on dedicated queues.
- **Global state:** none at module level on the server except `log` and `DEFAULT_CONFIG` (note `load_config` does a shallow `dict(DEFAULT_CONFIG)` copy; a config `[modes]` table replaces the whole default modes dict). Client singletons are owned by `CaptureStreamApp` `@StateObject`s; `UserDefaults.standard` is shared global state.
- **Fixed ports:** client binds UDP 47101/47102 with `SO_REUSEADDR` (`Wire.videoPort/audioPort`); only one stream per Mac. Server sends to the TCP peer's IP, so NAT between hosts breaks it.
- **Protocol:** version byte is 1 on both sides but neither side checks it on receive.
- **MTU:** datagrams capped at 1400 B (`MAX_DATAGRAM`); no FEC or retransmit.
- **Clock sync:** delays rely on wall clocks plus ping/pong offset (`StreamStats.setClockOffset`); stats are only meaningful after the first pong.
- **Circular imports:** none (single Swift module, single-file Python).

## Anti-Patterns

### Touching video pipeline state off its queue

**What happens:** reassembly, decode session, format, size and failure flags are confined to `VideoPipeline.queue`. Reading or writing them from main, from the VideoToolbox handler or from a Metal callback reintroduces the race that `reset` used to have.
**Why it's wrong:** unsynchronised dictionary and session mutation across threads can crash or drop the first frames.
**Do this instead:** hop onto `VideoPipeline.queue` with `async` and re-check the generation, as `reset` and the Metal completion do. Never add `dispatchPrecondition` to the VideoToolbox handler: it runs on a VideoToolbox thread.

### Locking inside the audio render callback

**What happens:** `AudioPlayer.render` takes `os_unfair_lock` shared with the network queue.
**Why it's wrong:** a descheduled `"audio"` queue thread can stall the real-time thread (glitches).
**Do this instead:** keep the critical section copy-only as it is now; do not add stats calls, logging or allocation inside `render` or inside the lock in `handle`.

### Duplicated wire constants

**What happens:** header layouts and ports are redefined in `server/capture-streamd.py`, `Protocol.swift`, `tools/probe.py`.
**Do this instead:** change all three in the same commit and update the docstring at the top of `server/capture-streamd.py`.

## Error Handling

**Strategy:** degrade, report over the control channel, never crash the stream loop.

**Patterns:**
- Server: catch `ConnectionError`/`IncompleteReadError` in `Server.handle`; ignore malformed JSON lines; `OSError` on `sendto` is logged and the frame skipped; control-channel errors are `{"type":"error","message"}` messages.
- Client: `ConnectionMachine` ends a session in `.failed(message)` (and `StreamClient` mirrors it) or moves a lost stream to `.reconnecting`; non-fatal server problems set `warning`; hardware JPEG decode falls back to ImageIO after 3 consecutive failures (`VideoPipeline.decodeAndShow`); `Upscaler.upscale` returns `false` and the frame is shown un-upscaled.

## Cross-Cutting Concerns

**Logging:** server uses `logging` (`log`, INFO to stderr, picked up by journald); client uses `print` to stdout only with `--log-stats`.
**Validation:** server validates custom modes (`custom_mode`: 160-4096 px, 1-240 fps, even dimensions); client validates packet magic and length in `Wire.parse*`.
**Authentication:** none on the stream (LAN trust); the controller link talks plain HTTP/WebRTC to the PS4 with no credentials.

---

*Architecture analysis: 2026-11-29*
