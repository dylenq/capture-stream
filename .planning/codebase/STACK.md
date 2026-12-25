---
last_mapped_commit: 8bd1e3836211766a6f60a18f1e81322a568ec9dd
last_mapped_at: 2026-11-29
---
# Technology Stack

**Analysis Date:** 2026-11-29

## Languages

**Primary:**
- Python 3.11+ - Linux streaming server `server/capture-streamd.py`, diagnostic client `tools/probe.py`, and the server test suite `server/tests/`. 3.11 is a hard minimum (`tomllib`); `server/install.sh` checks it. CI runs 3.11 and 3.13.
- Swift 5.10 (`swift-tools-version:5.10` in `client/Package.swift`) - macOS client in `client/Sources/CaptureStream/*.swift` (16 files: SwiftUI, `@MainActor` classes, non-isolated media classes) and its tests in `client/Tests/CaptureStreamTests/`.

**Secondary:**
- Bash - `server/install.sh` (systemd user-service installer), `client/make-app.sh` (app bundle), `tools/smoke.sh` (demo smoke test), `client/scripts/delay-compare.sh` (delay comparison of two client builds), `client/scripts/e2e-reconnect.sh` (end-to-end reconnect check).
- HTML/CSS/JS - static site `docs/index.html`; JS also embedded as a string in `client/Sources/CaptureStream/WebRTCBridge.swift` (hidden `WKWebView` running `RTCPeerConnection`).
- TOML - server config `server/config.example.toml`.
- YAML - CI workflow `.github/workflows/ci.yml`.

## Runtime

**Environment:**
- Server: CPython 3.11+ on Linux with a systemd user session (unit `server/capture-streamd.service`, `ExecStart=/usr/bin/python3 %h/.local/lib/capture-stream/capture-streamd.py`, `Restart=on-failure`). `asyncio` runs the TCP control channel; plain `threading` runs the ffmpeg pipe readers, the video pacer and the UDP senders. Also runs on macOS with `--demo`.
- Server external binary: `ffmpeg` on PATH with `v4l2` and `pulse` inputs (`lavfi` for demo).
- Client: macOS 14+ (`platforms: [.macOS(.v14)]` in `client/Package.swift`, `LSMinimumSystemVersion` 14.0 in `client/Info.plist`), Apple Silicon assumed for hardware JPEG decode and MetalFX.

**Package Manager:**
- Python: none. Standard library only; no `requirements.txt` or `pyproject.toml`.
- Swift: SwiftPM, no third-party dependencies, no `Package.resolved`.
- Lockfile: not applicable.

## Frameworks

**Core:**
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

**Testing:**
- Python `unittest` (stdlib) in `server/tests/` (about 23 test modules plus helpers `loader.py`, `control_harness.py`, `pace_evidence.py`). Run: `python3 -X dev -W error -m unittest discover -s server/tests -t server`. `-W error` turns warnings into failures; `server/tests/loader.py` provides strict test-case base classes that fail on leaked resources.
- XCTest, test target `CaptureStreamTests` in `client/Package.swift` (`path: "Tests/CaptureStreamTests"`, `resources: [.copy("Fixtures")]`, depends on the executable target). 10 test files; golden wire fixtures `client/Tests/CaptureStreamTests/Fixtures/video_packet.bin` and `audio_packet.bin` are read by both the Swift and Python suites (see `Fixtures/README.md`). Run: `cd client && swift test`; with ThreadSanitizer: `swift test --sanitize=thread`.

**Build/Dev:**
- `swift build -c release` via `client/make-app.sh`, which assembles `client/build/Capture Stream.app` and ad-hoc signs it (`codesign --force --sign -`).
- `server/install.sh` installs to `~/.local/lib/capture-stream`, config to `~/.config/capture-stream`, unit to `~/.config/systemd/user`.
- `tools/smoke.sh` - starts the demo server on free loopback ports, receives 5 s with `tools/probe.py`, passes only if complete video frames and audio arrived. Env: `PYTHON`, `SMOKE_TOML_EXTRA`.
- CI: `.github/workflows/ci.yml` (see Platform Requirements).

## Key Dependencies

**Critical:**
- `ffmpeg` (system, unpinned) - sole media engine on the server; spawned from `Streamer` in `server/capture-streamd.py`.
- Apple VideoToolbox and MetalFX - decode and upscale; no fallback outside macOS 14+ beyond ImageIO decode and un-upscaled display.
- No third-party Swift or Python packages. Keep it that way (project constraint).

**Infrastructure:**
- GitHub Actions: `actions/checkout@v7`, `actions/setup-python@v7`.

## Configuration

**Environment:**
- Server config: TOML at `~/.config/capture-stream/config.toml` (override with `--config`); defaults in `DEFAULT_CONFIG` in `server/capture-streamd.py`; template `server/config.example.toml`. `config.toml` is gitignored. Keys: `listen`, `control_port` (47100), `source` (`card`|`demo`), `video_device`, `audio_source`, `default_mode`, `pre_start`, `post_stop`, `pace` (bool, default true), `pace_fraction` (number above 0, at most 0.9, default 0.25), `pace_burst` (integer 1 to 64, default 4), and `[modes.*]` tables (`width`, `height`, `fps`). Invalid values raise `ConfigError` at load.
- Pacing: with `pace = true` the packets of a frame are spread in groups over up to `pace_fraction` of a frame interval (about 4 ms at 60 fps), trading delay for fewer Wi-Fi burst losses; groups are never closer than 1 ms (`MIN_PACE_GAP`).
- Server CLI flags: `--config`, `--demo`.
- Server constants (module top of `server/capture-streamd.py`): `PROTOCOL_VERSION = 1`, `MAX_DATAGRAM = 1400`, `PING_TIMEOUT = 3.0`, `NO_FRAMES_TIMEOUT = 4.0`, `HOOK_TIMEOUT = 15.0`, `KILL_WAIT = 5.0`, `SEND_TIMEOUT = 2.0`, `RESTART_DELAYS = (1.0, 2.0, 4.0)`, `RESTART_WINDOW = 60.0`, `MAX_FRAME_BUFFER` 16 MiB.
- Client settings: `UserDefaults` / `@AppStorage` (`host`, `mode`, `consoleHost`, `controllerEnabled`, `upscale`, plus `VideoSettings.Key.*` in `VideoSettings.swift`). Launch flags (`--connect`, `--mode`, `--controller <ip>`, `--upscale`, `--no-upscale`, `--show-stats`, `--log-stats`) are parsed in `CaptureStreamApp.swift`.
- Script env vars: `delay-compare.sh` uses `ROUNDS`, `RUN_SECONDS`, `DISCARD_SECONDS`, `BASE_TOML_EXTRA`, `NEW_TOML_EXTRA`, `REPORT_ONLY`, `SETTINGS`; `smoke.sh` uses `PYTHON`, `SMOKE_TOML_EXTRA`.
- No `.env` files.

**Build:**
- `client/Package.swift`, `client/Info.plist` (bundle id `io.github.dylenq.capture-stream`, version 0.3.0, build 3, `NSLocalNetworkUsageDescription`).
- `.github/workflows/ci.yml`.
- `.gitignore` excludes `.build/`, `build/`, `*.app`, `__pycache__/`, `config.toml`, `.swiftpm/`, `graphify-out/`.

## Platform Requirements

**Development:**
- macOS with Swift 5.10+ toolchain (Xcode) for the client and its tests; Python 3.11+ and ffmpeg for server, probe, tests needing the demo (`test_demo_integration.py`) and `tools/smoke.sh`.

**Production:**
- Server: Linux box with a systemd user session, a UVC MJPEG USB capture card (`/dev/video0`), PulseAudio or PipeWire, ffmpeg; `loginctl enable-linger` to run while logged out.
- Client: ad-hoc signed `.app` (not notarized), distributed through GitHub Releases.
- Site: GitHub Pages serving `docs/` (`docs/.nojekyll`, `docs/sitemap.xml`, `docs/robots.txt`).

**CI (`.github/workflows/ci.yml`, triggers: push to `main`, pull requests; `permissions: contents: read`):**
- Job `server` on `ubuntu-24.04`, Python matrix 3.11 and 3.13, 15 min timeout: `py_compile` of `server/capture-streamd.py` and `tools/probe.py`, the unittest command above, `apt-get install ffmpeg`, then `PYTHON=python bash tools/smoke.sh`.
- Job `client` on `macos-15`, 20 min timeout, working directory `client`: `swift build -c release`, `swift test`, then `swift test --sanitize=thread` (blocking ThreadSanitizer step). Default Xcode 16.4 is assumed; the workflow comments say how to select a newer Xcode if the build needs one.
- `client/scripts/*.sh` are not run in CI.

---

*Stack analysis: 2026-11-29*
