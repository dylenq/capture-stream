# capture-stream

Low-delay streaming from a USB HDMI capture card (Linux) to a native macOS app. Planning state lives in `.planning/` (GSD); the codebase map is `.planning/codebase/`.

## Commands

- Server, no capture card needed: `python3 server/capture-streamd.py --demo` (ffmpeg lavfi test pattern and tone; works on macOS)
- Receive-side check: `python3 tools/probe.py 127.0.0.1 --mode 720p60`
- Client build: `cd client && swift build`
- Client checks: `cd client && swift build -c release && swift test && swift test --sanitize=thread`; end-to-end reconnect against the demo server: `bash client/scripts/e2e-reconnect.sh` after the release build. `client/scripts/e2e-reconnect.sh` and `delay-compare.sh` exit 77 when UDP 47101/47102 are held (the owner's app may hold them): that is a skip, not a failure. Pacing evidence on loopback: `python3 server/tests/pace_evidence.py`
- Client app bundle: `cd client && ./make-app.sh` → `client/build/Capture Stream.app` (ad-hoc signed)
- Client flags: `--connect <host> --mode <name> --show-stats --log-stats`
- Server install on Linux: `cd server && ./install.sh` (systemd user unit)

## Constraints

- Server: Python 3.11+, standard library only. Client: no third-party Swift packages, macOS 14+, swift-tools 5.10.
- Wire format is version 1 and must stay compatible. Clients ignore control message types they do not know, so new server events are safe; changing a header is not.
- Never add a queue to the video path. A frame is shown when complete or dropped; a late frame is dropped, not delayed. The one exception is the pacer's `FrameSlot`: one frame, newest wins, never two.

## Gotchas

- Four things must change together: the header layouts in `server/capture-streamd.py` (`VIDEO_HEADER`, `AUDIO_HEADER`), `client/Sources/CaptureStream/Protocol.swift` and `tools/probe.py`, and the slice size (`VIDEO_PAYLOAD` in the server, `Wire.videoPayloadSize` in `Protocol.swift`, both 1380). Tests check the layouts against fixtures and the two sizes against each other.
- Server pacing (`pace`, `pace_fraction`, `pace_burst`): the reader thread stamps `capture_us` and puts the frame in the slot and never sleeps; a separate pacer thread sends it in groups at least 1 ms apart. `Streamer._release` closes the slot before ending ffmpeg and joins the pacer before the socket closes. `pace_plan` is pure; the pacer is tested with the injected `Streamer.clock`, `pace_sleep` and `pace_yield`, never by real waiting.
- If the pacer thread dies (an exception, not a send error), `_pace_loop` kills ffmpeg's process group so the supervisor restarts the stream. `tools/probe.py` prints `incomplete` (some packets arrived) and `missing` (none arrived, including the pacer's own drops, the `M` in the server's stop line) as separate figures.
- `pace` is off by default: measured on the owner's link on 2026-11-29 (1080p60, 80 s), no frames were lost either way and pacing added about 3.4 ms. With it on, delay figures include pacing time (up to `pace_fraction` of a frame interval) because `capture_us` is stamped when the frame is read. Tests that exercise the pacer must set `pace=True` explicitly.
- `FrameAssembler` assembles each frame in one buffer and falls back to per-slice storage for a sender whose slices are not 1380 bytes.
- The server answers `hello` only after the `pre_start` hook finishes (up to 15 s). Client timeouts must allow for that.
- The server drops a client after 3 s without a ping (`PING_TIMEOUT`).
- Client threading: `VideoPipeline.queue` owns reassembly, decode session, format, size and failure flags. The video UDP receiver's read source runs on that queue, `reset` is callable from any thread and runs on it, and renderer `enqueue` and `flush` are only called on it, so the Metal completion hops back with `queue.async` and checks the generation and a sequence number. `StreamClient` is on the main actor.
- `VTDecompressionSessionDecodeFrame` is called without an async or temporal flag, so it returns only after its output handler has run, but the handler runs on a VideoToolbox thread, never on the video queue. It only stores its result in a locked box that the video queue reads right after the call; an async or temporal flag would leave the box empty. Do not put `dispatchPrecondition` in that handler.
- `ConnectionMachine` is pure and holds every reconnect rule (watchdog, retry schedule, give-up window, terminal states); it is tested without a clock. `StreamClient` only performs its effects, and starts its connection and 1 s timer on a private queue so a stalled main thread cannot cause a false watchdog.
- Measure client delay against a build of the same feature set, not the installed app: `/Applications/Capture Stream.app` can be older (the one measured on 2026-11-29 was v0.3.0, 3d3da0d, with no GPU path). On the real link at 1080p60 the nearest-neighbour pass costs about 4 ms and MetalFX to 2160p about 6-8 ms; the Metal completion's hop to the video queue about 1 ms (median wait 0.03 ms, p90 1-3 ms). The link has bad periods every few minutes that hit every build alike, so interleave runs and read the `rtt` field at the end of the `--log-stats` line.
- `--upscale`, `--no-upscale` and `--connect` write the saved preferences (`@AppStorage`, `UserDefaults`). To measure without changing them pass `-upscale YES -scalingFilter sharp` (defaults argument domain) and omit `--upscale`.
- Real capture-card and Wi-Fi behaviour can only be checked on the owner's Linux box; `--demo` on a Mac covers everything else.
- CI runners: `macos-14` was retired on 2026-11-02. Pin `macos-15` and `ubuntu-24.04`.

## Git

- Work on a branch, not `main`. Commit as `dylenq`; no Claude attribution in commits or PRs.
