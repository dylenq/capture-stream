# Phase 2: Server reliability - Context

**Gathered:** 2026-11-29
**Status:** Ready for planning

<domain>
## Phase Boundary

`server/capture-streamd.py` survives bad control input, concurrent clients, a failed ffmpeg start and an ffmpeg crash mid-session, without leaking processes, file descriptors or sockets, and tells the client why. Tests for all of it land in `server/tests/`. No change to the packet headers, to pacing, or to the client.

</domain>

<decisions>
## Implementation Decisions

### Session ownership
- **D-01:** The server stays one file. Session state moves into a small `Session` object (owner writer, mode, mode name, client address and ports, streamer, generation number, `frame_id` and `audio_seq` counters, restart history). `Server` remains the only code that assigns `self.session`.
- **D-02:** One `asyncio.Lock` is held across the whole of every transition: stop the old session, run `pre_start`, start the streamer, assign the session. `stop_session` becomes a locked wrapper around an unlocked `_stop_locked`; `start_session` calls `_stop_locked`. `asyncio.Lock` is not reentrant, so no locked method may call another locked method.
- **D-03:** Every session gets a generation number from a counter on `Server`. Anything that acts later (the supervisor, a delayed restart) re-checks `self.session is not None and self.session.gen == gen` after it acquires the lock, and does nothing if the session has moved on.
- **D-04:** The slow parts of a transition (`streamer.start`, `streamer.stop`) run in `asyncio.to_thread` as today. Cancelling the awaiting task does not stop the worker thread, so a start that completes after its handler was cancelled must still be stopped: wrap the start so the streamer is always either installed as the session or stopped.
- **D-05:** `hello` is still answered only after `pre_start` and the streamer start finish. Pings from that client are not processed in the meantime; that is today's behaviour and the client's timeout is adjusted in Phase 3 (CLI-09).

### Failed start (SRV-02)
- **D-06:** `Streamer.start` cleans up after itself on any exception: both pipe ends closed, the UDP socket closed, the process (if it was spawned) killed and reaped, then the exception re-raised.
- **D-07:** `start_session` catches the failure, runs `post_stop` (because `pre_start` ran), leaves `self.session` as `None`, and replies `{"type": "error", "message": "couldn't start ffmpeg: <reason>", "fatal": true}`. The connection stays open so the client can send another `hello`.
- **D-08:** New optional key `"fatal": true` on `error` messages marks an error after which no stream is running. v1 clients ignore keys they do not know. Non-fatal errors (a frozen card, a restart in progress) omit it.

### Input validation (SRV-03)
- **D-09:** A pure function `parse_hello(msg, config) -> (request, error_message)` validates the whole message and never raises. It rejects: `mode` that is not a string or `None`; unknown mode names; `video_port` / `audio_port` that are missing-and-defaulted is fine, but present values must be integers (not bool, not float, not string) in 1-65535; custom-mode sizes and rates that are not integers in range (a float such as `Infinity` or `1280.0` is rejected, fixing today's `OverflowError`).
- **D-10:** `serve_client` ignores a line that is not valid UTF-8 JSON, exactly as today, and now also ignores JSON that is not an object. A message with no string `type` is ignored. None of these close the connection.
- **D-11:** Error text stays in the existing style, for example `"unknown mode 4k"`, `"video_port must be a whole number from 1 to 65535"`. Mode errors keep the `"modes"` list.
- **D-12:** Sender threads catch `Exception`, not only `OSError`, around `sendto`, log once, and end the stream cleanly, so nothing a client sends can kill a thread with a traceback.

### ffmpeg supervision (SRV-04, SRV-05)
- **D-13:** One supervisor task per session, started when the session is installed. It waits for ffmpeg to exit with `asyncio.to_thread(proc.wait)` without holding the lock, then takes the lock, checks the generation, and decides.
- **D-14:** Restart policy is a pure function `restart_delay(history, now) -> seconds or None`: delays 1 s, 2 s, 4 s; at most 3 restarts inside any 60 s window; `None` means give up. Restart history lives on the session.
- **D-15:** A restart keeps the same mode, client address and ports, and the same `frame_id` and `audio_seq` counters (they live on the session and are passed to each `Streamer`). Hooks do not rerun on a restart: `pre_start` and `post_stop` run once per session. — **Reversibility:** reversible — hook pairing is one call site.
- **D-16:** Before each restart the client is sent a non-fatal `{"type": "error", "message": "capture restarted: <last ffmpeg stderr line>"}` so the existing warning banner explains the hiccup. During the backoff sleep the lock is released; the generation is re-checked after re-acquiring it.
- **D-17:** When the policy gives up, or a restart itself fails to start: under the lock, stop the streamer, run `post_stop`, clear the session, and send `{"type": "error", "message": "ffmpeg exited: <last stderr line>", "fatal": true}`. The control connection stays open. The server does not send `stopped` here: `stopped` remains reserved for "another client connected", so clients can tell a takeover from a failure.
- **D-18:** ffmpeg's stderr is piped and drained by a daemon thread into a `collections.deque(maxlen=10)` of decoded lines; each line is also logged at warning level as today's terminal output would have shown. The pipe is always drained, because an unread stderr pipe stalls ffmpeg.
- **D-19:** `check_frames` keeps its "no frames from the capture card" warning for a live ffmpeg that delivers nothing, and no longer reports a dead ffmpeg (the supervisor owns that). A stalled-but-alive ffmpeg is not restarted in this phase.

### Thread and descriptor hygiene
- **D-20:** `Streamer.stop` order: set `stopping`; terminate the process group (SIGTERM, 3 s, then SIGKILL) and reap it; join the reader threads, which end on EOF; only then close the UDP socket. Each reader thread closes the descriptor it reads. No descriptor is closed by a thread other than the one using it while that thread may still be running.
- **D-21:** The splitter buffer is capped: when `buf` is longer than 16 MB after `split_frames` returns, it is cleared and one warning is logged per stream (SRV-06). The cap is a module constant `MAX_FRAME_BUFFER = 16 * 1024 * 1024`.

### Hooks (SRV-07)
- **D-22:** Hooks start with `start_new_session=True`. On the 15 s timeout the whole process group gets SIGKILL and the shell is awaited, so nothing is left running or unreaped. A hook that exits non-zero is logged and does not block the session, as today.
- **D-23:** On SIGTERM and SIGINT the server stops the current session under the lock (which runs `post_stop`) before exiting, so `systemctl stop` leaves the card free. Implemented with `loop.add_signal_handler`.

### Config (SRV-08)
- **D-24:** `load_config` merges `[modes.*]` from the file over the built-in modes instead of replacing the table; other keys override as today.
- **D-25:** Startup validation, failing with a one-line message on stderr and exit status 2 (no traceback): `default_mode` must be a defined mode; `control_port` must be an integer 1-65535; every mode needs integer `width`, `height`, `fps` within the same limits as custom modes.

### Tests (TEST-02 and the Phase 1 pins)
- **D-26:** Control-protocol tests run a real `Server` on `127.0.0.1` port 0 with `IsolatedAsyncioTestCase` and a fake streamer class injected through a `streamer_factory` attribute on `Server` (default `Streamer`). The fake records start and stop calls, can be told to fail on start, and exposes an event the test sets to simulate ffmpeg exiting.
- **D-27:** Required cases: unknown mode; each bad-port form; non-object JSON; non-UTF-8 line; ping timeout drops the client and stops its session; a second client takes over and the first receives `stopped`; two `hello` messages gated to overlap leave exactly one started-and-not-stopped streamer; failed start sends a fatal error and runs `post_stop`; simulated ffmpeg exit restarts with the same counters and no hook rerun; three exits give up with a fatal error; a restart racing a takeover does nothing (generation check).
- **D-28:** A small number of tests use a real child process in place of ffmpeg (a `python -c` script chosen through a module-level `FFMPEG = "ffmpeg"` constant that tests override) to prove descriptors and sockets are released after a failed start and after stop, under `-X dev -W error` with the Phase 1 leak guard.
- **D-29:** Timing in tests comes from injected values: `PING_TIMEOUT`, hook timeout and restart delays are module constants or parameters the tests shrink; no test sleeps longer than about 0.2 s, and none asserts on wall-clock duration.
- **D-30:** The Phase 1 tests that pinned bugs are updated in the same commit as each fix: `[modes.x]` now merges (SRV-08), ports are validated (SRV-03), `custom_mode` rejects `Infinity` instead of raising.
- **D-31:** `tools/smoke.sh` must still pass after every plan in this phase.

### Claude's Discretion
- Names of helpers other than those fixed above, and how the tests are split across files.
- Exact log wording.
- Whether `Session` is a dataclass or a plain class.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Scope and requirements
- `.planning/ROADMAP.md` § Phase 2 — goal and six success criteria
- `.planning/REQUIREMENTS.md` — SRV-01 to SRV-08, TEST-02
- `.planning/PROJECT.md` § Constraints — Python 3.11, stdlib only, wire format v1

### Research
- `.planning/research/ARCHITECTURE.md` — server session state machine, the supervisor/takeover interaction table, test seams
- `.planning/research/PITFALLS.md` — asyncio lock and cancellation, process groups, closing descriptors across threads, unread stderr
- `.planning/research/SUMMARY.md` § Disagreements — one lock chosen over a session-manager task

### Code
- `server/capture-streamd.py` — the whole file
- `server/tests/loader.py` and `server/tests/__init__.py` — how tests load the server, and the leak guard
- `server/tests/test_ports.py`, `test_config.py`, `test_custom_mode.py` — the pinned behaviours this phase changes
- `client/Sources/CaptureStream/StreamClient.swift` `handle(_:_:)` — how the client reacts to `error` (sets a warning, stream continues) and `stopped` (fails the session); unknown keys and types are ignored
- `.planning/codebase/CONCERNS.md` — the verified audit findings with line numbers

### Phase 1 record
- `.planning/phases/01-test-and-ci-foundations/01-02-SUMMARY.md`, `01-03-SUMMARY.md` — what the test scaffold provides
- `.planning/phases/01-test-and-ci-foundations/01-REVIEW.md` — IN-02 (smoke script stops the server with SIGTERM, which this phase's D-23 makes clean)

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `split_frames`, `custom_mode`, `load_config`, `send`: already module-level and tested.
- `server/tests/loader.py`: loads the server by path and provides `StrictTestCase` with the unraisable-hook leak guard.
- `tools/smoke.sh` and `tools/probe.py`: end-to-end check with a real ffmpeg.

### Established Patterns
- asyncio for control, plain threads for the two ffmpeg pipes, `asyncio.to_thread` for blocking process calls.
- Errors to the client are `{"type": "error", "message": ...}`; the client shows the message as a warning banner and keeps the stream. `{"type": "stopped", "reason": ...}` ends the client's session.
- Module constants in capitals at the top of the file; short docstrings; `log.info` / `log.warning`.

### Integration Points
- `Server.start_session`, `Server.stop_session`, `Server.check_frames`, `Server.run_hook`, `Server.serve_client`
- `Streamer.__init__` (gains counters), `Streamer.start`, `Streamer.stop`, `_video_loop`, `_audio_loop`, `_send_frame`
- `main()` for config validation and signal handling
- `server/config.example.toml` and `README.md` need no new keys in this phase; mention the merge behaviour of `[modes.*]` in the example file's comment.

</code_context>

<specifics>
## Specific Ideas

- The approved plan had `check_frames` restart ffmpeg on the next ping. Research replaced that with a supervisor task, so a restart does not wait up to a second for a ping and cannot race a takeover.
- The approved plan's restart delays (1 s, 2 s, 4 s; three attempts) are kept.
- Verification on this Mac: `pkill ffmpeg` while `tools/probe.py --seconds 15` is receiving should show frames resuming after about a second with the same session; running the server with ffmpeg missing from `PATH` should give the probe a fatal error message rather than a hang.

</specifics>

<deferred>
## Deferred Ideas

- Restarting an ffmpeg that is alive but delivers no frames (stall detection): not in the requirements; the existing warning stays.
- Answering pings while `pre_start` runs, by handling `hello` in its own task: Phase 3 handles the client side with a longer handshake timeout instead.
- Packet pacing and the reader/pacer thread split: Phase 4.
- Authentication, source checks, systemd hardening: v2 (SEC-01 to SEC-03).
- `install.sh` checks `python3` on `PATH` while the unit hardcodes `/usr/bin/python3`: noted in CONCERNS.md, not in this milestone's requirements.

</deferred>

---

*Phase: 2-Server reliability*
*Context gathered: 2026-11-29*
