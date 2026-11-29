# Project Research Summary

**Project:** capture-stream (reliability, Wi-Fi quality, tests and CI milestone)
**Domain:** Low-latency LAN video streaming (MJPEG and PCM over UDP; Python stdlib server, native macOS client)
**Researched:** 2026-11-29
**Confidence:** MEDIUM-HIGH

## Executive Summary

capture-stream is a single-session MJPEG-over-UDP streamer whose core rule is that nothing may queue video. The only queues this milestone may add are one frame deep. The recommended approach is one owner per piece of mutable state, with pure testable cores under thin effectful shells, all inside wire format v1 and with no new dependencies.

On the server, every session transition (start, takeover, stop, restart) runs under one lock with a generation token, and a supervisor restarts ffmpeg with bounded backoff. On the client, the video pipeline owns one serial queue, and the connection logic becomes a small state machine with a watchdog and reconnect.

The main risks are lock and cancellation bugs on the server, pacing that turns into hidden delay, reconnect storms or fights after a takeover, and pacing values that only the owner's Wi-Fi can validate.

## Key Findings

### Recommended Stack

No new dependencies. See `STACK.md`.

- **Python server:** `socket.sendmsg([header, memoryview])` for sends without a concatenation copy; one `asyncio.Lock` with `_locked` helpers; `asyncio.to_thread` for blocking process calls; pacing by absolute `perf_counter_ns` deadlines (a single `time.sleep` per gap is too coarse). `SO_TXTIME` and `SO_MAX_PACING_RATE` are not usable from the stdlib on a default Ubuntu qdisc.
- **Python tests:** `unittest` with `IsolatedAsyncioTestCase`, `start_server(..., 0)` on loopback, a fake `ffmpeg` script on `PATH`, the hyphenated script loaded with `importlib.util.spec_from_file_location`, run with `-X dev -W error` so leaked sockets and fds fail.
- **Swift tests:** a `.testTarget` that depends on the existing `@main` executable target works with `@testable import`; fixtures via `resources: [.copy("Fixtures")]`; `swift test --sanitize=thread` runs. Verified locally on Xcode 27.2, not on the CI toolchain.
- **CI:** pin `macos-15` (the `macos-14` image was retired on 2026-11-02) and `ubuntu-24.04`; install ffmpeg with `apt`; actions `checkout@v7`, `setup-python@v7`.

### Expected Features

See `FEATURES.md`.

**Must have (table stakes):**
- Server lifecycle correctness, input validation, and crash recovery that tells the client the reason
- Client watchdog and reason-based reconnect: never after a takeover (`stopped`) or a user stop
- Bounded reassembly memory and a loss counter separate from local drops
- Packet pacing, since there is no FEC
- Tests and CI

**Should have:**
- Control-channel round-trip time in the overlay (free from ping/pong)
- A packet-loss option on the demo source, so loss handling can be tested on a Mac

**Defer:**
- FEC or retransmits (needs wire format v2), authentication, adaptive bitrate

**Do not build:** any jitter buffer or frame queue for video, a pacing queue that spans frames, unbounded reconnect or restart loops.

### Architecture Approach

See `ARCHITECTURE.md`.

1. **Server session owner** — the only code that writes session state; one lock plus a generation token that a late supervisor or timer re-checks after acquiring.
2. **ffmpeg supervisor** — waits for exit and sleeps its backoff outside the lock; frame and audio counters live on the session so they survive a restart; hooks run once per session, not per restart.
3. **Pacer** — a separate thread fed by a one-frame "newest wins" slot; the thread that drains ffmpeg's pipe never sleeps.
4. **Client video pipeline** — owns the serial video queue; the UDP read source runs on it; `reset` hops onto it; callbacks carry a generation token so old-session work is discarded.
5. **Client connection state machine** — idle, connecting, streaming, reconnecting, failed; each attempt carries a token so callbacks from a cancelled connection are ignored; UDP receivers stay bound across reconnect attempts.
6. **Test seams** — pure JPEG splitter, packet packer, hello parser and pace schedule on the server; pure frame assembler and connection reducer on the client; golden header bytes shared by Python and Swift tests.

### Critical Pitfalls

See `PITFALLS.md` (30 entries).

1. **Pacing adds delay** — sleep to absolute deadlines, drop a late frame whole or send it unpaced, never carry a backlog into the next frame.
2. **`asyncio.Lock` is not reentrant and cancellation does not stop a `to_thread` worker** — use `_locked` helpers, and clean up a start that was abandoned mid-way.
3. **Counters reset on ffmpeg restart** — the client's `frameID > lastShown` check then drops every frame; keep counters on the session.
4. **Main-thread `Timer` stalls during menu tracking and live resize** — pings stop, the server drops the session at its 3 s timeout, and a naive watchdog misfires. Drive pings and the watchdog from a private-queue timer.
5. **Client handshake timeout shorter than the server's `pre_start` hook (up to 15 s)** — the client would give up on a healthy connect.
6. **Closing a pipe or socket from another thread** — does not wake a blocked `os.read`, and fd reuse can hit the wrong descriptor; the thread that uses a descriptor closes it after a join.
7. **An unread ffmpeg stderr pipe stalls ffmpeg** — always drain it.
8. **`stopped` lost to a TCP reset** — write, drain, then close.

## Disagreements Between Research Files

| Topic | Positions | Recommendation | Reason |
|-------|-----------|----------------|--------|
| Swift test target | STACK: test the executable target directly. ARCHITECTURE, PITFALLS: split out a `CaptureStreamCore` library. | Test the executable target. Make an empty `@testable import` test the first thing CI runs; fall back to a library only if that fails on `macos-15`. | Verified locally, needs no `public` churn, leaves `make-app.sh` alone. The pure seams are extracted either way. |
| Pacing burst and spread | 2-4, 4-8 or 8-16 datagrams; a quarter to a half of the frame interval | Defaults `pace_burst = 4` and `pace_fraction = 0.4`, both configurable, `0` disables | Every number is an estimate. Make the schedule a pure function and plan an owner-run measurement. |
| Session serialisation | One lock with `_locked` helpers, or a single session-manager task | One lock held across the whole sequence, with a generation token | Smaller change to a 360-line file; revisit only if cancellation tests fail. |
| What triggers reconnect | Video silence, or pong loss | Only pong loss or TCP close. Video silence stays a warning. | If pongs flow the server is alive and its supervisor owns capture recovery. |

## Implications for Roadmap

Research suggests seven fine-grained steps. The project is configured for coarse granularity, so they group into four phases.

### Phase 1: Test and CI foundations
**Rationale:** Seams and a green CI first, so every later fix lands with a test. No behaviour change.
**Delivers:** `unittest` and XCTest scaffolds, a fake ffmpeg, golden header bytes, pure extractions (JPEG splitter, frame assembler), CI on `macos-15` and `ubuntu-24.04` with a `--demo` smoke test.
**Avoids:** discovering late that the executable target cannot be imported on the CI toolchain.

### Phase 2: Server reliability
**Rationale:** Session serialisation must exist before supervision, because a restart races takeover and disconnect.
**Delivers:** strict `hello` parsing, guarded start with cleanup, one-lock session transitions with a generation token, paired hooks, process-group kill and reap, ffmpeg supervisor with bounded restarts, stderr in error messages, config validation.
**Avoids:** pitfalls 2, 3, 6, 7, 8.

### Phase 3: Client reliability
**Rationale:** Pipeline confinement must exist before reconnect, because reconnect resets the pipeline repeatedly. Independent of phase 2 and can run in parallel with it.
**Delivers:** queue-confined pipeline with generation tokens, bounded partials, frame-ID restart handling, upscaler in-flight cap, connection state machine, watchdog on a private-queue timer, auto-reconnect, handshake timeout that allows for `pre_start`.
**Avoids:** pitfalls 4, 5.

### Phase 4: Wi-Fi stream quality
**Rationale:** Needs the loss counter to judge pacing, and stable server threads to add a pacer to. Copy reduction last, and only where profiling shows a gain.
**Delivers:** reader/slot/pacer split, pure pace schedule, config knobs, `sendmsg` gather sends, per-frame assembly buffer on the client, "frames lost to missing packets" in the overlay and `--log-stats`.
**Avoids:** pitfall 1.

### Phase Ordering Rationale

- Phase 1 first: it is the safety net for the rest.
- Phases 2 and 3 touch different languages and files and can run in parallel.
- Phase 4 last: it touches both ends and depends on the server thread structure from phase 2 and the assembler from phase 3.

### Research Flags

Needs a spike or measurement during planning:
- **Phase 4:** pacing values need a measurement on the owner's Wi-Fi with `tools/probe.py`; it cannot be checked with `--demo` on a Mac.
- **Phase 3:** `NWConnection` `.waiting` and cancel-callback behaviour, and sleep/wake handling in the watchdog.
- **Phase 1:** whether `@testable import` of the executable target works on the `macos-15` toolchain, and whether the CI VM has a Metal device (keep Metal and VideoToolbox paths out of CI tests).

Standard patterns: phase 2.

## Confidence Assessment

| Area | Confidence | Notes |
|------|------------|-------|
| Stack | HIGH | Runner images and action versions read today; Swift test setup run locally |
| Features | MEDIUM | From general knowledge of comparable streamers, not re-checked against their docs |
| Architecture | HIGH | Based on the current code; pacing numbers excepted |
| Pitfalls | MEDIUM | Tied to verified audit findings; platform behaviour not re-checked this session |

**Overall confidence:** MEDIUM-HIGH

### Gaps to Address

- **Pacing values:** estimates until measured on the Linux box and the Wi-Fi link.
- **Datagrams per frame:** PROJECT.md says about 100 for a 1080p frame; PITFALLS computes about 220 at 145 Mbps and 60 fps. Measure with `tools/probe.py` against the real card.
- **Unknown control messages:** confirmed safe. `StreamClient.handle` ignores message types it does not know (`default: break`), so the server can add events without breaking v1 clients.
- **Hooks on restart:** research assumes `pre_start` does not rerun on an in-session ffmpeg restart. Owner can overrule.
- **Reconnect window:** 30 s in the approved plan; research suggests up to 60 s. Product call.
- **Frame-ID restart threshold:** needs a quick property test before it is fixed.

## Sources

### Primary (HIGH confidence)
- The repository's own code: `server/capture-streamd.py`, `client/Sources/CaptureStream/*.swift`, `client/Package.swift`
- `.planning/codebase/ARCHITECTURE.md`, `.planning/codebase/CONCERNS.md` (audit of 2026-11-29)
- GitHub `actions/runner-images` and GitHub changelog (runner labels, retirement of `macos-14`)
- Python standard library documentation (`asyncio`, `socket`, `unittest`)
- Local run of `swift test` with a test target on the executable target (Xcode 27.2)

### Secondary (MEDIUM confidence)
- Behaviour of Moonlight/Sunshine, Parsec and Steam Link for reconnect and overlay conventions (general knowledge and community threads)
- WebRTC pacer design as a reference for burst size and interval

### Tertiary (LOW confidence)
- Pacing burst and spread numbers; `SO_TXTIME` and qdisc behaviour on the owner's distribution

---
*Research completed: 2026-11-29*
*Ready for roadmap: yes*
