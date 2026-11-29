---
last_mapped_commit: 88830dc4d94b660e01c61e5b40a5941a3bb0e533
last_mapped_at: 2026-11-29
---
# Codebase Concerns

**Analysis Date:** 2026-11-29

Scope: `server/capture-streamd.py` (360 lines), `client/Sources/CaptureStream/*.swift`, `tools/probe.py`, `server/install.sh`, `server/capture-streamd.service`, `client/make-app.sh`. Each item is marked **Verified** (confirmed in code at the cited lines) or **Not reproduced** (follows from the code and platform semantics but was not run). Items from the brief that were checked are marked "(brief)".

## Tech Debt

**No tests, no CI (brief) - Verified:**
- Issue: `git ls-files` lists no test file, no test target in `client/Package.swift` (one `.executableTarget`), and no `.github/` or other CI config. Executable targets are also awkward to unit-test; protocol and reassembly logic has no seam.
- Files: `client/Package.swift`, `server/capture-streamd.py`, `client/Sources/CaptureStream/VideoPipeline.swift`, `client/Sources/CaptureStream/Protocol.swift`
- Impact: Every concern in this file is unguarded against regression. `tools/probe.py` is the only integration check and it is manual.
- Fix approach: Split the pure logic into a library target (`Wire` parsing, frame reassembly, `custom_mode`-style validation) and add `Tests/`. Server: `unittest` for `custom_mode`, hello validation, and the JPEG splitter in `Streamer._video_loop` (extract it into a pure function first). Add a CI job that runs `python3 -m py_compile`, the server tests and `swift build`.

**Wire-format constants duplicated in three places (brief) - Verified:**
- Issue: Header layout, magics and ports are hand-copied: `server/capture-streamd.py:29-34` (`VIDEO_HEADER = "!2sBBIHHQ"`, `AUDIO_HEADER`, `PROTOCOL_VERSION`), `client/Sources/CaptureStream/Protocol.swift:5-13,29-47` (offsets `4`, `8`, `10`, `12` hard-coded in `parseVideo`), and `tools/probe.py:18-19`. Ports 47100/47101/47102 appear in `server/capture-streamd.py:43,302`, `Protocol.swift:6-8`, `tools/probe.py:25-29`, `server/config.example.toml:5`.
- Impact: A header change silently breaks one consumer. Nothing checks that the three agree.
- Fix approach: Keep one written spec (the docstring at `server/capture-streamd.py:8-11` is the de facto spec) and add a golden-bytes test that packs a header in Python and parses it in Swift, or at least in `tools/probe.py`.

**Protocol version and flags are never checked - Verified:**
- Issue: Server writes `PROTOCOL_VERSION` and `flags=0` (`server/capture-streamd.py:154,207`). `Wire.parseVideo`/`parseAudio` check only magic bytes (`Protocol.swift:30,41`); byte 2 (version) and byte 3 (flags) are ignored. The JSON `hello`/`ok` exchange carries no version either (`StreamClient.swift:109`, `capture-streamd.py:307`).
- Impact: A future incompatible server is parsed as if it were v1, producing garbage instead of a clear error.
- Fix approach: Send `version` in `hello`/`ok`; drop packets whose version byte differs and surface a warning.

**Startup config is not validated - Verified:**
- Issue: `load_config` (`server/capture-streamd.py:60-68`) does `config.update(tomllib.load(f))`. Unknown keys and typos pass silently; a missing file falls back to defaults with only an info log. `default_mode` is never checked against `modes`, so `modes[mode_name]` is only hit later at hello time (`:294`) and a bad `default_mode` yields `unknown mode` to every client.
- Fix approach: Validate keys, types and `default_mode in modes` after load; exit non-zero with a clear message.

**`install.sh` and the unit file can disagree on the interpreter - Verified:**
- Issue: `server/install.sh:6` checks whichever `python3` is first on `PATH` for 3.11+, but `server/capture-streamd.service:6` hard-codes `/usr/bin/python3`. On a host where `PATH` python is newer than `/usr/bin/python3` (pyenv, Homebrew-on-Linux), install succeeds and the service fails at `import tomllib`.
- Fix approach: Have `install.sh` write the resolved interpreter path into the installed unit, or check `/usr/bin/python3` explicitly.

**`tools/probe.py` weaknesses - Verified:**
- Issue: `frames` (`tools/probe.py:64,94`) is only pruned when a frame completes, the same pattern as the client. `VIDEO_HEADER.unpack_from(data)` (`:90`) and `AUDIO_HEADER.unpack_from(data)` (`:75`) raise `struct.error` on any short packet, killing the audio thread or aborting the run. `json.loads(line)` in `control_reader` (`:53`) is unguarded.
- Fix approach: Guard unpack with a length check; prune old frame ids.

## Known Bugs

**Concurrent `hello` messages can orphan an ffmpeg (brief) - Verified:**
- Symptoms: Two clients (or a client plus a stray connection) sending `hello` close together leave one ffmpeg running with no owner. It keeps the capture device and keeps streaming UDP to the first client's IP until the daemon restarts.
- Files: `server/capture-streamd.py:235-249` (`stop_session`), `:285-307` (`start_session`)
- Cause: `self.lock` is held only inside `stop_session` (`:238-242`) and around the final assignment (`:304-305`). Between them the coroutine awaits `stop_session` (`:299`), the `pre_start` hook (`:300`, up to 15 s timeout at `:230`) and `asyncio.to_thread(streamer.start)` (`:303`). A second `hello` passes through the same gap, both create a `Streamer`, and the second `self.session = (writer, streamer)` (`:305`) overwrites the first without stopping it. The first client's `handle` cleanup, `stop_session(owner=writer)` (`:259`), sees `self.session[0] is not owner` and returns (`:239`), so nothing ever stops it.
- Workaround: Restart `capture-streamd`.
- Fix approach: Hold one lock (or a per-server "starting" state) across the whole stop, hook, start and assign sequence, and run the `stop_session` body without releasing it. Stop any prior streamer found at assignment time.

**`Streamer.start` is unguarded (brief) - Verified:**
- Symptoms: If `subprocess.Popen` raises (ffmpeg not installed gives `FileNotFoundError`; `EAGAIN`; bad `pass_fds`), the exception escapes `start_session` and the client receives no `error` or `ok`. Its connection is torn down with an asyncio "Unhandled exception in client_connected_callback" traceback.
- Files: `server/capture-streamd.py:110-130`, `:83` (socket created in `__init__`), `:111` (`os.pipe`)
- Cause: `audio_r` and `audio_w` are created at `:111` and only `audio_w` is closed on the success path (`:124`). On failure both pipe fds leak. The UDP socket opened in `Streamer.__init__` (`:83`) is only closed by `stop()` (`:143`), which is never called for a streamer that did not get assigned. `post_stop` is skipped even though `pre_start` already ran (`:300`), so a hook that frees the card is not undone.
- Fix approach: Wrap `Streamer(...)` + `start()` in try/except in `start_session`; on failure close both fds and the socket, run `post_stop`, and `send({"type": "error", ...})`.

**`hello` parsing accepts untyped input (brief) - Verified (probed with Python 3):**
- Symptoms: Each of these raises inside the connection handler (traceback in the log, connection closed, no reply) instead of a protocol `error`:
  - Non-object JSON such as `[1]` or `123`: `msg.get("type")` at `server/capture-streamd.py:276` raises `AttributeError`. `json.loads` accepts both.
  - Bytes that are not UTF-8: `json.loads` raises `UnicodeDecodeError`, which is not a `JSONDecodeError` (`:273-275` only catches the latter).
  - `"mode": [..]` or any unhashable value: `mode_name in modes` (`:294`) raises `TypeError`.
  - `"video_port": null` / non-numeric: `int(msg.get("video_port", 47101))` at `:302` raises `TypeError`/`ValueError`.
  - `"width": Infinity` (Python's json accepts it): `int(msg["width"])` in `custom_mode` (`:325`) raises `OverflowError`, which `:326` does not catch.
- Port range: `int(...)` has no 1-65535 check. `sendto` to port `70000` or `-1` raises `OverflowError`, which is not an `OSError` (verified), so the `except OSError` at `:157` and `:210` does not catch it. The sender thread dies with a thread traceback while ffmpeg keeps running, and the stream is only reported as "no frames" by `check_frames` after 4 s. Port `0` raises `OSError` per packet, logged once per datagram at 60+ fps (`:158`).
- Fix approach: Reject non-dict messages, catch `(ValueError, UnicodeDecodeError)` around `json.loads`, validate `mode` is a `str`, validate ports with `1 <= p <= 65535` and reply `error`. Widen `custom_mode`'s except to include `OverflowError`.

**Client `VideoPipeline.reset` races with `handle` (brief) - Verified:**
- Symptoms: Possible use of an invalidated `VTDecompressionSession`, torn `partials` dictionary access (crash), or a stale `lastShown` after a reset.
- Files: `client/Sources/CaptureStream/VideoPipeline.swift:75-86` (`reset`), `:89-112` (`handle`), `:146-168` (`decodeAndShow`)
- Cause: `StreamClient` is `@MainActor`, so `video.reset(...)` (`StreamClient.swift:179`) runs on the main thread. `handle` runs on the `"video"` `DispatchQueue` created in `UDPReceiver.swift:35`. Both touch `partials`, `lastShown`, `session`, `size`, `hardwareFailures` and `useSoftwareDecoder` with no lock (only `PictureState` is behind `state`, `:37`). `reset` calls `VTDecompressionSessionInvalidate(session)` (`:81`) while `decodeAndShow` may be calling `VTDecompressionSessionDecodeFrame` on it (`:154`). The receivers are already live when `ok` arrives (`StreamClient.swift:45-48` start before the TCP connection is ready), so packets are in flight at reset time.
- Related: the VT output closure (`:155-167`) mutates `hardwareFailures` and `useSoftwareDecoder` on a third thread (VideoToolbox's callback queue), and `present` (`:179`) and `show` (`:257`) can then run on the GPU completion thread (`:188-191`).
- Fix approach: Make `VideoPipeline` own a serial queue; have `reset` and `handle` both `queue.async`/`sync` onto it, and have the VT and upscaler callbacks hop back to it before touching state.

**Any packet from any host can freeze the stream - Verified:**
- Symptoms: One UDP datagram to the client's video port with a valid `"CV"` header, `count = 1` and `frame_id = 0xFFFFFFFF` completes immediately and sets `lastShown` to that value (`VideoPipeline.swift:107`). Every genuine frame after that fails `packet.frameID > lastShown` (`:91`) and is discarded until the next `ok`/`reset`.
- Files: `client/Sources/CaptureStream/UDPReceiver.swift:41` (`recv`, source address discarded), `client/Sources/CaptureStream/Protocol.swift:29-38`, `VideoPipeline.swift:89-107`
- Fix approach: See Security. At minimum, bound how far `frameID` may jump ahead of `lastShown`, and `connect()` the UDP socket to the server IP so the kernel filters senders.

**Warning banner never clears - Verified:**
- Symptoms: After the server reports `no frames from the capture card`, the red banner stays on screen even after frames resume.
- Files: `client/Sources/CaptureStream/StreamClient.swift:191-192` (sets `warning`), `:39` (only `connect()` resets it to `nil`), `client/Sources/CaptureStream/Views.swift:56-58`
- Fix approach: Clear `warning` when a frame is shown (stats `fps > 0` in `tick`) or when the server stops sending the error.

**`post_stop` is skipped when the service is stopped - Verified:**
- Symptoms: `systemctl --user stop capture-streamd` (SIGTERM) ends the daemon without running `post_stop`, so a hook that hands the card back to another program does not run.
- Files: `server/capture-streamd.py:339-360` (only `KeyboardInterrupt`/SIGINT is handled; `signal` is imported only for `killpg` at `:135,139`), `server/capture-streamd.service`
- Fix approach: Install a SIGTERM handler with `loop.add_signal_handler` that stops the active session (including `post_stop`) before exit.

**Client main-thread ping timer may stall during UI tracking - Not reproduced:**
- Files: `client/Sources/CaptureStream/StreamClient.swift:119` (`Timer.scheduledTimer`, default run-loop mode), `server/capture-streamd.py:36,266` (`PING_TIMEOUT = 3.0`)
- Risk: Timers in the default mode do not fire while AppKit is in an event-tracking mode (open menu, live resize). If that lasts more than 3 s the server drops the session as "stopped pinging". Not reproduced.
- Fix approach: Add the timer to `.common` modes, or send pings from a `DispatchSourceTimer`.

## Security Considerations

**No authentication anywhere (brief) - Verified:**
- Risk: Any host that can reach TCP 47100 can start or take over a stream. `hello` from a new client calls `stop_session(replaced_by=writer)` (`server/capture-streamd.py:299`), which evicts the active viewer with `"another client connected"` (`:247`). The default bind is `0.0.0.0` (`:42`, `server/config.example.toml:4`). `README.md` states "the server has no authentication, so don't expose its ports to the internet."
- Files: `server/capture-streamd.py:251-307`
- Current mitigation: Documentation only; LAN deployment assumed.
- Recommendations: Support a shared secret in `hello` (compare with `hmac.compare_digest`) and refuse to evict an active session without it. Document `listen = "<LAN IP>"` or a firewall rule as the minimum. Add a limit on concurrent connections.

**Each `hello` runs configured shell hooks - Verified:**
- Risk: `run_hook` uses `asyncio.create_subprocess_shell(command)` (`server/capture-streamd.py:228`). The command comes from the server config only, not the client, so it is not client-injectable. But any unauthenticated `hello` triggers `post_stop` for the evicted session and `pre_start` (`:243-244,299-300`), up to 15 s each. Repeated hellos repeatedly invoke the hooks. On timeout `proc.kill()` (`:232`) kills only the shell, not its children, and the process is not awaited.
- Recommendations: Rate-limit hellos; start hooks in their own session and `killpg` on timeout, then `await proc.wait()`.

**UDP receivers accept packets from any sender (brief) - Verified:**
- Risk: `recv` (not `recvfrom`) on a socket bound to `INADDR_ANY` with no `connect` (`client/Sources/CaptureStream/UDPReceiver.swift:22,41`). Any host on the network can inject video or audio, freeze the stream (see Known Bugs), or exhaust memory (below). Audio injection plays attacker PCM (`AudioPlayer.swift:64-90`).
- Recommendations: Resolve the server address, `connect()` the UDP socket to it (the kernel then drops other senders), or compare `recvfrom` source to the server IP.

**Client memory growth from forged video headers - Verified:**
- Risk: `Array(repeating: nil, count: packet.count)` (`client/Sources/CaptureStream/VideoPipeline.swift:93`) allocates up to 65535 slots per new `frameID`, and incomplete frames are kept in `partials` until a later frame completes (`:98,106`). A stream of unique frame ids with `count = 65535` grows memory without bound.
- Fix approach: Cap `partials.count` (for example the newest 8 frames) and cap `packet.count` to a sane maximum (a 4096x4096 MJPEG frame is far below 65535 x 1380 bytes).

**Unprivileged-service hardening absent - Verified:**
- Files: `server/capture-streamd.service` has no `NoNewPrivileges`, `ProtectSystem`, `PrivateTmp` or similar. It is a user unit, so blast radius is limited to the user account; `ffmpeg` runs with the same rights.
- Recommendations: Add `NoNewPrivileges=yes`, `ProtectHome=read-only` (with the config dir allowed) and `PrivateTmp=yes`, keeping device access to `/dev/video0` and the pulse socket.

**Client builds are ad-hoc signed - Verified:**
- Files: `client/make-app.sh:15` (`codesign --sign -`). Users must bypass Gatekeeper (documented in `README.md`). Not a code risk, but there is no notarization path.

## Performance Bottlenecks

**A frame is sent as a burst of unpaced datagrams (brief) - Verified:**
- Problem: `_send_frame` (`server/capture-streamd.py:149-161`) loops `sendto` over `ceil(len(frame) / 1380)` slices (`VIDEO_PAYLOAD = 1400 - 20`, `:33`) back to back with no pacing. A 1080p MJPEG frame of about 140 KB is roughly 100 datagrams in one burst; the README quotes 35-145 Mbps.
- Cause: Bursts overflow switch/Wi-Fi queues and the client receive buffer, set to `1 << 20` for video (`StreamClient.swift:45`) and capped by the kernel. Any lost slice drops the whole frame (`VideoPipeline.swift:97,105`). The server sets a 4 MiB `SO_SNDBUF` (`:84`).
- Improvement path: Spread slices across a fraction of the frame interval (for example `time.sleep` in 1-2 ms steps in the sender thread, or pace in groups), and add optional forward error correction for the last slices. Measure with `tools/probe.py` incomplete-frame counts.

**`Upscaler.upscale` has no cap on frames in flight (brief) - Verified:**
- Problem: Each call builds and commits a new command buffer (`client/Sources/CaptureStream/Upscaler.swift:77,118`) and returns immediately. Nothing counts or limits outstanding buffers; there is no semaphore, and `CVPixelBufferPool`s are created without a maximum count (`:183-191`). If the GPU falls behind (for example 4K output on a busy GPU), frames queue up, adding latency and memory. This contradicts the pipeline's no-queue design stated at `VideoPipeline.swift:8-10`. Frames are also not dropped when stale.
- Fix approach: Add a `DispatchSemaphore(value: 2)` signalled in `addCompletedHandler`; on `wait(timeout: .now())` failure return `false` so the pipeline shows or drops the frame immediately. Set `kCVPixelBufferPoolMinimumBufferCountKey`/an allocation threshold.

**Video splitter rescans the whole buffer per read - Verified:**
- Problem: In `_video_loop` (`server/capture-streamd.py:163-191`) every 256 KiB read re-runs `buf.find(EOI, 3)` and `buf.find(SOI, 3)` from the start of the buffer, and `del buf[:frame_end]` copies the remainder. For a frame spanning several reads the scan is repeated. At 60 fps and 1080p the cost is modest but runs on the single sender thread in the GIL, in competition with `_audio_loop`.
- Improvement path: Remember the scan offset between reads; use a `memoryview`.

**Software JPEG fallback allocates per frame - Verified:**
- Files: `client/Sources/CaptureStream/VideoPipeline.swift:236-255` (`softwareDecode` creates a new `CVPixelBuffer` and `CGContext` per frame), `:160-162` (switches permanently after 3 consecutive hardware failures)
- Impact: Cards whose JPEGs the hardware decoder rejects run on the CPU path at full frame rate with no buffer reuse.
- Fix approach: Use a `CVPixelBufferPool`.

## Fragile Areas

**`StreamClient` has no pong watchdog and no reconnect (brief) - Verified:**
- Files: `client/Sources/CaptureStream/StreamClient.swift:133-149` (`tick` only sends `ping`), `:182-190` (`pong` only updates the clock offset), `:123-127` (any `.failed`/`.waiting` calls `fail`)
- Why fragile: If the server host stalls or the network drops without a TCP reset, the UI stays on `.streaming` with a frozen last frame until TCP gives up. There is no timer for "no pong in N seconds" and no "no video in N seconds" check. Any failure ends in `.failed` and the user must reconnect by hand; `.waiting` (a transient state in Network.framework) fails immediately. Contrast with `ControllerLink`, which has `scheduleReconnect` (`ControllerLink.swift:92-103`).
- Safe modification: Record the time of the last `pong` and the last shown frame; in `tick` fail or reconnect if both exceed a threshold (for example 3 s). Treat `.waiting` as a grace period.

**`partials` is pruned only when a later frame completes (brief) - Verified:**
- Files: `client/Sources/CaptureStream/VideoPipeline.swift:20,92-106`
- Why fragile: The only removal paths are `reset` and a frame completing (`:104-106`). Under heavy loss, where no frame completes, `partials` grows by one entry per `frameID` of buffered `Data` slices. Frames that stop partway when the server stops also stay until the next `reset`. Combined with the forged-header case above, there is no upper bound.
- Safe modification: Evict by age or by count at insertion (`:98`), not only at completion.

**Server `check_frames` runs only when a ping arrives - Verified:**
- Files: `server/capture-streamd.py:277-279,309-319`
- Why fragile: Error reporting is coupled to the client's ping, and it re-sends the same error every second while the condition holds. If ffmpeg dies, the session object remains in `self.session` until the client disconnects; the server does not restart ffmpeg or stop the session.
- Safe modification: Add a server-side watcher task that ends a dead session (and runs `post_stop`) and sends the error once.

**ffmpeg input assumes MJPEG framing - Verified:**
- Files: `server/capture-streamd.py:163-191`
- Why fragile: Frames are split on `FF D8 FF` / `FF D9` byte scans. The comment at `:164-165` asserts EOI "can't occur inside JPEG data"; cards that embed other JPEG streams (thumbnails) would split frames early. Not observed with any card in the repo; there is no test with sample card output.
- Safe modification: Add sample captures as fixtures when the splitter gets tests.

**Audio clock drift and out-of-order detection - Verified in code:**
- Files: `client/Sources/CaptureStream/AudioPlayer.swift:70-71,84-89,98-111`
- Why fragile: The server's pulse clock and the Mac's output clock are not locked; there is no resampling. Drift is corrected only by skipping audio when more than 60 ms is buffered (`:84-89`) or re-priming when dry (`:110`), each producing an audible glitch. The gap check `packet.sequence &- last > 1` (`:70`) also counts a reordered or duplicate packet as a gap (the unsigned difference wraps to a huge value) and moves `lastSequence` backwards (`:73`).
- Safe modification: Use signed difference for sequence comparison; consider light resampling for drift.

**Upscaled frames can display out of order relative to direct frames - Verified in code:**
- Files: `client/Sources/CaptureStream/VideoPipeline.swift:179-214`
- Why fragile: Upscaled frames are shown from the GPU completion handler (`:188-191`); when `upscale` returns `false` the same call shows the raw frame immediately (`:212`). A frame that falls back can appear before an earlier frame still on the GPU, then be overwritten by it. Samples are marked `DisplayImmediately` (`:268,292-298`), so the layer does not reorder.

**ControllerLink requests have no timeout - Verified:**
- Files: `client/Sources/CaptureStream/ControllerLink.swift:35,146,213-218`
- Why fragile: `replies[id]` is cleared only in `tearDown` or when the reply arrives. If the PS4 never answers `status` or `claim`, the link stays in `.connecting` forever; the data channels staying open means `.closed` never fires and no reconnect occurs.
- Safe modification: Time out requests (for example 3 s) and call `scheduleReconnect`.

**Clock offset stats are sticky - Verified:**
- Files: `client/Sources/CaptureStream/StreamClient.swift:31,182-190`, `client/Sources/CaptureStream/StreamStats.swift:18,71-73`
- Why fragile: The offset is only replaced by a round trip at or below the best seen (`rtt <= bestRTT`, never relaxed), so clock drift over a long session accumulates in the shown delay. Until the first pong the offset is `0`, so the first delay samples are meaningless. Display only; does not affect playback.

## Scaling Limits

**One session per server - Verified:**
- Current capacity: A single `self.session` (`server/capture-streamd.py:220`). A second client replaces the first by design. A capture card cannot be opened twice, so this is inherent.
- Limit: No spectating or multiple viewers; any `hello` evicts the viewer.
- Scaling path: Fan out one ffmpeg to several UDP destinations (needs a per-client port list in `Streamer`).

**Fixed client ports - Verified:**
- Files: `client/Sources/CaptureStream/Protocol.swift:7-8`, `UDPReceiver.swift:14` (`SO_REUSEADDR`)
- Limit: Video and audio ports are constants. Two app instances on one Mac collide on bind (`StreamClient.swift:52-53` reports it).

**IPv4 only - Verified:**
- Files: `server/capture-streamd.py:83` (`AF_INET`), `client/Sources/CaptureStream/UDPReceiver.swift:11,22`
- Limit: Setting `listen = "::"` would produce IPv6 `peer_ip` values that the `AF_INET` sender cannot use (`sendto` raises `OSError`/`gaierror`, logged per packet).

## Dependencies at Risk

**External binaries and services - Verified:**
- `ffmpeg` with `v4l2` and `pulse` inputs is an unpinned runtime dependency (`server/capture-streamd.py:102-108`, check at `server/install.sh:8`). Option behaviour (`-fflags nobuffer`, `-flush_packets`) varies by version; there is no version check.
- The controller feature depends on a third-party GPL service (Control4Free) and its undocumented-here protocol on port 4264 (`ControllerLink.swift:4-5,18`; `WebRTCBridge.swift:143-203` hand-builds HTTP). The HTTP response parser reads until the connection closes and requires a `v=0` prefix (`:194-201`); a server that keeps the connection open past the 5 s timeout (`:189-191`) fails the offer.
- Client requires macOS 14 and MetalFX support (`client/Package.swift:6`, `Upscaler.swift:38-40`); unsupported Macs get `not supported on this Mac` (`VideoPipeline.swift:69`).

## Missing Critical Features

**Reconnect and resilience (client) - Verified:** see "no pong watchdog and no reconnect" above. Blocks unattended or flaky Wi-Fi use.

**Server-side session supervision - Verified:** nothing restarts ffmpeg or tells the client to reconnect after the card is replugged (`server/capture-streamd.py:309-319` only reports it).

**Retransmission / loss recovery for video - Verified:** a lost slice drops the frame (`VideoPipeline.swift:97,105`); there is no FEC or NACK and no sender-side adaptation to loss.

## Test Coverage Gaps

**Everything is untested - Verified (no test files, no CI):**
- Frame reassembly and drop accounting: `client/Sources/CaptureStream/VideoPipeline.swift:89-112`. Priority: High (concurrency, memory, spoofing issues above).
- `hello` handling, `custom_mode`, hook and stop/start ordering: `server/capture-streamd.py:235-331`. Priority: High (the race and the unguarded start).
- JPEG splitter `_video_loop`: `server/capture-streamd.py:163-191`. Priority: Medium.
- Audio ring buffer and gap counting: `client/Sources/CaptureStream/AudioPlayer.swift`. Priority: Medium.
- `ControllerLink` claim/reconnect logic: `client/Sources/CaptureStream/ControllerLink.swift`. Priority: Low (needs a PS4 or a fake peer).
- Cross-language wire compatibility (Python vs Swift): `server/capture-streamd.py:29-34` vs `client/Sources/CaptureStream/Protocol.swift`. Priority: High.

---

*Concerns audit: 2026-11-29*
