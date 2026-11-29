<!-- GSD:project-start source:PROJECT.md -->

## Project

**capture-stream**

capture-stream sends video and audio from a USB HDMI capture card on a Linux box to a native macOS app with about 12 ms of video delay, so a console (PS4, PS5, Switch, Xbox) can be played from another room. The server is one Python file that runs ffmpeg and forwards the card's MJPEG frames unchanged over UDP; the client is a SwiftUI/AppKit app that decodes in hardware and shows each frame the moment it is complete.

**Core Value:** The picture stays live and low-delay: a frame is shown as soon as it arrives, and nothing is ever queued in a way that lets delay build up.

### Constraints

- **Compatibility**: Wire format stays at version 1 — existing clients and servers must keep working with new ones.
- **Dependencies**: Server stays standard library only; client stays free of third-party packages — the project's install story depends on it.
- **Performance**: No change may add queued delay to the video path — low delay is the product.
- **Platform**: Server must keep running on Python 3.11; client on macOS 14 with Swift tools 5.10.
- **Testing**: Real capture-card and Wi-Fi behaviour can only be checked by the owner on the Linux box; everything else must be verifiable with `--demo` on a Mac.

<!-- GSD:project-end -->

<!-- GSD:stack-start source:codebase/STACK.md -->

## Technology Stack

## Languages

- Python 3.11+ - Linux streaming server `server/capture-streamd.py` (needs `tomllib`, so 3.11 is a hard minimum; checked in `server/install.sh`) and the diagnostic client `tools/probe.py`
- Swift 5.10 (swift-tools-version) - macOS client in `client/Sources/CaptureStream/*.swift` (14 files, SwiftUI + `@MainActor` classes)
- Bash - `server/install.sh` (systemd user-service installer), `client/make-app.sh` (app bundle builder)
- HTML/CSS/JS (inline) - static site `docs/index.html`; JS also embedded as a string in `client/Sources/CaptureStream/WebRTCBridge.swift` (hidden WKWebView page running `RTCPeerConnection`)
- TOML - server config `server/config.example.toml`

## Runtime

- Server: CPython 3.11+ on Linux with systemd (user unit `server/capture-streamd.service`, runs `/usr/bin/python3`). Uses `asyncio` for the TCP control channel and plain `threading` for ffmpeg pipe readers/UDP senders.
- Server external binary: `ffmpeg` on PATH built with `v4l2` and `pulse` inputs (`lavfi` for demo mode).
- Client: macOS 14+ (`platforms: [.macOS(.v14)]` in `client/Package.swift`, `LSMinimumSystemVersion` 14.0 in `client/Info.plist`), Apple Silicon (hardware JPEG decode, MetalFX).
- Python: none (standard library only; no `requirements.txt`/`pyproject.toml`)
- Swift: SwiftPM, no third-party dependencies, no `Package.resolved`
- Lockfile: not applicable

## Frameworks

- SwiftUI / AppKit - macOS UI (`Views.swift`, `SettingsView.swift`, `CaptureStreamApp.swift`)
- Python stdlib `asyncio`, `socket`, `struct`, `subprocess`, `argparse`, `logging`, `tomllib` - server (`server/capture-streamd.py`)
- ffmpeg (system binary) - capture, MJPEG passthrough (`-c:v copy`), PCM audio, demo generator (`testsrc2`, `sine`)
- `VideoToolbox`, `CoreMedia`, `CoreVideo`, `ImageIO` - JPEG hardware decode (`VideoPipeline.swift`)
- `Metal`, `MetalFX`, `QuartzCore` - spatial upscaling (`Upscaler.swift`)
- `AVFoundation` - audio playback (`AudioPlayer.swift`)
- `Network` - `NWConnection` TCP control and HTTP offer POST (`StreamClient.swift`, `WebRTCBridge.swift`); raw BSD UDP sockets via `Darwin` (`UDPReceiver.swift`)
- `GameController`, `CoreHaptics` - controller input and rumble (`ControllerInput.swift`)
- `WebKit` - hidden `WKWebView` supplies WebRTC data channels (`WebRTCBridge.swift`)
- `os` - logging
- None detected (no test targets, no test files)
- `swift build -c release` via `client/make-app.sh`; assembles `client/build/Capture Stream.app`, ad-hoc signed with `codesign --sign -`
- `server/install.sh` - installs to `~/.local/lib/capture-stream`, config to `~/.config/capture-stream`, unit to `~/.config/systemd/user`

## Key Dependencies

- `ffmpeg` (system, unpinned) - sole media engine on server; spawned in `Streamer.start()` in `server/capture-streamd.py`
- Apple VideoToolbox/MetalFX - decode and upscale; no fallback outside macOS 14+
- No third-party Swift or Python packages. Project intentionally stays dependency-free (README: "Python standard library on the server and no dependencies on the Mac").

## Configuration

- Server config: TOML at `~/.config/capture-stream/config.toml` (override with `--config`); defaults in `DEFAULT_CONFIG` in `server/capture-streamd.py`; template `server/config.example.toml`. Keys: `listen`, `control_port` (47100), `source` (`card`|`demo`), `video_device`, `audio_source`, `default_mode`, `pre_start`, `post_stop`, `[modes.*]`. `config.toml` is gitignored.
- CLI flags server: `--config`, `--demo`.
- Client settings: `UserDefaults`/`@AppStorage` (keys `host`, `mode`, `consoleHost`, `controllerEnabled`, `upscale`, plus `VideoSettings.Key.*` in `VideoSettings.swift`). Launch flags documented in `README.md` (`--mode`, `--controller <ip>`, `--upscale`, `--no-upscale`, `--show-stats`, `--log-stats`), parsed in `CaptureStreamApp.swift`.
- No `.env` files detected.
- `client/Package.swift`, `client/Info.plist` (bundle id `io.github.dylenq.capture-stream`, version 0.3.0, build 3, `NSLocalNetworkUsageDescription`)
- No CI configuration (`.github/` absent)

## Platform Requirements

- macOS with Swift 5.10+ toolchain (Xcode CLT) for the client; any Python 3.11+ for server/probe; ffmpeg for running the server
- Server: Linux box with systemd user session, a UVC MJPEG USB capture card (`/dev/video0`), PulseAudio/PipeWire, ffmpeg; `loginctl enable-linger` for running while logged out
- Client: distributed as ad-hoc signed `.app` via GitHub Releases (not notarized)
- Site: GitHub Pages serving `docs/` (`docs/.nojekyll`, canonical `https://dylenq.github.io/capture-stream/`)

<!-- GSD:stack-end -->

<!-- GSD:conventions-start source:CONVENTIONS.md -->

## Conventions

## Naming Patterns

- Swift: one primary type per file, file named after it in UpperCamelCase (`StreamClient.swift`, `UDPReceiver.swift`, `VideoPipeline.swift`). Grouping files without a single type use a topic noun (`Protocol.swift` holds `Wire`, `Views.swift` holds SwiftUI views).
- Python: lowercase with hyphens for executables (`server/capture-streamd.py`), lowercase single word for tools (`tools/probe.py`). Both carry `#!/usr/bin/env python3`.
- Shell: lowercase hyphenated (`client/make-app.sh`, `server/install.sh`).
- Python: `snake_case`; private helpers/methods get a leading underscore (`_inputs`, `_send_frame`, `_video_loop`); public lifecycle methods are bare (`start`, `stop`, `alive`). Async server handlers are plain verbs (`handle`, `serve_client`, `start_session`).
- Swift: `lowerCamelCase`, verbs for actions (`connect`, `disconnect`, `fail`, `processLines`), `private` by default; `private func` for everything not used outside the type.
- Python: `snake_case`; module constants `UPPER_SNAKE` at the top (`PROTOCOL_VERSION`, `VIDEO_HEADER`, `PING_TIMEOUT`, `SOI`). Short local names are fine in tight loops (`m`, `f`, `t`, `fd`, `buf`).
- Swift: `lowerCamelCase`; units go in the name (`captureMicros`, `audioDelayMs`, `receiveBufferBytes`).
- Swift: `UpperCamelCase`. Caseless `enum` as a namespace for constants and pure functions (`Wire` in `client/Sources/CaptureStream/Protocol.swift`); nested `enum Key` for UserDefaults keys (`VideoSettings.Key`); raw-value `String` enums with `CaseIterable, Identifiable` for picker options (`VideoSettings.UpscaleTarget`).
- Python: `UpperCamelCase` classes (`Streamer`, `Server`).

## Code Style

- Python: 4-space indent, double quotes, f-strings, trailing-comma style as in `server/capture-streamd.py`. Lines up to about 115 characters (longest in the file is 113); wrap long calls with a hanging indent. `tools/probe.py` has a couple of ~130-character lines; avoid adding more.
- Swift: 4-space indent, K&R braces, double quotes. Lines usually under 120 characters, with a hard ceiling around 120-130 (a few lines in `client/Sources/CaptureStream/` reach ~212, mostly doc comments and the shader string; do not copy that). Single-expression `guard ... else { return }` on one line is normal.
- Python tuples/lists of ffmpeg arguments are grouped per logical flag on one line (see `Streamer._inputs`).
- None. Swift builds with default `swift build`; Python is run directly. Keep Python stdlib-only (see `server/capture-streamd.py` docstring: "Python 3.11+, standard library only") and Swift free of third-party packages (`client/Package.swift` has no dependencies).

## Import Organization

## Error Handling

- Catch narrow exceptions at I/O boundaries and keep going: `except OSError as e: log.warning("video send failed: %s", e)` in `Streamer._send_frame`; `except (ConnectionError, asyncio.IncompleteReadError): pass` in `Server.handle`.
- Bad client input never raises: malformed JSON is skipped (`except json.JSONDecodeError: continue`), invalid modes return `None` from `custom_mode` and the server replies `{"type": "error", "message": ...}`.
- Tell the client in-band (`{"type": "error", ...}` / `{"type": "stopped", ...}`) rather than raising or closing silently.
- Cleanup goes in `finally` (`Server.handle`) and escalates SIGTERM to SIGKILL on a timeout (`Streamer.stop`).
- Top level swallows only `KeyboardInterrupt` (`if __name__ == "__main__"` block).
- Throwing initialisers for resource acquisition (`UDPReceiver.init ... throws`), caught once in the owner and turned into a user-facing string: `fail("Couldn't open the receive ports ...: \(error.localizedDescription)")` in `StreamClient.connect`.
- Failures surface as state, not exceptions: `StreamClient.State.failed(String)`; `fail(_:)` calls `disconnect()` then sets the state. Non-fatal server problems go to `warning`.
- Optional-return parsers for untrusted bytes (`Wire.parseVideo` returns `VideoPacket?`); malformed packets are dropped silently.
- `try?` is used for best-effort JSON and Metal setup (`JSONSerialization`, `device.makeLibrary`); degrade gracefully (Metal failure disables upscaling) instead of crashing. No `fatalError` or `precondition` in the code.
- Force unwrap appears only on provably valid values (`NWEndpoint.Port(rawValue: Wire.defaultControlPort)!`).

## Logging

## Comments

- Comment the why and the non-obvious constraint, in plain sentences, not the what. Examples: `# MJPEG needs even dimensions for 4:2:0.` (`server/capture-streamd.py`), `// Drain everything that's queued so a burst never sits in the socket buffer.` (`client/Sources/CaptureStream/UDPReceiver.swift`).
- Python comments are lowercase-or-sentence, `#` with one space; trailing `#` comments for byte sizes on constants (`# 20 bytes`).
- Wire-format changes must be mirrored in three places with matching comments: the module docstring and constants in `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, and `tools/probe.py`.
- Python: every module has a top docstring (what it does, wire format, requirements; `tools/probe.py` includes a usage line). Classes and non-trivial helpers get a one- or two-line `"""..."""` (`Streamer`, `custom_mode`, `Server.stop_session`). Small methods have none.
- Swift: `///` doc comments on types and non-obvious properties/functions (`/// Owns one streaming session: ...`, `/// Accepts "host" or "host:port".`). Use `// MARK: - Section` to divide long files (`ControllerLink.swift`). Property docs state units and value meaning (`/// 0 is off; up to 1 ...`).
- Prose style: no emoji, no exclamation marks, no temporal language.

## Function Design

## Module Design

<!-- GSD:conventions-end -->

<!-- GSD:architecture-start source:ARCHITECTURE.md -->

## Architecture

## System Overview

```text

```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| `Server` | TCP control loop, one active session, hooks, client ping timeout | `server/capture-streamd.py` |
| `Streamer` | One ffmpeg process, parses JPEG frames, slices and sends UDP | `server/capture-streamd.py` |
| `Wire` | Packet header layout and parsing (mirror of server constants) | `client/Sources/CaptureStream/Protocol.swift` |
| `StreamClient` | Session lifecycle, control channel, ping/clock offset, stats snapshot | `client/Sources/CaptureStream/StreamClient.swift` |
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

- No playback clock and no frame queue on the client: incomplete or out-of-order frames are dropped (`VideoPipeline.handle`, `guard packet.frameID > lastShown`).
- Audio is the only buffered path, bounded to 60 ms with a 20 ms target (`AudioPlayer.maxBufferedFrames`).
- Server holds at most one session; a new `hello` replaces the old owner (`Server.stop_session(replaced_by=...)`).
- Liveness is client-driven: client pings every 1 s, server drops the session after `PING_TIMEOUT = 3.0` s of silence.
- Wire constants are duplicated by hand in `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift` and `tools/probe.py`; change all three together.

## Layers

- Purpose: accept clients, validate mode, start/stop sessions.
- Location: `server/capture-streamd.py` (`Server`, `custom_mode`, `send`, `main`)
- Depends on: `Streamer`, config dict from `load_config`.
- Purpose: supervise ffmpeg and push datagrams.
- Location: `server/capture-streamd.py` (`Streamer`)
- Depends on: `ffmpeg` binary, one UDP socket shared by both sender threads.

## Data Flow

### Primary Request Path (connect and stream)

### Failure and teardown flows

- Client `bye`, EOF, or 3 s ping silence -> `Server.handle` `finally` -> `stop_session(owner=writer)` -> `Streamer.stop` (SIGTERM process group, SIGKILL after 3 s) -> `post_stop` hook.
- Frozen card: `Server.check_frames` runs on each ping and sends `{"type":"error"}`; client shows it as `StreamClient.warning` (banner), stream stays up.
- Another client connecting: old owner gets `{"type":"stopped"}` and `StreamClient.fail` shows "Streaming stopped".

### Controller flow (PS4, optional)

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
- Only the event loop mutates `Server.session`; never touch it from sender threads.
- Sender threads share one UDP socket (`Streamer.sock`); `sendto` on a datagram socket is safe across the two threads.
- `frames_sent` / `last_frame_time` are plain attributes written by the video thread and read by the loop without a lock; reads are advisory only (health check), keep them that way (single writer, float/int assignment).
- Shutdown is cooperative: `stopping.set()`, then ffmpeg dies, `os.read` returns empty, loops exit. `join(timeout=2)` can time out and `sock.close()` then races a thread still in `sendto` (caught by `except OSError`).

### Client (`client/Sources/CaptureStream/`)

| Execution context | Touches |
|---|---|
| Main actor / main queue | `StreamClient` (all state, `NWConnection` started on `.main`, 1 s `Timer`), `ControllerLink`, `ControllerInput` (GameController handlers delivered on main, wrapped in `MainActor.assumeIsolated`), `WebRTCBridge` (WKWebView callbacks), SwiftUI views, `VideoView.layout` -> `VideoPipeline.setViewPixelSize`, `UserDefaults.didChangeNotification` observer (`queue: .main`) -> `VideoPipeline.loadSettings`, `VideoPipeline.reset` (called from `StreamClient.handle("ok")`) |
| `"video"` DispatchQueue (serial, `.userInteractive`, from `UDPReceiver`) | `Wire.parseVideo`, `VideoPipeline.handle`, and the unsynchronised decode state: `partials`, `lastShown`, `session`, `jpegFormat`, `size`, `hardwareFailures`, `useSoftwareDecoder`; also calls `decodeAndShow`, `show`, `stats.*` |
| `"audio"` DispatchQueue (serial, `.userInteractive`) | `Wire.parseAudio`, `AudioPlayer.handle` (writes ring under `os_unfair_lock`), `stats.audioReceived/addAudioGap/addAudioSkip` |
| VideoToolbox output handler | `VTDecompressionSessionDecodeFrame` is called with no async flag, so the handler normally runs on the calling `"video"` queue; it mutates `hardwareFailures` / `useSoftwareDecoder` and calls `present`. Treat it as possibly another thread if flags are ever changed |
| Metal completion handler (`MTLCommandBuffer.addCompletedHandler`, Metal-owned thread) | `Upscaler` completion closure -> `VideoPipeline.show` (enqueue to display layer), `stats.frameShown` |
| CoreAudio real-time render thread (`AVAudioSourceNode` block) | `AudioPlayer.render` takes the same `os_unfair_lock` as `handle`; never allocate or block here beyond that lock |
| Global queue (`.userInitiated`) | `postOffer` `NWConnection` callbacks; `Atomic` guard makes the continuation resume once |
| WebKit web content process | JS `RTCPeerConnection`; messages hop to main via `WKScriptMessageHandler` |
- `VideoPipeline.state` (`OSAllocatedUnfairLock<PictureState>`): `settings`, `viewPixels`, `status`, `nextDue` (fps cap). Written from main, read on decode path.
- `Upscaler.lock` (`NSLock`): serialises `upscale(...)` calls and its pools/scaler/scratch/`config`; GPU command order guarantees output order.
- `AudioPlayer.lock` (`os_unfair_lock`): ring buffer indices, `buffered`, `priming`, `lastSequence`. Main reads `queuedMs` under it; `start()/stop()` (main) call `clear()` under it. Lock order is ring lock then `StreamStats` lock (`addAudioGap`, `addAudioSkip` inside `handle`); never take the ring lock while holding the stats lock.
- `StreamStats.lock` (`os_unfair_lock`): all counters; called from video queue, Metal thread, audio queue and main.

## Key Abstractions

- Purpose: collects `count` slices per `frameID`; completes only when all arrive.
- Pattern: drop-on-loss; older partials are discarded when a newer frame completes; `frameID` is a wrapping UInt32 (server increments mod 2^32).
- Purpose: single-owner stream; ownership compared by writer identity (`is`).

## Entry Points

- Location: `server/capture-streamd.py` (`main()`, run as `python3 capture-streamd.py [--config PATH] [--demo]`)
- Triggers: systemd user unit `server/capture-streamd.service` (installed by `server/install.sh`) or manual run.
- Location: `client/Sources/CaptureStream/CaptureStreamApp.swift` (`@main CaptureStreamApp`)
- Triggers: app launch; launch flags `--connect <host> [--mode m]`, `--controller <ip>`, `--upscale`/`--no-upscale`, `--show-stats`, `--log-stats` parsed in `applyLaunchArguments`.

## Architectural Constraints

- **Threading:** see Threading Model. Server is asyncio + 2 daemon threads per session; client media runs off the main actor on dedicated queues.
- **Global state:** none at module level on the server except `log` and `DEFAULT_CONFIG` (note `load_config` does a shallow `dict(DEFAULT_CONFIG)` copy; a config `[modes]` table replaces the whole default modes dict). Client singletons are owned by `CaptureStreamApp` `@StateObject`s; `UserDefaults.standard` is shared global state.
- **Fixed ports:** client binds UDP 47101/47102 with `SO_REUSEADDR` (`Wire.videoPort/audioPort`); only one stream per Mac. Server sends to the TCP peer's IP, so NAT between hosts breaks it.
- **Protocol:** version byte is 1 on both sides but neither side checks it on receive.
- **MTU:** datagrams capped at 1400 B (`MAX_DATAGRAM`); no FEC or retransmit.
- **Clock sync:** delays rely on wall clocks plus ping/pong offset (`StreamStats.setClockOffset`); stats are only meaningful after the first pong.
- **Circular imports:** none (single Swift module, single-file Python).

## Anti-Patterns

### Resetting decode state from the main actor

### Locking inside the audio render callback

### Duplicated wire constants

## Error Handling

- Server: catch `ConnectionError`/`IncompleteReadError` in `Server.handle`; ignore malformed JSON lines; `OSError` on `sendto` is logged and the frame skipped; control-channel errors are `{"type":"error","message"}` messages.
- Client: `StreamClient.fail(_:)` tears down and sets `.failed(message)`; non-fatal server problems set `warning`; hardware JPEG decode falls back to ImageIO after 3 consecutive failures (`VideoPipeline.decodeAndShow`); `Upscaler.upscale` returns `false` and the frame is shown un-upscaled.

## Cross-Cutting Concerns

<!-- GSD:architecture-end -->

<!-- GSD:skills-start source:skills/ -->

## Project Skills

No project skills found. Add skills to any of: `.claude/skills/`, `.agents/skills/`, `.cursor/skills/`, `.github/skills/`, or `.codex/skills/` with a `SKILL.md` index file.
<!-- GSD:skills-end -->

<!-- GSD:workflow-start source:GSD defaults -->

## GSD Workflow Enforcement

Before using Edit, Write, or other file-changing tools, start work through a GSD command so planning artifacts and execution context stay in sync.

Use these entry points:
- `/gsd-quick` for small fixes, doc updates, and ad-hoc tasks
- `/gsd-debug` for investigation and bug fixing
- `/gsd-execute-phase` for planned phase work

Do not make direct repo edits outside a GSD workflow unless the user explicitly asks to bypass it.
<!-- GSD:workflow-end -->

<!-- GSD:profile-start -->

## Developer Profile

> Profile not yet configured. Run `/gsd-profile-user` to generate your developer profile.
> This section is managed by `generate-claude-profile` -- do not edit manually.
<!-- GSD:profile-end -->
