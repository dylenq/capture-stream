# Phase 2: Server reliability - Research

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions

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

### Deferred Ideas (OUT OF SCOPE)

- Restarting an ffmpeg that is alive but delivers no frames (stall detection): not in the requirements; the existing warning stays.
- Answering pings while `pre_start` runs, by handling `hello` in its own task: Phase 3 handles the client side with a longer handshake timeout instead.
- Packet pacing and the reader/pacer thread split: Phase 4.
- Authentication, source checks, systemd hardening: v2 (SEC-01 to SEC-03).
- `install.sh` checks `python3` on `PATH` while the unit hardcodes `/usr/bin/python3`: noted in CONCERNS.md, not in this milestone's requirements.
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| SRV-01 | Two simultaneous `hello`s leave one ffmpeg and one streamer | Section "Lock across the whole transition": shielded locked transition; gated two-hello test passes |
| SRV-02 | Failed ffmpeg start: client gets `error`, `post_stop` runs, nothing leaks | "Descriptor and thread hygiene": `Streamer.start` try/except shape; 10x failed-start loop leaves `/dev/fd` unchanged |
| SRV-03 | Malformed `hello` (non-object, bad/missing/out-of-range port) gets `error`, never raises | "parse_hello" with the verified rejection table; two extra crashers found (below) |
| SRV-04 | ffmpeg exit mid-session restarts up to 3 times, counters carry on, hooks do not rerun | "Supervisor"; real `pkill` of demo ffmpeg resumed with frame ids continuing |
| SRV-05 | Restart failure error carries ffmpeg's last stderr line | stderr drain thread; verified real ffmpeg last lines |
| SRV-06 | Splitter buffer capped at 16 MB | `MAX_FRAME_BUFFER` check in `_video_loop` after `split_frames` |
| SRV-07 | Timed-out hook killed with children and reaped | "Hooks": `killpg` + `await proc.wait()`, verified no stray `sleep` |
| SRV-08 | Extra modes keep built-ins; undefined `default_mode` stops startup | `load_config` merge + `validate_config`, exit 2 |
| TEST-02 | Loopback control-protocol tests with fake streamer | "Test harness": 9 behaviour tests green under `-X dev -W error` with the leak guard (a 10th deliberately leaks a socket and fails, proving the guard is live) |
</phase_requirements>

**Researched:** 2026-11-29
**Domain:** asyncio control plane + threaded ffmpeg supervision in one stdlib-only Python file
**Confidence:** HIGH for every mechanism marked `[VERIFIED: ran ...]` (executed on Python 3.12.14, macOS, real ffmpeg 9.0.2 and a real child process). MEDIUM for Python 3.11 / Linux differences (not run: only 3.12 is installed here).

Scratch evidence (not in the repo, session-local): `/private/tmp/claude-501/-Users-dylenquyn-Documents/b0153d37-5db9-4dbe-8441-1172c32d408b/scratchpad/phase2/` — `server/capture-streamd-proto.py` (a full working prototype of the Phase 2 design), `server/tests/test_proto.py`, `server/tests/test_real_child.py`, `exp/e*.py`. The snippets below are excerpts of code that ran green under `python3 -X dev -W error`. Treat them as the shape to implement, not as files to copy.


## Summary

The design in CONTEXT.md works as specified on Python 3.12; every risky mechanism was executed. Four findings change how the plan should be written. (1) The lock-across-transition pattern is only safe against handler cancellation if each locked transition runs as its own **shielded task** (the handler's cancellation then abandons the wait, not the transition); a second helper (`start_streamer`) covers the case where the loop itself is torn down mid-start. (2) `asyncio.run` at loop teardown **hangs forever** if a supervisor's `to_thread(proc.wait)` is still blocked, so every session must be stopped before the loop ends (D-23 handles production; the test harness teardown must too). (3) The SIGTERM shape in CONTEXT.md (stop event, then leave `async with tcp`) **hangs on Python 3.12+ while a client keeps pinging**, because `Server.wait_closed()` waits for active connections; `shutdown()` must set a `closing` flag under the lock and close tracked client writers (verified: exit 0 in 0.07 s). (4) Two hostile-input crashers exist that CONCERNS.md does not list: a line longer than 64 KiB makes `reader.readline()` raise `ValueError`, and deeply nested JSON raises `RecursionError` (not a `ValueError`).

The rest is mechanical and was proven: a real child process standing in for ffmpeg shows zero leaked descriptors and zero zombies after 10 failed starts and 10 start/stop cycles, whereas today's code leaks 2 pipe fds per failed start; ffmpeg's stderr last line is useful for the "missing input" case; hooks die with their process group; SIGTERM and SIGINT exit 0 with `post_stop` run; `IsolatedAsyncioTestCase` combines with the Phase 1 leak guard when `StrictTestCase` comes first in the MRO.

**Primary recommendation:** implement the prototype's structure (pure functions first, then `Streamer`, then `Session`/`Server`), in three sequential plans, updating the pinned Phase 1 tests in the same commit as each fix.

## Project Constraints (from CLAUDE.md)

- Server: Python 3.11+, standard library only; wire format v1 unchanged; new server events are safe because clients ignore unknown types and keys. `[VERIFIED: CLAUDE.md]`
- Never add a queue to the video path. (Nothing in this phase adds one.)
- Work on a branch, commit as `dylenq`, no Claude attribution in commits or PRs.
- The server answers `hello` only after `pre_start` finishes (up to 15 s); the server drops a client after 3 s without a ping (`PING_TIMEOUT`).
- `.claude/CLAUDE.md`: file-changing work goes through a GSD workflow; Python style: 4-space indent, double quotes, lines up to about 115 characters, module constants `UPPER_SNAKE` at the top, private helpers with a leading underscore, short docstrings, prose comments with no emoji and no temporal language.
- CI: `python -X dev -W error -m unittest discover -s server/tests -t server` on ubuntu-24.04 with Python `["3.11", "3.13"]`, run **before** ffmpeg is installed, so unit tests must not need ffmpeg. `[VERIFIED: .github/workflows/ci.yml:13-26]` quoted: `runs-on: ubuntu-24.04`, `python: ["3.11", "3.13"]`, `run: python -X dev -W error -m unittest discover -s server/tests -t server`, then `- name: Install ffmpeg`.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| Input validation (`parse_hello`, config) | Server asyncio control layer (pure functions) | — | Pure, table-testable, runs before any side effect |
| Session ownership and transitions | Server asyncio loop (`Server` + `Session`, one lock) | — | Only the loop mutates `self.session` |
| ffmpeg lifecycle, fds, sockets | `Streamer` (worker threads + child) | Supervisor task | Streamer owns every descriptor it opens; supervisor only observes exit |
| Restart policy | Pure `restart_delay` | Supervisor | Time injected, testable without sleeping |
| Hooks | asyncio subprocess with own process group | — | Kill group on timeout |
| Process shutdown | `main()` signal handlers | `Server.shutdown` | Releases the card via `post_stop` |

## Standard Stack

### Core
No third-party packages. Python 3.11+ standard library only (`asyncio`, `threading`, `subprocess`, `collections.deque`, `unittest.IsolatedAsyncioTestCase`, `unittest.mock`). `[VERIFIED: CLAUDE.md "Server: Python 3.11+, standard library only"]`

### Alternatives Considered
| Instead of | Could Use | Tradeoff |
|------------|-----------|----------|
| `asyncio.to_thread(proc.wait)` supervisor (D-13, locked) | Dedicated daemon thread + `call_soon_threadsafe` | Avoids the teardown hang, but needs a closed-loop guard; not tested; not chosen because D-13 is locked |

**Installation:** none. **Package Legitimacy Audit:** no external packages are installed in this phase, so the gate does not apply.

## Architecture Patterns

### System Architecture Diagram

```
client TCP line --> serve_client --(readline ValueError/oversize)--> drop that client only
                       | json.loads (ValueError, RecursionError) -> ignore line
                       | not dict / no str "type"              -> ignore line
                       v
        ping --> pong (+ check_frames: only "no frames", never "dead")
        hello --> parse_hello --(error)--> {"type":"error",message,modes}
                       |ok
                       v
        start_session = shield( task( async with lock:
              _stop_locked (cancel supervisor, to_thread stop, post_stop)
              pre_start hook -> factory(...counters) -> start_streamer (to_thread, handoff)
                 fail --> post_stop, session stays None, reply fatal error
                 ok   --> session.streamer, session.supervisor = task ) )
              then (outside lock) "stopped" to previous owner if different, then reply "ok"

supervisor(session):  loop:
   to_thread(streamer.wait_exit)            <- outside lock; unblocked by exit or by stop() killing ffmpeg
   async with lock: gen check -> restart_delay(history, now)
        None  -> to_thread(stop), _stop_locked (post_stop), fatal "ffmpeg exited: <stderr>"  -> end
        delay -> to_thread(stop old), record restart
   send non-fatal "capture restarted: <stderr>"   <- outside lock
   await sleep(delay)                              <- outside lock (takeover can run here)
   async with lock: gen check -> new streamer (same counters), start; failure -> give up

SIGTERM/SIGINT --> stop Event --> tcp.close() --> Server.shutdown() = stop_session() --> exit 0
```

### Recommended Project Structure
```
server/capture-streamd.py            # still one file
server/tests/loader.py               # add AsyncStrictTestCase (4 lines)
server/tests/test_parse_hello.py     # pure table tests (SRV-03)
server/tests/test_restart_delay.py   # pure (SRV-04)
server/tests/test_config.py          # updated pins + validate_config (SRV-08)
server/tests/test_streamer_child.py  # real child, fds/zombies (SRV-02/06/07, D-28)
server/tests/test_control.py         # loopback Server + fake streamer (TEST-02)
```

### Pattern 1: Lock across the whole transition, shielded (D-02, D-04, SRV-01) 
**What:** each locked operation runs as a tracked task; the handler awaits it through `asyncio.shield`. If the handler is cancelled mid-`to_thread(streamer.start)`, the transition task is not cancelled, keeps the lock, finishes, installs the session; the handler's `finally: stop_session(owner=writer)` then queues behind the lock and stops it. No orphan, no extra bookkeeping.
**Verified:** `[VERIFIED: ran exp/e1_lock_cancel.py under -X dev -W error]` two tests pass: (a) handler `Task.cancel()` while the fake `start` blocks on a `threading.Event`; lock stays locked; the queued `stop_session("A")` does not complete until the event is set; afterwards `(start_calls, stop_calls) == (1, 1)`, `session is None`; (b) two overlapping starts: second waits on the lock (`len(streamers) == 1`), after release exactly one started-and-not-stopped streamer and `session[0] == "B"`.
```python
def _spawn(self, coro):                      # keep a reference: tasks are weakly held by the loop
    task = asyncio.ensure_future(coro)
    self._tasks.add(task)
    task.add_done_callback(self._tasks.discard)
    return task

async def stop_session(self, owner=None):
    return await asyncio.shield(self._spawn(self._stop_transition(owner)))

async def _stop_transition(self, owner):
    async with self.lock:
        if self.session is None or (owner is not None and self.session.owner is not owner):
            return None
        return await self._stop_locked()

async def start_session(self, writer, peer_ip, req):   # returns None or the error text
    return await asyncio.shield(self._spawn(self._start_transition(writer, peer_ip, req)))
```
Verbatim from the prototype (ran green; `closing` is the shutdown flag from Pattern 6):
```python
    def _spawn(self, coro):
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task
    async def _stop_locked(self):
        """Stop the current session and run post_stop. Caller holds self.lock. Returns the old session."""
        session, self.session = self.session, None
        if session is None:
            return None
        task = session.supervisor
        if task is not None and task is not asyncio.current_task():
            task.cancel()
        if session.streamer is not None:
            await asyncio.to_thread(session.streamer.stop)
        await self.run_hook("post_stop")
        return session

    async def stop_session(self, owner=None, replaced_by=None):
        """Locked wrapper. Shielded: cancelling the caller (a dropped client) must not abandon a half-done stop."""
        return await asyncio.shield(self._spawn(self._stop_transition(owner)))

    async def _stop_transition(self, owner):
        async with self.lock:
            if self.session is None or (owner is not None and self.session.owner is not owner):
                return None
            return await self._stop_locked()

    async def start_session(self, writer, peer_ip, req):
        """Replace any session with a new one. Returns None on success or the error message."""
        return await asyncio.shield(self._spawn(self._start_transition(writer, peer_ip, req)))

    async def _start_transition(self, writer, peer_ip, req):
        old = None
        async with self.lock:
            if self.closing:
                return "server is shutting down"
            old = await self._stop_locked()
            self.next_gen += 1
            session = Session(self.next_gen, writer, req["mode"], req["mode_name"], peer_ip,
                              req["video_port"], req["audio_port"])
            error = None
            await self.run_hook("pre_start")
            streamer = self.streamer_factory(self.config, session.mode, peer_ip, session.video_port,
                                             session.audio_port, session.counters)
            try:
                await start_streamer(streamer)
            except Exception as e:
                error = f"couldn't start ffmpeg: {e}"
                log.error(error)
                await self.run_hook("post_stop")  # pre_start ran, so pair it
            else:
                session.streamer = streamer
                self.session = session
                session.supervisor = self._spawn(self._supervise(session))
        if old is not None and old.owner is not writer:
            await send_quietly(old.owner, {"type": "stopped", "reason": "another client connected"})
        return error

```
Neither transition calls a locked public method (the lock is not reentrant); `_start_transition` calls `_stop_locked`. `stop_session` kept an unused `replaced_by` parameter in the prototype; drop it, `stopped` is sent by `_start_transition`.

### Pattern 2: `start_streamer` handoff for loop teardown (D-04 "installed or stopped")
**Why also needed:** when `asyncio.run` ends, it cancels the transition task itself; shielding cannot help. In that case the worker thread keeps running `streamer.start`, and a naive `except: stop()` would call `stop` on a half-started streamer concurrently. The handoff makes "whoever finishes second stops it" thread-safe.
**Verified:** `[VERIFIED: ran exp/e1c_handoff.py -X dev -W error]` loop torn down while `start` blocked; after the gate opened: `start 1 stop 1`, no warnings. The earlier naive variant (exp/e1b) reported `stop_calls 1` but ran `stop` **while `start` was still blocked**; do not use it.
```python
async def start_streamer(streamer):
    state = {"lock": threading.Lock(), "done": False, "abandoned": False}
    def work():
        streamer.start()                       # on failure it cleaned itself up and raises
        with state["lock"]:
            stop_now = state["abandoned"]; state["done"] = True
        if stop_now:
            streamer.stop()                    # abandoned while starting: last owner stops it
    try:
        await asyncio.to_thread(work)
    except asyncio.CancelledError:
        with state["lock"]:
            state["abandoned"] = True; finished = state["done"]
        if finished:                           # start won the race, nobody consumed it
            threading.Thread(target=streamer.stop, daemon=True).start()
        raise
```

### Pattern 3: Supervisor (D-13 to D-17)
`[VERIFIED: ran test_proto.py::test_restart_keeps_counters_and_hooks_then_gives_up, ::test_restart_racing_takeover_does_nothing]` and a real run: demo server + real ffmpeg, `pkill -f testsrc2=size=1280x720` mid-stream: client received `{'type': 'error', 'message': 'capture restarted: '}`, frame ids continued (last id before kill 112, max id after 170, no reset to low ids), SIGTERM then exited 0.
- Generation check (D-03): the prototype compares identity (`self.session is session`), which is equivalent because every `Session` is a unique object. To honour D-03 literally, keep `session.gen` and use `self.session is not None and self.session.gen == gen`; no behaviour difference.
- Wait: `await asyncio.to_thread(streamer.wait_exit)` outside the lock. `wait_exit` = `proc.wait()` then `threads[stderr].join(timeout=2)` so the last stderr line is in the deque when the supervisor reads it (without that join it is a race: the drain thread can lag the exit).
- Abandoning the wait on stop: nothing to do. `_stop_locked` sets `self.session = None`, calls `to_thread(streamer.stop)` (kills ffmpeg, so `proc.wait` returns); the supervisor wakes, takes the lock, sees `self.session is not session`, returns. Also `session.supervisor.cancel()` in `_stop_locked` **unless** `task is asyncio.current_task()` (the give-up path runs inside the supervisor). Cancel is only ever delivered while the supervisor is in `wait_exit`, in the backoff sleep or queued for the lock, because anyone who can call `_stop_locked` holds the lock and the supervisor never holds it across a cancellable wait except `start_streamer`, which is itself cancel-safe (Pattern 2).
- `Popen.wait()` in the supervisor thread concurrently with `stop()`'s `wait(timeout=3)`: `[VERIFIED: ran exp/e3_fds.py]` `stop with concurrent wait ok True 0.0 rc -15`.
- Restart sequence: first locked section stops the dead streamer (`to_thread(stop)`: joins threads, closes fds and socket, so the card and fds are free during backoff) and appends `time.monotonic()` to `session.restarts`; send the non-fatal error **outside** the lock via `send_quietly`; sleep outside the lock; second locked section re-checks the generation (`self.session is session`), builds a new streamer with `session.counters`, `start_streamer`; failure -> give up.
- Give-up: inside the lock, `await self._stop_locked()` (runs `post_stop`), then notify with `fatal: true` from a tracked task after the lock is released.

Verbatim supervisor and give-up from the prototype (ran green):
```python
    async def _supervise(self, session):
        while True:
            streamer = session.streamer
            await asyncio.to_thread(streamer.wait_exit)  # outside the lock; stop() ends this by killing ffmpeg
            async with self.lock:
                if not self._current(session):
                    return
                reason = streamer.last_stderr()
                delay = restart_delay(session.restarts, time.monotonic())
                await asyncio.to_thread(streamer.stop)  # joins threads, closes fds and socket
                if delay is None:
                    return await self._give_up(session, f"ffmpeg exited: {reason}")
                session.restarts.append(time.monotonic())
            await send_quietly(session.owner, {"type": "error", "message": f"capture restarted: {reason}"})
            await self.sleep(delay)  # lock released: a takeover or disconnect can run now
            async with self.lock:
                if not self._current(session):
                    return
                new = self.streamer_factory(self.config, session.mode, session.ip, session.video_port,
                                            session.audio_port, session.counters)
                try:
                    await start_streamer(new)
                except Exception as e:
                    return await self._give_up(session, f"ffmpeg exited: {reason or e}")
                session.streamer = new

    async def _give_up(self, session, message):
        """Caller holds the lock and is the supervisor task. Ends the session and tells the owner."""
        await self._stop_locked()
        self._spawn(send_quietly(session.owner, {"type": "error", "message": message, "fatal": True}))
```
- Test seam for the backoff sleep: `self.sleep = asyncio.sleep` on `Server`; the race test replaces it with a coroutine that sets an `asyncio.Event` and waits on another. Delays themselves are the module tuple `RESTART_DELAYS`, patched with `mock.patch.object(srv, "RESTART_DELAYS", (0.0, 0.0, 0.0))`. No wall-clock sleeping.
- **Teardown hazard:** `[VERIFIED: ran exp/e2_teardown.py, killed by timeout 8 (rc=124)]` `asyncio.run` ending while a supervisor thread is still blocked in `proc.wait` hangs in `shutdown_default_executor` (`loop.shutdown_default_executor()` is unbounded by default and `asyncio.run` gives the executor "a timeout duration of 5 minutes" `[CITED: docs.python.org/3/library/asyncio-runner.html]`; the docs do not say from which version `asyncio.run` applies that timeout, and `shutdown_default_executor(timeout)` itself was "Added ... Changed in version 3.12" `[CITED: docs.python.org/3/library/asyncio-eventloop.html]`, so on 3.11 treat it as unbounded). Consequence: production stops the session first (D-23), and every test's cleanup must call `await server.shutdown()` and set every fake's exit event.
- Zero "Task was destroyed but it is pending" / "Task exception was never retrieved" lines and zero unraisable warnings across 5 consecutive runs of the 17 prototype tests under `-X dev -W error`. `[VERIFIED: ran, grep of combined output]`

### Pattern 4: Streamer descriptors and threads (D-06, D-20)

Today's descriptors (read from `server/capture-streamd.py` this session):

| fd | Created | Closed today | Safe owner |
|----|---------|--------------|-----------|
| audio pipe write end | `audio_r, audio_w = os.pipe()` (line 134) | `os.close(audio_w)` after Popen (147) only on success | `start()` closes it right after Popen; in the except path too |
| audio pipe read end | same | `os.close(fd)` at end of `_audio_loop` (221), not on exception | `_audio_loop` in `finally`; until the thread exists, `start()` closes it |
| stdout pipe read end | `Popen(..., stdout=subprocess.PIPE)` (144-146); read with `os.read(self.proc.stdout.fileno(), ...)` | never (the `BufferedReader` is closed only by GC, a `ResourceWarning` under `-X dev`) | `_video_loop` in `finally`: `proc.stdout.close()` (close the file object, not `os.close(fd)`, so GC cannot double-close) |
| stderr pipe read end (new) | `stderr=subprocess.PIPE` | n/a | `_stderr_loop` in `finally`: `proc.stderr.close()` |
| UDP socket | `Streamer.__init__` (106) | `stop()` (166), never for a streamer whose start failed | `_release()` after the threads are joined |

Quoted for the record: `self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)` is in `__init__`, so a streamer that never starts still owns a socket; the factory caller must call `stop()` (or `sock.close()`) on it. In the prototype `start()` failure calls `_release()` (which closes it).

**Today leaks, measured:** `[VERIFIED: ran exp/e3b_today.py]` 5 failed starts with ffmpeg missing from `PATH` -> `leaked fds after 5 failed starts today: 11`.

Prototype shape that passed (`[VERIFIED: ran test_real_child.py under -X dev -W error: failed-start x10, start/stop x10 leave /dev/fd listing identical, no zombie child, no live thread]`):
```python
def start(self):
    audio_r = audio_w = None
    try:
        audio_r, audio_w = os.pipe()
        self.proc = subprocess.Popen(self._command(audio_w), stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, pass_fds=(audio_w,), start_new_session=True)
        os.close(audio_w); audio_w = None
        for target, args in ((self._video_loop, ()), (self._audio_loop, (audio_r,)), (self._stderr_loop, ())):
            t = threading.Thread(target=target, args=args, daemon=True)
            self.threads.append(t); t.start()
            if target == self._audio_loop:
                audio_r = None            # the audio thread owns it now
    except BaseException:
        for fd in (audio_r, audio_w):
            if fd is not None: os.close(fd)
        self._release()                   # stopping.set(); _terminate(); join threads; sock.close()
        raise

def _terminate(self):                      # idempotent
    p = self.proc
    if p is None: return
    if p.poll() is None:
        try: os.killpg(p.pid, signal.SIGTERM)
        except ProcessLookupError: pass
        try: p.wait(timeout=3)
        except subprocess.TimeoutExpired:
            try: os.killpg(p.pid, signal.SIGKILL)
            except ProcessLookupError: pass
            p.wait()
```
`_video_loop`, `_audio_loop`, `_stderr_loop` each wrap their body in `try: ... except Exception as e: self._fail(...) finally: <close what it reads>`. `FFMPEG = "ffmpeg"` is the first element of the command list.

Notes:
- Thread-start failure `[ASSUMED: not run]`: in the prototype `t` is appended to `self.threads` **before** `t.start()`, so if `start()` raises, `_release()` calls `join` on a never-started thread, which raises `RuntimeError: cannot join thread before it is started`. Fix when implementing: append **after** a successful `t.start()` (then `self.threads` holds only started threads), and add the test `mock.patch.object(threading.Thread, "start", side_effect=[None, RuntimeError("can't start new thread")])` asserting the fd listing is unchanged, the child is reaped and the first reader thread ended.
- Zombies: `[VERIFIED: ran]` `proc.wait()` in `_terminate` reaps; `os.waitpid`-visible children list was empty after every loop.
- `p.poll()` followed by `killpg` has a theoretical pid-reuse window if the supervisor thread reaps the child between the two calls; ignore `ProcessLookupError` (done). `[ASSUMED]` negligible.
- Sender threads, what ran: the prototype **removed** the per-datagram `except OSError` from `_send_frame` and `_audio_loop` and put one `try/except Exception as e: self._fail(...)` around each loop body, so **any** `sendto` error (including a transient `OSError`) logs, kills the ffmpeg group (`os.killpg(..., SIGKILL)`) and goes through the supervisor, burning one of the 3 restarts. That is simple but harsher than today, where a transient `OSError` drops one datagram and the stream continues. Recommended instead `[ASSUMED: not run]`: keep `except OSError` inside `_send_frame`/the audio send, log **once per stream** via a flag and drop the datagram; make the loop-level `except Exception` the fatal path (log, append to `stderr_tail`, kill the group). This matches D-12 ("log once, end the stream cleanly" for anything unexpected) without turning a Wi-Fi hiccup into a restart. `_send_frame(frame_id, frame)` stays a plain function either way (the Phase 1 golden test calls it directly).

### Pattern 5: Hooks (D-22, SRV-07)
`[VERIFIED: ran exp/e5_hook.py -X dev -W error]` with `HOOK_TIMEOUT = 0.3`: hook `sleep 61 & sleep 62` -> `timeout`, `pgrep -f "sleep 6[12]"` empty, no zombie of the test process; `exit 3` -> returns 3 (logged, not blocking); `true` -> 0.
```python
proc = await asyncio.create_subprocess_shell(command, start_new_session=True)
try:
    await asyncio.wait_for(proc.wait(), timeout=HOOK_TIMEOUT)      # module constant, 15.0
except asyncio.TimeoutError:
    try: os.killpg(proc.pid, signal.SIGKILL)       # the shell is the group leader: pid == pgid
    except ProcessLookupError: pass
    await proc.wait()
```
Today's line to replace: `proc = await asyncio.create_subprocess_shell(command)` and `await asyncio.wait_for(proc.wait(), timeout=15)` then `proc.kill()`. `[VERIFIED: server/capture-streamd.py:236-240]`. Under `-X dev`, asyncio logs `Executing <Task ...> took 0.127 seconds` for the subprocess spawn; that is a log line, not a warning, and `-W error` does not fail on it. For hook tests use a fast injected timeout and real `sleep`; the Linux CI image has `sleep`/`pgrep`. (`pgrep` availability on ubuntu-24.04 runners: `[ASSUMED]`; alternative check without pgrep: write the child's pid to a temp file in the hook and test `os.kill(pid, 0)` raises `ProcessLookupError`.)

### Pattern 6: Signals and shutdown (D-23)
Two runs, and the second one changed the design.
- `[VERIFIED: ran exp/e6_signal.py]` first shape (stop Event, `tcp.close()`, `stop_session()`), client connected but **not pinging**: SIGTERM and SIGINT both exit status 0, `post_stop` ran, no ffmpeg left. This passed only because the server's own `PING_TIMEOUT` closed the idle client within about 3 s.
- `[VERIFIED: ran exp/e6b_signal_ping.py]` same shape, client that **pings every 0.5 s** through the signal: `exit status: TIMEOUT(15s)` for both signals (`post_stop` did run). Cause: leaving `async with tcp:` awaits `Server.wait_closed()`, which on 3.12+ "waits until the server is closed and all active connections have finished" `[CITED: docs.python.org/3/library/asyncio-eventloop.html, Server.wait_closed, "Changed in version 3.12"]`; before 3.12 it "returned immediately if the server was already closed, even if connections were still active" (same page). So the hang is 3.12+ only; on CI's 3.11 the first shape would exit, on 3.13 it would hang. `Server.close_clients()` exists only from 3.13 `[CITED: same page, "Added in version 3.13"]`, so it cannot be used on 3.11.
- Fix, `[VERIFIED: ran exp/e6b_signal_ping.py again]` both signals: `exit status: 0 | signal-to-exit 0.07s | post_stop ran: True`. `Server` tracks writers and has a `closing` flag checked under the lock:
```python
# Server.__init__: self.closing = False; self.writers = set()
# handle(): self.writers.add(writer) at the top; self.writers.discard(writer) before writer.close()
# _start_transition(): first line inside `async with self.lock:` -> if self.closing: return "server is shutting down"
    async def shutdown(self):
        """Stop accepting hellos, stop the session (post_stop), then drop every control connection.
        Without the last step wait_closed() waits for clients that keep pinging (3.12.1+)."""
        async with self.lock:
            self.closing = True
        await self.stop_session()
        for w in list(self.writers):
            w.close()
```
```python
# main()
stop = asyncio.Event()
loop = asyncio.get_running_loop()
for sig in (signal.SIGTERM, signal.SIGINT):
    loop.add_signal_handler(sig, stop.set)
async with tcp:
    await stop.wait()
    tcp.close()                      # no new connections first (close() before closing clients, as the docs advise)
    await server.shutdown()          # closing flag under the lock, stop_session() (post_stop), close every writer
```
A `hello` that arrives during teardown gets the fatal reply `server is shutting down` instead of starting a session that would hit Pitfall 1. `[VERIFIED: ran test_hello_after_shutdown_is_refused_and_clients_closed]` (client sees EOF, no live streamer, `start_session` returns `"server is shutting down"`).
Interaction with `except KeyboardInterrupt` in `__main__`: the prototype replaced it by a `run()` wrapper that catches only `ConfigError` (exit 2). With `add_signal_handler(SIGINT, ...)` installed, Ctrl-C never raises `KeyboardInterrupt` inside the loop; it only could before the handler is installed (config loading, port bind). Recommended: keep `except KeyboardInterrupt: pass` in the wrapper for that window `[ASSUMED: not run; the prototype omitted it]`. `add_signal_handler` must be called from the main thread and is Unix-only `[CITED: docs.python.org/3/library/asyncio-eventloop.html]`.
Startup validation: `ConfigError` caught in `run()`: `print(f"capture-streamd: {e}", file=sys.stderr); sys.exit(2)`. `[VERIFIED: ran exp/e2b_rows.py]` real process runs: `control_port = "abc"` -> `rc 2`, message `capture-streamd: control_port must be a whole number from 1 to 65535`; `default_mode = "nope"` -> `rc 2`, `capture-streamd: default_mode 'nope' is not a defined mode`; `[modes.x] width = 640.5` -> `rc 2`, `capture-streamd: mode x: width, height and fps must be whole numbers`; no `Traceback` in any. (stderr also carries the existing `INFO loaded config ...` log line, so "one-line message" means one error line.) **A TOML syntax error is not handled by D-25**: `[VERIFIED: ran]` it exits `rc 1` with a 32-line traceback (`tomllib.TOMLDecodeError`). Recommended: catch `tomllib.TOMLDecodeError` in `run()` too and exit 2 with `capture-streamd: cannot parse <path>: <error>`; `test_invalid_toml_raises` pins `load_config` raising, so catch in `run()`, not in `load_config`.

### Pattern 7: `parse_hello` (D-09)
`[VERIFIED: ran exp/e7_parse.py]` The type test is `type(v) is int` (not `isinstance`, because `bool` subclasses `int`). Results: rejected -> mode `[]`, `{}`, `4`; unknown mode; `video_port` null, `"47101"`, `47101.0`, `True`, `0`, `70000`; `audio_port` `-1`, `Infinity`; custom `width` `Infinity`, `1280.0`, `True`, `"1280"`, `NaN`, `10**400`; custom with `fps` missing. Accepted -> `{}` (defaults 720p60, 47101, 47102), custom 161x721@60 with ports 1 and 65535 (sizes rounded down to even), `"mode": null` -> default mode.
```python
def is_int(v): return type(v) is int
def parse_hello(msg, config):               # msg is a dict
    name = msg.get("mode")
    if name is None or name == "": name = config["default_mode"]   # "" falls back today (msg.get("mode") or ...)
    if not isinstance(name, str): return None, "mode must be a string"
    ports = []
    for key, default in (("video_port", 47101), ("audio_port", 47102)):
        v = msg.get(key, default)
        if not is_int(v) or not 1 <= v <= 65535:
            return None, f"{key} must be a whole number from 1 to 65535"
        ports.append(v)
    ... custom -> custom_mode(msg) (made strict: is_int on all three); else name in modes; else f"unknown mode {name}"
```
Because `name in modes` with an unhashable `name` raises `TypeError`, the `isinstance(name, str)` check must come first. Error replies keep `"modes": list(modes)` (D-11). `custom_mode` should stay callable with a non-dict (returns None) because `test_non_dict_rejected` pins that.

Hostile inputs for test rows: from `.planning/codebase/CONCERNS.md:56-64` `[VERIFIED: read via cat this session]`: `[1]` and `123` (non-object JSON), non-UTF-8 bytes, `"mode": [..]`/unhashable, `"video_port": null` / non-numeric, `"width": Infinity`, ports `70000` and `-1`, port `0`. **Two more found by running** `[VERIFIED: ran]`:
1. A line longer than 64 KiB: `reader.readline()` raises `ValueError: Separator is not found, and chunk exceed the limit` inside `serve_client`; today that is an unhandled handler exception. Fix: `except ValueError` around the `wait_for(reader.readline(), ...)`; log and return (drop only that client). After the error the stream buffer is unusable, so closing is correct.
2. `json.loads(b"[" * 100000)` raises `RecursionError`, which is **not** a `ValueError`. Catch `(ValueError, RecursionError)` around `json.loads`. (A 5000-digit integer raises `ValueError`, already covered. `json.loads(b'{"w": 1e999}')` returns `inf`; `NaN` returns `nan`: both die in `is_int`.)
Test for the nesting case must keep the line under 64 KiB (5000 `[` works) or it exercises the oversize path instead.

### Pattern 8: Test harness (D-26 to D-29)
`[VERIFIED: ran test_proto.py, 8 behaviour tests + 1 deliberate-leak test, -X dev -W error]`.
- Leak guard combination: `class AsyncStrictTestCase(StrictTestCase, unittest.IsolatedAsyncioTestCase)` in `loader.py`. `StrictTestCase` must be **first**: its `run()` calls `super().run()` (which runs the async runner and closes the loop), then `gc.collect()` and checks the unraisable list, so a socket or transport that leaked inside the loop is caught after the loop closed. Proof: a test that creates `socket.socket()` and drops it fails with `leaked: ResourceWarning: unclosed <socket.socket fd=7 ...>` in this class. On 3.11 the CPython source `Lib/unittest/async_case.py` (3.11 branch) shows `_setupAsyncioRunner` creating `asyncio.Runner(debug=True)` and `run()` calling `_tearDownAsyncioRunner()` (which calls `runner.close()`) in a `finally` before returning, so the same MRO order checks leaks after the loop is closed `[CITED: raw.githubusercontent.com/python/cpython/3.11/Lib/unittest/async_case.py, summarised by the fetch tool, not quoted line by line]`. Note `debug=True`: the loop runs in asyncio debug mode, which is why `Executing <Task ...> took 0.127 seconds` slow-callback log lines appear (log output, not warnings). CI still runs 3.11 and 3.13 and is the real confirmation.
- Writers closed properly (`writer.close(); await writer.wait_closed()`) plus `tcp.close(); await tcp.wait_closed()` in `asyncTearDown`: no ResourceWarning under `-X dev -W error` in 5 consecutive runs.
- Fake streamer: constructor `(config, mode, ip, video_port, audio_port, counters)` via `Server.streamer_factory`; methods `start` (blocks on an optional `threading.Event` gate, may raise `FileNotFoundError`), `stop` (sets its `exited` event), `wait_exit` (blocks on `exited`), `alive`, `last_stderr`, attributes `last_frame_time`, `started_at`; `crash()` sets `exited` (simulates ffmpeg dying). Factory records every instance; `live()` = started and not stopped.
- Hooks: replace `server.run_hook` with a coroutine recording names (`["pre_start","post_stop"]` assertions). Hook-timeout is tested separately with the real `run_hook`.
- Port 0: `tcp = await asyncio.start_server(server.handle, "127.0.0.1", 0)`; `port = tcp.sockets[0].getsockname()[1]`.
- Gate two overlapping `hello`s deterministically: factory queue `gates`; first `start` blocks on a `threading.Event`; poll `factory.made[0].begun.is_set()` with `await asyncio.sleep(0.005)` steps (bounded 400 iterations = 2 s); send the second `hello`; `await asyncio.sleep(0.05)`; assert `len(factory.made) == 1` (second waits on the lock); set the gate; assert replies in order `ok`, `stopped` (first client), `ok` (second) and `len(factory.live()) == 1`.
- Shrink timing: `mock.patch.object(srv, "PING_TIMEOUT", 0.1)` works because `serve_client` reads the global at call time `[VERIFIED: ran test_ping_timeout_stops_session]`; same for `RESTART_DELAYS`, `HOOK_TIMEOUT`. `server.sleep` replaced for the backoff gate. Waiting for an outcome uses an `eventually(cond)` poll (5 ms steps, bounded), never a fixed sleep and never a wall-clock assertion.
Verbatim harness from the prototype (ran green under `-X dev -W error`). Fake streamer and factory:
```python
class FakeStreamer:
    def __init__(self, factory, counters):
        self.factory, self.counters = factory, counters
        self.exited = threading.Event(); self.start_calls = self.stop_calls = 0
        self.stderr = "Error opening input files: No such file or directory"
        self.gate = factory.gates.pop(0) if factory.gates else None
        self.begun = threading.Event()
    def start(self):
        self.start_calls += 1; self.begun.set()
        if self.gate: self.gate.wait(5)
        if self.factory.fail_next:
            self.factory.fail_next -= 1; raise FileNotFoundError("ffmpeg")
    def stop(self): self.stop_calls += 1; self.exited.set()
    def wait_exit(self): self.exited.wait(); return 0
    def alive(self): return not self.exited.is_set()
    def last_stderr(self): return self.stderr
    last_frame_time = 0.0; started_at = 0.0
    def crash(self): self.exited.set()          # simulate ffmpeg dying on its own

class Factory:
    def __init__(self): self.made = []; self.gates = []; self.fail_next = 0
    def __call__(self, config, mode, ip, vport, aport, counters):
        s = FakeStreamer(self, counters); s.args = (mode, ip, vport, aport); self.made.append(s); return s
    def live(self): return [s for s in self.made if s.start_calls and s.stop_calls < s.start_calls]


class Client:
    def __init__(self, r, w): self.r, self.w = r, w
    async def send(self, obj): self.w.write(json.dumps(obj).encode() + b"\n"); await self.w.drain()
    async def raw(self, data): self.w.write(data); await self.w.drain()
    async def recv(self, timeout=2):
        return json.loads(await asyncio.wait_for(self.r.readline(), timeout))
    async def close(self):
        self.w.close(); await self.w.wait_closed()
```
Setup/teardown (note the teardown order and that every fake's exit event is set, Pitfall 1):
```python
class ProtoTest(AsyncStrictTestCase):
    async def asyncSetUp(self):
        self.factory = Factory(); self.hooks = []
        self.server = srv.Server(dict(srv.DEFAULT_CONFIG))
        self.server.streamer_factory = self.factory
        async def hook(name): self.hooks.append(name)
        self.server.run_hook = hook
        self.tcp = await asyncio.start_server(self.server.handle, "127.0.0.1", 0)
        self.port = self.tcp.sockets[0].getsockname()[1]
        self.clients = []
        for p in (mock.patch.object(srv, "PING_TIMEOUT", 5.0), mock.patch.object(srv, "RESTART_DELAYS", (0.0, 0.0, 0.0))):
            p.start(); self.addCleanup(p.stop)
    async def asyncTearDown(self):
        for c in self.clients: await c.close()
        await self.server.shutdown()
        self.tcp.close(); await self.tcp.wait_closed()
        for s in self.factory.made: s.exited.set()
    async def connect(self):
        c = Client(*await asyncio.open_connection("127.0.0.1", self.port)); self.clients.append(c); return c
    async def eventually(self, cond, what="condition"):
        for _ in range(400):
            if cond(): return
            await asyncio.sleep(0.005)
        self.fail("timed out waiting for " + what)
```
The gated two-`hello` test:
```python
    async def test_simultaneous_hellos_leave_one_streamer(self):
        gate = threading.Event(); self.factory.gates.append(gate)
        a, b = await self.connect(), await self.connect()
        await a.send({"type": "hello"})
        await self.eventually(lambda: self.factory.made and self.factory.made[0].begun.is_set(), "first start")
        await b.send({"type": "hello"})
        await asyncio.sleep(0.05)
        self.assertEqual(len(self.factory.made), 1)            # second hello waits on the lock
        gate.set()
        self.assertEqual((await a.recv())["type"], "ok")
        self.assertEqual((await a.recv())["type"], "stopped")  # taken over by b
        self.assertEqual((await b.recv())["type"], "ok")
        self.assertEqual(len(self.factory.live()), 1)
```
The restart, give-up and restart-versus-takeover tests:
```python
    async def test_restart_keeps_counters_and_hooks_then_gives_up(self):
        c = await self.connect(); await c.send({"type": "hello"}); await c.recv()
        counters = self.factory.made[0].counters
        for n in (1, 2, 3):
            self.factory.made[-1].crash()
            self.assertEqual((await c.recv())["message"], "capture restarted: Error opening input files: No such file or directory")
            await self.eventually(lambda: len(self.factory.made) == n + 1, "restart")
            self.assertIs(self.factory.made[-1].counters, counters)
        self.assertEqual(self.hooks, ["pre_start"])             # no hook rerun on restart
        self.factory.made[-1].crash()                            # 4th exit: out of restarts
        r = await c.recv(); self.assertTrue(r["fatal"]); self.assertTrue(r["message"].startswith("ffmpeg exited: Error"))
        await self.eventually(lambda: self.server.session is None and self.hooks[-1] == "post_stop", "give up")
        await c.send({"type": "ping"}); self.assertEqual((await c.recv())["type"], "pong")  # connection stays open
        self.assertEqual(len(self.factory.live()), 0)

    async def test_restart_racing_takeover_does_nothing(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def gated_sleep(d): entered.set(); await release.wait()
        self.server.sleep = gated_sleep
        a, b = await self.connect(), await self.connect()
        await a.send({"type": "hello"}); await a.recv()
        self.factory.made[0].crash(); await a.recv()            # "capture restarted"
        await asyncio.wait_for(entered.wait(), 2)                # supervisor is in backoff, lock free
        await b.send({"type": "hello"}); self.assertEqual((await b.recv())["type"], "ok")
        release.set(); await asyncio.sleep(0.05)
        self.assertEqual(len(self.factory.made), 2)              # only b's streamer; no restart for a's session
        self.assertEqual(len(self.factory.live()), 1)
```
Real-child stand-in and helpers (writes the stand-in with `with open`, patches `FFMPEG`, binds a UDP receiver):
```python
STAND_IN = textwrap.dedent('''\
    #!%s
    import os, sys, time
    audio_fd = int(sys.argv[-1].split(":")[1])
    sys.stderr.write("fake ffmpeg: boom\\n"); sys.stderr.flush()
    mode = os.environ.get("FAKE_MODE", "run")
    if mode == "exit":
        sys.exit(1)
    while True:
        os.write(audio_fd, b"\\0" * 1920)
        sys.stdout.buffer.write(b"\\xff\\xd8\\xff" + b"x" * 3000 + b"\\xff\\xd9"); sys.stdout.buffer.flush()
        time.sleep(0.01)
''' % sys.executable)
```
```python
class Base:
    def setUpFake(self, mode="run"):
        d = tempfile.TemporaryDirectory(); self.addCleanup(d.cleanup)
        path = os.path.join(d.name, "ffmpeg"); self._write(path); os.chmod(path, 0o755)
        for p in (mock.patch.object(srv, "FFMPEG", path), mock.patch.dict(os.environ, {"FAKE_MODE": mode})):
            p.start(); self.addCleanup(p.stop)
        self.rx = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); self.rx.bind(("127.0.0.1", 0)); self.addCleanup(self.rx.close)
    def _write(self, path):
        with open(path, "w") as f: f.write(STAND_IN)
    def streamer(self, counters=None):
        port = self.rx.getsockname()[1]
        return srv.Streamer(dict(srv.DEFAULT_CONFIG, source="demo"), srv.DEFAULT_CONFIG["modes"]["720p60"],
                            "127.0.0.1", port, port, counters)
```
- "Takeover" and "gives up" semantic: **a 4th exit** gives up (initial run + 3 restarts), see Open Question 1. Prototype test asserts `capture restarted: ...` x3 (`len(made) == 2,3,4` and the same `counters` object each time), `hooks == ["pre_start"]` meanwhile, then the 4th crash yields `{"fatal": true, "message": "ffmpeg exited: ..."}`, `session is None`, last hook `post_stop`, and the connection still answers `ping`.
- Real child (D-28): a temp script with `#!<sys.executable>` shebang, `chmod 0o755`, patched in with `mock.patch.object(srv, "FFMPEG", path)`; it reads the audio fd from the last argument `pipe:N`, writes PCM to it and JPEG-ish bytes to stdout, writes `fake ffmpeg: boom` to stderr, and with env `FAKE_MODE=exit` exits 1 at once. Works without ffmpeg installed (CI runs unit tests before installing it). Supervised crash loop through the real `Server` + real `Streamer`: replies `ok, error, error, error, error(fatal)` with final message `ffmpeg exited: fake ffmpeg: boom`; fds and children unchanged afterwards.
- Descriptor check helper: `sorted(os.listdir("/dev/fd"))` before/after plus `gc.collect()`. Works on macOS and Linux (`/dev/fd` -> `/proc/self/fd`) `[ASSUMED for Linux]`. Zombie check: `ps -A -o pid=,ppid=,stat=,comm=` filtered to `ppid == os.getpid()` and `comm` not ending in `ps` (the `ps` process itself is a child) `[VERIFIED on macOS]`; a Linux-safe alternative with no subprocess is `os.waitpid(-1, os.WNOHANG)` raising `ChildProcessError` when there are no children `[ASSUMED]`.
- Test files that write the stand-in script must use `with open(...)`: the leak guard flagged a bare `open(path, "w").write(...)` during development.

### Anti-Patterns to Avoid
- Awaiting `to_thread(streamer.start)` under the lock without the shield or handoff (orphan on cancellation).
- Calling `stop_session` (locked) from `start_session`/supervisor code that already holds the lock (self-deadlock).
- Reading `last_stderr()` before the drain thread is joined (race; `wait_exit` joins it).
- Sending to a client (`await send(...)`) while holding the lock: a stalled client would block every transition. Use `send_quietly` (`asyncio.wait_for(send(...), 1.0)`, swallow `OSError`/`TimeoutError`/`RuntimeError`) after the lock is released.
- `isinstance(v, int)` for port/size validation (accepts `True`).
- `load_config` doing `config["modes"] = loaded["modes"]` or `config.update(loaded)` for modes; also `dict(DEFAULT_CONFIG)` is shallow, so the merge must start from `dict(DEFAULT_CONFIG["modes"])` or it mutates the module default `[VERIFIED: server/capture-streamd.py:60-68]` (`config = dict(DEFAULT_CONFIG)` then `config.update(tomllib.load(f))`).

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Cancel-safe transition | custom pending-slot bookkeeping | `asyncio.shield(task)` of a tracked task | Handler cancellation then only abandons the wait |
| Mutual exclusion | actor/queue manager | one `asyncio.Lock` (D-02, locked) | Decided in SUMMARY.md |
| Process-group kill | `proc.kill()` | `os.killpg` with `start_new_session=True`, then `wait` | `proc.kill()` leaves a hook's children running |
| Backoff arithmetic | inline sleeps in the supervisor | pure `restart_delay(history, now)` | Table-testable |
| Hook/ffmpeg zombie reaping | polling loops | `await proc.wait()` / `Popen.wait()` after the kill | Verified no zombie |

## Runtime State Inventory
Not a rename/refactor phase. Omitted.

## Common Pitfalls

### Pitfall 1: Loop teardown hangs on a blocked supervisor thread
**What goes wrong:** `asyncio.run` never returns; test run stalls with no traceback. **Verified** (rc=124 under `timeout 8`). **Avoid:** stop every session before loop end; test teardown calls `server.shutdown()` and sets all fake exit events; main stops the session on signal. **Warning sign:** a test that passes but the process does not exit.

### Pitfall 2: Reason string is empty or stale
ffmpeg killed by SIGTERM prints nothing at `-loglevel error`, so `capture restarted: ` ends with a dangling colon `[VERIFIED: ran, message was 'capture restarted: ']`. Format as `capture restarted` when the line is empty, otherwise `capture restarted: <line>`; the same for `ffmpeg exited`.

### Pitfall 3: The last stderr line is the generic one
Real ffmpeg 9.0.2 `[VERIFIED: ran /opt/homebrew/bin/ffmpeg -loglevel error, stderr as a pipe]`:
- input path missing: lines `[in#0 @ 0x...] Error opening input: No such file or directory`, `Error opening input file /dev/video0.`, `Error opening input files: No such file or directory` (rc 254). Last line is useful.
- unknown filter: `... No such filter: 'nosuchfilter'` ... last line `Error opening input files: Filter not found` (rc 8).
- unknown input format (`-f pulse` on macOS): last line `Error opening input files: Invalid argument` (rc 234): less specific; the line before names the cause (`Unknown input format: 'pulse'`).
- unknown option (`-f v4l2 -input_format` on macOS): `Unrecognized option 'input_format'.` then `Error splitting the argument list: Option not found` (rc 8).
D-16/D-17 say "last line"; it is acceptable. If the planner wants better messages at no cost: use the last line, and when it starts with `Error opening input files` also append the previous line. Optional; not required by SRV-05.
- ffmpeg with `-loglevel error` and stderr as a pipe: a clean SIGTERM wrote nothing and exited 255; the drain thread sees EOF immediately.

### Pitfall 4: Pinned tests break for the right reason
Updating them is part of each fix (D-30). See next section.

### Pitfall 5: Existing callers depend on signatures
`test_wire_golden.py` builds `srv.Streamer(srv.DEFAULT_CONFIG, srv.DEFAULT_CONFIG["modes"]["720p60"], ...)` with five positional arguments, replaces `streamer.sock`, patches `srv.now_us`, and calls `streamer._send_frame(0x01020304, VIDEO_PAYLOAD)`. Keep: five positional arguments with `counters` as an optional sixth, `now_us`, `_send_frame(frame_id, frame)`. `[VERIFIED: ran the existing 37 tests against the prototype: only the 3 pinned tests below fail; 2 further errors were my scratch copy lacking client/Tests fixtures, not a code problem]`.

### Pitfall 6: Hook runs in tests
Tests of `Server` replace `run_hook`; a stray real `pre_start` string from config would run a shell. The default config has empty hooks.

## Existing tests that pin behaviour this phase changes (D-30)

Read from `server/tests/` this session. Method names verbatim:

| File | Test method | Change |
|------|-------------|--------|
| `test_config.py` | `test_modes_table_replaces_builtins` | Becomes "merges": `config["modes"]` contains `x` **and** `720p60`, `1080p30`, `1080p60`; `default_mode` stays valid. Same commit as the `load_config` change (SRV-08) |
| `test_config.py` | `test_bad_port_type_passes_through` | Still true if validation is a separate `validate_config` called from `main` (recommended: `load_config` stays a plain loader, easy to test). Rewrite the "Pinned" comment; add `validate_config` rows (string, bool, float, 0, 65536, undefined `default_mode`, mode missing `fps`, mode with float width). If instead the plan validates inside `load_config`, this test must change to `assertRaises(ConfigError)` |
| `test_config.py` | `test_none_gives_defaults_copy`, `test_missing_file_gives_defaults` | Still pass (`assertEqual(config, srv.DEFAULT_CONFIG)`, `assertIsNot`). Add `assertIsNot(config["modes"], srv.DEFAULT_CONFIG["modes"])` for the aliasing risk |
| `test_custom_mode.py` | `test_strings_and_floats_coerced` (pins `req("1280", 720.9, "60")` -> `req(1280, 720, 60)`) | Contradicts D-09 (floats rejected; the prototype also rejects numeric strings). Replace with a rejection test: `"1280"`, `720.9`, `1280.0`, `True` -> `None` |
| `test_custom_mode.py` | `test_infinity_raises_today` | Becomes `assertIsNone(srv.custom_mode(req(float("inf"), 720, 60)))` (name e.g. `test_infinity_rejected`) |
| `test_custom_mode.py` | `test_nan_rejected`, `test_non_dict_rejected`, `test_missing_or_bad_fields_rejected`, `test_boundaries_accepted`, `test_out_of_range_rejected`, `test_odd_sizes_rounded_down`, `test_even_sizes_unchanged` | Still pass against the prototype |
| `test_ports.py` | `test_out_of_range_control_port_passes_through` | Same decision as `test_bad_port_type_passes_through` (stays valid if `validate_config` is separate); fix the comment; add `validate_config` rows for 0, 65536, `"abc"` |
| `test_ports.py` | `test_streamer_accepts_invalid_client_ports` | `Streamer` itself still accepts them (validation lives in `parse_hello`); keep, reword the comment, and add `parse_hello` rows for the same values. Needs `streamer.sock.close` cleanup as today |
| `test_ports.py` | module docstring ("There is no validation yet ... arrive with SRV-03 in Phase 2") | Update |
| `test_ports.py` | `test_default_control_port`, `test_wire_constants` | Unchanged |
| `test_split_frames.py`, `test_wire_golden.py` | all | Unchanged (see Pitfall 5) |

## Plan split (3 plans, sequential)

Everything lands in one source file, so edits to it are sequential by wave; test files do not overlap. Each plan ends with `tools/smoke.sh` and the full unittest run under `-X dev -W error` (D-31).

**Plan 02-01: pure core and config (SRV-03 parse side, SRV-08, SRV-06 constant).**
Source: module constants (`FFMPEG`, `MAX_FRAME_BUFFER`, `HOOK_TIMEOUT`, `RESTART_DELAYS`, `RESTART_WINDOW`, `STDERR_LINES`), `ConfigError`, `is_int`, `parse_hello`, strict `custom_mode`, `restart_delay`, `load_config` merge, `validate_config`, `main()` startup validation with exit 2 (`run()` wrapper, which also catches `tomllib.TOMLDecodeError`), `server/config.example.toml` comment about merging. Tests: new `test_parse_hello.py`, `test_restart_delay.py`; update `test_config.py`, `test_custom_mode.py`, `test_ports.py` (table above). Nothing here touches `Streamer` or `Server` internals, so it is safe to run first.

**Plan 02-02: Streamer and hooks (SRV-02 streamer side, SRV-06, SRV-07, SRV-05 capture, D-12, D-18, D-20, D-21).**
Source: `Streamer.__init__(…, counters=None)`, `Counters`, `_command` with `FFMPEG`, stderr pipe + `_stderr_loop`, `start` cleanup, `_terminate`/`_release`/`stop`, `wait_exit`, `last_stderr`, readers closing their own descriptors, buffer cap with one warning, `except Exception` in sender loops with `_fail`; `Server.run_hook` process-group kill (a 10-line edit inside `Server`, done here so Plan 02-03 does not need it). Tests: `test_streamer_child.py` (real child: failed start x N, start/stop x N, stderr last line, exit code, splitter cap with a stand-in that writes 17 MB without a boundary or a direct `_video_loop` test on a pipe), `test_hooks.py` (`HOOK_TIMEOUT` patched, `sleep` child killed). Depends on Plan 02-01 only for the constants.

**Plan 02-03: Session, supervisor, control protocol, signals, harness (SRV-01, SRV-02 reply, SRV-03 wire side, SRV-04, SRV-05, TEST-02, D-23).**
Source: `Session`, `Server.streamer_factory`, `sleep` seam, shielded transitions, `start_streamer`, `_stop_locked`, `_supervise`, `_give_up`, `send_quietly`, `serve_client` hardening (`ValueError` on readline, `(ValueError, RecursionError)` on `loads`, non-dict ignore, `type` not a string ignore), `handle_hello`, `check_frames` trimmed, `shutdown` with `closing` flag and tracked writers (Pattern 6), signal handlers in `main`. Tests: `loader.py` `AsyncStrictTestCase`; `test_control.py` with every D-27 case; supervised real-child crash loop. Depends on both previous plans (needs `parse_hello`, and `Streamer(counters)`, `wait_exit`, `last_stderr`, `stop`).
Note: after Plan 02-02 the ffmpeg stderr is logged as `WARNING ffmpeg: <line>`; `smoke.sh` greps the log for `listening on` only (`[VERIFIED: tools/smoke.sh read this session, grep -q "listening on"]`), so no change is needed there. `smoke.sh` stops the server with SIGTERM; after D-23 that exit is clean.

Alternative if the planner wants 2 plans: merge 02-01 and 02-02 (pure core + streamer). Do not split Plan 02-03.

## Code Examples
The Pattern sections above contain the shapes. Additional ones:

```python
def restart_delay(history, now):
    recent = [t for t in history if now - t < RESTART_WINDOW]
    return RESTART_DELAYS[len(recent)] if len(recent) < len(RESTART_DELAYS) else None
```
Test rows: `([], 100) -> 1.0`; `([99], 100) -> 2.0`; `([98, 99], 100) -> 4.0`; `([97, 98, 99], 100) -> None`; `([0, 1, 2], 100) -> 1.0` (all older than the 60 s window); `([0, 50, 99], 100) -> 4.0` (two recent). `[VERIFIED: ran exp/e2b_rows.py, all six rows print OK]`

```python
def load_config(path):
    config = dict(DEFAULT_CONFIG)
    config["modes"] = dict(DEFAULT_CONFIG["modes"])
    if path and Path(path).exists():
        with open(path, "rb") as f: loaded = tomllib.load(f)
        loaded_modes = loaded.pop("modes", {})
        config.update(loaded)
        if isinstance(loaded_modes, dict): config["modes"].update(loaded_modes)
        else: config["modes"] = loaded_modes          # validate_config reports it
```
`validate_config(config)` raises `ConfigError` with: `control_port must be a whole number from 1 to 65535`; `mode <name>: width, height and fps must be whole numbers`; `mode <name>: width/height must be 160-4096 and fps 1-240`; `default_mode 'x' is not a defined mode`. `[VERIFIED: ran exp/e2b_rows.py, see Pattern 6]` exit status 2 and no traceback. The plan should include a subprocess test: run `python capture-streamd.py --config bad.toml`, assert `returncode == 2`, the last stderr line equals the message, and `Traceback` not in stderr.

Splitter cap (D-21), inside `_video_loop` after the `for frame in split_frames(buf)` loop:
```python
if len(buf) > MAX_FRAME_BUFFER:
    buf.clear()
    if not self._warned_overflow:
        self._warned_overflow = True
        log.warning("no JPEG frame boundary in %d bytes; dropping buffered data", MAX_FRAME_BUFFER)
```
`split_frames` keeps a remainder starting at an SOI, so a stream that never produces EOI or a second SOI grows `buf` by up to 256 KiB per read; the cap check per read bounds it at 16 MB + 256 KiB. A test can call a small helper or run `_video_loop` over an `os.pipe()` fed with `SOI + b"x" * N` and assert `len(buf)` never exceeded (expose via a counter or patch `MAX_FRAME_BUFFER` small, e.g. 1024, which is the cheap way). `[ASSUMED]` — not run.

## State of the Art

| Old Approach | Current Approach | Impact |
|--------------|------------------|--------|
| `check_frames` restarting on ping (approved plan) | supervisor task | No wait for a ping; no race with takeover |
| `asyncio.get_event_loop().run_in_executor` | `asyncio.to_thread` | Same default executor, same teardown hazard |

Python version notes (only 3.12.14 installed here; CI runs 3.11 and 3.13):
- `asyncio.to_thread` (3.9), `loop.add_signal_handler`, `asyncio.wait_for`, `asyncio.shield`, `IsolatedAsyncioTestCase`: all present in 3.11. The prototype uses none of `asyncio.timeout` and `asyncio.TaskGroup` (both 3.11+, avoid anyway). `[ASSUMED]` that nothing else in the prototype needs 3.12; `test_proto.py`/`test_real_child.py` have not been run on 3.11 or 3.13: the plan's CI run is the first check.
- 3.12+ child watcher is pidfd based on Linux, 3.11 uses a thread per child; both support `create_subprocess_shell(..., start_new_session=True)` and `await proc.wait()` `[ASSUMED]`.
- `asyncio.run` default-executor shutdown: 5-minute timeout per the runner docs (version not stated there), unbounded `shutdown_default_executor` on 3.11 `[CITED: see Pattern 3]`, so Pitfall 1 is a hang on CI's 3.11 and at best a 5-minute stall elsewhere.
- `Server.wait_closed()` waits for active connections from 3.12 (`[CITED]`), which is why the SIGTERM shape in Pattern 6 closes tracked writers itself; verified to hang on 3.12.14 without that and to exit in 0.07 s with it. Not run on 3.11 (where the old shape would have worked) or 3.13.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A3 | `/dev/fd` listing and `os.waitpid(-1, WNOHANG)` behave on ubuntu-24.04 as on macOS | Pattern 8 | Leak/zombie helpers need a `/proc/self/fd` branch |
| A4 | `pgrep` exists on the CI runner for hook tests | Pattern 5 | Use pid-file + `os.kill(pid, 0)` instead |
| A5 | Thread-start failure releases everything once threads are appended only after a successful `start()` | Pattern 4 | Leaked fd or `RuntimeError` on join on a rare path; add the mock-based test |
| A6 | Child watcher differences 3.11/3.12 do not affect hook tests | State of the art | Hook test flakiness on one version |
| A9 | Splitter-cap test with a patched small `MAX_FRAME_BUFFER` is sufficient | Code Examples | Cap untested at 16 MB (fine) |
| A11 | **D-14 vs D-27**: "at most 3 restarts" read as the 4th exit giving up (D-27's "three exits give up" read as three exhausted restarts). Both are locked; this is my reading | Pattern 8, Open Questions | If D-27 was literal (give up on the 3rd exit) then `RESTART_DELAYS` must have 2 entries and the SRV-04 "up to 3 times" text is wrong: user to confirm |
| A12 | Transient `sendto` `OSError` should drop the datagram, not kill ffmpeg (prototype did the latter) | Pattern 4 | Wi-Fi hiccup burns restarts |
| A13 | Keep `except KeyboardInterrupt` for the pre-handler window | Pattern 6 | Traceback on Ctrl-C during startup |
| A10 | `p.poll()`-then-`killpg` pid-reuse window is negligible | Pattern 4 | Signal to an unrelated group (practically never) |

## Open Questions (RESOLVED)

1. **"Three exits give up" (D-27) versus "restarts up to 3 times" (SRV-04, D-14).**
   - Resolution: SRV-04 and D-14 govern. The initial run plus 3 restarts means the **4th exit** gives up. The test asserts three `capture restarted` messages and a fatal one on the next exit (prototype test passes this way). If the user meant give up on the 3rd exit, change `RESTART_DELAYS` to two entries; the code needs no other edit because everything keys off `len(RESTART_DELAYS)`.
2. **Where does config validation live (D-25)?**
   - Resolution: a separate `validate_config(config)` called from `main()` before binding, raising `ConfigError`; `load_config` stays a plain loader so the two Phase 1 `*_passes_through` tests remain true (comments updated).
3. **Do numeric strings in `custom` size fields stay accepted (today `"1280"` coerces)?**
   - Resolution (compatibility checked, see below): no. D-09 requires integers; the strict `is_int` rejects strings. Update `test_strings_and_floats_coerced` accordingly. Compatibility checked: the Swift client builds `["type": "hello", "mode": mode, "video_port": Int(Wire.videoPort), "audio_port": Int(Wire.audioPort)]` and for custom adds `hello["width"] = custom.width` etc. where `customMode()` returns `(width: Int, height: Int, fps: Int)` `[VERIFIED: client/Sources/CaptureStream/StreamClient.swift:109-117 and VideoSettings.swift:59-63, read this session]`, so all numeric fields are `Int` (JSON integers; the `Int` to JSON-integer encoding by `JSONSerialization` is `[ASSUMED]`, not run). `tools/probe.py:50` sends `a.video_port`/`a.audio_port` (`argparse` `type=int`, lines 29-30) and `a.mode` (may be `None`, which `parse_hello` accepts as the default). No in-repo sender emits floats or numeric strings, so strict ints do not break any known client; a third-party client sending `"1280"` would now get an `error` (a v1 behaviour change that D-09 chose).
4. **Oversized control line (not in CONTEXT.md).**
   - Resolution: drop only that client (return from `serve_client`, `finally` stops its session). Keeps D-10's "do not crash"; silently ignoring is impossible because the stream buffer is poisoned.
5. **Empty stderr reason formatting.**
   - Resolution: omit the colon when the line is empty (Pitfall 2).
6. **Lock held while notifying clients.**
   - Resolution: notifications go out after the lock is released through `send_quietly` (1 s `wait_for`); the `ok`/`error` reply to the requester is also sent after release.
7. **Teardown of a loop with a live supervisor.**
   - Resolution: sessions are always stopped first (signal path and test teardown). No dedicated-thread alternative is needed.

8. **SIGTERM with a pinging client hangs on 3.12+ (new).**
   - Resolution: `shutdown()` sets `closing` under the lock, stops the session, closes tracked writers; `_start_transition` refuses new starts while closing. Verified on 3.12.14; the 3.11 behaviour (old shape would exit) and 3.13 are not run, the shape is correct on all three.
9. **TOML syntax error shows a 32-line traceback (not in D-25).**
   - Resolution: catch `tomllib.TOMLDecodeError` in `run()`, exit 2, one line.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| python3 | everything | yes | 3.12.14 (3.11 and 3.13 only in CI) | CI matrix is the 3.11/3.13 check |
| ffmpeg | `smoke.sh`, demo end-to-end | yes | 9.0.2 at `/opt/homebrew/bin/ffmpeg` | unit tests use the stand-in script and do not need it |
| `ps`, `pgrep`, `sleep` | zombie/hook assertions | yes (macOS) | — | pid-file + `os.kill(pid, 0)` |

No missing blocking dependencies. Leftover processes from the experiments: checked, none (`pgrep -fl 'capture-streamd|ffmpeg|sleep 60'` empty at resume and after every later run).

## Validation Architecture
Skipped: `workflow.nyquist_validation` is `false` in `.planning/config.json`. `[VERIFIED: .planning/config.json read this session: "nyquist_validation": false]`. The test commands for the plans: quick `python3 -X dev -W error -m unittest discover -s server/tests -t server`; end to end `bash tools/smoke.sh`.

## Security Domain

`security_enforcement` is on (ASVS level 1).

| ASVS Category | Applies | Standard Control |
|---------------|---------|-----------------|
| V2/V3 Authentication, Session | no (auth deferred to v2, SEC-01 to SEC-03) | — |
| V4 Access Control | no | — |
| V5 Input Validation | yes | `parse_hello` (strict `type(v) is int`, range checks), `validate_config`, ignore non-object JSON, bounded line length |
| V6 Cryptography | no | — |
| V12 Resources/DoS | yes | `MAX_FRAME_BUFFER`, 64 KiB line limit handled, restart cap (3 per 60 s) |

| Pattern | STRIDE | Mitigation |
|---------|--------|------------|
| Malformed `hello` crashing the handler or a sender thread | Denial of service | `parse_hello`, `except Exception` in sender loops |
| Deeply nested JSON (`RecursionError`) | DoS | catch `(ValueError, RecursionError)` |
| Oversized line | DoS | `except ValueError` on readline, drop client |
| Unbounded splitter buffer | DoS | 16 MB cap |
| Hook shell commands | Elevation | Hooks come from the operator's config file, not from clients `[VERIFIED: server/capture-streamd.py:231-236 reads config.get(name)]`; no client value is interpolated into a command. `start_new_session` plus group SIGKILL bounds a runaway hook |
| Sending UDP to a client-chosen port | Spoofing/abuse | ports validated 1-65535; destination IP is the TCP peer, unchanged; no source check (deferred SEC-02) |

## Sources

### Primary (HIGH)
- Executed experiments listed at the top (Python 3.12.14, macOS, ffmpeg 9.0.2).
- `server/capture-streamd.py`, `server/tests/*.py`, `.github/workflows/ci.yml`, `tools/smoke.sh`, `.planning/codebase/CONCERNS.md`, `.planning/research/ARCHITECTURE.md`, `.planning/research/PITFALLS.md`, `02-CONTEXT.md` (all read this session).

### Secondary (MEDIUM)
- `docs.python.org/3/library/asyncio-eventloop.html` (fetched this session): `Server.wait_closed`, `close_clients` (3.13), `shutdown_default_executor`, `add_signal_handler`.
- `docs.python.org/3/library/asyncio-runner.html` (fetched): `asyncio.run` executor timeout.
- `raw.githubusercontent.com/python/cpython/3.11/Lib/unittest/async_case.py` (fetched).

### Tertiary (LOW)
- Python 3.11 / 3.13 behaviour differences not covered by a fetched source: Assumptions A3, A6, A11.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH (stdlib only).
- Architecture patterns: HIGH on 3.12 (ran), MEDIUM on 3.11/3.13 (CI will confirm).
- Pitfalls: HIGH (each reproduced or measured).

**Research date:** 2026-11-29
**Valid until:** 2026-12-29 (stable stdlib; re-check if the CI Python matrix changes)
