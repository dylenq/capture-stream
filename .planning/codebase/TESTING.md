---
last_mapped_commit: 88830dc4d94b660e01c61e5b40a5941a3bb0e533
last_mapped_at: 2026-11-29
---
# Testing Patterns

**Analysis Date:** 2026-11-29

## Test Framework

**Status: there are no automated tests and no CI.** No test files, no `Tests/` directory, no test target in `client/Package.swift` (only the single `executableTarget` "CaptureStream"), no `pytest`/`unittest` files, no `.github/workflows/`, and no coverage tooling. Do not assume a runner exists. Verification is manual, using the loop below.

**Runner:** None.
**Assertion Library:** None.

## Manual Test Loop

Run from the repo root. Needs `ffmpeg` and Python 3.11+ for the server; macOS 14+ with Xcode command-line tools for the app.

```bash

# 1. Start the server with a generated test pattern and tone (no capture card needed).

python3 server/capture-streamd.py --demo

# 2. Verify the wire protocol end to end without the app (10 s by default).

python3 tools/probe.py localhost --mode 720p60 --seconds 10 --save-frame /tmp/frame.jpg

# 3. Build and launch the real app.

cd client && ./make-app.sh
open "build/Capture Stream.app"

# 4. Drive the app headlessly via launch flags and read the stats line.

"build/Capture Stream.app/Contents/MacOS/CaptureStream" --connect localhost --mode 1080p60 --show-stats --log-stats
```

**What to check:**
- `tools/probe.py` output: `video: N complete frames, 0 incomplete`, fps near the mode's rate, `audio: ... 0 gaps`, and the `capture->receive delay` medians (low single-digit to tens of ms on a LAN). Incomplete frames or audio gaps indicate packet loss or a protocol regression.
- `--log-stats` prints once per second: `fps ... mbps ... dropped ... video ...ms audio ...ms gaps ... skips ...`. Expect no sustained drops in demo mode.
- Server log (INFO lines on stderr): `client connected`, `starting ffmpeg: ...`, `streaming 720p60 1280x720@60 to <ip>`, `client ... gone` after disconnect. Confirm ffmpeg exits when the client disconnects or stops pinging (3 s) and that a second client replaces the first (`stopped` / "another client connected").
- Error paths worth poking by hand: `--mode bogus` (server replies `error` with the mode list), `--mode custom` without width/height, killing the app mid-stream, unplugging the source (client shows the "no frames" warning after ~4 s).
- Build check: `swift build -c release` (or `client/make-app.sh`) must succeed; `make-app.sh` uses `set -euo pipefail` and ad-hoc signs the bundle.
- Settings and upscaling: toggle in the Settings window or start with `--upscale` / `--no-upscale`; the stats line appends `metalfx <status>` when active.
- Controller link needs a PS4 on the LAN (`--controller <PS4 IP>`); not testable in demo mode.
- Server install path: `server/install.sh` (systemd user service) can only be checked on a Linux host.

## Test File Organization

**Location:** Not applicable (no tests).

**If adding tests:** Do not introduce a framework without agreeing it first. Stay within the project's constraints (Python stdlib only, no third-party Swift packages). Natural, low-cost seams if tests are ever added:
- Python (`unittest` from stdlib): pure functions `custom_mode` and `load_config`, the JPEG framing logic in `Streamer._video_loop`, and header packing against `VIDEO_HEADER` / `AUDIO_HEADER` in `server/capture-streamd.py`. Place under `server/tests/` or `tests/`, run with `python3 -m unittest`.
- Swift (XCTest via a `.testTarget` in `client/Package.swift`): `Wire.parseVideo` / `Wire.parseAudio` in `client/Sources/CaptureStream/Protocol.swift` and `VideoSettings.load(_:)` / `customMode(_:)` (both already take an injectable `UserDefaults`). Note that the package is a single executable target, so test code would need the logic split into a library target first.
- Cross-language protocol parity: a fixed byte fixture parsed by both `Wire.parseVideo` and `tools/probe.py` would guard the shared wire format.

## Test Structure

**Suite Organization:** Not applicable.

**Patterns:** Not applicable. The closest thing to a test harness is `tools/probe.py`, a script (not a test) that connects as a client, receives for N seconds, and prints metrics. It makes no pass/fail assertions and exits 0; read its output yourself.

## Mocking

**Framework:** None.

**Patterns:** The only test double is the built-in demo source: `config["source"] = "demo"` (set by `--demo`, or `source = "demo"` in `server/config.example.toml`) makes `Streamer._inputs` feed ffmpeg `testsrc2` and `sine` lavfi inputs instead of `/dev/video0` and PulseAudio, re-encoded to MJPEG like a card. Use it in place of hardware.

**What to Mock:** Capture card and audio device (use `--demo`).

**What NOT to Mock:** The network path; test over real UDP/TCP on localhost so framing, MTU slicing (`MAX_DATAGRAM = 1400`) and ping/pong handling are exercised.

## Fixtures and Factories

**Test Data:** `tools/probe.py --save-frame frame.jpg` captures one reassembled JPEG, usable as a visual check or fixture. No checked-in fixtures exist.

**Location:** None.

## Coverage

**Requirements:** None enforced. No coverage tooling.

**View Coverage:** Not applicable.

## Test Types

**Unit Tests:** None.

**Integration Tests:** Manual only: `--demo` server plus `tools/probe.py` or the app.

**E2E Tests:** Not used. UI behaviour (`Views.swift`, `SettingsView.swift`, `VideoPipeline.swift`, `Upscaler.swift`) is verified by running the app and watching the stats overlay (`--show-stats`).

## Common Patterns

**Async Testing:** Not applicable. When verifying timing-sensitive behaviour, rely on `tools/probe.py` latency percentiles (it skips the first 30 samples as warm-up) and the app's per-second stats line.

**Error Testing:** Send bad input to the control port by hand, for example `printf '{"type":"hello","mode":"nope"}\n' | nc localhost 47100`, and confirm an `error` reply listing valid modes.

**Regression checklist before release:** run `--demo` + `tools/probe.py` (0 incomplete frames, 0 audio gaps), run `client/make-app.sh`, launch the app, connect to `localhost`, confirm video, audio and stats overlay, then disconnect and confirm the server logs `stopped after N frames`.

---

*Testing analysis: 2026-11-29*
