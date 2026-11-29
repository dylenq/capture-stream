# capture-stream

## What This Is

capture-stream sends video and audio from a USB HDMI capture card on a Linux box to a native macOS app with about 12 ms of video delay, so a console (PS4, PS5, Switch, Xbox) can be played from another room. The server is one Python file that runs ffmpeg and forwards the card's MJPEG frames unchanged over UDP; the client is a SwiftUI/AppKit app that decodes in hardware and shows each frame the moment it is complete.

## Core Value

The picture stays live and low-delay: a frame is shown as soon as it arrives, and nothing is ever queued in a way that lets delay build up.

## Requirements

### Validated

- ✓ MJPEG passthrough from a UVC capture card with no re-encode — existing
- ✓ 720p60, 1080p30, 1080p60 and custom modes selected by the client — existing
- ✓ Raw 48 kHz stereo PCM audio with a ~20 ms jitter buffer — existing
- ✓ Hardware JPEG decode with a software fallback after repeated failures — existing
- ✓ MetalFX upscaling, sharpening, fps cap and sharp-pixel scaling — existing
- ✓ Stats overlay (fps, Mbps, dropped frames, video and audio delay) — existing
- ✓ One client at a time; a new client takes over and the old one is told why — existing
- ✓ `pre_start` / `post_stop` shell hooks around a session — existing
- ✓ Demo source (`--demo`) and `tools/probe.py` for testing without a capture card — existing
- ✓ Controller forwarding from the Mac to a PS4 running Control4Free — existing
- ✓ Cursor auto-hide and display-sleep prevention while streaming — existing

### Active

- [ ] The server handles session start, stop and takeover without leaking ffmpeg processes, file descriptors or sockets
- [ ] Bad control input never crashes a connection handler or a sender thread
- [ ] The server recovers from an ffmpeg crash mid-session and reports the reason to the client
- [ ] The client video pipeline has no data races and bounded memory
- [ ] The client notices a silent server and reconnects on its own
- [ ] Video packets are paced so a 1080p frame survives a Wi-Fi link
- [ ] Per-frame copies are reduced on both ends
- [ ] The stats overlay shows frames lost to missing packets
- [ ] Automated tests cover the JPEG splitter, control protocol, packet parsing and frame reassembly
- [ ] CI builds and tests the server and the client on every push

### Out of Scope

- Authentication, source-IP filtering and systemd hardening — deferred by the owner on 2026-11-29; the app stays LAN-only as the README states
- FEC or retransmits — need a protocol version bump; revisit only if pacing is not enough
- Windows, iOS or Intel Mac clients, and non-Linux servers — not requested
- Developer ID signing and notarisation — not requested
- UI redesign — not requested

## Context

- Version 0.3.0, 14 commits, MIT, published at github.com/dylenq/capture-stream with a GitHub Pages site in `docs/`.
- Server: `server/capture-streamd.py` (360 lines, Python 3.11+, standard library only), installed as a systemd user service by `server/install.sh`. Config is TOML (`server/config.example.toml`).
- Client: SwiftPM executable target in `client/Sources/CaptureStream/` (13 files, about 2,400 lines), macOS 14+, Apple Silicon, no third-party packages. Built into an ad-hoc signed app by `client/make-app.sh`.
- Wire format v1: TCP control on 47100 (one JSON object per line), video on UDP 47101 (20-byte header), audio on UDP 47102 (16-byte header). The header layouts are defined three times: in the server, in `Protocol.swift` and in `tools/probe.py`.
- An audit on 2026-11-29 verified these problems in the code: `start_session` releases its lock mid-sequence; `streamer.start` is unguarded; `hello` fields are unvalidated; `VideoPipeline.reset` (main actor) races `handle` (video receive queue); `partials` is pruned only when a later frame completes; there is no pong watchdog and no reconnect; `Upscaler.upscale` has no cap on frames in flight; a 1080p frame goes out as about 100 unpaced datagrams. Details are in `.planning/codebase/CONCERNS.md`.
- There are no automated tests and no CI.
- The whole stack can be exercised on a Mac: `--demo` uses ffmpeg's lavfi sources, so no capture card or Linux box is needed.

## Constraints

- **Compatibility**: Wire format stays at version 1 — existing clients and servers must keep working with new ones.
- **Dependencies**: Server stays standard library only; client stays free of third-party packages — the project's install story depends on it.
- **Performance**: No change may add queued delay to the video path — low delay is the product.
- **Platform**: Server must keep running on Python 3.11; client on macOS 14 with Swift tools 5.10.
- **Testing**: Real capture-card and Wi-Fi behaviour can only be checked by the owner on the Linux box; everything else must be verifiable with `--demo` on a Mac.

## Key Decisions

| Decision | Rationale | Outcome |
|----------|-----------|---------|
| Scope is reliability, Wi-Fi stream quality, tests and CI | Chosen by the owner from the audit's four areas | — Pending |
| LAN security deferred | Not selected; README already states LAN-only | — Pending |
| Pacing instead of FEC | Keeps wire format v1; FEC needs a version bump | — Pending |
| Reassembly and decoder state are touched only on the video queue | Removes the reset/handle race without adding a lock to the per-packet path | — Pending |
| Auto-reconnect only after a session reached streaming, never after `stopped` | A takeover by another client must not start a reconnect fight | — Pending |
| stdlib `unittest` for Python, XCTest for Swift | No new dependencies | — Pending |

## Evolution

This document evolves at phase transitions and milestone boundaries.

**After each phase transition** (via `/gsd-transition`):
1. Requirements invalidated? → Move to Out of Scope with reason
2. Requirements validated? → Move to Validated with phase reference
3. New requirements emerged? → Add to Active
4. Decisions to log? → Add to Key Decisions
5. "What This Is" still accurate? → Update if drifted

**After each milestone** (via `/gsd:complete-milestone`):
1. Full review of all sections
2. Core Value check — still the right priority?
3. Audit Out of Scope — reasons still valid?
4. Update Context with current state

---
*Last updated: 2026-11-29 after initialization*
