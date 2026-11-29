# Architecture Patterns

**Domain:** Low-latency LAN video streamer (asyncio control plane + sender threads + ffmpeg child on Linux; UDP receive, VideoToolbox decode, Metal upscale, AVSampleBufferDisplayLayer on macOS)
**Milestone:** Reliability, Wi-Fi quality, tests and CI on the existing v0.3.0 app
**Researched:** 2026-11-29
**Confidence:** HIGH for ownership, state machines and seams (derived from the actual code in `server/capture-streamd.py`, `StreamClient.swift`, `VideoPipeline.swift` and the audit). MEDIUM for pacing numbers (need measuring on the owner's Wi-Fi).

The rule behind every choice below: **one owner per piece of mutable state, and no new queue that can hold more than one frame.** The wire format stays at v1 and only adds JSON message types that old peers already ignore (`default: break` in `StreamClient.handle`, `kind == ...` fall-through in `serve_client`).

## Recommended Architecture

```
SERVER (one file, stdlib only)                           CLIENT (SwiftPM: Core library + app)

 TCP handler (per connection, asyncio)                    UI / @MainActor
   parse_message() -> Hello|Ping|Bye|Invalid  [pure]        StreamClient (shell)  <-- effects --  ConnectionMachine [pure reducer]
        |                                                     |  owns NWConnection, timers,          ^ events (tcp, ok, pong, tick, timers)
        v                                                     |  receivers, display-sleep            |
   SessionManager  (ONLY writer of session state)             |
     one asyncio.Lock "transition lock"                       | reset / settings via queue.async
     generation counter, state enum                           v
     |-- start / takeover / stop / on_exit(gen)             VideoPipeline  (owns serial "video" queue)
     |-- hooks (pre_start once per session,                   UDPReceiver source  -> runs ON that queue
     |          post_stop once per pre_start success)         Wire.parseVideo [pure]
     |-- Supervisor task per session (waits OUTSIDE lock)     FrameAssembler [pure, bounded]  (only touched on video queue)
     v                                                        VT decode (sync) -> Upscaler (<=2 in flight) -> display layer
   Streamer (one ffmpeg incarnation)                        Audio: "audio" queue -> AudioPlayer ring (unchanged)
     reader thread: os.read -> JpegFrameSplitter [pure]
        -> LatestFrameSlot (1 frame, drop-oldest)
     pacer thread: slot -> pack_video_packets [pure]
        -> paced sendto (injected clock/sleep/sock)
     audio thread: unchanged (own thread, same socket)
     ffmpeg child (own process group)
   Session counters (frame_id, audio_seq) live on Session,
   NOT on Streamer, so a restart keeps IDs monotonic.
```

### Component Boundaries

| Component | Responsibility | Communicates With |
|-----------|---------------|-------------------|
| `parse_message` / `parse_hello` (server, pure) | Turn one raw line into a typed message or a protocol error string. Rejects non-dict JSON, bad UTF-8, non-str mode, ports outside 1-65535, `Infinity`/overflow sizes. Never raises. | `Server.serve_client` only |
| `Server` (asyncio handler) | Per-connection read loop, ping timeout, reply `pong`/`error`. Owns no session state. | `SessionManager` |
| `SessionManager` (new, server) | The only code that reads or writes the current session. Every transition (start, takeover, stop, restart, shutdown) runs under one `asyncio.Lock`. | `Server`, `Supervisor`, `Streamer` factory, hook runner, `notify(writer, msg)` |
| `Session` (dataclass) | `id`/generation, owner writer, mode, state, `frame_id` and `audio_seq` counters, restart history, `pre_start_ran` flag | `SessionManager` |
| `Supervisor` (task per session) | Waits for the streamer to exit **without** holding the lock, then asks `SessionManager.on_exit(generation)` | `SessionManager` |
| `RestartPolicy` (pure) | `next_delay(history, now) -> seconds | GIVE_UP` (backoff 0.5/1/2 s, max 3 in 30 s) | `SessionManager` |
| `Streamer` (one ffmpeg incarnation) | Spawn ffmpeg, start threads, `stop()`, expose `wait_exit()`. Owns fds and the socket; closes them itself on any failure inside `start()`. | `SessionManager`, reader/pacer/audio threads |
| `JpegFrameSplitter` (pure) | `feed(chunk) -> list[bytes]`, keeps a scan offset, bounded buffer, `reset()`. No IDs, no I/O. | reader thread |
| `LatestFrameSlot` | Single-slot hand-off reader to pacer; newer frame replaces an unsent one and bumps `frames_skipped` | reader, pacer |
| `pack_video_packets` (pure) | `(frame_id, frame, captured_us) -> list[bytes]` using the header struct | pacer, tests, golden vectors |
| `PacePlan` (pure) | `(n_packets, frame_interval) -> list[offset_seconds]` | pacer |
| `ConnectionMachine` (client, pure) | `reduce(state, event) -> (state, [Effect])`; no timers, no sockets, no Date() | `StreamClient` |
| `StreamClient` (client shell, `@MainActor`) | Executes effects: NWConnection, Timer/`DispatchSourceTimer`, UDP receivers, display-sleep; feeds events back with a connection-attempt token | `ConnectionMachine`, `VideoPipeline`, `AudioPlayer` |
| `ControlMessage` (client, pure) | Encode `hello`/`ping`/`bye`; decode `ok`/`pong`/`error`/`stopped` lines | `StreamClient`, tests |
| `FrameAssembler` (client, pure) | `ingest(VideoPacket) -> Result` with bounded partials, jump window, drop/loss counters | `VideoPipeline` (video queue only) |
| `VideoPipeline` (client) | Owns the serial queue, the assembler, VT session and decoder flags; the single place decoder state is touched | `UDPReceiver`, `Upscaler`, display layer, `StreamStats` |

### Data Flow

**Video (direction: card to screen), with the one allowed queue marked:**
ffmpeg stdout, reader thread (`os.read` + splitter, never sleeps), `LatestFrameSlot` (<= 1 frame, the only server-side queue), pacer thread (slices paced over at most half a frame interval), UDP, client kernel buffer, `"video"` queue (`Wire.parseVideo`, `FrameAssembler`, VT decode), `Upscaler` (<= 2 frames in flight, else show raw), `AVSampleBufferDisplayLayer`.

**Control (direction: client to server and back):** client `ConnectionMachine` effect `sendHello`, `parse_message`, `SessionManager.start`, hook, `Streamer.start`, reply `ok`. Pings drive `pong` and the client watchdog. Server pushes `error` (warning, stream continues) and `stopped` (terminal) at any time.

**Exit/supervision (direction: ffmpeg to owner):** `Streamer.wait_exit()` returns in a worker thread, `Supervisor` wakes, takes the transition lock, checks `generation`, then restarts or ends the session and notifies the owner.

## Server Session State Machine

### States and owner of transitions

| State | Meaning | Entered by | Left by |
|-------|---------|-----------|---------|
| `IDLE` | `session is None` | boot, `stop`, give-up | `start` |
| `STARTING` | lock held; old session stopped, `pre_start` run or running, streamer spawning | `SessionManager.start()` | success -> `STREAMING`; failure -> `IDLE` after cleanup and `post_stop` |
| `STREAMING` | ffmpeg alive, owner attached, supervisor armed | `start()` success, successful restart | `stop`, takeover, `on_exit` |
| `RESTARTING` | ffmpeg died; waiting out backoff (lock **not** held) then respawn (lock held) | `on_exit(gen)` | respawn ok -> `STREAMING`; policy says give up -> `STOPPING`/`IDLE` |
| `STOPPING` | lock held, streamer stopping, `post_stop` running, owner being notified | `stop`, takeover, give-up, shutdown | `IDLE` (or `STARTING` for a takeover in the same locked section) |

`SessionManager` is the only owner. `Server`, hook runner and sender threads never assign `session`. Threads talk to it only by exiting (the supervisor observes that).

### Rules that make concurrency safe

1. **One lock, whole sequences.** `start()` holds the lock from "stop previous" through hook, `Streamer.start`, and assignment. `stop(owner)` holds it from check through `post_stop`. This is the fix for the orphan-ffmpeg race. The previous design released the lock between stop and assign.
2. **Generation token.** Every `Session` gets a monotonically increasing `gen`. Anything asynchronous (supervisor wake-up, delayed restart, stop requests carrying an owner) re-checks `self.session is not None and self.session.gen == gen` **after acquiring the lock**. A stale actor does nothing and says nothing.
3. **Never wait for ffmpeg while holding the lock.** The supervisor waits on `Streamer.wait_exit()` (thread) and sleeps backoff delays outside the lock. It takes the lock only to decide and to respawn.
4. **Never `await` a client socket drain while holding the lock without a timeout.** Collect notifications (`stopped`, `error`) in a list and send them after release, each under `asyncio.wait_for(..., 1.0)`; a stalled evicted client must not block a takeover.
5. **Hooks pair up per session, not per ffmpeg incarnation.** `pre_start` runs once when a session starts, `post_stop` once when it ends (including start failure after `pre_start` succeeded, and SIGTERM shutdown). A supervisor restart reuses the card claim and runs **no** hooks.
6. **Counters outlive streamers.** `frame_id` and `audio_seq` live on `Session`, passed into each `Streamer`. If they reset to 0 on restart, the client's `frameID > lastShown` check discards every frame until the next `ok`. This is the most important interaction between supervision and the existing client.
7. **Sender-thread death is ffmpeg death.** Wrap `_video_loop`/pacer/`_audio_loop` bodies in `try/except Exception`; on failure log, set `streamer.failed`, kill the process group. The supervisor then handles it through the one exit path.

### How a supervisor restart interacts with concurrent events

| Concurrent event | What happens |
|------------------|--------------|
| ffmpeg exits, nothing else happening | Supervisor takes lock, gen matches, `RestartPolicy` returns delay. Send `{"type":"error","message":"capture restarted"}` to owner, release lock, sleep, retake lock, re-check gen, respawn with same counters, no hooks. |
| Takeover `hello` arrives while ffmpeg is alive | Takeover takes lock, `gen` bumps, old streamer stopped, `stopped` sent to old owner, new session starts. Old supervisor wakes from `wait_exit`, takes lock, gen mismatch, returns silently. |
| Takeover arrives during the backoff sleep (lock free) | Takeover proceeds normally. `session.supervisor_task.cancel()` ends the sleep; if the sleep already finished the gen check ends it. |
| Takeover arrives while the supervisor holds the lock respawning | Takeover queues FIFO on the lock, then stops the freshly respawned streamer. No orphan, no double process. |
| Owner disconnects during backoff | `handle()` `finally` calls `stop(owner=writer)`. It sees the session, cancels the supervisor, runs `post_stop`. |
| Owner disconnects while supervisor holds the lock | Disconnect waits, then stops the new streamer. |
| Supervisor exhausts retries | Under the lock: state `STOPPING`, `post_stop`, session cleared, send `error` then `{"type":"stopped","reason":"capture failed repeatedly; check the card"}`. The client treats `stopped` as terminal, so no reconnect loop. |
| Same client sends a second `hello` (mode change) | Same path as takeover, but `replaced_by is old_writer`, so no `stopped` is sent to itself. |
| SIGTERM | `loop.add_signal_handler(SIGTERM, ...)` sets a shutdown event; `main` calls `manager.shutdown()` which is `stop()` under the lock (includes `post_stop`), then closes the server. Fixes the skipped `post_stop`. |
| Frozen card (ffmpeg alive, no frames) | The supervisor also polls `streamer.last_frame_time` (replacing the ping-coupled `check_frames`): warn once at `NO_FRAMES_TIMEOUT`, treat as exit and restart after a longer threshold. Reuses the same restart path. |

## Client Connection State Machine

Lives in the Core library as a pure reducer. `StreamClient` keeps `@Published state` for SwiftUI, but derives it from the machine instead of mutating it ad hoc.

```swift
enum ConnState: Equatable {
    case idle
    case connecting(attempt: Int)                    // TCP open or waiting for `ok`
    case streaming
    case reconnecting(attempt: Int)                  // backoff timer or re-handshake in progress
    case failed(String)
}
// context carried alongside: hasStreamed: Bool (reached .streaming at least once this user session)
```

Events (everything carries the `attemptToken` of the NWConnection that produced it; the shell drops events whose token is stale):

| Event | Source |
|-------|--------|
| `userConnect(host, mode)`, `userDisconnect` | UI / launch args |
| `tcpReady`, `tcpFailed`, `tcpWaiting`, `tcpClosed` | NWConnection state handler / receive completion |
| `ok`, `pong`, `warning`, `stopped(reason)` | decoded `ControlMessage` |
| `tick(now)` | 1 s timer (use `.common` run-loop mode or a `DispatchSourceTimer` so menus and live resize do not starve it) |
| `waitingGraceExpired`, `handshakeTimeout`, `retryTimerFired` | timers started by effects |

Transitions:

| From | Event | To | Effects |
|------|-------|----|---------|
| `idle`, `failed` | `userConnect` | `connecting(0)`, `hasStreamed=false` | open UDP receivers + audio (once per user session), open TCP, arm `handshakeTimeout` (about 25 s: must exceed the server's 15 s hook timeout plus ffmpeg start, since the server will not answer `hello` until that is done) |
| `connecting` | `tcpReady` | same | send `hello`, start tick timer |
| `connecting` | `ok` | `streaming`, `hasStreamed=true` | `video.reset(w,h)` (queue-hopped), prevent display sleep, clear warning, reset attempt counter |
| `connecting` | `tcpFailed` or `handshakeTimeout`, `hasStreamed=false` | `failed(msg)` | tear down everything |
| `connecting` | `tcpFailed` or `handshakeTimeout`, `hasStreamed=true` | `reconnecting(n+1)` or `failed` when cap reached | close TCP, schedule retry with backoff 1, 2, 4, 8 s (cap about 60 s total) |
| `connecting` | `tcpWaiting` | same | arm `waitingGraceExpired` (about 5 s); if it fires first, same as `tcpFailed`. `.waiting` is transient in Network.framework, today it fails instantly |
| `streaming` | `tick(now)` with `now - lastPong > 3.5 s` (pong watchdog; slightly above the server's 3 s ping timeout) | `reconnecting(1)` | close TCP, keep receivers and the last frame on screen, schedule retry |
| `streaming` | `tcpFailed` / `tcpClosed` | `reconnecting(1)` | same |
| `streaming` | `pong` | same | record `lastPong`, clock offset |
| `streaming` | `warning(msg)` | same | set `warning`; cleared when `tick` sees fps > 0 or on next `ok` |
| `reconnecting` | `retryTimerFired` | `connecting(attempt)` | open TCP (receivers are still open) |
| any | `stopped(reason)` | `failed("Streaming stopped: ...")` | teardown. **Never reconnect after `stopped`** (takeover must not start a fight) |
| any | `userDisconnect` | `idle` | send `bye`, tear down everything |
| `reconnecting` | cap reached | `failed("Lost the connection to the server.")` | teardown |

Design points:
- **Keep UDP receivers and audio open across reconnect attempts**; only the TCP connection and `ok` handshake repeat. Rebinding fixed ports 47101/47102 on every attempt is churn and a window for bind failures. Close them only on `idle`/`failed`.
- **Connection token.** `Task { @MainActor in ... }` hops make stale callbacks from a cancelled `NWConnection` arrive late. Each attempt increments `attemptToken`; the shell drops events from older tokens. Without it a late `.failed` from attempt N kills attempt N+1.
- **Server-initiated end vs. network loss** are different events (`stopped` vs `tcpClosed`/watchdog). That distinction is the entire takeover-safety rule.
- **Video stall is a warning, not a reconnect trigger.** If pongs arrive the server is up, and the server supervisor owns capture recovery. A reconnect for "no video" would restart a healthy session.
- **Time is injected.** The reducer takes `now` in events, so watchdog and backoff tests need no sleeping.

## Client Thread and Queue Ownership After the Change

| Context | Owns / may touch | Must not touch |
|---------|------------------|----------------|
| `@MainActor` | `StreamClient`, `ConnectionMachine` state, all `@Published` values, NWConnection (started on `.main`), timers, UI | assembler, decoder state, VT session |
| `VideoPipeline.queue` (serial, `.userInteractive`, new owner) | `FrameAssembler`, `session`, `jpegFormat`, `size`, `hardwareFailures`, `useSoftwareDecoder`, `lastShown`; runs `UDPReceiver` read source handler, `Wire.parseVideo`, `handle`, `decodeAndShow`, `reset`, VT output handling | main-actor state |
| `"audio"` queue | unchanged (`AudioPlayer.handle`, ring under `os_unfair_lock`) | |
| Metal completion thread | only `show(sampleBuffer)` and `stats.frameShown`; both are thread-safe. Releases the in-flight semaphore | assembler, VT flags, anything else `queue`-owned |
| CoreAudio render thread | unchanged | |
| `PictureState` lock | settings, view size, status, `nextDue`; written from main, read on `queue` | unchanged |

Changes:
1. `VideoPipeline` creates its own serial queue and passes it to `UDPReceiver` as the dispatch-source target queue (today `UDPReceiver` creates the `"video"` queue itself). The receiver then calls `handle` already on the owning queue, with no extra hop on the per-packet path.
2. `reset(width:height:)` becomes `queue.async { ... }` (async, so main never blocks on a busy decode). Everything it touches is queue-owned, which removes the main-vs-video race without any lock on the packet path.
3. Decode flags (`hardwareFailures`, `useSoftwareDecoder`) are only mutated on `queue`. Keep `VTDecompressionSessionDecodeFrame` synchronous (no async flag) so the output handler runs on `queue`. Add `dispatchPrecondition(condition: .onQueue(queue))` at the top of `handle`, `reset` and the output handler so a future flag change fails loudly in debug.
4. `Upscaler`: add `DispatchSemaphore(value: 2)`; `wait(timeout: .now())` failure returns `false` so the frame is shown raw immediately, never queued. Signal in `addCompletedHandler`. This keeps the no-queue invariant on the GPU side and is cheap to test only on hardware, so it needs no seam beyond the Boolean result.
5. Stale pre-reset packets: `ok` can race with packets of the previous session still in the kernel buffer. The assembler uses serial-number comparison and a forward-jump window (about 600 frames, roughly 10 s at 60 fps) and resyncs after N consecutive out-of-window complete frames, so a stale or forged high `frameID` cannot freeze the stream permanently. `connect()`ing the UDP socket to the server IP is a cheap complement but not required for correctness.

## Where Pacing Belongs

**Separate pacer thread fed by a one-frame slot. Do not sleep in the thread that reads ffmpeg.**

Reason: `_video_loop` today reads and sends in one thread. If it sleeps between slices, it stops draining ffmpeg's stdout (a 64 KiB pipe). ffmpeg blocks on write, the capture side backs up, and delay builds invisibly inside ffmpeg and the kernel. That violates the product's core rule.

Design:
- **Reader thread:** `os.read` then `JpegFrameSplitter.feed()` then `slot.put(frame)`. Never sleeps. If the slot is occupied (pacer still sending the previous frame), the unsent frame is replaced and `frames_skipped` incremented. Skipping before any datagram is sent costs no bandwidth, unlike abandoning a half-sent frame.
- **Pacer thread:** `slot.take()` (blocking), `pack_video_packets`, `PacePlan` then send. Budget is `min(0.5 * frame_interval, ~8 ms)` per frame, in groups (for example 4 to 8 datagrams per group), using `time.sleep` per group against a monotonic deadline (not per-datagram sleeps; Linux sleep granularity makes per-datagram pacing both inaccurate and CPU-hungry). A frame that finishes late does not sleep at all.
- **Worst-case added delay** is bounded by the pacing budget (about 8 ms) plus at most one skipped frame. At 60 fps that is under half a frame interval.
- **Audio thread** is unaffected: separate thread, same socket, sends immediately. It only competes via the GIL, and `time.sleep` releases it.
- `frames_sent`/`last_frame_time` are written by the pacer (single writer), preserving the existing advisory-read rule.
- Make budget and group size config values with safe defaults (`pace_ms`, `pace_group`), `0` disables pacing. This lets the owner A/B on Wi-Fi using `tools/probe.py` incomplete-frame counts.
- Not recommended: `SO_MAX_PACING_RATE` or `SO_TXTIME`. They need qdisc support (fq/etf) that a user-level systemd service cannot assume, and they would be untestable on a Mac.

## Seams for Testing Without ffmpeg, VideoToolbox or a Network

### Server (stdlib `unittest`, single file kept)

The install story is one file, so keep `capture-streamd.py` as one file but arrange it as a pure core on top, effects below. Tests load it with `importlib.util.spec_from_file_location` (the hyphen prevents a normal import).

| Seam | Test it provides |
|------|------------------|
| `JpegFrameSplitter.feed()` | Split on EOI; split on next SOI when EOI missing; chunk boundaries at every byte offset; garbage before first SOI; embedded thumbnail case (documents the known weakness); unbounded buffer cap |
| `pack_video_packets()` + golden vectors | Header bytes equal the fixture; slice count/index/size at boundaries (1, 1380, 1381 bytes) |
| `parse_message` / `parse_hello` / `custom_mode` | Table of hostile inputs from the audit: `[1]`, `123`, invalid UTF-8, `"mode": []`, `"video_port": null`, `70000`, `-1`, `0`, `Infinity` |
| `RestartPolicy`, `PacePlan` | Pure arithmetic, injected `now` |
| `SessionManager` with fake `streamer_factory`, `run_hook`, `notify`, clock | Concurrent `hello`s leave exactly one streamer running (count `start`/`stop` on fakes); start failure triggers cleanup plus `post_stop`; supervisor/takeover/disconnect interleavings from the table above, driven with `asyncio.Event` gates in the fake streamer; hook pairing invariant |
| `Streamer` with injected `spawn` and `sock` | Use `[sys.executable, "-c", script]` as the "ffmpeg": a script that writes fixture JPEGs to stdout and PCM to the extra fd, then exits or crashes on demand. Exercises process-group kill, fd closure and supervisor restart against a real child with no ffmpeg installed |
| `Server.handle` with `asyncio.StreamReader` + fake writer | Control protocol end to end: hello, ok, ping, pong, bad input, `stopped`; no sockets, no ports |

Add a leak assertion helper (`len(os.listdir("/proc/self/fd"))` or `/dev/fd` equal before/after on a start/stop loop) for the "no leaked fds" requirement.

### Client (XCTest; requires a package split)

`Package.swift` becomes:
- `CaptureStreamCore` (library, Foundation only; no AppKit, VideoToolbox, Metal, Network): `Wire`/`Protocol.swift`, `FrameAssembler`, `ConnectionMachine`, `ControlMessage`, `ReconnectPolicy`.
- `CaptureStream` (executable, name unchanged so `make-app.sh` still works) depends on Core.
- `CaptureStreamCoreTests` (XCTest) depends on Core only. Testing an executable target directly is awkward; this is the reason for the split.

Cost to note: types the executable uses must become `public`. Do it mechanically in the extraction phase, not mixed with behaviour changes.

| Seam | Test it provides |
|------|------------------|
| `Wire.parseVideo/parseAudio` + golden fixture file | Same JSON/bin fixtures that the Python test generates; wrong magic, short packet, version byte. This is the Python-vs-Swift drift guard for the three duplicated constants |
| `FrameAssembler` | In-order, reordered, duplicate slices; loss accounting; partial eviction by count and age (bounded memory); `count = 65535` forged header rejected; wraparound at `UInt32.max`; stale high frameID then real frames resync |
| `ConnectionMachine` | Table-driven: every row of the transition table; stale-token events ignored; `stopped` never reconnects; first-connect failure is `failed`, post-stream failure is `reconnecting`; backoff schedule and cap; `.waiting` grace; injected `now` for the pong watchdog |
| `ControlMessage` | Encode/decode round trips, malformed and unknown types ignored |

Anything touching VideoToolbox, Metal, `AVSampleBufferDisplayLayer` stays untested by design and is covered by `--demo` plus manual checks. Keep `VideoPipeline` a thin shell: assembler output in, decode call out.

`tools/probe.py` stays the end-to-end check; give it the same short-packet guard and import the golden vectors so all three header definitions are exercised.

## Patterns to Follow

### Pattern 1: Pure core, effectful shell, injected effects
**What:** State machines and parsers return values or effect lists; shells perform I/O. **When:** every item in this milestone (splitter, assembler, connection machine, restart policy, pace plan).
```swift
func reduce(_ s: Context, _ e: Event) -> (Context, [Effect])
```

### Pattern 2: Generation-checked asynchronous actors
**What:** Any delayed actor re-validates `gen`/`attemptToken` after acquiring the lock or hopping to the main actor. **When:** supervisor, backoff timers, NWConnection callbacks.
```python
async with self._lock:
    if self.session is None or self.session.gen != gen:
        return
```

### Pattern 3: Queue confinement instead of locks on the hot path
**What:** Mutable decoder state belongs to one serial queue; other contexts `queue.async` in. **When:** `VideoPipeline` reset, settings that affect decoding, teardown.

### Pattern 4: Latest-wins single slot
**What:** The only queue is one frame; newer replaces older before transmission. **When:** reader-to-pacer hand-off, and the upscaler's in-flight cap.

## Anti-Patterns to Avoid

### Anti-Pattern 1: Sleeping in the thread that drains ffmpeg
**Why bad:** Pipe backpressure turns pacing into hidden latency inside ffmpeg. **Instead:** pacer thread plus one-frame slot.

### Anti-Pattern 2: Releasing the lock mid-transition
**Why bad:** Reproduces the orphaned-ffmpeg race. **Instead:** one lock across stop, hook, start, assign; stale actors guarded by generation.

### Anti-Pattern 3: Per-streamer frame counters
**Why bad:** Restart resets `frame_id` to 0 and the client discards every frame (`frameID > lastShown`). **Instead:** counters on `Session`.

### Anti-Pattern 4: Reconnecting on `stopped`, or on mere missing video
**Why bad:** Reconnect fights between two clients; restarting a healthy server session. **Instead:** `stopped` is terminal; only network loss or pong silence reconnects.

### Anti-Pattern 5: Tearing down and rebinding UDP ports per reconnect attempt
**Why bad:** Fixed ports, `SO_REUSEADDR` surprises, glitchy audio restart. **Instead:** receivers live for the user session.

### Anti-Pattern 6: Hooks per ffmpeg restart
**Why bad:** `post_stop` could hand the card to another program mid-restart. **Instead:** hooks per session.

## Scalability Considerations

Single session by design, so "scale" means stream load rather than users.

| Concern | 720p60 (about 35 Mbps) | 1080p60 (about 145 Mbps) | Lossy Wi-Fi |
|---------|------------------------|--------------------------|-------------|
| Burst size per frame | ~40 datagrams, usually survives unpaced | ~100 datagrams; pacing over about 8 ms needed | Pacing helps, FEC/retransmit still out of scope (needs v2) |
| Server CPU (Python, GIL) | splitter + pacer + audio fine | keep splitter scan-offset incremental; consider `memoryview` | n/a |
| Client memory | assembler bounded to about 8 partials | same; cap slices per frame | stale partials evicted by count/age, not only on completion |
| GPU backlog | semaphore 2 | semaphore 2, drop to raw frame | n/a |

## Suggested Build Order and Dependencies

```
1 Seams + CI (no behaviour change)
   |-- server track:  2 Input hardening -> 3 SessionManager -> 4 Supervisor/restart -> 7 Pacing
   |-- client track:  5 Pipeline queue + assembler bounds -> 6 Connection machine/watchdog/reconnect -> 8 Loss stat
```

| # | Step | Depends on | Why this position |
|---|------|-----------|-------------------|
| 1 | **Foundations:** extract `JpegFrameSplitter`, `pack_video_packets`, `parse_message`; SwiftPM Core split (`Wire`, `FrameAssembler` as a straight extraction); golden wire fixtures; `unittest` + XCTest scaffolds; CI (`py_compile`, server tests, `swift build`, `swift test`) | none | Everything later is tested against these seams. Pure moves only, so regressions are provable by `--demo` and probe |
| 2 | **Server input hardening:** validated `hello`, port range, `OverflowError`, sender-thread try/except, guarded `Streamer.start` with fd and socket cleanup | 1 | Small, closes the crash class, needed before the manager so its failure paths are real |
| 3 | **`SessionManager` + single transition lock + hook pairing + SIGTERM shutdown** | 2 | Core of the server fix; supervision builds on its lock and generation |
| 4 | **Supervisor + `RestartPolicy` + counters on `Session` + `error`/`stopped` reporting** | 3 | Needs the lock/generation model; counter persistence must ship with it or restarts freeze the client |
| 5 | **Client pipeline confinement:** `VideoPipeline` owns the queue, `reset` via `queue.async`, assembler bounds and jump window, upscaler semaphore | 1 (assembler) | Independent of the server track; must precede reconnect because reconnect calls `reset` repeatedly |
| 6 | **Client connection machine:** pong watchdog, reconnect, `.waiting` grace, timer in common modes, warning clear, attempt tokens | 5; ideally 3 and 4 (reconnect depends on takeover being clean) | Uses the protocol semantics (`stopped` vs loss) that steps 3 and 4 define |
| 7 | **Pacing:** reader/slot/pacer split, `PacePlan`, config knobs | 1 (splitter), 4 (so `Streamer` stops churning) | Touches `Streamer` internals; doing it after supervision avoids conflicting rewrites. Validation needs the owner's Wi-Fi |
| 8 | **Stats:** lost-frame count in overlay | 5 (assembler counters) | Pure plumbing once the assembler reports drops and evictions |

The two tracks can run in parallel after step 1. If a single stream of work is preferred, the order 1, 2, 3, 4, 5, 6, 7, 8 respects every dependency.

## Open Questions for Phase Research

- Pacing budget and group size are estimates; the right values need measurement on the owner's Wi-Fi (incomplete-frame rate in `tools/probe.py` against `pace_ms`). Plan the phase with an explicit measurement task, not a fixed number.
- Whether `hello` handling should become a per-connection task so `pong` keeps flowing during a slow `pre_start` hook. This document avoids it by giving the client a longer handshake timeout; revisit if hooks routinely take more than a few seconds.
- Exact reconnect cap (about 60 s assumed) is a product decision for the owner.
- `FrameAssembler` jump window and resync threshold need a quick property test against forged and wrapped IDs before being fixed.

## Sources

- `.planning/PROJECT.md`, `.planning/codebase/ARCHITECTURE.md`, `.planning/codebase/CONCERNS.md` (audit of 2026-11-29)
- `server/capture-streamd.py` lines 75-331 (Streamer, Server, session lock, `check_frames`)
- `client/Sources/CaptureStream/StreamClient.swift` (state enum, `fail`, ping `Timer`, `ok`/`stopped` handling)
- `client/Sources/CaptureStream/VideoPipeline.swift` (`partials`, `lastShown`, `reset`/`handle` ownership)
- `client/Package.swift` (single executable target; basis for the Core split)
- Confidence: HIGH (primary source: the repository itself). Pacing figures and Network.framework `.waiting` behaviour are from existing audit notes and general platform knowledge, MEDIUM.
