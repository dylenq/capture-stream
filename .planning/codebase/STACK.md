---
last_mapped_commit: 88830dc4d94b660e01c61e5b40a5941a3bb0e533
last_mapped_at: 2026-11-29
---
# Technology Stack

**Analysis Date:** 2026-11-29

## Languages

**Primary:**
- Python 3.11+ - Linux streaming server `server/capture-streamd.py` (needs `tomllib`, so 3.11 is a hard minimum; checked in `server/install.sh`) and the diagnostic client `tools/probe.py`
- Swift 5.10 (swift-tools-version) - macOS client in `client/Sources/CaptureStream/*.swift` (14 files, SwiftUI + `@MainActor` classes)

**Secondary:**
- Bash - `server/install.sh` (systemd user-service installer), `client/make-app.sh` (app bundle builder)
- HTML/CSS/JS (inline) - static site `docs/index.html`; JS also embedded as a string in `client/Sources/CaptureStream/WebRTCBridge.swift` (hidden WKWebView page running `RTCPeerConnection`)
- TOML - server config `server/config.example.toml`

## Runtime

**Environment:**
- Server: CPython 3.11+ on Linux with systemd (user unit `server/capture-streamd.service`, runs `/usr/bin/python3`). Uses `asyncio` for the TCP control channel and plain `threading` for ffmpeg pipe readers/UDP senders.
- Server external binary: `ffmpeg` on PATH built with `v4l2` and `pulse` inputs (`lavfi` for demo mode).
- Client: macOS 14+ (`platforms: [.macOS(.v14)]` in `client/Package.swift`, `LSMinimumSystemVersion` 14.0 in `client/Info.plist`), Apple Silicon (hardware JPEG decode, MetalFX).

**Package Manager:**
- Python: none (standard library only; no `requirements.txt`/`pyproject.toml`)
- Swift: SwiftPM, no third-party dependencies, no `Package.resolved`
- Lockfile: not applicable

## Frameworks

**Core:**
- SwiftUI / AppKit - macOS UI (`Views.swift`, `SettingsView.swift`, `CaptureStreamApp.swift`)
- Python stdlib `asyncio`, `socket`, `struct`, `subprocess`, `argparse`, `logging`, `tomllib` - server (`server/capture-streamd.py`)
- ffmpeg (system binary) - capture, MJPEG passthrough (`-c:v copy`), PCM audio, demo generator (`testsrc2`, `sine`)

**Apple frameworks (imported in client):**
- `VideoToolbox`, `CoreMedia`, `CoreVideo`, `ImageIO` - JPEG hardware decode (`VideoPipeline.swift`)
- `Metal`, `MetalFX`, `QuartzCore` - spatial upscaling (`Upscaler.swift`)
- `AVFoundation` - audio playback (`AudioPlayer.swift`)
- `Network` - `NWConnection` TCP control and HTTP offer POST (`StreamClient.swift`, `WebRTCBridge.swift`); raw BSD UDP sockets via `Darwin` (`UDPReceiver.swift`)
- `GameController`, `CoreHaptics` - controller input and rumble (`ControllerInput.swift`)
- `WebKit` - hidden `WKWebView` supplies WebRTC data channels (`WebRTCBridge.swift`)
- `os` - logging

**Testing:**
- None detected (no test targets, no test files)

**Build/Dev:**
- `swift build -c release` via `client/make-app.sh`; assembles `client/build/Capture Stream.app`, ad-hoc signed with `codesign --sign -`
- `server/install.sh` - installs to `~/.local/lib/capture-stream`, config to `~/.config/capture-stream`, unit to `~/.config/systemd/user`

## Key Dependencies

**Critical:**
- `ffmpeg` (system, unpinned) - sole media engine on server; spawned in `Streamer.start()` in `server/capture-streamd.py`
- Apple VideoToolbox/MetalFX - decode and upscale; no fallback outside macOS 14+

**Infrastructure:**
- No third-party Swift or Python packages. Project intentionally stays dependency-free (README: "Python standard library on the server and no dependencies on the Mac").

## Configuration

**Environment:**
- Server config: TOML at `~/.config/capture-stream/config.toml` (override with `--config`); defaults in `DEFAULT_CONFIG` in `server/capture-streamd.py`; template `server/config.example.toml`. Keys: `listen`, `control_port` (47100), `source` (`card`|`demo`), `video_device`, `audio_source`, `default_mode`, `pre_start`, `post_stop`, `[modes.*]`. `config.toml` is gitignored.
- CLI flags server: `--config`, `--demo`.
- Client settings: `UserDefaults`/`@AppStorage` (keys `host`, `mode`, `consoleHost`, `controllerEnabled`, `upscale`, plus `VideoSettings.Key.*` in `VideoSettings.swift`). Launch flags documented in `README.md` (`--mode`, `--controller <ip>`, `--upscale`, `--no-upscale`, `--show-stats`, `--log-stats`), parsed in `CaptureStreamApp.swift`.
- No `.env` files detected.

**Build:**
- `client/Package.swift`, `client/Info.plist` (bundle id `io.github.dylenq.capture-stream`, version 0.3.0, build 3, `NSLocalNetworkUsageDescription`)
- No CI configuration (`.github/` absent)

## Platform Requirements

**Development:**
- macOS with Swift 5.10+ toolchain (Xcode CLT) for the client; any Python 3.11+ for server/probe; ffmpeg for running the server

**Production:**
- Server: Linux box with systemd user session, a UVC MJPEG USB capture card (`/dev/video0`), PulseAudio/PipeWire, ffmpeg; `loginctl enable-linger` for running while logged out
- Client: distributed as ad-hoc signed `.app` via GitHub Releases (not notarized)
- Site: GitHub Pages serving `docs/` (`docs/.nojekyll`, canonical `https://dylenq.github.io/capture-stream/`)

---

*Stack analysis: 2026-11-29*
