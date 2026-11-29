---
last_mapped_commit: 8bd1e3836211766a6f60a18f1e81322a568ec9dd
last_mapped_at: 2026-11-29
---
<!-- refreshed: 2026-11-29 -->

# Architecture

**Analysis Date:** 2026-11-29

## System Overview

```text
 Linux box                                              Mac (macOS 14+)
┌──────────────────────────────────────────┐          ┌──────────────────────────────────────────────┐
│ ffmpeg (own session, `-c:v copy` MJPEG)  │          │ Views / SwiftUI (main actor)                  │
│   stdout ─► Streamer._video_loop thread  │          │   StreamClient ◄── ConnectionMachine (pure)   │
│              │ FrameSlot (1, newest wins)│          │      │ control NWConnection + 1 s timer        │
│              ▼                           │  UDP     │      │ (callbacks on "control" queue → main)   │
│            Streamer._pace_loop thread ───┼─────────►│  UDPReceiver(video) on VideoPipeline.queue    │
│   pipe:N ─► Streamer._audio_loop thread ─┼─────────►│     FrameAssembler → VideoToolbox/ImageIO     │
│   stderr ─► Streamer._stderr_loop thread │  47101/2 │     → (Upscaler, Metal) → display layer       │
│                                          │          │  UDPReceiver(audio) on "audio" queue          │
│ Server (asyncio): control TCP :47100  ◄──┼─────────►│     AudioPlayer ring → CoreAudio render       │
│   Session ► supervisor task ► Streamer   │  TCP     └──────────────────────────────────────────────┘
└──────────────────────────────────────────┘  JSON lines
```

## Component Responsibilities

| Component | Responsibility | File |
|-----------|----------------|------|
| `Server` | Control TCP loop, one `Session`, hooks, shutdown, `closing` flag, one `asyncio.Lock` over every start and stop | `server/capture-streamd.py` |
| `Session` | One client's stream: generation `gen`, owner writer, mode, ports, `Counters`, current `Streamer`, supervisor task, restart times | `server/capture-streamd.py` |
| `Counters` | `frame_id` and `audio_seq`; shared by successive Streamers of one session so a restart keeps counting | `server/capture-streamd.py` |
| `Streamer` | One ffmpeg process plus reader, stderr, and (when `pace`) pacer threads; owns the UDP socket | `server/capture-streamd.py` |
| `FrameSlot` | One-frame, newest-wins hand-off from video reader to pacer; counts `dropped` | `server/capture-streamd.py` |
| `pace_plan`, `restart_delay`, `parse_hello`, `validate_config`, `custom_mode`, `split_frames` | Pure helpers (no I/O), unit-tested directly | `server/capture-streamd.py` |
| `send` / `queue_reply` / `send_quietly` | The control-write paths: bounded and per-writer serialised / buffer only / swallow failure | `server/capture-streamd.py` |
| `Wire` | Packet layout, ports, `parseVideo`/`parseAudio`, `nowMicros()` | `client/Sources/CaptureStream/Protocol.swift` |
| `ConnectionMachine` | Pure reducer: `Event` + time in, `[Effect]` out; holds every reconnect, watchdog and give-up rule | `client/Sources/CaptureStream/ConnectionMachine.swift` |
| `StreamClient` | Main-actor shell: feeds events to the machine, performs effects (sockets, timers, audio, pipeline reset), publishes state | `client/Sources/CaptureStream/StreamClient.swift` |
| `UDPReceiver` | BSD UDP socket, `DispatchSourceRead` on a caller-supplied or private queue, drains the socket | `client/Sources/CaptureStream/UDPReceiver.swift` |
| `VideoPipeline` | Owns the serial `queue`; reassembly, decode, present, display layer enqueue/flush | `client/Sources/CaptureStream/VideoPipeline.swift` |
| `FrameAssembler` | Bounded single-buffer frame assembly with per-slice fallback, eviction and resync (struct, no locks) | `client/Sources/CaptureStream/FrameAssembler.swift` |
| `Upscaler` / `FrameUpscaling` / `InFlightCounter` | MetalFX and nearest-neighbour GPU scale with a cap of 2 frames in flight | `client/Sources/CaptureStream/Upscaler.swift` |
| `AudioPlayer` | Bounded PCM ring (20 ms target, 60 ms max), CoreAudio render callback | `client/Sources/CaptureStream/AudioPlayer.swift` |
| `StreamStats` | Lock-protected counters (dropped, incomplete, shown, delays, audio gaps) and `Snapshot` | `client/Sources/CaptureStream/StreamStats.swift` |
| `VideoSettings` | UserDefaults-backed picture settings and custom mode | `client/Sources/CaptureStream/VideoSettings.swift` |
| `ControllerLink`, `ControllerInput`, `WebRTCBridge` | Optional PS4 Control4Free feature (main actor); WebRTC through a hidden `WKWebView` | `client/Sources/CaptureStream/ControllerLink.swift`, `ControllerInput.swift`, `WebRTCBridge.swift` |
| Views and app | Scenes, `VideoView` layer host, stats overlay, launch flags | `client/Sources/CaptureStream/Views.swift`, `SettingsView.swift`, `CaptureStreamApp.swift` |
| `probe` | Headless test client; reports loss, fps, delay | `tools/probe.py` |

## Pattern Overview

**Overall:** Two-process low-delay pipeline, single-owner server with a supervised child, and an event-reducer client control plane (functional core `ConnectionMachine`, imperative shell `StreamClient`).

**Key Characteristics:**
- Nothing queues video. A frame is shown when complete or dropped; a late frame is dropped (`FrameAssembler.add`, `VideoPipeline.handle`). The only bounded buffers are: `FrameSlot` (one frame, newest wins), the Upscaler in-flight cap (2; over it the raw frame is shown), the audio ring (60 ms max).
- Server holds at most one session. A new valid `hello` replaces it; the old owner gets `{"type":"stopped"}` after the lock is released.
- Liveness is client-driven: client pings every 1 s, server drops the connection after `PING_TIMEOUT = 3.0` s of silence; client's watchdog is `ConnectionMachine.watchdog = 3` s without a pong.
- Server never trusts a client: `parse_hello` and `validate_config` return errors, never raise.
- Wire format v1 is duplicated by hand in `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`; golden tests pin it (`server/tests/test_wire_golden.py`, `client/Tests/CaptureStreamTests/WireTests.swift`, fixtures in `client/Tests/CaptureStreamTests/Fixtures/`).

## Layers

**Server control plane (asyncio):**
- Purpose: accept clients, validate requests, run start/stop transitions, supervise ffmpeg.
- Location: `server/capture-streamd.py` (`Server`, `Session`, `start_streamer`, `send`, `main`, `run`)
- Depends on: `Streamer`, config dict from `load_config`/`validate_config`.
- Used by: TCP clients.

**Server media plane (threads):**
- Purpose: supervise ffmpeg output and push datagrams.
- Location: `server/capture-streamd.py` (`Streamer`, `FrameSlot`, `split_frames`, `pace_plan`)
- Depends on: `ffmpeg` binary, one UDP socket shared by sender threads.
- Used by: `Server` through `start_streamer` (worker thread via `asyncio.to_thread`).

**Client control plane (main actor):**
- Purpose: decide (`ConnectionMachine`) and perform (`StreamClient`) connect, handshake, ping, retry, give-up.
- Location: `client/Sources/CaptureStream/ConnectionMachine.swift`, `StreamClient.swift`

**Client media plane (queues):**
- Purpose: receive, reassemble, decode, upscale, display, play audio.
- Location: `client/Sources/CaptureStream/UDPReceiver.swift`, `VideoPipeline.swift`, `FrameAssembler.swift`, `Upscaler.swift`, `AudioPlayer.swift`, `StreamStats.swift`

**Presentation:** `client/Sources/CaptureStream/Views.swift`, `SettingsView.swift`, `CaptureStreamApp.swift`.

## Data Flow

### Primary request path (connect and stream)

1. User connects; `StreamClient.connect` calls `feed(.userConnect)`; the machine returns `[setWarning(nil), bindReceivers, openConnection(token), startTimer]` (`ConnectionMachine.handle`).
2. `StreamClient.bindReceivers` opens UDP 47101 (video, on `VideoPipeline.queue`) and 47102 (audio, private `"audio"` queue); idempotent across reconnects.
3. `.tcpReady` produces `[sendHello, startAudio, sendPing]`. Hello: `{"type":"hello","mode",...,"video_port","audio_port"}` (plus `width/height/fps` for `custom`).
4. Server `Server.serve_client` -> `parse_hello` -> `Server.start_session` (shielded task `_start_transition`): under `self.lock` it stops the old session (`_stop_locked`), runs `pre_start` (up to `HOOK_TIMEOUT` 15 s; the reply waits), builds the `Streamer`, starts it via `start_streamer`, installs `Session`, spawns `_supervise`, and queues `{"type":"ok","mode","modes",width,height,fps}` with `queue_reply` before releasing the lock. `serve_client` then drains with `send(writer)`.
5. Client `ok` -> `.ok` -> `[resetPipeline, setWarning(nil), preventDisplaySleep]`; `VideoPipeline.reset` hops onto the video queue.
6. ffmpeg stdout -> `Streamer._video_loop` (`split_frames`, bump `Counters.frame_id`, stamp `now_us()`) -> with `pace` on, `FrameSlot.put`; `Streamer._pace_loop` takes the frame and sends it in groups per `pace_plan` using `sendmsg([header, payload_slice])`; with `pace` off `_video_loop` calls `_send_frame` itself.
7. Client `UDPReceiver` handler (on video queue) -> `Wire.parseVideo` -> `VideoPipeline.handle` -> `FrameAssembler.add` -> `decodeAndShow` (VideoToolbox, ImageIO after 3 failures) -> `present` -> optional `Upscaler.upscale` -> `show` (`renderer.enqueue`) and `StreamStats.frameShown`.
8. Audio: ffmpeg pipe -> `Streamer._audio_loop` (5 ms PCM chunks, `AUDIO_HEADER`, `sock.sendto`) -> `AudioPlayer.handle` -> ring -> `AudioPlayer.render`.
9. Every 1 s the client timer sends `ping`; server replies `pong` with `server_t` and runs `check_frames`; the client keeps the clock offset from the fastest RTT (`StreamClient.handle` "pong").

### Capture failure and restart (server)

1. `Server._supervise_loop` waits for `Streamer.wait_exit` on a worker thread, outside the lock.
2. Under the lock, if the session is still current: `restart_delay(session.restarts, now)` gives 1 s, 2 s, 4 s, then `None` (three restarts within `RESTART_WINDOW` 60 s).
3. On a restart: `Streamer.stop` runs during the backoff, the owner gets `{"type":"error","message":"capture restarted: ..."}` (non-fatal, `send_quietly`), `await self.sleep(delay)` runs with the lock free, then a new `Streamer` shares `session.counters` (frame IDs and audio sequence continue).
4. On give-up or a failed restart: `_give_up` stops the session (`post_stop` hook) and sends `{"type":"error","fatal":true}`.

### Teardown and takeover

- Client `bye`, EOF, ping silence, over-long control line: `Server.handle` `finally` -> `stop_session(owner=writer)`; only stops if that writer still owns the session.
- Another client connects: old owner receives `{"type":"stopped","reason":"another client connected"}`; client machine goes to `.failed("Streaming stopped: ...")` with no retry.
- Frozen card: `Server.check_frames` (per ping) sends a non-fatal `error`; client shows it as `StreamClient.warning`, stream stays up; the machine clears it on frames shown or after 5 s.
- SIGTERM/SIGINT: `main` closes the listener, `Server.shutdown` sets `closing`, stops the session (`post_stop`), closes every control writer. A second signal calls `Server.kill_streamer` and `os._exit(1)`.

### Client reconnect

- `.tcpClosed`, `.tcpFailed` or watchdog timeout while streaming -> `connectionEnded` -> `.reconnecting(attempt)` with `retryDelays` 0.5 s, 1 s, 2 s then 3 s; the give-up window is 30 s from first loss, reset after 10 s of stable streaming. Receivers and display stay up.
- A gap over 30 s between ticks (Mac slept) fails instead of reconnecting, so a sleeping Mac does not take the stream back from another client.
- Every event carries the attempt `token`; stale events are ignored in `ConnectionMachine.handle`.

## Threading Model

### Server (`server/capture-streamd.py`)

| Context | Owns / touches |
|---|---|
| asyncio loop (main thread, `asyncio.run(main())`) | All `Server` state: `session`, `next_gen`, `closing`, `writers`, `_tasks`; TCP reads/writes; hooks; `Session.restarts`; `Session.streamer` assignment |
| Shielded transition tasks (`_spawn` of `_start_transition`, `_stop_transition`) | Run on the loop under `Server.lock`; a cancelled caller cannot abandon a half-done start or stop (`asyncio.shield`) |
| One supervisor task per session (`Session.supervisor`) | Waits for ffmpeg exit, restarts, gives up. Cancelled by `_stop_locked` unless it is the current task |
| Worker thread from `asyncio.to_thread` | `Streamer.start`, `Streamer.stop`, `Streamer.wait_exit` (blocking); keeps the loop free |
| `_video_loop` reader thread | Blocking `os.read` on ffmpeg stdout; owns and closes that stream; `split_frames`; writes `Counters.frame_id`; `FrameSlot.put` (pace) or `_send_frame` (no pace); writes `buffer_peak` |
| `_pace_loop` thread (only when `pace`) | The only video sender when pacing: `FrameSlot.take`, `pace_plan`, `_wait_until`, `sendmsg`; writes `frames_sent`, `last_frame_time` |
| `_audio_loop` reader thread | Blocking `os.read` on the audio pipe; owns and closes it; `sock.sendto`; writes `Counters.audio_seq` |
| `_stderr_loop` drain thread | Reads ffmpeg stderr so a full pipe never stalls ffmpeg; owns and closes it; fills `stderr_tail` (last 10 lines) |
| ffmpeg child (`start_new_session=True`) | Own process group; ended by `os.killpg` |

Locks and guards:
- `Server.lock` (`asyncio.Lock`): held across every start and stop and across supervisor decisions; never re-entered. Only transitions assign `Server.session`. Supervisor sleeps and `send_quietly` calls happen with it released so a stalled client cannot hold a transition up.
- `_send_locks` (`WeakKeyDictionary` of per-writer `asyncio.Lock`): `send` serialises drains on one transport (two concurrent `drain()` calls assert on Python 3.11) and bounds each send to `SEND_TIMEOUT` 2 s; a timeout aborts the transport and raises.
- `FrameSlot._cond` (`threading.Condition`): guards the single item, `_closed`, `dropped`; `wake` (`threading.Event`) is set under that lock by `put` and `close`, cleared by `take`.
- `start_streamer`'s local `threading.Lock`: settles which side stops a streamer when a start is cancelled mid-flight.
- `Streamer.stopping` (`threading.Event`): cooperative stop for all threads.

Rules a change must keep (server):
- Nothing queues video. `FrameSlot` holds one frame; a waiting frame is dropped whole when a newer one arrives. Never add a deque or queue between reader and sender.
- Reader threads never wait on the pacer: `FrameSlot.put` never blocks and the video reader must not take a lock the pacer holds.
- Each descriptor is closed by the thread that uses it (`stream.close()` in the `finally` of `_video_loop`, `_audio_loop`, `_stderr_loop`). `Streamer.start` closes only streams not yet handed to a thread. `Streamer._release` order is fixed: `stopping.set()`, `slot.close()`, `_terminate()` (SIGTERM then SIGKILL to the group), join threads (2 s), then `sock.close()` last, so no sender is in `sendmsg` when the socket closes.
- With `pace` on the pacer is the only video sender; `_video_loop` must not also send.
- `_end_after_pacer_failure` only signals (closes slot, SIGKILLs the group); it must not join itself or take a lock `_release` holds. The supervisor then restarts.
- Control writes go through `send` (bounded) or `queue_reply` (buffer only). The `ok` reply is queued while `Server.lock` is held so a takeover's `stopped` can never overtake it.
- `frames_sent`, `last_frame_time`, `buffer_peak` are plain attributes with one writer thread; the loop reads them for `check_frames` only (advisory).
- Stop and start run via `_spawn` + `asyncio.shield`; do not `await` them unshielded from a handler that can be cancelled.

### Client (`client/Sources/CaptureStream/`)

| Context | Owns / touches |
|---|---|
| Main actor | `StreamClient` (all state, `ConnectionMachine`, `retry` work item), `ControllerLink`, `ControllerInput`, `WebRTCBridge`, SwiftUI; `UserDefaults.didChangeNotification` observer (`queue: .main`) -> `VideoPipeline.loadSettings`; `VideoView.layout` -> `VideoPipeline.setViewPixelSize` |
| `"control"` queue (`.userInitiated`, `StreamClient.controlQueue`) | `NWConnection` callbacks and the 1 s `DispatchSourceTimer`. Each stamps the arrival time with `StreamClient.clock()` and hops to main with the token; nothing else runs here |
| `VideoPipeline.queue` (`"video"`, serial, `.userInteractive`) | All reassembly and decode state: `assembler` (`FrameAssembler`), `session`, `jpegFormat`, `size`, `hardwareFailures`, `useSoftwareDecoder`, `generation`, `presentedSeq`, `shownSeq`; `UDPReceiver` for video runs here; `renderer.enqueue` and `renderer.flush`; `reset` hops here |
| VideoToolbox thread | The output handler only stores `(status, image)` in a local `OSAllocatedUnfairLock` box; `decodeAndShow` on the video queue reads it after `VTDecompressionSessionDecodeFrame` returns |
| Metal completion thread | `Upscaler` completion calls `showLater`, which does `queue.async` back to the video queue, re-checks `generation` and `seq > shownSeq`, then `show` and `stats.frameShown`. Measured on the real link (1080p60): the hop waits a median 0.03 ms and p90 1-3 ms for the video queue, about 1 ms of delay in all; a lock-based display step was considered and not made |
| `"audio"` queue (`.userInteractive`) | `UDPReceiver` for audio, `Wire.parseAudio`, `AudioPlayer.handle` |
| CoreAudio real-time thread | `AudioPlayer.render` (`AVAudioSourceNode` block) |
| Global queue / `Atomic` guard | `WebRTCBridge.postOffer` callbacks |

Locks and guards:
- `VideoPipeline.state` (`OSAllocatedUnfairLock<PictureState>`): `settings`, `viewPixels`, `status`, `nextDue` (fps cap); written from main, read on the video queue.
- `Upscaler.lock` (`NSLock`): serialises `upscale` and guards config, pools, scaler, scratch. `InFlightCounter` has its own `OSAllocatedUnfairLock` so the GPU completion handler never waits behind an `upscale` call still encoding; `isBusy` reads it without `Upscaler.lock`.
- `AudioPlayer.lock` (`os_unfair_lock`): ring indices, `buffered`, `priming`, `lastSequence`. Lock order: ring lock, then `StreamStats` lock (`addAudioGap`, `addAudioSkip` inside `handle`); never take the ring lock while holding the stats lock.
- `StreamStats.lock` (`OSAllocatedUnfairLock`): all counters; called from the video queue, audio queue and main.
- `FrameAssembler` and `ConnectionMachine` take no locks: the first is video-queue-only, the second main-actor-only.

Rules a change must keep (client):
- Nothing queues video. The re-dispatch in `present` (`showLater`) moves one decoded frame; it is not a frame queue. Late or older frames are dropped (`FrameAssembler.add`, `shownSeq` check).
- `renderer.enqueue` and `renderer.flush` happen only on the video queue; `renderer` is fetched once in `VideoPipeline.init` on the main thread.
- Every other thread reaches reassembly and decoder state by hopping to `VideoPipeline.queue` (`reset` does this). Work finishing on another thread must re-check `generation` before showing.
- `VTDecompressionSessionDecodeFrame` keeps `flags: []`; the output handler must stay a box-fill. An async or temporal flag would leave the box empty on return and silently drop frames.
- The video receiver must keep running on `VideoPipeline.queue` (passed as `queue:` to `UDPReceiver`).
- Do not take a lock or allocate in `AudioPlayer.render` beyond the ring lock.
- `ConnectionMachine` stays pure: no sockets, timers or clocks; time arrives as `now` from a clock that counts through sleep (`StreamClient.clock`, `CLOCK_MONOTONIC`). Add reconnect rules there, effects in `StreamClient.perform`.
- Timestamp events where they arrive (`controlQueue`), not where the main thread gets to them.

## Key Abstractions

**Frame (wire):**
- Purpose: a JPEG sliced into 1380-byte payloads (`VIDEO_PAYLOAD` / `Wire.videoPayloadSize`), 20-byte header with `frame_id`, `index`, `count`, `capture_us`.
- Examples: `server/capture-streamd.py` `Streamer._send_datagrams`, `client/Sources/CaptureStream/FrameAssembler.swift`.
- Pattern: drop-on-loss, wrapping `UInt32` frame IDs compared by wrapping distance.

**`FrameAssembler`:**
- Single buffer at `index * videoPayloadSize` while every slice conforms; one `Data` per slice after the first non-conforming slice (never moves back).
- Bounds: `maxSlices` 4096, `maxPartials` 8; eviction prefers partials far ahead of the last shown, then longest idle; evicted IDs remembered (16) so late slices do not take a slot.
- Resync: a frame ID more than `restartGap` 600 behind, or `lateResyncFrames` 30 late frames in a row, forgets the numbering.
- Reports `skipped` (frame IDs never completed, capped at 4096) and `incomplete` (partials given up on) in `Completed`; `StreamStats` shows them as dropped and incomplete.

**`Session` (server):** generation-numbered, owner compared by writer identity (`is`); `_current(session)` compares `gen`, so a stale supervisor does nothing after a takeover.

**`ConnectionMachine`:** `State` (`idle`, `connecting`, `streaming`, `reconnecting(attempt:)`, `failed(String)`), `Event`s with tokens, `Effect`s. Constants: `watchdog` 3 s, `connectTimeout` 10 s, `handshakeTimeout` 25 s (covers a slow `pre_start`), `giveUpWindow` 30 s, `stableStreaming` 10 s, `warningLifetime` 5 s.

## Entry Points

**Server:**
- Location: `server/capture-streamd.py` (`run()` -> `asyncio.run(main())`; `python3 capture-streamd.py [--config PATH] [--demo]`)
- Triggers: systemd user unit `server/capture-streamd.service` (installed by `server/install.sh`) or manual run. `ConfigError` exits with status 2 and one line on stderr.

**Client app:**
- Location: `client/Sources/CaptureStream/CaptureStreamApp.swift` (`@main CaptureStreamApp`, `applyLaunchArguments`, `AppDelegate`)
- Flags: `--connect <host> [--mode m]`, `--controller <ip>`, `--upscale`/`--no-upscale`, `--show-stats`, `--log-stats`.

**Probe:** `tools/probe.py` (`main()`, `frame_loss`); **Smoke:** `tools/smoke.sh`.

## Architectural Constraints

- **Threading:** see Threading Model. Server is asyncio plus 3 reader/drain threads and an optional pacer thread per Streamer; client media runs off the main actor on the video and audio queues.
- **Global state:** server module level has only `log`, `DEFAULT_CONFIG`, `_send_locks`. `load_config` copies `modes` so `DEFAULT_CONFIG` is never mutated; a config `[modes]` table adds to or replaces built-in modes by name. Client: `UserDefaults.standard` is shared; singletons are `@StateObject`s of `CaptureStreamApp`.
- **Fixed ports:** client binds UDP 47101/47102 with `SO_REUSEADDR` (`Wire.videoPort/audioPort`); one stream per Mac. Server sends to the TCP peer's IP, so NAT between hosts breaks it. `hello` may name other ports (`parse_hello` accepts 1-65535).
- **Protocol:** version byte is 1 on both sides; neither side checks it on receive.
- **MTU:** datagrams capped at 1400 B (`MAX_DATAGRAM`); no FEC or retransmit.
- **Pacing:** `capture_us` is stamped on the reader thread before pacing, so reported delay includes pacing time (up to `pace_fraction` of a frame interval). `pace_plan` never spaces groups closer than `MIN_PACE_GAP` 1 ms.
- **Clock sync:** delay figures use wall clocks plus the ping/pong offset (`StreamStats.setClockOffset`); only meaningful after the first pong.
- **Control line size:** a control line over the asyncio reader limit drops only that client (`ValueError` in `serve_client`).
- **Circular imports:** none (single Swift module, single-file Python).

## Anti-Patterns

### Adding a queue to the video path

**What happens:** buffering frames (a deque between reader and sender, a frame queue before decode) to smooth jitter.
**Why it's wrong:** delay builds up; low delay is the product.
**Do this instead:** keep `FrameSlot` newest-wins on the server and drop in `FrameAssembler`/`present` on the client.

### Touching video state or the renderer off the video queue

**What happens:** calling `renderer.enqueue`/`flush` or mutating assembler/decoder state from main, VideoToolbox's thread or a Metal thread.
**Why it's wrong:** unsynchronised data races; a frame from before a reset can be shown after it.
**Do this instead:** `queue.async` onto `VideoPipeline.queue` and re-check `generation` and `seq` as `VideoPipeline.present` and `reset` do.

### Reconnect logic in `StreamClient`

**What happens:** adding timers or branching on connection state in the shell.
**Why it's wrong:** the rules become untestable and race with token checks.
**Do this instead:** add an `Event`/`Effect` and a transition in `client/Sources/CaptureStream/ConnectionMachine.swift` with a test in `client/Tests/CaptureStreamTests/ConnectionMachineTests.swift`.

### Closing a stream or socket from another thread

**What happens:** closing a pipe or the UDP socket while a reader or sender thread is still using it.
**Why it's wrong:** reused descriptor numbers, `EBADF`, sends to the wrong file.
**Do this instead:** let the owning thread close in its `finally`; kill ffmpeg so reads return empty; close the socket last in `Streamer._release`.

### Duplicated wire constants

**What happens:** changing a header in one file.
**Why it's wrong:** three hand-kept copies drift silently.
**Do this instead:** change `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py` together and update the golden tests and `client/Tests/CaptureStreamTests/Fixtures/`.

## Error Handling

**Strategy:** narrow `except` at I/O boundaries, tell the client in-band, never raise on bad client input.

**Patterns:**
- Server: `parse_hello` returns `(None, message)`; non-fatal `{"type":"error"}` for a bad hello keeps the connection; `fatal: true` ends the client's session. Control-send failure is `OSError`/`TimeoutError`, caught in `Server.handle`. Hooks time out after `HOOK_TIMEOUT` and are SIGKILLed by group. `Streamer.start` cleans up fully on failure.
- Client: `ConnectionMachine` turns failures into `.failed(message)` or `.reconnecting`; `StreamClient.perform` returns a message for local failures (ports, audio) which becomes `.localFailure`. Hardware decode falls back to ImageIO after 3 consecutive failures; a failed decode call invalidates the session so the next frame rebuilds it. `Upscaler.upscale` returns `false` and the frame is shown raw.

## Cross-Cutting Concerns

**Logging:** server uses `logging` (`log = logging.getLogger("capture-streamd")`, INFO); client prints state and stats lines only with `--log-stats` (format pinned in `StreamStats.Snapshot.logLine`, read by `client/scripts/`).
**Validation:** `validate_config` at start-up, `parse_hello` and `custom_mode` per hello; `Wire.parseVideo`/`parseAudio` return nil for bad packets; `FrameAssembler.add` rejects out-of-range counts and mismatched stored counts.
**Authentication:** none; the control port is open to the LAN.
**Testing:** server `server/tests/` (unittest, `python -X dev -W error`), client `client/Tests/CaptureStreamTests/` (`swift test`, also under ThreadSanitizer), both in `.github/workflows/ci.yml`.

---

*Architecture analysis: 2026-11-29*
