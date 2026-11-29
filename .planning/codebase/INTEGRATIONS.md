---
last_mapped_commit: 8bd1e3836211766a6f60a18f1e81322a568ec9dd
last_mapped_at: 2026-11-29
---
# External Integrations

**Analysis Date:** 2026-11-29

## APIs & External Services

**Media capture:**
- ffmpeg (local subprocess) - capture and demo generation, spawned in its own process group by `Streamer` in `server/capture-streamd.py`.
  - Inputs: `-f v4l2 -input_format mjpeg` on `video_device`, `-f pulse` on `audio_source`; demo uses `lavfi` (`testsrc2`, `sine`).
  - Config: `video_device`, `audio_source`, `source` in `server/config.example.toml`.

**Game console control (optional):**
- Control4Free on a PS4 - the client sends controller state and receives rumble and light-bar events.
  - Protocol: `https://github.com/MoHadiShibli/Control4Free/blob/main/docs/protocol.md`.
  - Client: `client/Sources/CaptureStream/ControllerLink.swift` (state machine), `ControllerInput.swift` (GameController to pad state), `WebRTCBridge.swift`.
  - Transport: HTTP/1.1 POST of a WebRTC SDP offer to the console's `/rtc` (`postOffer`, raw `NWConnection` so App Transport Security does not apply to a plain-http IP), then WebRTC data channels in a hidden `WKWebView` with no ICE servers (LAN only).
  - Auth: none. Target is the `consoleHost` setting or `--controller <ip>`.

**Other:**
- No cloud APIs, SDKs, analytics or telemetry. No outbound internet calls from the server or client.

## Data Storage

**Databases:**
- None.

**File Storage:**
- Local filesystem only: server config `~/.config/capture-stream/config.toml`; client settings in `UserDefaults`.

**Caching:**
- None. Media is never persisted; the only buffers are the one-frame pacer slot (`server/capture-streamd.py`) and the bounded audio ring (`client/Sources/CaptureStream/AudioPlayer.swift`).

## Authentication & Identity

**Auth Provider:**
- None. The control port is unauthenticated; the server trusts any TCP peer on `listen`:`control_port` and sends media to that peer's IP. Intended for a trusted LAN.

## Network Protocols (project-internal)

- Control: TCP, default port 47100, newline-delimited JSON (`hello`, `ok`, `ping`/`pong`, `error`, `stopped`, `bye`); client ignores unknown message types. Handled by `Server` in `server/capture-streamd.py`, `StreamClient.swift` and `ConnectionMachine.swift` on the client, `tools/probe.py`.
- Media: UDP, client ports 47101 (video) and 47102 (audio), fixed header version 1 (video 20 bytes `!2sBBIHHQ`, audio 16 bytes `!2sBBIQ`), datagrams at most 1400 bytes. The header is defined in `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift` and `tools/probe.py`; golden bytes in `client/Tests/CaptureStreamTests/Fixtures/` guard drift.
- Hooks: `pre_start` / `post_stop` shell commands from config run by the server (`HOOK_TIMEOUT = 15.0` s); the `hello` reply waits for `pre_start`.

## Monitoring & Observability

**Error Tracking:**
- None.

**Logs:**
- Server: Python `logging` to stderr, captured by journald under systemd (`journalctl --user -u capture-streamd`).
- Client: `os` logging; `--show-stats` overlay and `--log-stats` stdout lines (`StreamStats.swift`) used by `client/scripts/delay-compare.sh` and `client/scripts/e2e-reconnect.sh`.
- `tools/probe.py` reports loss, fps and delay from the receive side.

## CI/CD & Deployment

**Hosting:**
- Server: user-level systemd service on the owner's Linux box (`server/install.sh`).
- Client: ad-hoc signed app bundle from `client/make-app.sh`, released via GitHub Releases.
- Site: GitHub Pages from `docs/` (canonical `https://dylenq.github.io/capture-stream/`).

**CI Pipeline:**
- GitHub Actions, `.github/workflows/ci.yml`, on push to `main` and on pull requests. Server job (`ubuntu-24.04`, Python 3.11 and 3.13): compile check, `unittest` suite, ffmpeg install, `tools/smoke.sh` demo test. Client job (`macos-15`): release build, `swift test`, `swift test --sanitize=thread`. Read-only token (`contents: read`); no secrets used. No release or deploy automation.

## Environment Configuration

**Required env vars:**
- None for the app or server. Optional script variables are listed in `.planning/codebase/STACK.md`.

**Secrets location:**
- None in the repo. No `.env` files, no signing identity (ad-hoc signing only).

## Webhooks & Callbacks

**Incoming:**
- None.

**Outgoing:**
- None (the `/rtc` POST to the console is a request/response call, not a webhook).

---

*Integration audit: 2026-11-29*
