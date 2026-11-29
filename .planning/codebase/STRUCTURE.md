---
last_mapped_commit: 8bd1e3836211766a6f60a18f1e81322a568ec9dd
last_mapped_at: 2026-11-29
---
# Codebase Structure

**Analysis Date:** 2026-11-29

## Directory Layout

```
capture-stream/
├── client/                         # macOS 14 SwiftUI app (SwiftPM, no dependencies)
│   ├── Package.swift               # swift-tools 5.10; executableTarget "CaptureStream" + testTarget "CaptureStreamTests"
│   ├── Info.plist                  # bundle metadata copied into the .app
│   ├── make-app.sh                 # release build + .app bundle + ad-hoc codesign -> client/build/
│   ├── Sources/CaptureStream/      # all app code, flat, one module
│   ├── Tests/CaptureStreamTests/   # XCTest suites; Fixtures/ holds golden packet files
│   └── scripts/                    # loopback end-to-end checks (delay-compare.sh, e2e-reconnect.sh)
├── server/                         # Linux streaming daemon (Python 3.11 stdlib only)
│   ├── capture-streamd.py          # entire server (asyncio control + ffmpeg threads)
│   ├── config.example.toml         # copied to ~/.config/capture-stream/config.toml
│   ├── capture-streamd.service     # systemd user unit
│   ├── install.sh                  # installs to ~/.local/lib/capture-stream + enables the unit
│   └── tests/                      # unittest suites, harnesses, evidence script
├── tools/
│   ├── probe.py                    # headless test client (same wire protocol)
│   └── smoke.sh                    # demo server on loopback + probe for 5 s; used by CI
├── docs/                           # static GitHub Pages site
│   ├── index.html, robots.txt, sitemap.xml, .nojekyll
│   └── images/                     # screenshots, diagram.svg, social-preview.{png,svg}
├── .github/workflows/ci.yml        # server job (ubuntu-24.04, Python 3.11 and 3.13) and client job (macos-15)
├── .planning/                      # GSD state, phases, codebase maps (this directory), graphs
├── CLAUDE.md, .claude/CLAUDE.md    # project instructions for Claude
├── README.md                       # user documentation (setup, FAQ, controller feature)
├── LICENSE
└── .gitignore                      # .build/, build/, *.app, config.toml, .swiftpm/, __pycache__/, graphify-out/
```

`client/Sources/CaptureStream/` contents:

```
CaptureStreamApp.swift   # @main App, scenes, Stream menu, launch flags (applyLaunchArguments), AppDelegate
Views.swift              # ContentView, connect/stream views, StatsOverlay, VideoView (NSViewRepresentable), fullscreen helpers
SettingsView.swift       # Settings window (@AppStorage bound to VideoSettings.Key)
VideoSettings.swift      # UserDefaults keys, UpscaleTarget, ScalingFilter, customMode()
StreamClient.swift       # @MainActor shell: performs ConnectionMachine effects, control NWConnection, timer, stats snapshot
ConnectionMachine.swift  # pure reducer: State/Event/Effect, every reconnect and timeout rule
UDPReceiver.swift        # BSD UDP socket + DispatchSourceRead on a given or private queue
Protocol.swift           # Wire: ports, header sizes, videoPayloadSize, parseVideo/parseAudio, nowMicros()
VideoPipeline.swift      # owns the video queue: decode (VideoToolbox/ImageIO), present, display layer
FrameAssembler.swift     # bounded frame reassembly struct (video queue only)
Upscaler.swift           # FrameUpscaling protocol, InFlightCounter, MetalFX + CAS sharpen + nearest-neighbour (Metal shader inline)
AudioPlayer.swift        # PCM ring buffer + AVAudioEngine source node
StreamStats.swift        # lock-protected counters, Snapshot, lossText, logLine
ControllerLink.swift     # Control4Free protocol over WebRTC data channels (@MainActor)
ControllerInput.swift    # GameController -> PadState, haptics, light bar (@MainActor)
WebRTCBridge.swift       # hidden WKWebView with inline JS page; postOffer HTTP helper
```

`client/Tests/CaptureStreamTests/`:

```
ConnectionMachineTests.swift     # reducer transitions, tokens, give-up window, suspension
FrameAssemblerTests.swift        # reassembly, eviction, resync, wrap-around
FrameAssemblerPackedTests.swift  # single-buffer layout and per-slice fallback
PackedFrameDecodeTests.swift     # packed frames through the decoder
VideoPipelineTests.swift         # video queue ownership, reset, generation and sequence checks (hooks: frameHook, showHook, decodeCall)
UpscalerGateTests.swift          # in-flight cap and raw-frame fallback via FrameUpscaling stand-in
StreamStatsTests.swift, WireTests.swift, SplitHostTests.swift, LinkTests.swift
Fixtures/                        # audio_packet.bin, video_packet.bin, README.md (golden packets)
```

`server/tests/` (all `unittest`; shared helpers in `loader.py` and `control_harness.py`):

```
loader.py                  # load_module() for hyphen-named scripts; StrictTestCase/AsyncStrictTestCase fail on leaked sockets/files
control_harness.py         # fake Streamer, real Server on loopback, fake client, stand-in ffmpeg script (STAND_IN)
pace_evidence.py           # scripted loopback evidence for the pacer; run directly, not collected by discovery
test_control.py, test_parse_hello.py, test_config.py, test_startup_config.py, test_custom_mode.py, test_ports.py
test_supervisor.py, test_supervised_child.py, test_restart_delay.py, test_shutdown.py, test_hooks.py, test_send.py
test_streamer_loops.py, test_streamer_child.py, test_kill_wait.py, test_split_frames.py
test_pacer.py, test_pacer_child.py, test_wire_golden.py, test_probe.py, test_demo_integration.py
```

## Directory Purposes

**`client/Sources/CaptureStream/`:**
- Purpose: the whole Mac app; flat layout, one type family per file.
- Contains: Swift sources only. The Metal shader and the WebRTC HTML/JS are inline string literals in `Upscaler.swift` and `WebRTCBridge.swift`.
- Key files: `StreamClient.swift` and `ConnectionMachine.swift` (control), `VideoPipeline.swift` and `FrameAssembler.swift` (hot path), `Protocol.swift` (wire format).

**`client/Tests/CaptureStreamTests/`:**
- Purpose: tests of the executable target (imported with `@testable`); no hardware or network needed.
- Key files: `ConnectionMachineTests.swift`, `FrameAssemblerTests.swift`, `VideoPipelineTests.swift`.

**`client/scripts/`:**
- Purpose: bash end-to-end checks against the demo server (need ffmpeg and the built app); exit 77 means skipped.

**`server/`:**
- Purpose: everything deployed to the Linux host.
- Contains: single Python script, config template, systemd unit, installer, `tests/`.
- Key files: `server/capture-streamd.py`.

**`tools/`:**
- Purpose: developer utilities not shipped with either product. `tools/probe.py` runs against a server without the Mac app; `tools/smoke.sh` starts the demo server and probes it (`PYTHON` and `SMOKE_TOML_EXTRA` env vars).

**`docs/`:**
- Purpose: landing site served by GitHub Pages; no build step.
- Key files: `docs/index.html`, `docs/images/diagram.svg`.

## Key File Locations

**Entry Points:**
- `server/capture-streamd.py`: `run()` / `main()` at the bottom.
- `client/Sources/CaptureStream/CaptureStreamApp.swift`: `@main CaptureStreamApp`.
- `tools/probe.py`: `main()`.

**Configuration:**
- `server/config.example.toml`: server settings template (real `config.toml` is gitignored); defaults and limits in `DEFAULT_CONFIG` and `validate_config` in `server/capture-streamd.py`.
- `client/Package.swift`, `client/Info.plist`: build and bundle config.
- `client/Sources/CaptureStream/VideoSettings.swift`: client runtime settings keys.
- `.github/workflows/ci.yml`: CI.

**Core Logic:**
- Server control: `Server`, `Session`, `send`, `parse_hello` in `server/capture-streamd.py`.
- Server media: `Streamer`, `FrameSlot`, `pace_plan` in `server/capture-streamd.py`.
- Client control: `client/Sources/CaptureStream/ConnectionMachine.swift`, `StreamClient.swift`.
- Client media: `client/Sources/CaptureStream/VideoPipeline.swift`, `FrameAssembler.swift`, `Upscaler.swift`, `AudioPlayer.swift`.

**Wire protocol (keep in sync):**
- `server/capture-streamd.py` (top docstring, `VIDEO_HEADER`, `AUDIO_HEADER`, `VIDEO_PAYLOAD`), `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`. Pinned by `server/tests/test_wire_golden.py` and `client/Tests/CaptureStreamTests/WireTests.swift` with `Fixtures/*.bin`.

**Testing:**
- Server: `python3 -X dev -W error -m unittest discover -s server/tests -t server`.
- Client: `cd client && swift test` (and `swift test --sanitize=thread`).
- End to end: `bash tools/smoke.sh`, `client/scripts/e2e-reconnect.sh`, `client/scripts/delay-compare.sh`, `python3 server/tests/pace_evidence.py`.

## Naming Conventions

**Files:**
- Swift: `UpperCamelCase.swift`, named after the primary type (`VideoPipeline.swift`); multi-type files are named for the feature (`Views.swift`, `Protocol.swift`).
- Swift tests: `<Subject>Tests.swift` in `client/Tests/CaptureStreamTests/`.
- Python: kebab-case script `capture-streamd.py`; tools lowercase `probe.py`; server tests `test_<topic>.py` plus helper modules without the prefix (`loader.py`, `control_harness.py`, `pace_evidence.py`).
- Config/ops files: kebab-case with purpose extension (`capture-streamd.service`, `config.example.toml`); scripts `kebab-case.sh`.

**Code:**
- Swift: `UpperCamelCase` types, `lowerCamelCase` members, `// MARK: -` sections in long files; `@MainActor final class ...: ObservableObject` for UI-facing state; pure logic in `struct`s (`ConnectionMachine`, `FrameAssembler`).
- Python: `snake_case` functions, `UpperCamelCase` classes, `UPPER_SNAKE` module constants, private methods prefixed `_`.
- Control-channel JSON: `{"type": "<lowercase>"}` messages, `snake_case` keys (`video_port`, `server_t`).

## Where to Add New Code

**New client UI (view, overlay, menu item):**
- Views: `client/Sources/CaptureStream/Views.swift` (or a new `UpperCamelCase.swift` beside it); menu commands in `CaptureStreamApp.swift`.
- New setting: key in `VideoSettings.Key`, field in `VideoSettings` and `load()`, control in `SettingsView.swift`; `VideoPipeline.loadSettings` picks it up via `UserDefaults.didChangeNotification`.

**New connection or reconnect rule (client):**
- Add `Event`/`Effect` cases and the transition in `client/Sources/CaptureStream/ConnectionMachine.swift`; perform the effect in `StreamClient.perform`; test in `client/Tests/CaptureStreamTests/ConnectionMachineTests.swift`.

**New control-channel message:**
- Server: add a branch in `Server.serve_client` in `server/capture-streamd.py` (reply through `send`). Server-initiated events: use `send_quietly`, or `queue_reply` while holding `Server.lock`.
- Client: add a case in `StreamClient.handle(_:_:_:_:_:)` and, if it changes state, an `Event`; clients ignore unknown types, so new server events are safe. Update `tools/probe.py` if the probe should understand it. Tests: `server/tests/test_control.py` using `server/tests/control_harness.py`.

**New media processing stage (client):**
- Add a non-isolated class in `client/Sources/CaptureStream/`; call it from `VideoPipeline.present` (video queue) or `AudioPlayer.handle`. Never run it on the main actor, never queue frames, and hop back to `VideoPipeline.queue` with a generation check if it finishes elsewhere.

**New packet field or protocol change:**
- Edit all three of `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`; update golden tests and fixtures. Wire version stays 1 unless compatibility is deliberately broken (it must not be).

**New server option:**
- Default in `DEFAULT_CONFIG`, a check in `validate_config`, a commented entry in `server/config.example.toml`; read via `self.config[...]`; test in `server/tests/test_config.py`.

**New server behaviour in the session life cycle:**
- Transitions go through `Server._start_transition` / `_stop_transition` under `Server.lock`, spawned with `_spawn` and shielded. Supervisor changes go in `_supervise_loop`; keep decisions pure (`restart_delay`) so they test without a process.

**New controller feature:**
- Protocol handling in `ControllerLink.swift`, hardware access in `ControllerInput.swift`, JS in the page string in `WebRTCBridge.swift`. Keep all three `@MainActor`.

**Tests:**
- Python: `server/tests/test_<topic>.py`, `unittest`, standard library only; subclass `StrictTestCase` or `AsyncStrictTestCase` from `loader.py`; load the server with `load_module("name", "server/capture-streamd.py")`.
- Swift: `client/Tests/CaptureStreamTests/<Subject>Tests.swift`; use the hooks on `VideoPipeline.init` (`frameHook`, `showHook`, `decodeCall`, `upscaler`) instead of a GPU or decoder.

**Utilities / dev tools:** `tools/` (Python stdlib only, like the server); client-only scripts in `client/scripts/`.

**Docs / site:** `docs/index.html` and `docs/images/`; user-facing documentation also in `README.md`.

## Special Directories

**`client/build/` and `client/.build/`:**
- Purpose: `make-app.sh` output and SwiftPM build cache.
- Generated: Yes. Committed: No (`.gitignore`).

**`client/Tests/CaptureStreamTests/Fixtures/`:**
- Purpose: golden wire packets copied into the test bundle (`resources: [.copy("Fixtures")]`).
- Generated: No. Committed: Yes.

**`~/.config/capture-stream/config.toml` (outside repo):**
- Purpose: live server config created by `server/install.sh`.
- Generated: Yes. Committed: No.

**`.planning/`:**
- Purpose: GSD planning, phases, codebase maps, graphs.
- Generated: Yes. Committed: per project workflow.

---

*Structure analysis: 2026-11-29*
