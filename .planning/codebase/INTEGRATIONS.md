---
last_mapped_commit: 88830dc4d94b660e01c61e5b40a5941a3bb0e533
last_mapped_at: 2026-11-29
---
# External Integrations

**Analysis Date:** 2026-11-29

No cloud APIs, databases, auth providers or SaaS services are used. All integrations are local-network protocols between the server, the Mac app and (optionally) a PS4.

## APIs & External Services

**Server <-> Mac app (project's own protocol):**
- Control channel: TCP port 47100 (`control_port`), newline-delimited JSON, both directions
  - Server: `Server.serve_client` in `server/capture-streamd.py`; client: `NWConnection` in `client/Sources/CaptureStream/StreamClient.swift`
  - Messages: `hello` (mode, `video_port`, `audio_port`, custom `width`/`height`/`fps`), `ping`/`pong` (clock offset), `bye`; replies `ok`, `error`, `stopped`
  - Liveness: server drops session after 3 s without ping (`PING_TIMEOUT`); one client at a time, a new `hello` replaces the old session
- Video: UDP to client port 47101, header `"CV"` (20 bytes, big-endian) + JPEG slices, max datagram 1400 B
- Audio: UDP to client port 47102, header `"CA"` (16 bytes) + 5 ms s16le 48 kHz stereo PCM
- Wire constants must stay in sync across `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift` and `tools/probe.py`
- Auth: none (unauthenticated, LAN only; server binds `0.0.0.0` by default)

**Control4Free (optional PS4 controller link):**
- Third-party GoldHEN payload on a jailbroken PS4 turning network input into virtual DualShock 4 (https://github.com/MoHadiShibli/Control4Free, protocol docs `docs/protocol.md` there)
  - Client: `client/Sources/CaptureStream/ControllerLink.swift` (port `4264`), `WebRTCBridge.swift`
  - Transport: HTTP `POST /rtc` with SDP offer over raw `NWConnection` (`postOffer` in `WebRTCBridge.swift`), then WebRTC data channels via hidden `WKWebView` (`RTCPeerConnection({iceServers: []})`, no STUN/TURN)
  - Input: `GameController` framework (`ControllerInput.swift`); rumble and light bar returned over data channel
  - Auth: none; user chosen on the PS4 "Who's using this controller?" screen
  - Configured by `consoleHost` default or `--controller <PS4 IP>`

**ffmpeg (local subprocess):**
- Spawned by `Streamer.start()` in `server/capture-streamd.py`; video to stdout pipe, audio over an inherited pipe fd; inputs `v4l2` + `pulse` (card mode) or `lavfi` (demo mode)

**Hooks:**
- `pre_start` / `post_stop` shell commands from config, run via `asyncio.create_subprocess_shell` with a 15 s timeout (`Server.run_hook`). Config-controlled, treat the config file as trusted.

## Data Storage

**Databases:**
- None

**File Storage:**
- Local filesystem only: server config `~/.config/capture-stream/config.toml`; client prefs in macOS `UserDefaults`; `tools/probe.py --save-frame` writes one JPEG

**Caching:**
- None

## Authentication & Identity

**Auth Provider:**
- None. No accounts, tokens or TLS. Control and media traffic is plaintext on the LAN; do not expose ports 47100-47102 to the internet.

## Monitoring & Observability

**Error Tracking:**
- None

**Logs:**
- Server: Python `logging` to stderr (journald under systemd), `INFO` level, format `%(levelname)s %(message)s`
- Client: `os` logger and `--log-stats` stdout stats line; in-app stats overlay (`StreamStats.swift`)
- `tools/probe.py` reports fps, Mbps, frame loss and capture-to-receive delay

## CI/CD & Deployment

**Hosting:**
- GitHub repo `dylenq/capture-stream`; Mac app binaries via GitHub Releases; site via GitHub Pages from `docs/` (`docs/sitemap.xml`, `docs/robots.txt`)
- Server deployed by `server/install.sh` as a systemd user service (`server/capture-streamd.service`)

**CI Pipeline:**
- None detected

## Environment Configuration

**Required env vars:**
- None. `install.sh` reads `$USER` and uses `~` paths only.

**Secrets location:**
- Not applicable; no secrets in the repo. Release signing is ad-hoc (`client/make-app.sh`); a Developer ID is only needed if sharing builds.

## Webhooks & Callbacks

**Incoming:**
- None

**Outgoing:**
- None. The static site (`docs/index.html`) only links to GitHub; no analytics or third-party scripts detected (only JSON-LD structured data).

---

*Integration audit: 2026-11-29*
