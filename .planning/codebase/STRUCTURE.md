---
last_mapped_commit: 88830dc4d94b660e01c61e5b40a5941a3bb0e533
last_mapped_at: 2026-11-29
---
# Codebase Structure

**Analysis Date:** 2026-11-29

## Directory Layout

```
capture-stream/
├── client/                         # macOS 14 SwiftUI app (SwiftPM, no dependencies)
│   ├── Package.swift               # swift-tools 5.10, one executableTarget "CaptureStream"
│   ├── Info.plist                  # bundle metadata copied into the .app
│   ├── make-app.sh                 # release build + .app bundle + ad-hoc codesign -> client/build/
│   └── Sources/CaptureStream/      # all app code, flat, one module
├── server/                         # Linux streaming daemon (Python 3.11 stdlib only)
│   ├── capture-streamd.py          # entire server (asyncio control + sender threads + ffmpeg)
│   ├── config.example.toml         # copied to ~/.config/capture-stream/config.toml
│   ├── capture-streamd.service     # systemd user unit
│   └── install.sh                  # installs to ~/.local/lib/capture-stream + enables the unit
├── tools/
│   └── probe.py                    # headless test client (same wire protocol)
├── docs/                           # static GitHub Pages site
│   ├── index.html, robots.txt, sitemap.xml, .nojekyll
│   └── images/                     # screenshots, diagram.svg, social-preview.{png,svg}
├── .planning/codebase/             # GSD codebase maps (this directory)
├── README.md                       # user documentation (setup, FAQ, controller feature)
├── LICENSE
└── .gitignore                      # .build/, build/, *.app, config.toml, .swiftpm/, __pycache__/
```

`client/Sources/CaptureStream/` contents:

```
CaptureStreamApp.swift   # @main App, scenes, Stream menu, launch flags, AppDelegate
Views.swift              # ContentView, connect/stream views, StatsOverlay, VideoView (NSViewRepresentable), fullscreen helpers
SettingsView.swift       # Settings window (@AppStorage bound to VideoSettings.Key)
VideoSettings.swift      # UserDefaults keys, UpscaleTarget, ScalingFilter, customMode()
StreamClient.swift       # @MainActor session: TCP control, receivers, ping, stats snapshot
UDPReceiver.swift        # BSD UDP socket + DispatchSourceRead
Protocol.swift           # Wire: ports, header sizes, parseVideo/parseAudio, nowMicros()
VideoPipeline.swift      # reassembly, VideoToolbox/ImageIO decode, present, display layer
Upscaler.swift           # MetalFX + CAS sharpen + nearest-neighbour (Metal shader source inline)
AudioPlayer.swift        # PCM ring buffer + AVAudioEngine source node
StreamStats.swift        # thread-safe counters and Snapshot
ControllerLink.swift     # Control4Free protocol over WebRTC data channels (@MainActor)
ControllerInput.swift    # GameController -> PadState, haptics, light bar (@MainActor)
WebRTCBridge.swift       # hidden WKWebView with inline JS page; postOffer HTTP helper
```

## Directory Purposes

**`client/Sources/CaptureStream/`:**
- Purpose: the whole Mac app; flat layout, one type family per file.
- Contains: Swift sources only. Metal shaders and the WebRTC HTML/JS are inline string literals in `Upscaler.swift` and `WebRTCBridge.swift`.
- Key files: `StreamClient.swift` (orchestration), `VideoPipeline.swift` (hot path), `Protocol.swift` (wire format).

**`server/`:**
- Purpose: everything deployed to the Linux host.
- Contains: single Python script, config template, systemd unit, installer.
- Key files: `server/capture-streamd.py`.

**`tools/`:**
- Purpose: developer utilities that are not shipped with either product.
- Key files: `tools/probe.py` (run against a server without the Mac app).

**`docs/`:**
- Purpose: marketing/landing site served by GitHub Pages; no build step.
- Key files: `docs/index.html`, `docs/images/diagram.svg`.

## Key File Locations

**Entry Points:**
- `server/capture-streamd.py`: `main()` at the bottom, `asyncio.run(main())`.
- `client/Sources/CaptureStream/CaptureStreamApp.swift`: `@main CaptureStreamApp`.
- `tools/probe.py`: `main()`.

**Configuration:**
- `server/config.example.toml`: server settings template (real `config.toml` is gitignored).
- `client/Package.swift`, `client/Info.plist`: build and bundle config.
- `client/Sources/CaptureStream/VideoSettings.swift`: client runtime settings keys.

**Core Logic:**
- `server/capture-streamd.py`: `Streamer` (media), `Server` (control).
- `client/Sources/CaptureStream/VideoPipeline.swift`, `AudioPlayer.swift`, `Upscaler.swift`, `StreamClient.swift`.

**Wire protocol (keep in sync):**
- `server/capture-streamd.py` (top docstring + `VIDEO_HEADER`/`AUDIO_HEADER`), `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`.

**Testing:**
- Not detected: no test targets, no `Tests/` directory, no Python tests. Manual verification uses `python3 server/capture-streamd.py --demo` plus `tools/probe.py`, or the app's `--log-stats` / `--show-stats` flags.

## Naming Conventions

**Files:**
- Swift: `UpperCamelCase.swift`, named after the primary type (`VideoPipeline.swift`); multi-type files are named for the feature (`Views.swift`, `Protocol.swift`).
- Python: kebab-case script `capture-streamd.py`; tool scripts lowercase `probe.py`.
- Config/ops files: `kebab-case` with purpose extension (`capture-streamd.service`, `config.example.toml`).

**Code:**
- Swift: `UpperCamelCase` types, `lowerCamelCase` members, `// MARK: -` sections in long files; `@MainActor final class ...: ObservableObject` for UI-facing state.
- Python: `snake_case` functions, `UpperCamelCase` classes, `UPPER_SNAKE` module constants, private methods prefixed `_`.
- Control-channel JSON: `{"type": "<lowercase>"}` messages, `snake_case` keys (`video_port`, `server_t`).

## Where to Add New Code

**New client UI (view, overlay, menu item):**
- Views: `client/Sources/CaptureStream/Views.swift` (or a new `UpperCamelCase.swift` beside it if it grows); menu commands in `CaptureStreamApp.swift`.
- New setting: add a key in `VideoSettings.Key`, field in `VideoSettings` + `load()`, control in `SettingsView.swift`; `VideoPipeline.loadSettings` picks it up via `UserDefaults.didChangeNotification`.

**New control-channel message:**
- Server: add a branch in `Server.serve_client` in `server/capture-streamd.py`.
- Client: add a case in `StreamClient.handle(_:_:)`; update `tools/probe.py` if the probe should understand it.

**New media processing stage (client):**
- Add a non-isolated class in `client/Sources/CaptureStream/`, give it its own lock or serial queue, and call it from `VideoPipeline.present` or `AudioPlayer.handle`. Never run it on the main actor.

**New packet field or protocol change:**
- Edit all three: `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`; bump `PROTOCOL_VERSION` / `Wire.version` and document it in the `server/capture-streamd.py` header docstring and `README.md`.

**New server option:**
- Add a default to `DEFAULT_CONFIG` and a commented entry in `server/config.example.toml`; read it in `Streamer`/`Server` via `self.config[...]`.

**New controller feature:**
- Protocol handling in `ControllerLink.swift`, hardware access in `ControllerInput.swift`, JS-side changes in the `page` string in `WebRTCBridge.swift`. Keep all three `@MainActor`.

**Utilities / dev tools:** `tools/` (Python, stdlib only, like the server).

**Docs / site:** `docs/index.html` and `docs/images/`; user-facing documentation also in `README.md`.

**Tests (none exist yet):** if added, put Swift tests in `client/Tests/CaptureStreamTests/` with a `.testTarget` in `client/Package.swift` (the executable target must be split into a library target to be importable), and Python tests in `server/tests/` or `tools/` using `unittest` to preserve the stdlib-only rule.

## Special Directories

**`client/build/` and `client/.build/`:**
- Purpose: `make-app.sh` output and SwiftPM build cache.
- Generated: Yes. Committed: No (`.gitignore`).

**`~/.config/capture-stream/config.toml` (outside repo):**
- Purpose: live server config created by `server/install.sh`.
- Generated: Yes. Committed: No.

**`.planning/`:**
- Purpose: GSD planning and codebase maps.
- Generated: Yes. Committed: per project workflow.

---

*Structure analysis: 2026-11-29*
