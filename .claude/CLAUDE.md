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

- Python 3.11+ - Linux streaming server `server/capture-streamd.py`, diagnostic client `tools/probe.py`, and the server test suite `server/tests/`. 3.11 is a hard minimum (`tomllib`); `server/install.sh` checks it. CI runs 3.11 and 3.13.
- Swift 5.10 (`swift-tools-version:5.10` in `client/Package.swift`) - macOS client in `client/Sources/CaptureStream/*.swift` (16 files: SwiftUI, `@MainActor` classes, non-isolated media classes) and its tests in `client/Tests/CaptureStreamTests/`.
- Bash - `server/install.sh` (systemd user-service installer), `client/make-app.sh` (app bundle), `tools/smoke.sh` (demo smoke test), `client/scripts/delay-compare.sh` (delay comparison of two client builds), `client/scripts/e2e-reconnect.sh` (end-to-end reconnect check).
- HTML/CSS/JS - static site `docs/index.html`; JS also embedded as a string in `client/Sources/CaptureStream/WebRTCBridge.swift` (hidden `WKWebView` running `RTCPeerConnection`).
- TOML - server config `server/config.example.toml`.
- YAML - CI workflow `.github/workflows/ci.yml`.

## Runtime

- Server: CPython 3.11+ on Linux with a systemd user session (unit `server/capture-streamd.service`, `ExecStart=/usr/bin/python3 %h/.local/lib/capture-stream/capture-streamd.py`, `Restart=on-failure`). `asyncio` runs the TCP control channel; plain `threading` runs the ffmpeg pipe readers, the video pacer and the UDP senders. Also runs on macOS with `--demo`.
- Server external binary: `ffmpeg` on PATH with `v4l2` and `pulse` inputs (`lavfi` for demo).
- Client: macOS 14+ (`platforms: [.macOS(.v14)]` in `client/Package.swift`, `LSMinimumSystemVersion` 14.0 in `client/Info.plist`), Apple Silicon assumed for hardware JPEG decode and MetalFX.
- Python: none. Standard library only; no `requirements.txt` or `pyproject.toml`.
- Swift: SwiftPM, no third-party dependencies, no `Package.resolved`.
- Lockfile: not applicable.

## Frameworks

- Python stdlib: `asyncio`, `socket`, `struct`, `subprocess`, `threading`, `argparse`, `logging`, `tomllib`, `collections`, `weakref`, `signal`, `statistics` (`server/capture-streamd.py`, `tools/probe.py`).
- ffmpeg (system binary) - capture, MJPEG passthrough (`-c:v copy`), PCM audio, demo generator (`testsrc2`, `sine`).
- SwiftUI / AppKit - UI (`Views.swift`, `SettingsView.swift`, `CaptureStreamApp.swift`).
- `VideoToolbox`, `CoreMedia`, `CoreVideo`, `ImageIO` - JPEG hardware decode (`VideoPipeline.swift`).
- `Metal`, `MetalFX`, `QuartzCore` - upscaling (`Upscaler.swift`).
- `AVFoundation` - audio playback (`AudioPlayer.swift`).
- `Network` (`NWConnection`) for TCP control and the HTTP offer POST (`StreamClient.swift`, `WebRTCBridge.swift`); BSD UDP sockets via `Darwin` (`UDPReceiver.swift`).
- `GameController`, `CoreHaptics` - controller input and rumble (`ControllerInput.swift`).
- `WebKit` - hidden `WKWebView` for WebRTC data channels (`WebRTCBridge.swift`).
- `os` - logging and `OSAllocatedUnfairLock`.
- Python `unittest` (stdlib) in `server/tests/` (about 23 test modules plus helpers `loader.py`, `control_harness.py`, `pace_evidence.py`). Run: `python3 -X dev -W error -m unittest discover -s server/tests -t server`. `-W error` turns warnings into failures; `server/tests/loader.py` provides strict test-case base classes that fail on leaked resources.
- XCTest, test target `CaptureStreamTests` in `client/Package.swift` (`path: "Tests/CaptureStreamTests"`, `resources: [.copy("Fixtures")]`, depends on the executable target). 10 test files; golden wire fixtures `client/Tests/CaptureStreamTests/Fixtures/video_packet.bin` and `audio_packet.bin` are read by both the Swift and Python suites (see `Fixtures/README.md`). Run: `cd client && swift test`; with ThreadSanitizer: `swift test --sanitize=thread`.
- `swift build -c release` via `client/make-app.sh`, which assembles `client/build/Capture Stream.app` and ad-hoc signs it (`codesign --force --sign -`).
- `server/install.sh` installs to `~/.local/lib/capture-stream`, config to `~/.config/capture-stream`, unit to `~/.config/systemd/user`.
- `tools/smoke.sh` - starts the demo server on free loopback ports, receives 5 s with `tools/probe.py`, passes only if complete video frames and audio arrived. Env: `PYTHON`, `SMOKE_TOML_EXTRA`.
- CI: `.github/workflows/ci.yml` (see Platform Requirements).

## Key Dependencies

- `ffmpeg` (system, unpinned) - sole media engine on the server; spawned from `Streamer` in `server/capture-streamd.py`.
- Apple VideoToolbox and MetalFX - decode and upscale; no fallback outside macOS 14+ beyond ImageIO decode and un-upscaled display.
- No third-party Swift or Python packages. Keep it that way (project constraint).
- GitHub Actions: `actions/checkout@v7`, `actions/setup-python@v7`.

## Configuration

- Server config: TOML at `~/.config/capture-stream/config.toml` (override with `--config`); defaults in `DEFAULT_CONFIG` in `server/capture-streamd.py`; template `server/config.example.toml`. `config.toml` is gitignored. Keys: `listen`, `control_port` (47100), `source` (`card`|`demo`), `video_device`, `audio_source`, `default_mode`, `pre_start`, `post_stop`, `pace` (bool, default true), `pace_fraction` (number above 0, at most 0.9, default 0.25), `pace_burst` (integer 1 to 64, default 4), and `[modes.*]` tables (`width`, `height`, `fps`). Invalid values raise `ConfigError` at load.
- Pacing: with `pace = true` the packets of a frame are spread in groups over up to `pace_fraction` of a frame interval (about 4 ms at 60 fps), trading delay for fewer Wi-Fi burst losses; groups are never closer than 1 ms (`MIN_PACE_GAP`).
- Server CLI flags: `--config`, `--demo`.
- Server constants (module top of `server/capture-streamd.py`): `PROTOCOL_VERSION = 1`, `MAX_DATAGRAM = 1400`, `PING_TIMEOUT = 3.0`, `NO_FRAMES_TIMEOUT = 4.0`, `HOOK_TIMEOUT = 15.0`, `KILL_WAIT = 5.0`, `SEND_TIMEOUT = 2.0`, `RESTART_DELAYS = (1.0, 2.0, 4.0)`, `RESTART_WINDOW = 60.0`, `MAX_FRAME_BUFFER` 16 MiB.
- Client settings: `UserDefaults` / `@AppStorage` (`host`, `mode`, `consoleHost`, `controllerEnabled`, `upscale`, plus `VideoSettings.Key.*` in `VideoSettings.swift`). Launch flags (`--connect`, `--mode`, `--controller <ip>`, `--upscale`, `--no-upscale`, `--show-stats`, `--log-stats`) are parsed in `CaptureStreamApp.swift`.
- Script env vars: `delay-compare.sh` uses `ROUNDS`, `RUN_SECONDS`, `DISCARD_SECONDS`, `BASE_TOML_EXTRA`, `NEW_TOML_EXTRA`, `REPORT_ONLY`, `SETTINGS`; `smoke.sh` uses `PYTHON`, `SMOKE_TOML_EXTRA`.
- No `.env` files.
- `client/Package.swift`, `client/Info.plist` (bundle id `io.github.dylenq.capture-stream`, version 0.3.0, build 3, `NSLocalNetworkUsageDescription`).
- `.github/workflows/ci.yml`.
- `.gitignore` excludes `.build/`, `build/`, `*.app`, `__pycache__/`, `config.toml`, `.swiftpm/`, `graphify-out/`.

## Platform Requirements

- macOS with Swift 5.10+ toolchain (Xcode) for the client and its tests; Python 3.11+ and ffmpeg for server, probe, tests needing the demo (`test_demo_integration.py`) and `tools/smoke.sh`.
- Server: Linux box with a systemd user session, a UVC MJPEG USB capture card (`/dev/video0`), PulseAudio or PipeWire, ffmpeg; `loginctl enable-linger` to run while logged out.
- Client: ad-hoc signed `.app` (not notarized), distributed through GitHub Releases.
- Site: GitHub Pages serving `docs/` (`docs/.nojekyll`, `docs/sitemap.xml`, `docs/robots.txt`).
- Job `server` on `ubuntu-24.04`, Python matrix 3.11 and 3.13, 15 min timeout: `py_compile` of `server/capture-streamd.py` and `tools/probe.py`, the unittest command above, `apt-get install ffmpeg`, then `PYTHON=python bash tools/smoke.sh`.
- Job `client` on `macos-15`, 20 min timeout, working directory `client`: `swift build -c release`, `swift test`, then `swift test --sanitize=thread` (blocking ThreadSanitizer step). Default Xcode 16.4 is assumed; the workflow comments say how to select a newer Xcode if the build needs one.
- `client/scripts/*.sh` are not run in CI.

<!-- GSD:stack-end -->

<!-- GSD:conventions-start source:CONVENTIONS.md -->

## Conventions

## Naming Patterns

- Swift: one primary type per file, UpperCamelCase, file named after it (`client/Sources/CaptureStream/StreamClient.swift`, `ConnectionMachine.swift`, `UDPReceiver.swift`). Topic-noun files hold groups (`Protocol.swift` holds `Wire`, `Views.swift` holds the SwiftUI views).
- Python: executables lowercase with hyphens (`server/capture-streamd.py`), single lowercase word for tools (`tools/probe.py`). Test modules `server/tests/test_<topic>.py`; shared helpers are plain modules (`loader.py`, `control_harness.py`).
- Shell: lowercase hyphenated (`tools/smoke.sh`, `client/scripts/e2e-reconnect.sh`, `client/scripts/delay-compare.sh`, `client/make-app.sh`, `server/install.sh`).
- Swift tests: `<Type>Tests.swift` in `client/Tests/CaptureStreamTests/`.
- Python: `snake_case`; leading underscore for private (`_send_frame`, `_video_loop`, `_warn_once`); lifecycle methods bare (`start`, `stop`, `alive`); async handlers plain verbs (`handle`, `shutdown`). Pure helpers are module-level functions (`split_frames`, `pace_plan`, `restart_delay`, `parse_hello`, `custom_mode`, `validate_config`, `load_config`).
- Swift: `lowerCamelCase`, `private` by default; the pure state machine handles events via `handle(_:now:)`.
- Python module constants `UPPER_SNAKE` in one block near the top of `server/capture-streamd.py` (`PROTOCOL_VERSION`, `MAX_DATAGRAM`, `PING_TIMEOUT`, `SEND_TIMEOUT`, `HOOK_TIMEOUT`, `KILL_WAIT`, `RESTART_DELAYS`, `RESTART_WINDOW`, `MIN_PACE_GAP`, `PACE_SPIN`). Each tunable gets a trailing comment with its unit or purpose (`KILL_WAIT = 5.0  # longest to wait for a child to disappear after SIGKILL before abandoning it`). Tests patch these by name, so keep them module-level, not buried in methods.
- Swift: units in the name (`captureMicros`, `audioDelayMs`, `receiveBufferBytes`); timing constants are `static let` on the owning type with a doc comment (`ConnectionMachine.watchdog`, `connectTimeout`, `handshakeTimeout`, `giveUpWindow`, `stableStreaming`).
- Short locals are fine in tight loops (`m`, `f`, `t`, `fd`, `buf`).
- Swift `UpperCamelCase`. Caseless `enum` as a namespace (`Wire`); nested `enum Key` for `UserDefaults` keys; `enum State/Event/Effect: Equatable` inside a state machine (`ConnectionMachine`); a small protocol where a test double is needed (`FrameUpscaling`).
- Python classes `UpperCamelCase` (`Streamer`, `Server`, `Session`, `FrameSlot`, `Counters`, `ConfigError`).

## Code Style

- No formatter or linter is configured. Match the surrounding file.
- Python: 4-space indent, double quotes, f-strings, lines to about 115 characters (one line over 115 in `server/capture-streamd.py`; do not add more). Hanging indent for wrapped calls.
- Swift: 4-space indent, K&R braces, double quotes, lines normally under 120 (17 lines in `client/Sources/CaptureStream/` exceed 120, mostly the shader string and doc comments; do not copy that). One-line `guard ... else { return }` is normal.
- Server stays standard library only; client stays dependency-free (`client/Package.swift` lists no packages).

## Import Organization

## Error Handling

- One bounded send path for control messages: `send(writer, obj)` waits for `drain()` for at most `SEND_TIMEOUT` (2 s), serialises sends per writer with a lock (two tasks inside `drain()` on one transport raise `AssertionError` on 3.11), aborts the transport and re-raises on timeout. Use `send` for anything that may wait; `queue_reply` for fire-and-forget (swallows `OSError`/`RuntimeError`); `send_quietly` when a stalled or gone client is to be skipped. Never call `writer.write` + `drain` directly.
- Errors reach the client as messages, not exceptions or silent closes: `{"type": "error", "message": ..., "fatal": True}` for fatal ones (failed start, unknown mode, bad port, shutting down, gave up after restarts), `{"type": "stopped", ...}` on takeover. Messages are short lowercase sentences without a trailing period (`unknown mode 4k`, `video_port must be a whole number from 1 to 65535`, `couldn't start ffmpeg: ...`, `capture restarted: <last stderr>`). A failed start leaves the connection usable (the client may send `ping` or another `hello`).
- Bad client input never raises: malformed JSON lines are skipped, over-size control lines drop the client with one warning, parsers return `None` (`custom_mode`) or an error reply (`parse_hello`).
- Config errors: `validate_config` raises `ConfigError` with a one-line message and nothing else; `run()` prints `capture-streamd: <message>` to stderr and `sys.exit(2)`, with no traceback, before any port is bound. `is_int` rejects `bool` on purpose. `load_config` is a plain loader (it does not validate); `main()` validates.
- Log once per stream: `Streamer._warn_once(kind, message, *args)` records `kind` in `self._warned`, so a dead socket logs one `video send failed` or `audio send failed`, one `overflow`, not one per datagram. Use it for anything inside the per-frame or per-datagram loops.
- Narrow `except` at I/O boundaries (`except OSError as e:`); log and keep going. Cleanup in `finally`; child processes get SIGTERM to the process group, SIGKILL after a timeout, and are abandoned after `KILL_WAIT` rather than waited on forever. Hooks run under `HOOK_TIMEOUT`; a hung hook is killed with its children and a failing hook never raises (`log.warning("%s hook timed out", name)`).
- Frame data is never queued: a one-frame slot (`FrameSlot`) holds the newest frame, the pacer takes it, an older frame is dropped whole and counted.
- Failures become state: `StreamClient.State.failed(String)`; non-fatal server problems set `warning`. The connection logic is the pure `ConnectionMachine` returning `[Effect]` (`ConnectionMachine.swift`); events carry the attempt `token` and a stale token is ignored; `StreamClient` performs the effects.
- Time comes in as an argument (`now:`), from a clock that keeps counting while the Mac sleeps (`StreamClient.clock`).
- Untrusted bytes are parsed by optional-returning functions (`Wire.parseVideo`, `Wire.parseAudio`); a malformed packet is dropped silently. Forged far-ahead frame IDs must not stall reassembly (`FrameAssembler`).
- `try?` only for best-effort setup (JSON, Metal); degrade, do not crash (Metal failure disables upscaling; hardware JPEG decode falls back to ImageIO after 3 consecutive failures; a decode call that fails drops the session and rebuilds it). No `fatalError` or `precondition`; force unwrap only on provably valid constants.

## Logging

- Server: `logging` with `log = logging.getLogger("capture-streamd")`, configured once in `main()` with `format="%(levelname)s %(message)s"` at `INFO`. `log.info` for lifecycle, `log.warning` for recoverable faults. Use `%s` arguments, not f-strings, in log calls. Config errors go to stderr via `print` and exit 2, not through `log`.
- Client: `print` for the opt-in `--log-stats` / state lines (`state: ...`, the stats line, `controller: ...`); `os` logging elsewhere. Stats lines are machine-read by `client/scripts/delay-compare.sh` (`video NNms`) and `client/scripts/e2e-reconnect.sh`; keep their text stable.
- `tools/probe.py` prints a fixed report format that `smoke.sh`, `pace_evidence.py` and `test_demo_integration.py` parse (`video: N`, `messages:`, `incomplete`, `missing`); keep the labels.

## Comments

- Comment why and the non-obvious constraint, in plain sentences: `# a frame that never ends must not grow the buffer without bound`, `# the lock is free: a takeover or a disconnect may run now`. Python trailing comments carry byte sizes and units (`# 20 bytes`).
- Mark test seams where they are declared (`# Test seams for the pacer: a clock, a wait that a new frame or a stop interrupts, and a yield.`, `self.sleep = asyncio.sleep  # test seam for the restart backoff`).
- State measured facts as measured and quote the number with its condition (the pacer's CPU cost, start-up drops, the packed buffer's worst case); commits `8686f45`, `aca9beb` and `235549e` corrected comments that overstated.
- Docstrings: every Python module has a top docstring (what it does, wire format or usage); classes and non-trivial helpers get one or two lines. Swift: `///` on types and non-obvious members, units and meaning stated; `// MARK: - Section` for long files.
- Wire-format changes are mirrored by hand in three places with matching comments: `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`; `server/tests/test_wire_golden.py` and the Swift `WireTests` fail if they drift from the fixtures.
- Prose: no emoji, no exclamation marks, no temporal language ("now", "no longer") in comments or docs.

## Function and Module Design

- Keep logic that can be pure pure: `split_frames`, `pace_plan`, `restart_delay`, `frame_loss` (probe), `FrameAssembler`, `ConnectionMachine`. Side effects live in thin wrappers (`Streamer`, `Server`, `StreamClient`).
- Time, sleeping and construction are injectable attributes with real defaults (`Server.sleep`, `Server.streamer_factory`, `Server.run_hook`, `Streamer.clock`, `pace_sleep`, `pace_yield`); Swift uses defaulted init parameters (`VideoPipeline`'s `frameHook`, `upscaler`, `showHook`, `decodeCall`).
- Threads: server shared state is touched by one writer (`Server.session` only on the event loop; counters single-writer). Client reassembly and decoder state belong to the `"video"` queue only; settings cross threads through locks (`OSAllocatedUnfairLock`, `NSLock`, `os_unfair_lock`); take the audio ring lock before the stats lock, never the reverse.
- Exports: Swift is a single module, internal visibility; mark things `private` unless a test or another type needs them (tests use `@testable import`). Python has no `__all__`; the server is a script with `run()` under `if __name__ == "__main__":`.
- No barrel files.

## Commit and Branch Style

## Prescriptive Summary

<!-- GSD:conventions-end -->

<!-- GSD:architecture-start source:ARCHITECTURE.md -->

## Architecture

## System Overview

```text

```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| `Server` | Control TCP loop, one `Session`, hooks, shutdown, `closing` flag, one `asyncio.Lock` over every start and stop | `server/capture-streamd.py` |
| `Session` | One client's stream: generation `gen`, owner writer, mode, ports, `Counters`, current `Streamer`, supervisor task, restart times | `server/capture-streamd.py` |
| `Counters` | `frame_id` and `audio_seq`; shared by successive Streamers of one session so a restart keeps counting | `server/capture-streamd.py` |
| `Streamer` | One ffmpeg process plus reader, stderr, and (when `pace`) pacer threads; owns the UDP socket | `server/capture-streamd.py` |
| `FrameSlot` | One-frame, newest-wins hand-off from video reader to pacer; counts `dropped` | `server/capture-streamd.py` |
| `pace_plan`, `restart_delay`, `parse_hello`, `validate_config`, `custom_mode`, `split_frames` | Pure helpers (no I/O), unit-tested directly | `server/capture-streamd.py` |
| `send` / `queue_reply` / `send_quietly` | The control-write paths: bounded and per-writer serialised / buffer only / swallow failure | `server/capture-streamd.py` |
| `Wire` | Packet layout, ports, `parseVideo`/`parseAudio`, `nowMicros()` | `client/Sources/CaptureStream/Protocol.swift` |
| `ConnectionMachine` | Pure reducer: `Event` + time in, `[Effect]` out; holds every reconnect, watchdog and give-up rule | `client/Sources/CaptureStream/ConnectionMachine.swift` |
| `StreamClient` | Main-actor shell: feeds events to the machine, performs effects (sockets, timers, audio, pipeline reset), publishes state | `client/Sources/CaptureStream/StreamClient.swift` |
| `UDPReceiver` | BSD UDP socket, `DispatchSourceRead` on a caller-supplied or private queue, drains the socket | `client/Sources/CaptureStream/UDPReceiver.swift` |
| `VideoPipeline` | Owns the serial `queue`; reassembly, decode, present, display layer enqueue/flush | `client/Sources/CaptureStream/VideoPipeline.swift` |
| `FrameAssembler` | Bounded single-buffer frame assembly with per-slice fallback, eviction and resync (struct, no locks) | `client/Sources/CaptureStream/FrameAssembler.swift` |
| `Upscaler` / `FrameUpscaling` / `InFlightCounter` | MetalFX and nearest-neighbour GPU scale with a cap of 2 frames in flight | `client/Sources/CaptureStream/Upscaler.swift` |
| `AudioPlayer` | Bounded PCM ring (20 ms target, 60 ms max), CoreAudio render callback | `client/Sources/CaptureStream/AudioPlayer.swift` |
| `StreamStats` | Lock-protected counters (dropped, incomplete, shown, delays, audio gaps) and `Snapshot` | `client/Sources/CaptureStream/StreamStats.swift` |
| `VideoSettings` | UserDefaults-backed picture settings and custom mode | `client/Sources/CaptureStream/VideoSettings.swift` |
| `ControllerLink`, `ControllerInput`, `WebRTCBridge` | Optional PS4 Control4Free feature (main actor); WebRTC through a hidden `WKWebView` | `client/Sources/CaptureStream/ControllerLink.swift`, `ControllerInput.swift`, `WebRTCBridge.swift` |
| Views and app | Scenes, `VideoView` layer host, stats overlay, launch flags | `client/Sources/CaptureStream/Views.swift`, `SettingsView.swift`, `CaptureStreamApp.swift` |
| `probe` | Headless test client; reports loss, fps, delay | `tools/probe.py` |

## Pattern Overview

- Nothing queues video. A frame is shown when complete or dropped; a late frame is dropped (`FrameAssembler.add`, `VideoPipeline.handle`). The only bounded buffers are: `FrameSlot` (one frame, newest wins), the Upscaler in-flight cap (2; over it the raw frame is shown), the audio ring (60 ms max).
- Server holds at most one session. A new valid `hello` replaces it; the old owner gets `{"type":"stopped"}` after the lock is released.
- Liveness is client-driven: client pings every 1 s, server drops the connection after `PING_TIMEOUT = 3.0` s of silence; client's watchdog is `ConnectionMachine.watchdog = 3` s without a pong.
- Server never trusts a client: `parse_hello` and `validate_config` return errors, never raise.
- Wire format v1 is duplicated by hand in `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`; golden tests pin it (`server/tests/test_wire_golden.py`, `client/Tests/CaptureStreamTests/WireTests.swift`, fixtures in `client/Tests/CaptureStreamTests/Fixtures/`).

## Layers

- Purpose: accept clients, validate requests, run start/stop transitions, supervise ffmpeg.
- Location: `server/capture-streamd.py` (`Server`, `Session`, `start_streamer`, `send`, `main`, `run`)
- Depends on: `Streamer`, config dict from `load_config`/`validate_config`.
- Used by: TCP clients.
- Purpose: supervise ffmpeg output and push datagrams.
- Location: `server/capture-streamd.py` (`Streamer`, `FrameSlot`, `split_frames`, `pace_plan`)
- Depends on: `ffmpeg` binary, one UDP socket shared by sender threads.
- Used by: `Server` through `start_streamer` (worker thread via `asyncio.to_thread`).
- Purpose: decide (`ConnectionMachine`) and perform (`StreamClient`) connect, handshake, ping, retry, give-up.
- Location: `client/Sources/CaptureStream/ConnectionMachine.swift`, `StreamClient.swift`
- Purpose: receive, reassemble, decode, upscale, display, play audio.
- Location: `client/Sources/CaptureStream/UDPReceiver.swift`, `VideoPipeline.swift`, `FrameAssembler.swift`, `Upscaler.swift`, `AudioPlayer.swift`, `StreamStats.swift`

## Data Flow

### Primary request path (connect and stream)

### Capture failure and restart (server)

### Teardown and takeover

- Client `bye`, EOF, ping silence, over-long control line: `Server.handle` `finally` -> `stop_session(owner=writer)`; only stops if that writer still owns the session.
- Another client connects: old owner receives `{"type":"stopped","reason":"another client connected"}`; client machine goes to `.failed("Streaming stopped: ...")` with no retry.
- Frozen card: `Server.check_frames` (per ping) sends a non-fatal `error`; client shows it as `StreamClient.warning`, stream stays up; the machine clears it on frames shown or after 5 s.
- SIGTERM/SIGINT: `main` closes the listener, `Server.shutdown` sets `closing`, stops the session (`post_stop`), closes every control writer. A second signal calls `Server.kill_streamer` and `os._exit(1)`.

### Client reconnect

- `.tcpClosed`, `.tcpFailed` or watchdog timeout while streaming -> `connectionEnded` -> `.reconnecting(attempt)` with `retryDelays` 0.5 s, 1 s, 2 s then 3 s; the give-up window is 30 s from first loss, reset after 10 s of stable streaming. Receivers and display stay up.
- A gap over 30 s between ticks (Mac slept) fails instead of reconnecting, so a sleeping Mac does not take the stream back from another client.
- Every event carries the attempt `token`; stale events are ignored in `ConnectionMachine.handle`.

## Threading Model

### Server (`server/capture-streamd.py`)

| Context | Owns / touches |
|---|---|
| asyncio loop (main thread, `asyncio.run(main())`) | All `Server` state: `session`, `next_gen`, `closing`, `writers`, `_tasks`; TCP reads/writes; hooks; `Session.restarts`; `Session.streamer` assignment |
| Shielded transition tasks (`_spawn` of `_start_transition`, `_stop_transition`) | Run on the loop under `Server.lock`; a cancelled caller cannot abandon a half-done start or stop (`asyncio.shield`) |
| One supervisor task per session (`Session.supervisor`) | Waits for ffmpeg exit, restarts, gives up. Cancelled by `_stop_locked` unless it is the current task |
| Worker thread from `asyncio.to_thread` | `Streamer.start`, `Streamer.stop`, `Streamer.wait_exit` (blocking); keeps the loop free |
| `_video_loop` reader thread | Blocking `os.read` on ffmpeg stdout; owns and closes that stream; `split_frames`; writes `Counters.frame_id`; `FrameSlot.put` (pace) or `_send_frame` (no pace); writes `buffer_peak` |
| `_pace_loop` thread (only when `pace`) | The only video sender when pacing: `FrameSlot.take`, `pace_plan`, `_wait_until`, `sendmsg`; writes `frames_sent`, `last_frame_time` |
| `_audio_loop` reader thread | Blocking `os.read` on the audio pipe; owns and closes it; `sock.sendto`; writes `Counters.audio_seq` |
| `_stderr_loop` drain thread | Reads ffmpeg stderr so a full pipe never stalls ffmpeg; owns and closes it; fills `stderr_tail` (last 10 lines) |
| ffmpeg child (`start_new_session=True`) | Own process group; ended by `os.killpg` |
- `Server.lock` (`asyncio.Lock`): held across every start and stop and across supervisor decisions; never re-entered. Only transitions assign `Server.session`. Supervisor sleeps and `send_quietly` calls happen with it released so a stalled client cannot hold a transition up.
- `_send_locks` (`WeakKeyDictionary` of per-writer `asyncio.Lock`): `send` serialises drains on one transport (two concurrent `drain()` calls assert on Python 3.11) and bounds each send to `SEND_TIMEOUT` 2 s; a timeout aborts the transport and raises.
- `FrameSlot._cond` (`threading.Condition`): guards the single item, `_closed`, `dropped`; `wake` (`threading.Event`) is set under that lock by `put` and `close`, cleared by `take`.
- `start_streamer`'s local `threading.Lock`: settles which side stops a streamer when a start is cancelled mid-flight.
- `Streamer.stopping` (`threading.Event`): cooperative stop for all threads.
- Nothing queues video. `FrameSlot` holds one frame; a waiting frame is dropped whole when a newer one arrives. Never add a deque or queue between reader and sender.
- Reader threads never wait on the pacer: `FrameSlot.put` never blocks and the video reader must not take a lock the pacer holds.
- Each descriptor is closed by the thread that uses it (`stream.close()` in the `finally` of `_video_loop`, `_audio_loop`, `_stderr_loop`). `Streamer.start` closes only streams not yet handed to a thread. `Streamer._release` order is fixed: `stopping.set()`, `slot.close()`, `_terminate()` (SIGTERM then SIGKILL to the group), join threads (2 s), then `sock.close()` last, so no sender is in `sendmsg` when the socket closes.
- With `pace` on the pacer is the only video sender; `_video_loop` must not also send.
- `_end_after_pacer_failure` only signals (closes slot, SIGKILLs the group); it must not join itself or take a lock `_release` holds. The supervisor then restarts.
- Control writes go through `send` (bounded) or `queue_reply` (buffer only). The `ok` reply is queued while `Server.lock` is held so a takeover's `stopped` can never overtake it.
- `frames_sent`, `last_frame_time`, `buffer_peak` are plain attributes with one writer thread; the loop reads them for `check_frames` only (advisory).
- Stop and start run via `_spawn` + `asyncio.shield`; do not `await` them unshielded from a handler that can be cancelled.

### Client (`client/Sources/CaptureStream/`)

| Context | Owns / touches |
|---|---|
| Main actor | `StreamClient` (all state, `ConnectionMachine`, `retry` work item), `ControllerLink`, `ControllerInput`, `WebRTCBridge`, SwiftUI; `UserDefaults.didChangeNotification` observer (`queue: .main`) -> `VideoPipeline.loadSettings`; `VideoView.layout` -> `VideoPipeline.setViewPixelSize` |
| `"control"` queue (`.userInitiated`, `StreamClient.controlQueue`) | `NWConnection` callbacks and the 1 s `DispatchSourceTimer`. Each stamps the arrival time with `StreamClient.clock()` and hops to main with the token; nothing else runs here |
| `VideoPipeline.queue` (`"video"`, serial, `.userInteractive`) | All reassembly and decode state: `assembler` (`FrameAssembler`), `session`, `jpegFormat`, `size`, `hardwareFailures`, `useSoftwareDecoder`, `generation`, `presentedSeq`, `shownSeq`; `UDPReceiver` for video runs here; `renderer.enqueue` and `renderer.flush`; `reset` hops here |
| VideoToolbox thread | The output handler only stores `(status, image)` in a local `OSAllocatedUnfairLock` box; `decodeAndShow` on the video queue reads it after `VTDecompressionSessionDecodeFrame` returns |
| Metal completion thread | `Upscaler` completion calls `showLater`, which does `queue.async` back to the video queue, re-checks `generation` and `seq > shownSeq`, then `show` and `stats.frameShown` |
| `"audio"` queue (`.userInteractive`) | `UDPReceiver` for audio, `Wire.parseAudio`, `AudioPlayer.handle` |
| CoreAudio real-time thread | `AudioPlayer.render` (`AVAudioSourceNode` block) |
| Global queue / `Atomic` guard | `WebRTCBridge.postOffer` callbacks |
- `VideoPipeline.state` (`OSAllocatedUnfairLock<PictureState>`): `settings`, `viewPixels`, `status`, `nextDue` (fps cap); written from main, read on the video queue.
- `Upscaler.lock` (`NSLock`): serialises `upscale` and guards config, pools, scaler, scratch. `InFlightCounter` has its own `OSAllocatedUnfairLock` so the GPU completion handler never waits behind an `upscale` call still encoding; `isBusy` reads it without `Upscaler.lock`.
- `AudioPlayer.lock` (`os_unfair_lock`): ring indices, `buffered`, `priming`, `lastSequence`. Lock order: ring lock, then `StreamStats` lock (`addAudioGap`, `addAudioSkip` inside `handle`); never take the ring lock while holding the stats lock.
- `StreamStats.lock` (`OSAllocatedUnfairLock`): all counters; called from the video queue, audio queue and main.
- `FrameAssembler` and `ConnectionMachine` take no locks: the first is video-queue-only, the second main-actor-only.
- Nothing queues video. The re-dispatch in `present` (`showLater`) moves one decoded frame; it is not a frame queue. Late or older frames are dropped (`FrameAssembler.add`, `shownSeq` check).
- `renderer.enqueue` and `renderer.flush` happen only on the video queue; `renderer` is fetched once in `VideoPipeline.init` on the main thread.
- Every other thread reaches reassembly and decoder state by hopping to `VideoPipeline.queue` (`reset` does this). Work finishing on another thread must re-check `generation` before showing.
- `VTDecompressionSessionDecodeFrame` keeps `flags: []`; the output handler must stay a box-fill. An async or temporal flag would leave the box empty on return and silently drop frames.
- The video receiver must keep running on `VideoPipeline.queue` (passed as `queue:` to `UDPReceiver`).
- Do not take a lock or allocate in `AudioPlayer.render` beyond the ring lock.
- `ConnectionMachine` stays pure: no sockets, timers or clocks; time arrives as `now` from a clock that counts through sleep (`StreamClient.clock`, `CLOCK_MONOTONIC`). Add reconnect rules there, effects in `StreamClient.perform`.
- Timestamp events where they arrive (`controlQueue`), not where the main thread gets to them.

## Key Abstractions

- Purpose: a JPEG sliced into 1380-byte payloads (`VIDEO_PAYLOAD` / `Wire.videoPayloadSize`), 20-byte header with `frame_id`, `index`, `count`, `capture_us`.
- Examples: `server/capture-streamd.py` `Streamer._send_datagrams`, `client/Sources/CaptureStream/FrameAssembler.swift`.
- Pattern: drop-on-loss, wrapping `UInt32` frame IDs compared by wrapping distance.
- Single buffer at `index * videoPayloadSize` while every slice conforms; one `Data` per slice after the first non-conforming slice (never moves back).
- Bounds: `maxSlices` 4096, `maxPartials` 8; eviction prefers partials far ahead of the last shown, then longest idle; evicted IDs remembered (16) so late slices do not take a slot.
- Resync: a frame ID more than `restartGap` 600 behind, or `lateResyncFrames` 30 late frames in a row, forgets the numbering.
- Reports `skipped` (frame IDs never completed, capped at 4096) and `incomplete` (partials given up on) in `Completed`; `StreamStats` shows them as dropped and incomplete.

## Entry Points

- Location: `server/capture-streamd.py` (`run()` -> `asyncio.run(main())`; `python3 capture-streamd.py [--config PATH] [--demo]`)
- Triggers: systemd user unit `server/capture-streamd.service` (installed by `server/install.sh`) or manual run. `ConfigError` exits with status 2 and one line on stderr.
- Location: `client/Sources/CaptureStream/CaptureStreamApp.swift` (`@main CaptureStreamApp`, `applyLaunchArguments`, `AppDelegate`)
- Flags: `--connect <host> [--mode m]`, `--controller <ip>`, `--upscale`/`--no-upscale`, `--show-stats`, `--log-stats`.

## Architectural Constraints

- **Threading:** see Threading Model. Server is asyncio plus 3 reader/drain threads and an optional pacer thread per Streamer; client media runs off the main actor on the video and audio queues.
- **Global state:** server module level has only `log`, `DEFAULT_CONFIG`, `_send_locks`. `load_config` copies `modes` so `DEFAULT_CONFIG` is never mutated; a config `[modes]` table adds to or replaces built-in modes by name. Client: `UserDefaults.standard` is shared; singletons are `@StateObject`s of `CaptureStreamApp`.
- **Fixed ports:** client binds UDP 47101/47102 with `SO_REUSEADDR` (`Wire.videoPort/audioPort`); one stream per Mac. Server sends to the TCP peer's IP, so NAT between hosts breaks it. `hello` may name other ports (`parse_hello` accepts 1-65535).
- **Protocol:** version byte is 1 on both sides; neither side checks it on receive.
- **MTU:** datagrams capped at 1400 B (`MAX_DATAGRAM`); no FEC or retransmit.
- **Pacing:** `capture_us` is stamped on the reader thread before pacing, so reported delay includes pacing time (up to `pace_fraction` of a frame interval). `pace_plan` never spaces groups closer than `MIN_PACE_GAP` 1 ms.
- **Clock sync:** delay figures use wall clocks plus the ping/pong offset (`StreamStats.setClockOffset`); only meaningful after the first pong.
- **Control line size:** a control line over the asyncio reader limit drops only that client (`ValueError` in `serve_client`).
- **Circular imports:** none (single Swift module, single-file Python).

## Anti-Patterns

### Adding a queue to the video path

### Touching video state or the renderer off the video queue

### Reconnect logic in `StreamClient`

### Closing a stream or socket from another thread

### Duplicated wire constants

## Error Handling

- Server: `parse_hello` returns `(None, message)`; non-fatal `{"type":"error"}` for a bad hello keeps the connection; `fatal: true` ends the client's session. Control-send failure is `OSError`/`TimeoutError`, caught in `Server.handle`. Hooks time out after `HOOK_TIMEOUT` and are SIGKILLed by group. `Streamer.start` cleans up fully on failure.
- Client: `ConnectionMachine` turns failures into `.failed(message)` or `.reconnecting`; `StreamClient.perform` returns a message for local failures (ports, audio) which becomes `.localFailure`. Hardware decode falls back to ImageIO after 3 consecutive failures; a failed decode call invalidates the session so the next frame rebuilds it. `Upscaler.upscale` returns `false` and the frame is shown raw.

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
