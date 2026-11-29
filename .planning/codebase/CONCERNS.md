---
last_mapped_commit: 8bd1e3836211766a6f60a18f1e81322a568ec9dd
last_mapped_at: 2026-11-29
---
# Codebase Concerns

**Analysis Date:** 2026-11-29

Scope: `server/capture-streamd.py` (1015 lines), `client/Sources/CaptureStream/*.swift`, `tools/probe.py`, `server/install.sh`, `server/capture-streamd.service`, `client/make-app.sh`, `.github/workflows/ci.yml`.

This document lists only what is still true on branch `reliability-wifi-tests`. Phases 1 to 4 fixed the earlier audit's races, unguarded starts, unvalidated input, unbounded memory, missing watchdog, unpaced bursts and missing tests (see "Resolved since the earlier audit" at the end). Nothing was run for this refresh: it was written by reading the code and the phase reports.

Evidence labels:
- **Verified in code** - the cited lines were read in this pass and show the behaviour. The consequence may still be reasoned; that is stated per entry.
- **From a review, not re-checked** - taken from a phase review or verification report; the code was not re-read for this claim.
- **Not exercised** - no test or run covers it.

## What is and is not tested

- Server: 191 unit and loopback tests under `-X dev -W error` and `tools/smoke.sh` (counts from `.planning/phases/04-wi-fi-stream-quality/04-UAT.md`, not re-run here). CI (`.github/workflows/ci.yml`) runs them on Python 3.11 and 3.13 (ubuntu-24.04), plus a `--demo` smoke test.
- Client: 116 tests (1 opt-in benchmark skipped), also under ThreadSanitizer, on `macos-15` in CI (same source, not re-run here). Test target is in `client/Package.swift`; pure types `FrameAssembler`, `ConnectionMachine`, `Wire` are well covered.
- Not exercised by any test: a real capture card (v4l2, PulseAudio/PipeWire), a real Wi-Fi link, the `StreamClient` shell with real sockets under ThreadSanitizer, `ControllerLink`/`WebRTCBridge` against a PS4 or Control4Free, sleep and wake, and the systemd unit. `--demo` stands in for the card; loopback has no loss mechanism.
- `client/scripts/e2e-reconnect.sh` is the only end-to-end check of the client shell. It last passed at `1ef1634`, before the Phase 3 fix round; it was not re-run at HEAD because the owner's app held UDP 47101/47102 (From a review, not re-checked: `.planning/phases/03-client-reliability/03-VERIFICATION.md`). 04-UAT.md records a later pass (exit 0, all steps), also not re-run here.

## Tech Debt

**Wire constants defined three times - Verified in code:**
- Issue: The header layout is still hand-copied in `server/capture-streamd.py` (`VIDEO_HEADER`, `AUDIO_HEADER`, `PROTOCOL_VERSION` at line 35, packing at lines 422 and 550), `client/Sources/CaptureStream/Protocol.swift` (offsets `4`, `8`, `10`, `12` hard-coded in `parseVideo`/`parseAudio`) and `tools/probe.py`. Ports 47100/47101/47102 appear in all three plus `server/config.example.toml`. `Wire.videoPayloadSize = 1380` in `Protocol.swift` duplicates `VIDEO_PAYLOAD` in the server and `FrameAssembler` depends on it.
- Impact: A drift is no longer silent for the header bytes: `server/tests/test_wire_golden.py` and `client/Tests/CaptureStreamTests/WireTests.swift` (with `Fixtures`) pin the layout. Nothing generates the three copies from one source, and I did not verify that the Swift fixtures are produced by the Python packer rather than copied by hand.
- Fix approach: Confirm the Swift fixtures are checked against the Python test's bytes in CI; if not, generate them from `server/tests/test_wire_golden.py`. Keep CLAUDE.md's "change all three" note.

**Protocol version and flags are never checked - Verified in code:**
- Issue: The server writes `PROTOCOL_VERSION` and `flags=0` (`server/capture-streamd.py:422,550`). `Wire.parseVideo`/`parseAudio` check only the two magic bytes (`client/Sources/CaptureStream/Protocol.swift:30,41`) and `tools/probe.py:96,111` ignore bytes 2 and 3. Neither `hello` nor the `ok` reply (`server/capture-streamd.py:736`) carries a version.
- Impact: A future incompatible server is parsed as v1 and produces garbage, not a clear error. Matters when WIFI-06 (FEC, needs wire format v2) is built.
- Fix approach: Add `version` to `hello` and `ok`; make the client drop packets with an unknown version byte and show a banner.

**`install.sh` and the unit file can disagree on the interpreter - Verified in code:**
- Issue: `server/install.sh:6` tests whichever `python3` is first on `PATH` for 3.11+; `server/capture-streamd.service:6` hard-codes `/usr/bin/python3`.
- Impact: On a host where `PATH` python is newer than `/usr/bin/python3` (pyenv, Homebrew on Linux), install reports success and the service fails at `import tomllib`, then restarts every 2 s.
- Fix approach: Check `/usr/bin/python3` in `install.sh`, or write the resolved interpreter into the installed unit.

**Config errors restart-loop under systemd - Verified in code (reasoned consequence):**
- Issue: `run()` exits 2 on a `ConfigError` (`server/capture-streamd.py:1004-1009`); `server/capture-streamd.service:7-8` has `Restart=on-failure` and `RestartSec=2` with no `RestartPreventExitStatus=2`. From a review, not re-checked: `02-REVIEW.md` WR-02 (start-limit borderline at 2 s).
- Impact: A bad `config.toml` restarts every 2 s until systemd's start limit trips; the operator sees repeated one-line stderr messages in the journal.
- Fix approach: Add `RestartPreventExitStatus=2` to the unit.

**`tools/probe.py` is fragile on hostile or short input - Verified in code:**
- Issue: `AUDIO_HEADER.unpack_from(data)` (`tools/probe.py:96`) and `VIDEO_HEADER.unpack_from(data)` (`:111`) raise `struct.error` on a datagram shorter than the header; `json.loads(line)` in `control_reader` (`:74`) is unguarded.
- Impact: A stray packet on the probe's ports kills the audio thread or aborts the run. Tool only, not shipped.
- Fix approach: Length-check before unpack; wrap `json.loads`.

**`StreamClient` shell has no unit tests (review WR-04) - From a review, not re-checked:**
- Issue: `.planning/phases/03-client-reliability/03-VERIFICATION.md` records WR-04 as accepted: the effect-performing shell in `client/Sources/CaptureStream/StreamClient.swift` (receive re-arm, token checks, effect ordering, timer and connection teardown) has no unit tests because there is no fake `NWConnection` seam. `e2e-reconnect.sh` is the only coverage. The same report says TSan covers the pipeline stress test and the machine tests, not the shell with real sockets.
- Impact: A leak of a timer, connection or display-sleep assertion on an unusual transition order would not be caught by `swift test`.
- Fix approach: Inject a small `Transport` protocol (open, send, cancel, timer) into `StreamClient`; test connect-while-reconnecting, disconnect-while-connecting, two quick connects, and a failing effect mid-batch.

**Server is a single 1015-line file - Verified in code:**
- Issue: Wire constants, config, the pacer, `Streamer`, supervisor and control server all live in `server/capture-streamd.py`. The lock rules (who may await what while holding `Server.lock`) are not written down in one place (From a review, not re-checked: `02-REVIEW.md` IN-04).
- Impact: Harder to change the transition code safely.
- Fix approach: Add an invariant comment above `Server`; the single-file install story (`server/install.sh` copies one file) limits splitting.

**Dead and unused state - From a review, not re-checked (`02-REVIEW.md` IN-04, `04-REVIEW.md` IN-06):**
- `Streamer.buffer_peak` is written (`server/capture-streamd.py:518`) and never read in the code I read. `started_at` is set in `__init__` (`:283`), not in `start()`, so a slow start counts against `NO_FRAMES_TIMEOUT`. A `FrameSlot` is created when `pace = false` (`:289`) and unused.

## Known Bugs and Behavioural Gaps

**A takeover is possible from a client whose link dropped for 3 to 30 s - From a review, not re-checked (reasoned in code; `ConnectionMachine.swift` at HEAD matches the description):**
- Symptoms: If client A's link is down longer than the server's `PING_TIMEOUT` (3 s, `server/capture-streamd.py:42`) the server drops A silently. If client B connects meanwhile, A's automatic reconnect (up to 30 s, `client/Sources/CaptureStream/ConnectionMachine.swift`) takes the stream back and B receives `stopped`. No loop: B does not reconnect.
- Files: `client/Sources/CaptureStream/ConnectionMachine.swift` (reconnect window, `suspended`), `client/Sources/CaptureStream/StreamClient.swift`
- Workaround: None needed in practice (single owner, LAN); B can connect again.
- Fix approach: Decide the policy in one sentence in the machine's header comment (the comment documents only the suspension case); or have the server report "already owned" without evicting an active client (needs auth, see Security).

**A `hello` flood from one connection churns ffmpeg (review WR-06) - Verified in code:**
- Symptoms: Every valid `hello` runs a full stop, `post_stop`, `pre_start`, and ffmpeg start (`server/capture-streamd.py:870-876` calling `_start_transition` at `:707-745`). There is no check for a `hello` that repeats the owner's current mode and ports and no per-connection interval or connection cap.
- Impact: One LAN client can keep the transition lock busy and starve other clients' `hello`, `bye` and cleanup. A takeover by any LAN client was already possible (see Security), so this adds denial of service, not new access.
- Fix approach: Ignore (re-ack) a `hello` from the current owner with identical parameters; add a minimum interval between hellos per connection; cap control connections.

**Process-group pid-reuse window when killing ffmpeg (review WR-07) - Verified in code (the race itself is reasoned):**
- Symptoms: In `Streamer._terminate` (`server/capture-streamd.py:367-387`), `p.poll()` at `:372` returns `None` while `wait_exit` (`:409-414`) is blocked in `self.proc.wait()` on another thread, so `os.killpg(p.pid, SIGTERM)` at `:374` can run after the waiter reaped the process. If the pid is reused in that window, the signal reaches an unrelated process group.
- Impact: Microsecond window, wrong-target signal. Never observed.
- Fix approach: Have the waiter set a flag (or have `_terminate` check `p.returncode`) before signalling, or make one thread the only reaper.

**`Streamer.wait_exit` can outlive an unkillable ffmpeg - Verified in code:**
- Symptoms: `self.proc.wait()` at `server/capture-streamd.py:411` has no timeout. It runs on a worker thread outside the lock (`:771`), so it cannot block transitions. `_terminate` abandons a child after `KILL_WAIT` (`:385-387`), but the waiter thread then lingers.
- Impact: Only with a process stuck in an uninterruptible kernel call (a yanked USB capture device). A leaked thread and a delayed interpreter exit; a second signal forces `os._exit(1)` (`:985-989`).
- Fix approach: Accept, or give the waiter a bounded poll loop.

**`check_frames` runs only when a ping arrives - Verified in code:**
- Symptoms: The "no frames from the capture card" error (`server/capture-streamd.py:880-889`) is sent from the ping handler (`:869`), once per ping (about once a second) for as long as the card stays silent. A dead ffmpeg is handled by the supervisor (`:755-799`), but a live, silent ffmpeg is only reported, never restarted.
- Impact: A frozen card sits "streaming" with a repeated warning; the client banner clears after frames resume or 5 s (`ConnectionMachine.warningLifetime`). A failing `sendto` also reports "no frames" because `last_frame_time` is only updated on a successful send (`:431-433`; From a review: `02-REVIEW.md` IN-01), which is a misleading message for a network error.
- Fix approach: Update `last_frame_time` when a frame is read; optionally restart ffmpeg after a longer silence.

**Audio gap counter counts reordered packets as gaps - Verified in code:**
- Symptoms: `client/Sources/CaptureStream/AudioPlayer.swift:70` uses `packet.sequence &- last > 1` (unsigned), so a reordered or duplicate packet wraps to a huge value and is counted as a gap, and `lastSequence` moves backwards (`:73`). Reordered packets are still written to the ring (no sequence check).
- Impact: The `gaps` figure in the overlay and `--log-stats` is overstated on a reordering network; audio itself is unaffected beyond the misplaced packet.
- Fix approach: Use a signed difference and ignore a negative one.

**Clock offset in the stats stays at the best round trip of the session - Verified in code:**
- Symptoms: `client/Sources/CaptureStream/StreamClient.swift:313-315` replaces the offset only when `rtt <= bestRTT` (reset per session at `:186`). Drift of the two clocks over a long session accumulates in the shown delay. Before the first pong the offset is 0.
- Impact: Display and `--log-stats` only; playback is unaffected. Also the reason the Phase 3 loopback delay figure moved (see Performance).
- Fix approach: Age `bestRTT` (for example let it relax slowly) or use a median of recent low-RTT samples.

**Reported video delay reads 1 to 2 ms higher than before Phase 3 on loopback - From a review, not re-checked (explained from code, not proven):**
- `03-REVIEW.md` and `03-VERIFICATION.md`: the pong arrival stamp moved from after a main-actor hop to the receive callback, which changes the clock-offset estimate by about half the old hop. Nobody measured it; no queue was found on the video path. Settling it needs a run with the old and new builds (`client/scripts/delay-compare.sh`, which now also prints a per-round sign count).

**`ControllerLink` requests have no timeout - Verified in code:**
- Symptoms: `request(...)` (`client/Sources/CaptureStream/ControllerLink.swift:213-218`) stores the reply closure in `replies` and nothing expires it; only `tearDown` clears `replies` (`:86`). If Control4Free never answers `status` or `claim` (`:140-165`), the link stays in its connecting state while the data channels remain open, so `.closed` never fires and no reconnect is scheduled.
- Impact: Controller input silently never starts; stream is unaffected.
- Fix approach: Time out each request (3 s) and call `scheduleReconnect`.

**`postOffer` hand-builds HTTP - Verified in code:**
- Symptoms: `client/Sources/CaptureStream/WebRTCBridge.swift:143-203` writes a raw HTTP/1.1 request, reads until the connection closes, requires `HTTP 200` and a body starting with `v=0` (`:201`), and times out at 5 s (`:189`). A server that keeps the connection open or chunks the body would fail the offer.
- Impact: Controller feature only, tied to one third-party service (Control4Free, port 4264, `ControllerLink.swift`). Not tested (`ControllerLink`/`WebRTCBridge` need a PS4 or a fake peer; `LinkTests.swift` covers 2 cases only).
- Fix approach: Accept; if Control4Free changes, switch to `URLSession` with an ATS exception for the IP.

## Security Considerations

All Security items were deliberately deferred to v2 (`.planning/REQUIREMENTS.md`). The README states the server has no authentication and its ports must not be exposed to the internet.

**No authentication (SEC-01) - Verified in code:**
- Risk: Any host that can reach TCP 47100 can start or take over a stream. `hello` replaces the active session (`server/capture-streamd.py:713` stops the old one, `:743-744` tells it "another client connected"). Default bind is `0.0.0.0` (`:63`, `server/config.example.toml`).
- Files: `server/capture-streamd.py:707-745,845-878`
- Current mitigation: LAN deployment assumed; documentation only. Bounded control writes (`SEND_TIMEOUT`, `:50,941-960`), a 3 s ping timeout, a line-size limit (`:853-856`) and hello validation (`parse_hello`, `:905-929`) limit what a stranger can break, not who can connect.
- Recommendations: A shared token in `hello` compared with `hmac.compare_digest`; refuse to evict an active session without it; document `listen = "<LAN IP>"`.

**Client UDP ports accept packets from any sender (SEC-02) - Verified in code:**
- Risk: `UDPReceiver` binds `INADDR_ANY` and uses `recv`, not `recvfrom`, with no `connect` (`client/Sources/CaptureStream/UDPReceiver.swift:22,41`). Any host can inject video or audio. The earlier freeze via one forged frame ID is fixed (`FrameAssembler`, restart and resync rules), but injected audio is played (`AudioPlayer.swift:64-90`) and injected frames can display.
- Memory worst case from forged packets: about 45 MB resident, reachable with about 2,700 small packets. `FrameAssembler.swift:11-14` documents it (8 partials x 4096 slices x 1380 bytes = 45,219,840 bytes, one slice in every 12 makes pages resident; measured 44.96 MB in `04-REVIEW.md`). Bounded, not removed. Each forged first packet also costs a large zero-filled allocation on the video queue (From a review, not re-checked).
- Recommendations: `connect()` the UDP socket to the server's IP after `ok` (the kernel then drops other senders) or compare a `recvfrom` source address.

**systemd unit has no hardening (SEC-03) - Verified in code:**
- Files: `server/capture-streamd.service` has no `NoNewPrivileges`, `ProtectSystem`, `PrivateTmp` or similar.
- Risk: A user unit, so blast radius is the user account; ffmpeg and hooks run with the same rights.
- Recommendations: `NoNewPrivileges=yes`, `PrivateTmp=yes`, `ProtectHome=read-only` with the config dir allowed, keeping `/dev/video0` and the audio socket reachable. Cannot be verified without the owner's Linux box.

**Hook commands run through a shell on every `hello` - Verified in code:**
- Risk: `run_hook` uses `asyncio.create_subprocess_shell(command, start_new_session=True)` (`server/capture-streamd.py:659`). The command comes from server config only, so a client cannot inject. A timed-out hook is killed with its whole group and reaped (`:662-671`; the real-process nested-hook test is in `02-VERIFICATION.md`, not re-run). Any unauthenticated `hello` still triggers `pre_start` and `post_stop` (up to 15 s each; `HOOK_TIMEOUT`, `:48`).
- Recommendations: Covered by hello rate limiting and authentication above.

**No notarisation (DIST-01) - Verified in code:**
- Files: `client/make-app.sh:15` (`codesign --force --sign - --timestamp=none`). Builds are ad-hoc signed; users bypass Gatekeeper. No Developer ID path.

## Performance Bottlenecks

**Pacing adds delay by design, and its Wi-Fi benefit is unmeasured - Verified in code (delay) and From a review (benefit):**
- Problem: With `pace = true` (default, `server/capture-streamd.py:69`) each frame's datagrams are spread over `pace_fraction` of the frame interval, default 0.25 (`:70`), so a frame arrives up to a quarter of a frame interval later (about 4 ms at 60 fps). The recorded loopback comparison was 2 ms off vs 6 ms on, difference 4 ms (`04-UAT.md`, From a review, not re-checked).
- Cause: Pacing exists to avoid burst loss on Wi-Fi. Loopback has no loss mechanism, so it cannot show a benefit. Whether pacing lowers loss on a real Wi-Fi link with a real capture card has not been measured; `.planning/phases/04-wi-fi-stream-quality/04-VERIFICATION.md` leaves the phase on this owner measurement (04-UAT item 1).
- Improvement path: Owner runs the 04-UAT procedure on the real link with `pace = true` and `pace = false`, comparing delay and loss. Switch the default off if there is no benefit. Also record the server stop line ("N dropped by the pacer") each run.

**Pacer start-up drops and "incomplete" wording - From a review, not re-checked:**
- The probe's old "incomplete" included frames the pacer dropped whole; `tools/probe.py` now separates `incomplete` from `missing` (`tools/probe.py:11-12,28-40,131`). `04-UAT.md` shows 14 to 21 start-up drops on loopback with pacing on (`pace=false`: 0). README says `incomplete` is a subset of `dropped`; `04-REVIEW.md` IN-03 notes it is only normally so (counter restarts and evicted forged partials add to `incomplete` only; `FrameAssembler.swift`, re-check README wording).
- With jittery sources the "rest of the old frame goes out at once" rule can bypass pacing on most frames, and the owner is not told how often (`04-REVIEW.md` IN-02; behaviour at `server/capture-streamd.py:444-461`, Verified in code). Group deadlines are absolute, so a late wake is followed by back-to-back sends (IN-01). Fix: count early finishes in the stop line.

**Pacer CPU cost - From a review, not re-checked:**
- `PACE_SPIN = 0.00005` (`server/capture-streamd.py:60`) bounds the busy-yield spin; `_wait_until` now clears a stale wake (`:444-461`, `FrameSlot.clear_stale_wake` `:237`). The recorded loopback CPU figures are noise-level (+1.4 percent at 720p60, -1.6 percent at 1080p60, `04-UAT.md`); the cost on the Linux box is unmeasured.

**Video splitter rescans the buffer per read - Verified in code:**
- Problem: `split_frames` (`server/capture-streamd.py:150-170`) calls `buf.find(EOI, 3)` and `buf.find(SOI, 3)` from the start of the remaining buffer after each 256 KiB read (`:514`), and `del buf[:frame_end]` copies the rest. For a frame spanning several reads the scan repeats.
- Impact: Modest at 1080p60; runs on the reader thread under the GIL alongside the audio and pacer threads. Not profiled on the real box.
- Improvement path: Remember the scan offset between reads.

**Software JPEG fallback allocates per frame - Verified in code:**
- Files: `client/Sources/CaptureStream/VideoPipeline.swift:291-310` (`softwareDecode` creates a new `CVPixelBuffer` and `CGContext` every frame); the fallback is entered after 3 consecutive hardware failures (`:186-196`, switch to software).
- Impact: A card whose JPEGs the hardware decoder rejects runs on the CPU at full frame rate with no buffer reuse.
- Fix approach: A `CVPixelBufferPool`.

**Audio render callback shares a lock with the network thread (WIFI-07) - Verified in code:**
- Files: `client/Sources/CaptureStream/AudioPlayer.swift:96` (`render` takes `os_unfair_lock`), `:68` (`handle` takes the same lock on the audio receive queue).
- Impact: A real-time thread can wait on the network thread for the length of one packet copy. No glitch is recorded, but this is the classic cause of one; the lock is held for 5 ms of samples at most. Deferred to v2.
- Fix approach: A lock-free single-producer, single-consumer ring.

## Fragile Areas

**Frame boundary detection assumes MJPEG framing - Verified in code:**
- Files: `server/capture-streamd.py:150-170,507-533`
- Why fragile: Frames are split on `FF D8` and `FF D9` byte scans; the comment at `:508-509` asserts EOI cannot occur inside JPEG data. Cards that embed thumbnails (an inner JPEG) could split early. Not seen with any card; `server/tests/test_split_frames.py` uses synthetic data, no sample card captures.
- Safe modification: Add real capture samples as fixtures before changing the splitter. A 16 MiB buffer cap clears a stream with no boundary (`MAX_FRAME_BUFFER`, `:47,525-528`).

**Audio clock drift - Verified in code:**
- Files: `client/Sources/CaptureStream/AudioPlayer.swift:84-89,96-112`
- Why fragile: The server's capture clock and the Mac's output clock are not locked and there is no resampling. Drift is absorbed by skipping audio when more than the 60 ms bound is buffered (`:84-89`) or re-priming when the ring runs dry (`:110`). Each causes an audible glitch. The `skips` stat counts them.
- Safe modification: Light resampling is the long-term fix; changing the bounds alters delay.

**Real capture-card behaviour - Not exercised:**
- Files: `server/capture-streamd.py` (`Streamer._inputs`, `_command`, `:301-327`)
- Why fragile: The card path (`-f v4l2 -input_format mjpeg`, `-f pulse`, `-c:v copy`) differs from the `--demo` path (`testsrc2`, `mjpeg` re-encode). Tests cover the demo path and a fake ffmpeg. ffmpeg's version and options (`-fflags nobuffer`, `-flush_packets`) are not pinned or version-checked. Only the owner can verify this on the Linux box.

**IPv4 only - Verified in code:**
- Files: `server/capture-streamd.py:276` (`AF_INET` sender socket), `client/Sources/CaptureStream/UDPReceiver.swift:11,22`
- Limit: `validate_config` accepts any string for `listen` (`:101-103`), so `listen = "::"` starts, but an IPv6 `peer_ip` then makes every `sendmsg` fail (logged once per stream through `_warn_once`) while the control connection stays up. Fix: reject non-IPv4 `listen` values, or use a dual-stack socket.

**Client fixed ports - Verified in code:**
- Files: `client/Sources/CaptureStream/Protocol.swift:7-8`, `UDPReceiver.swift:14` (`SO_REUSEADDR`)
- Limit: Video and audio ports are constants; two app instances on one Mac collide on bind (reported as a failure by `StreamClient`). Only one session per server (single `Server.session`, by design: one card).

**Test fragility - From a review, not re-checked (`02-REVIEW.md` IN-03, `04-REVIEW.md` IN-04):**
- Some server tests assert on every child of the test process (`os.waitpid(-1, WNOHANG)`), rely on `sleep` for negative assertions, or pick a free port and close it before the server binds. `server/tests/pace_evidence.py` can orphan ffmpeg on its fallback kill path and its pass bands were tuned on one machine. Small flake risks on a loaded runner; the owner reruns of `pace_evidence.py` are the only users.

**ThreadSanitizer CI step on an older toolchain - From a review, not re-checked:**
- `.github/workflows/ci.yml` runs `swift test --sanitize=thread` as a blocking step on `macos-15` (default Xcode 16.4). `03-VERIFICATION.md` records it passing on CI at its HEAD; the local runs used a newer toolchain. CI runner images are retired periodically; the comment in `ci.yml` names the fallback Xcode.

## Scaling Limits

**One session per server - Verified in code:**
- Current capacity: a single `Server.session` (`server/capture-streamd.py:636`); a second client replaces the first. A capture card cannot be opened twice, so this is inherent.
- Scaling path: Fan out one ffmpeg to several UDP destinations (a per-client address list in `Streamer`). Not planned.

**No loss recovery for video (WIFI-06) - Verified in code:**
- Files: `client/Sources/CaptureStream/FrameAssembler.swift` (drop-on-loss), `server/capture-streamd.py` (`MAX_DATAGRAM = 1400`, no FEC or retransmit).
- Limit: A lost slice drops the whole frame. Pacing reduces burst loss but cannot recover a loss. FEC or retransmit needs wire format v2, which would be the first real use of the unchecked version byte (see Tech Debt).

## Dependencies at Risk

**External binaries and services - Verified in code:**
- `ffmpeg` with `v4l2`, `pulse` and `lavfi` inputs is an unpinned system dependency (`server/capture-streamd.py` `_command`, check in `server/install.sh:8`). No version check.
- The controller feature depends on a third-party service (Control4Free) and its protocol on port 4264 (`client/Sources/CaptureStream/ControllerLink.swift`, `WebRTCBridge.swift`); WebRTC runs in a hidden `WKWebView` (`WebRTCBridge.swift`).
- Client needs macOS 14 and, for upscaling, MetalFX (`client/Package.swift`, `Upscaler.swift`); unsupported Macs get no upscaling, not a crash.
- CI action versions and runner images (`.github/workflows/ci.yml`: `actions/checkout@v7`, `actions/setup-python@v7`, `macos-15`, `ubuntu-24.04`) need periodic updates; CLAUDE.md records that `macos-14` was retired.

## Missing Critical Features

**Authentication and sender filtering** - see Security (SEC-01, SEC-02). Blocks use on any network that is not trusted.

**Notarised distribution** - see Security (DIST-01). Blocks installation without a Gatekeeper bypass.

**Wi-Fi proof** - the end-to-end claim "a 1080p frame survives a Wi-Fi link" is unproven until the owner's 04-UAT run; see Performance.

## Test Coverage Gaps

**Real hardware and network - Not exercised:**
- What's not tested: v4l2 capture, PulseAudio/PipeWire, a Wi-Fi link, packet loss at all (WIFI-08, a demo source that drops a set share of packets, is deferred to v2).
- Files: `server/capture-streamd.py` (`Streamer._inputs`, `_command`), `client/Sources/CaptureStream/FrameAssembler.swift`
- Risk: Loss handling is tested with synthetic packet streams only.
- Priority: High for the product's goal, but only the owner can close it.

**`StreamClient` shell, sleep/wake and the 3 s watchdog in real conditions - Not exercised:**
- What's not tested: real `NWConnection`s under TSan; sleep and wake behaviour; a menu held open or a window being resized (verified by design from the code, not observed, `03-VERIFICATION.md`). Owner follow-ups are listed in `03-VERIFICATION.md`.
- Files: `client/Sources/CaptureStream/StreamClient.swift`
- Priority: Medium.

**`ControllerLink` and `WebRTCBridge` - Mostly not exercised:**
- Files: `client/Sources/CaptureStream/ControllerLink.swift`, `ControllerInput.swift`, `WebRTCBridge.swift`; `client/Tests/CaptureStreamTests/LinkTests.swift` has two tests.
- Priority: Low (optional feature, needs a PS4 and Control4Free).

**Upscaler on real GPUs - From a review, not re-checked:**
- The in-flight gate is tested through `InFlightCounter` and a seam in `VideoPipeline`, not through `Upscaler.upscale` itself (`03-REVIEW.md` IN-06; `client/Tests/CaptureStreamTests/UpscalerGateTests.swift`). No test on a loaded GPU.
- Priority: Low.

**Python 3.11 behaviour - Partially covered:**
- CI runs the server tests on 3.11 and 3.13; local runs used 3.12 only. A 3.11-only asyncio detail (concurrent `drain()`) is handled by the per-writer lock in `send()` (`server/capture-streamd.py:938-960`), covered by `server/tests/test_send.py` (not re-run here).

## Resolved since the earlier audit (checked in code, removed from the list)

- Orphaned ffmpeg from concurrent `hello`: one transition lock, shielded transitions (`server/capture-streamd.py:690-745`).
- Unguarded `Streamer.start`, pipe and socket leaks, skipped `post_stop` after a failed start: `start` cleans up on any exception (`:329-365`); `_start_transition` pairs `pre_start` with `post_stop` and replies with a fatal error (`:722-741`).
- Untyped `hello` and port values: `parse_hello`, `valid_port`, non-object lines get an error reply (`:863-865,905-929`).
- `post_stop` skipped on SIGTERM; no way to force a shutdown: signal handlers and a second-signal exit (`:985-993`).
- Hook timeout killing only the shell: `start_new_session=True` and `killpg` (`:659-671`).
- Startup config validation and `default_mode` check: `validate_config` (`:97-128`); the unit-file restart loop on a config error remains (above).
- Unbounded splitter buffer, no ffmpeg supervision: 16 MiB cap, restarts with backoff and a fatal error after 3 in 60 s (`:47,51-52,755-808`).
- Unpaced bursts: the pacer (`:199-253,444-490`), with failure recovery (`_end_after_pacer_failure`, `:492-505`) and a stale-wake fix (`:237-242`).
- Client `VideoPipeline.reset` race, forged-frame freeze, unbounded `partials`: video state confined to one queue; `FrameAssembler` caps partials at 8 and slices at 4096, handles counter restart and wrap (`FrameAssembler.swift`).
- No pong watchdog, no reconnect, timer stalls in menu tracking, no cancel while connecting, warning banner never clearing: `ConnectionMachine` and a private-queue timer in `StreamClient.swift`; `Views.swift:94` Cancel; warning lifetime in `ConnectionMachine.swift:61,155-162`.
- Failed `VTDecompressionSessionDecodeFrame` freezing the picture: handled at `VideoPipeline.swift:177-196`.
- Upscaler with no in-flight cap: gate with `isBusy` (`VideoPipeline.swift:241`).
- No tests, no CI: server and client suites and `.github/workflows/ci.yml` exist.

---

*Concerns audit: 2026-11-29*
