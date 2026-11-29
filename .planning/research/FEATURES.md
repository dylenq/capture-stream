# Feature Landscape

**Domain:** Low-latency LAN game/capture streaming (Moonlight/Sunshine, Parsec, Steam Link, NDI-class), milestone scope: reliability, reconnect, pacing, loss stats, tests/CI
**Researched:** 2026-11-29
**Overall confidence:** MEDIUM. Behaviour of comparable tools is mostly from established knowledge of Moonlight/Sunshine/Parsec/WebRTC; only the Moonlight overlay naming was re-checked this session (community threads and issues, not official docs). Numeric pacing figures are marked by confidence. Treat all numbers as starting points to tune on the owner's Wi-Fi, which can only be tested on the Linux box.

## Table Stakes

Missing any of these makes the stream feel unreliable. All are compatible with wire format v1 and the "never queue video" rule.

| Feature | Why Expected | Complexity | Notes |
|---------|--------------|------------|-------|
| Clean session start/stop/takeover with no leaked ffmpeg, fds or sockets | Every comparable tool tears down the encoder/capture when a client leaves; a leaked capture device blocks the next connect | Med | Single lock around start/stop; idempotent stop; `post_stop` hook runs exactly once. Verify with `--demo` by looping connect/disconnect and counting processes/fds. |
| Input validation on control messages (bad JSON, wrong types, oversize lines, unknown ops) | A malformed client must never kill a handler or sender thread | Low | Reject-and-log, keep connection; cap line length. Easy to unit test. |
| Server restarts a dead capture/ffmpeg mid-session and tells the client why | Sunshine/Parsec restart the capture pipeline on failure or report an error; a frozen picture with no explanation is the worst outcome | Med | Detect exit via process wait or no-frames timeout. Send a control event (e.g. `error`/`restarting` with a reason string such as "capture device lost", "ffmpeg exited"). Restart with bounded retries and backoff (e.g. 3 tries over ~10 s), then end the session with a reason. Do not buffer frames during restart; client just sees a gap. |
| Distinct, human-readable end reasons (`stopped` by takeover, server error, timeout, user disconnect) | Moonlight shows "connection terminated" with a cause; the reconnect decision depends on the reason | Low | Already partly exists (takeover reason). Extend to a small fixed set of reason codes. |
| Client liveness watchdog (ping/pong plus "no video packets" timeout) | Moonlight terminates after roughly 10 s of silence on the control channel and shows a no-video-received error; users expect a dead link to be noticed, not hang forever | Med | Two independent signals: control pong missing for N intervals, and no video datagram for a short window while the session is "streaming". Suggest ~3 s of video silence to show "Reconnecting" state, ~10 s of pong silence to declare dead. Tune on Wi-Fi. |
| Auto-reconnect after an unexpected drop, with visible state | Parsec and Steam Link recover on their own after a Wi-Fi blip; users expect to walk back into range and have it resume | Med | Show an overlay on the last frame or a dark frame: "Reconnecting..." with attempt count. Retry quickly then back off (suggest 0.5 s, 1 s, 2 s, 4 s, cap ~5 s) for a bounded window (suggest about 30-60 s), then stop and show a manual "Reconnect" button. Never keep decoding stale frames as if live. |
| Do NOT reconnect after being replaced, user stop, or fatal server reason | Takeover plus auto-reconnect creates a fight between two clients | Low | Rule already in PROJECT.md: reconnect only if the session reached streaming and the end was not `stopped`/user-initiated/fatal. Needs explicit state machine and tests. Also do not reconnect on explicit server refusal (busy, bad version), and cancel retries when the user clicks Stop or quits. |
| Reassembly timeouts and bounded memory for partial frames | Moonlight drops incomplete frames rather than waiting; unbounded partial buffers become hidden delay and leaks | Low-Med | Drop a frame when a newer frame id completes or when it is older than roughly 1-2 frame intervals; hard cap on partials count. Keep latest-wins. |
| Loss counter: frames lost to missing packets, shown in overlay | Moonlight shows "frames dropped by your network connection" as a percentage; any streamer with an overlay shows loss | Low | Count incomplete frames discarded (distinct from decode failures and fps-cap drops). Show per-second and as a rolling percentage. Name it plainly, e.g. "Net loss" with frames/s and %. |
| Packet pacing of each frame's datagrams | A 1080p MJPEG frame is about 100 datagrams in one burst; Wi-Fi APs and kernel buffers drop microbursts. Sunshine batches sends and WebRTC paces explicitly | Med | See pacing section. Must be per-frame, never queue across frames. |
| Automated tests on the JPEG splitter, control protocol, packet parse, reassembly | Core logic is pure and easy to cover; wire format defined three times so drift is a real risk | Med | Add a cross-check test that the three header definitions agree (server, `Protocol.swift`, `probe.py`). |
| CI building and testing server and client on each push | Standard for any maintained project | Low-Med | macOS runner for SwiftPM build and XCTest; Python 3.11 `unittest` run, plus a `--demo` smoke test if feasible. |

### Reconnect behaviour: reference values from comparable tools

| Aspect | Typical behaviour | Recommended here |
|--------|------------------|------------------|
| Detection time | Moonlight/Sunshine tolerate a few seconds, declare dead about 10 s; Parsec shows a poor-connection icon within about 1-2 s and reconnects within seconds | "Reconnecting" state at about 2-3 s of video silence; declare dead at about 10 s of control silence (or as soon as TCP closes) |
| Retry | Parsec/Steam retry automatically; Moonlight desktop mostly does not (shows an error and returns to the host list) | Auto retry with capped backoff, bounded duration, then manual button |
| Shown meanwhile | Last frame dimmed or a spinner with text | Last frame dimmed plus "Reconnecting (attempt n)" overlay; audio muted (no stale audio loop) |
| Must not reconnect | Takeover, user quit, host says session ended, version mismatch | Same, as table stakes above |
| After success | Resume at live edge | Request fresh session; reset reassembly/decoder/jitter buffer so no old frames are replayed |

## Stream-health indicators

Moonlight's overlay (confidence MEDIUM, community-sourced) uses: video stream resolution and fps, incoming frame rate from network, decoding frame rate, rendering frame rate, "Frames dropped by your network connection" (percent), "Frames dropped due to network jitter" (percent), average network latency with variance in ms, average decoding time, average frame queue delay, average rendering time. Parsec shows network latency, decode time, bitrate and packet loss. Common thread: a few frame-rate lines, one loss percentage, one latency number, and decode/render time.

| Metric | Table stakes? | Naming suggestion | Notes |
|--------|---------------|-------------------|-------|
| Incoming fps / Mbps | Already exists | keep | |
| Frames lost to missing packets (count/s and %) | Yes | "Net loss" | Primary new indicator for this milestone |
| Frames dropped locally (fps cap, decoder busy, upscaler overload) | Already partly exists as "dropped" | "Dropped" | Keep separate from net loss so the user can tell network from local causes; this separation is what Moonlight's two percentages try to give |
| Video and audio delay | Already exists | keep | |
| Reconnect state / attempt count | Yes | in overlay or banner | Only visible while reconnecting |
| Late/out-of-order packet count or "jitter" | Differentiator | "Jitter" ms (inter-arrival variation) | Cheap to compute from existing arrival times; helps tune pacing |
| Control-channel RTT (from ping/pong) | Differentiator | "RTT" ms | Free once the watchdog sends pings; indicates Wi-Fi health even with no video loss. Caveat: it is not video latency, label it as RTT |
| Poor-connection warning banner when loss over a threshold | Differentiator | "Unstable connection" | Moonlight shows a transient on-screen "poor connection" notice. Use hysteresis so it does not flicker |
| Per-second sparkline/graph of loss | Extra | | Defer |

## Server-side recovery: expectations

- Capture card unplugged or ffmpeg exits: server detects, notifies client with a reason, retries a bounded number of times with backoff, keeps the TCP control session open meanwhile so the client does not need to reconnect (cheaper and faster than tearing everything down). If retries fail, send a terminal error and end the session; client treats it as fatal (no reconnect storm) unless the server says retryable.
- Stall without exit (ffmpeg alive but no frames): treat a no-frame window (suggest 2-3 s) as failure; kill and restart. This is the case the process-exit check misses.
- Client is told state transitions (`starting`, `streaming`, `restarting`, `error`) so the overlay can show them. Adding fields/events to the JSON control line must stay backward-compatible with v1 clients (unknown events ignored). Needs a check that existing clients tolerate unknown messages.
- Hooks: `post_stop` must still run after a crash path; `pre_start` should not rerun on an in-session restart (decision to make explicit).
- Clean up on every failure path: reap the child, close its pipes, release the device, stop sender threads.

## Pacing: reference values

| Tool | Behaviour | Confidence |
|------|-----------|------------|
| WebRTC | Explicit pacer; targets sending at a multiple (default about 2.5x) of the estimated bitrate; processes in roughly 5 ms intervals; a keyframe or large frame is spread rather than sent at once | MEDIUM |
| Moonlight/Sunshine | Video split into about 1.4 KB RTP-style packets (payload near 1392 bytes) plus FEC; Sunshine sends in batches, and frames are bursty enough that Wi-Fi users are told to lower bitrate or use 5 GHz/wired. No fine pacing; the stream relies on FEC | MEDIUM |
| NDI | Sender clocks frames at the source rate and relies on wired gigabit; Wi-Fi not recommended | MEDIUM |
| Practical rule | Spread a frame's packets across a fraction of the frame interval (e.g. 50-70 % of 16.7 ms at 60 fps, 33 ms at 30 fps), in small bursts | LOW (design suggestion, tune empirically) |

Recommendation for this project: no FEC available, so pacing is the only loss defence. Send each frame as bursts of about 4-8 datagrams (about 6-11 KB) separated by a short sleep or deadline-based spacing, so the whole frame finishes within roughly half the frame interval. Compute spacing from frame size and the target window, not a fixed sleep (Python `time.sleep` granularity is coarse; use a monotonic deadline schedule and accept small bursts when behind). Make the spread fraction and burst size configurable in `config.toml` with sane defaults, and allow disabling (0 = old behaviour) for wired users. Never carry a backlog from one frame to the next: if pacing falls behind, drop or skip pacing for the next frame rather than queue. Added pacing delay (up to about 8-10 ms) counts against the 12 ms delay budget, so state that cost in the docs and measure it with the existing delay stat.

## Differentiators

Valued but not expected. Pick at most one or two.

| Feature | Value Proposition | Complexity | Notes |
|---------|-------------------|------------|-------|
| Control-channel RTT and jitter in the overlay | Lets the owner tune pacing from the couch without logs | Low | Piggybacks on watchdog ping/pong |
| Server-side send statistics (bytes sent, send-spread time, late bursts) reported over the control channel | Shows whether pacing is actually working | Med | Optional; keep out of the hot path |
| Adaptive pacing (widen spread when client reports loss) | Self-tunes for Wi-Fi | High | Needs a client-to-server feedback message; borderline on v1 compatibility. Defer |
| Fast keyframe-style resync | N/A, MJPEG has every frame intact so no IDR request needed | n/a | This is an advantage of MJPEG passthrough: loss costs one frame, not a GOP |
| Reconnect timeline hint ("Server unreachable for 12 s") | Better diagnosis | Low | Cheap after state machine exists |
| `--demo` loss/jitter injection mode (drop N % of packets) | Makes loss counters and watchdog testable on a Mac without Wi-Fi | Med | High value for the "verifiable without hardware" constraint; can live in `probe.py` or a test proxy |

## Anti-Features

| Anti-Feature | Why Avoid | What to Do Instead |
|--------------|-----------|-------------------|
| Jitter buffer or frame queue on the video path | Adds delay permanently; breaks core value | Show frames immediately; drop late/incomplete frames |
| Retransmit or NACK of video packets | Needs wire version bump and adds delay; explicitly out of scope | Pacing; revisit only if pacing fails |
| FEC | Out of scope, protocol bump | Defer |
| Pacing that queues across frames or a pacing thread with an unbounded queue | A backlog becomes delay build-up | Per-frame pacing with a hard deadline; skip/drop when behind |
| Replaying or holding stale frames while "reconnecting" as if live | Misleads the user | Dim last frame, label state |
| Unlimited or fast-fixed-interval reconnect retries | Creates a reconnect storm after takeover or server restart, and floods the server | Capped exponential backoff, bounded window, manual retry |
| Reconnect after `stopped` (takeover) or user stop | Two clients fighting for the stream | Reason-based decision plus tests |
| Server restarting ffmpeg forever without limit | Hides a dead card and burns CPU | Bounded retries then terminal error with reason |
| Adaptive bitrate or resolution changes | MJPEG passthrough has no encoder to adapt; the card sets the bitrate | Let user choose a lower mode manually |
| Rich network diagnostics UI, graphs, logging export | UI redesign is out of scope | Keep to a few overlay lines |
| Auto-fallback to lower fps on loss | Hidden behaviour change, hard to test | Show warning and let the user choose |

## Feature Dependencies

```
Control reason codes -> Reconnect decision rules -> Auto-reconnect UI state
Server session lifecycle fix (lock, idempotent stop) -> ffmpeg crash recovery -> "restarting" control event
Server session lifecycle fix -> Takeover reason (already exists) -> No-reconnect-after-stopped
Ping/pong watchdog -> RTT stat -> Unstable connection warning
Reassembly timeout/partial pruning -> Frame-loss counter -> Overlay loss line
Packet pacing (server) -> Loss counter (client) used to evaluate it
Test seams (pure splitter/parser/reassembler) -> Unit tests -> CI
--demo loss injection -> Tests of loss counter, watchdog and reconnect without Wi-Fi
Single-queue reassembly ownership (no reset/handle race) -> Reliable reset on reconnect
```

## MVP Recommendation

Prioritize, in order:
1. Server lifecycle correctness and control validation (everything else leans on it).
2. Reassembly bounds plus frame-loss counter in the overlay (small, gives visibility to judge pacing).
3. Per-frame packet pacing, configurable, with 0 meaning off.
4. ffmpeg crash and stall recovery with reason events.
5. Client watchdog plus reason-based auto-reconnect with visible "Reconnecting" state.
6. Tests and CI throughout; cross-check header layouts across the three definitions.

Include one differentiator if cheap: RTT shown in the overlay (free from the watchdog).

Defer: adaptive pacing, graphs, loss-injection tooling beyond what tests need, anything needing a wire version bump.

## Open questions

- Exact pacing spread and burst values: need empirical tuning on the owner's Wi-Fi (LOW confidence until measured).
- Whether existing v1 clients ignore unknown control events: verify in `Protocol.swift` before adding `restarting`/`error` events.
- Whether `pre_start` should rerun on in-session ffmpeg restart: owner decision.

## Sources

- Moonlight overlay naming and drop semantics: [moonlight-qt issue 724](https://github.com/moonlight-stream/moonlight-qt/issues/724), [moonlight-qt issue 159](https://github.com/moonlight-stream/moonlight-qt/issues/159), community threads (MEDIUM, no official doc found)
- WebRTC pacer multiplier and interval, Moonlight packet size, Parsec/Steam Link reconnect behaviour: general domain knowledge, not re-verified this session (MEDIUM/LOW)
- Project context: `/Users/dylenquyn/Documents/capture-stream/.planning/PROJECT.md`
