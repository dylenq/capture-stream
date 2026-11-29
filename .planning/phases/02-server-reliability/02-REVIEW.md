---
phase: 02-server-reliability
reviewed: 2026-11-29T00:00:00Z
depth: deep
files_reviewed: 9
files_reviewed_list:
  - server/capture-streamd.py
  - server/config.example.toml
  - server/tests/control_harness.py
  - server/tests/test_control.py
  - server/tests/test_supervisor.py
  - server/tests/test_supervised_child.py
  - server/tests/test_streamer_child.py
  - server/tests/test_streamer_loops.py
  - server/tests/test_demo_integration.py
findings:
  critical: 3
  warning: 8
  info: 4
  total: 15
status: issues_found
---

# Phase 02: Code Review Report

**Reviewed:** 2026-11-29
**Depth:** deep
**Files Reviewed:** 9 (all of server/tests was skimmed; the listed test files were read in full or in the relevant parts)
**Status:** issues_found

## Summary

The one-lock transition design, shielded tasks, generation check and `start_streamer` hand-off hold up under review. I found no lock-order deadlock and no path where a cancelled handler loses a transition. The test suite passes (112 tests, 12 s, `-X dev -W error`, Python 3.12.14). Python 3.11 was not available locally. The tests do not cover three failure classes that matter for this code: a client that stops reading, an exception inside the supervisor, and a child that cannot be killed. All three can leave ffmpeg running with no owner, leave a session with nothing supervising it, or freeze every transition.

Evidence labels: **[reproduced]** means I ran a script against the real `Server` with the test harness's fake streamer (scripts in `/private/tmp/claude-501/-Users-dylenquyn-Documents-capture-stream/b0153d37-5db9-4dbe-8441-1172c32d408b/scratchpad/review2/exp.py`). **[reasoned]** means traced from the code only.

## Critical Issues

### CR-01: A client that stops reading wedges its handler for good, and ffmpeg keeps streaming to it

**File:** `server/capture-streamd.py:683-685` (`send`), called without a timeout from `609-610`, `614`, `618`, `620`, `633`
**Evidence:** reproduced.
**Issue:** `send()` awaits `writer.drain()` with no timeout. `serve_client` only applies `PING_TIMEOUT` to `readline()`. Once the kernel send buffer and the transport's 64 KB high-water mark fill, `drain()` never returns, so the handler can no longer reach `finally: stop_session(owner=writer)`.
**Failure scenario:** A LAN client sends `hello`, then writes pings as fast as it can without reading. Each ping produces a pong of about 80 bytes. I sent 49,953 pings against a 1 KB receive buffer and then stopped reading. With `PING_TIMEOUT=0.5`, two seconds later `server.session` was still set and one fake ffmpeg was still live. The session ended only when the client closed its socket. If it keeps the socket open, ffmpeg and the UDP sender run forever for a client that sends nothing, and the handler and its buffer are leaked. Every extra connection like this leaks another handler. At shutdown, `writer.close()` cannot complete while data is queued, so `tcp.wait_closed()` waits out its 5 s timeout. The handler is then only cancelled when `asyncio.run` tears down.
**Fix:** Bound every handler write, and treat a timeout as a dead client:
```python
async def send(writer, obj, timeout=PING_TIMEOUT):
    writer.write(json.dumps(obj).encode() + b"\n")
    await asyncio.wait_for(writer.drain(), timeout)   # TimeoutError -> serve_client returns
```
Catch `TimeoutError` in `handle` next to `ConnectionError`. For clients that vanish without closing, also set `SO_KEEPALIVE` on accepted sockets, or call `writer.transport.abort()` on a send timeout so the buffered data is discarded.

### CR-02: Any exception in `_supervise` leaves a session with no ffmpeg and no supervisor

**File:** `server/capture-streamd.py:528-557` (also `544` and `550`)
**Evidence:** reproduced.
**Issue:** The supervisor is a bare `while True` task. An exception from anything outside the narrow `try` around `start_streamer` ends the task. The lock is released by `async with`, but `self.session` stays set with a dead streamer and nothing watching it. `check_frames` does not report it (D-19: it only reports a live, silent ffmpeg), so the client is never told.
**Failure scenario:** `streamer_factory(...)` at line 550 runs `socket.socket()` and `setsockopt`. I patched it to raise `OSError(24)` (EMFILE) after a crash. The supervisor finished with that exception, and `server.session` stayed set. The client got the `capture restarted` banner and then nothing; the stream stayed dead until the client reconnected. The same happens on the first transition: `streamer_factory` at line 506 is outside the `try`, so a constructor failure there skips `post_stop` after `pre_start` ran and kills the client's handler. Python 3.11 adds a second trigger, described in WR-03. The `send_quietly` call at line 544 catches only `OSError`, `TimeoutError` and `RuntimeError`.
**Fix:** Make the supervisor total. Wrap the loop body so any `Exception` ends in the give-up path, and put the factory call inside the same `try` as `start_streamer`:
```python
async def _supervise(self, session):
    try:
        await self._supervise_loop(session)
    except asyncio.CancelledError:
        raise
    except Exception:
        log.exception("supervisor crashed for %s", session.ip)
        async with self.lock:
            if self._current(session):
                await self._give_up(session, "internal error; see the server log")
```
In `_start_transition`, move `streamer = self.streamer_factory(...)` into the existing `try`. Also widen `send_quietly` to `except Exception`.

### CR-03: `_terminate` waits for a process that may never die, while the transition lock is held

**File:** `server/capture-streamd.py:262-269`, reached from `476` and `538`
**Evidence:** reasoned.
**Issue:** After SIGKILL, `p.wait()` has no timeout. A process stuck in an uninterruptible kernel call (D state) cannot be killed until the call returns. A v4l2 capture whose USB device is yanked or wedged is a realistic case. `Streamer.stop` runs in `to_thread` while `_stop_locked` or the supervisor holds `self.lock`, so one stuck ffmpeg blocks every later `hello`, `bye`, disconnect cleanup and `shutdown`. Pings keep being answered, so clients look healthy. Shutdown waits on the lock forever, so SIGTERM never completes and systemd falls back to SIGKILL after its timeout. `run_hook` has the same unbounded `await proc.wait()` after the group kill at line 460.
**Fix:** Bound the final wait and carry on:
```python
try:
    p.wait(timeout=5)
except subprocess.TimeoutExpired:
    log.error("ffmpeg pid %d did not die after SIGKILL; abandoning it", p.pid)
```
The same applies to the hook wait: `await asyncio.wait_for(proc.wait(), 5)` inside a `contextlib.suppress(asyncio.TimeoutError)`. The lock must never wait on the kernel.

## Warnings

### WR-01: Unvalidated config types crash the handler at the first `hello`, and `post_stop` is skipped

**File:** `server/capture-streamd.py:83-101`, `447`, `452`
**Evidence:** reproduced.
**Issue:** `validate_config` checks only `control_port`, `modes` and `default_mode`. `pre_start`, `post_stop`, `listen`, `source`, `video_device` and `audio_source` are not type-checked. With `pre_start = 123` the server starts normally, and the first `hello` raises `ValueError("cmd must be a string")` from `create_subprocess_shell`. The exception escapes `_start_transition`, then `handle` (which catches only connection errors), and the client sees the connection close with no message. The old session was already stopped and no `post_stop` runs. The docstring says validation covers everything that would break the server later. Config modes with odd width or height (for example 1281) are accepted as well, although `custom_mode` rounds them down for MJPEG.
**Fix:** In `validate_config`, require `str` for the hook, `listen`, `video_device` and `audio_source` keys and `source in ("card", "demo")`. Round or reject odd mode sizes. As a backstop, have `_start_transition` catch `Exception` around the hook and return an error string.

### WR-02: Bad TOML encoding bypasses the clean exit-2 path, and the systemd unit will restart-loop on config errors

**File:** `server/capture-streamd.py:695-700`, `server/capture-streamd.service:7-8`
**Evidence:** reasoned (the unit file is unchanged).
**Issue:** A config file with invalid UTF-8 makes `tomllib.load` raise `UnicodeDecodeError`. That is a `ValueError`, not a `TOMLDecodeError` or `OSError`, so the operator gets a traceback and exit status 1. Separately, `ConfigError` exits with status 2 under `Restart=on-failure, RestartSec=2`. A bad config now restarts every two seconds until systemd's start limit trips (5 starts in 10 s is borderline at this interval), and the user sees only repeated one-line stderr messages.
**Fix:** Catch `(tomllib.TOMLDecodeError, UnicodeDecodeError)`. Add `RestartPreventExitStatus=2` to the unit, or note in `install.sh` that config errors should be fixed before restarting.

### WR-03: Concurrent `drain()` calls fail on Python 3.11, where this server writes from several tasks

**File:** `server/capture-streamd.py:421`, `544`, `563`, `609-610`
**Evidence:** reasoned. The asyncio source I checked is 3.12, which keeps a list of drain waiters. I did not run 3.11. In 3.11's `FlowControlMixin._drain_helper`, as I remember it, a second drain on a paused transport trips `assert waiter is None or waiter.cancelled()`. CI runs 3.11.
**Issue:** The handler's pong or `check_frames` send and the supervisor's or `_start_transition`'s `send_quietly` (to the same writer) can both be inside `drain()` once the client is slow. On 3.11 the second caller gets `AssertionError`. That error is not caught by `send_quietly`, so it kills the supervisor (see CR-02), or it escapes the handler.
**Fix:** Serialize writes per client, for example a per-writer `asyncio.Lock` inside a small `Client` wrapper that owns the write and the drain. Alternatively, have background notices only `write()` (bounded by CR-01's timeout) and let the handler drain. Run the control tests on 3.11 with a stalled reader to confirm.

### WR-04: `_give_up` and the supervisor stop the same streamer twice, and `restarts` is never pruned

**File:** `server/capture-streamd.py:538-540`, `562`, `541`
**Evidence:** reproduced (the log shows duplicate "stopped after" lines in the tests); the unbounded growth is reasoned.
**Issue:** On give-up, the supervisor stops the streamer at 538, then `_give_up` calls `_stop_locked`, which calls `streamer.stop()` again. This is harmless (`_release` is idempotent) but logs `stopped after N frames` twice and adds a second join round. `session.restarts` only grows. A flaky card that restarts once every 61 seconds adds an entry per restart for the life of the session. It is small, but it is state that exists only to be read through a window.
**Fix:** Skip the second stop in the give-up path, or make `stop` log once. Keep only entries inside `RESTART_WINDOW`: `session.restarts = [t for t in session.restarts if now - t < RESTART_WINDOW]`.

### WR-05: Non-`ConnectionError` socket errors escape `handle` as tracebacks

**File:** `server/capture-streamd.py:579`, `574`
**Evidence:** reasoned.
**Issue:** `handle` catches `ConnectionError` and `IncompleteReadError` only. A flaky Wi-Fi client that hits `ETIMEDOUT` or `EHOSTUNREACH` gets that `OSError` delivered through `drain()` (asyncio passes the original exception into the waiter). It escapes as `Unhandled exception in client_connected_cb` with a full traceback in the journal. Cleanup still runs because of `finally`. Also, `writer.get_extra_info("peername")[0]` at line 574 raises `TypeError` before the `try` if the socket was already reset when accepted (`peername` is `None`), and in that case the writer is neither tracked nor closed.
**Fix:** Catch `OSError` in `handle` instead of `ConnectionError`. Move the `peername` lookup inside the `try`, and close the writer when it is `None`.

### WR-06: A `ping` flood cannot be rate-limited and a `hello` flood churns ffmpeg without bound

**File:** `server/capture-streamd.py:608-621`
**Evidence:** reasoned.
**Issue:** Each valid `hello` is a full stop, hooks and ffmpeg start cycle, and the handler reads up to about 128 KB of queued lines (about 2,500 `hello` messages) from one connection. While they run, every other client's `hello`, `bye` and cleanup queues behind the FIFO lock. A takeover by any LAN client was already possible, so this is not new access, but the new lock makes the churn a denial of service for everyone, including post-stop cleanup of the real owner. Also, `check_frames` sends an error on every ping while a frozen card persists, as before.
**Fix:** Ignore a `hello` from the owner that repeats the current mode and ports. Add a minimum interval between `hello` messages per connection. Cap the number of control connections.

### WR-07: `_terminate` can signal a recycled process group

**File:** `server/capture-streamd.py:257-261`
**Evidence:** reasoned (a window of microseconds, but a wrong-target `killpg`).
**Issue:** The supervisor's `wait_exit` thread blocks in `p.wait()` holding `Popen._waitpid_lock`. While it does, `p.poll()` in `_terminate` returns `None` without checking, so `_terminate` proceeds to `killpg(p.pid)`. If ffmpeg exits and the waiter reaps it between those two steps, the pid has been released and the signal can reach an unrelated process group if the pid is reused. The window is small, but the effect is a signal to the wrong process.
**Fix:** Have `_terminate` check a flag that the waiter sets (or `p.returncode`) before signalling. Alternatively, make the supervisor the only reaper and have `stop()` signal then wait on an `Event` it sets.

### WR-08: Shutdown is slow and cannot be hurried while a start is in flight

**File:** `server/capture-streamd.py:565-571`, `707-711`
**Evidence:** reasoned.
**Issue:** `shutdown` takes the lock before it sets `closing`, so a SIGTERM during a `hello` waits for `pre_start` (up to 15 s) and the ffmpeg start. That start then completes and is immediately stopped, followed by `post_stop` (up to another 15 s) plus the 3 s SIGTERM grace. The total can exceed 35 s. A second SIGTERM or SIGINT only calls `stop.set()` again and does nothing. The operator has no way to ask for an immediate exit short of SIGKILL.
**Fix:** Set `self.closing = True` before taking the lock (a plain attribute write is safe on the loop). `_start_transition` already checks it, but add a second check after `pre_start`. Treat a second signal as "exit now".

## Info

### IN-01: A failing `sendto` makes `check_frames` report a misleading "no frames from the capture card"

**File:** `server/capture-streamd.py:303-307`, `631-634`
**Issue:** `_send_frame` returns before `last_frame_time` is updated when a send fails, so a persistent network error (for example `ENETUNREACH`) makes the client show "check the source or replug the card". The card is fine.
**Fix:** Update `last_frame_time` when a frame was read, regardless of the send result, or send a separate message for send failures.

### IN-02: `validate_config` docstring promises "never raises anything else"

**File:** `server/capture-streamd.py:84`
**Issue:** That holds only for the keys it checks (see WR-01). The docstring is stronger than the code.
**Fix:** Soften the docstring or complete the validation.

### IN-03: Test fragility

**File:** `server/tests/test_supervised_child.py:56-57`, `server/tests/test_demo_integration.py:39-46`, `178-185`, `server/tests/test_control.py:29`
**Issue:** `os.waitpid(-1, WNOHANG)` asserts on every child of the test process, so any other test's leaked or concurrent child makes it fail. `free_ports()` closes the sockets before the server binds, so another process can take a port in between. The restart integration test depends on wall-clock behaviour: a `sleep(1.5)` before the kill and a frame count of at least 200 out of about 540 possible. The control tests rely on `sleep(0.05)` for negative assertions. All are small flake risks on a loaded CI runner. None of the tests exercise a stalled reader, a crashing supervisor, or an unkillable child (CR-01 to CR-03), so the three worst failure modes in the phase are untested.
**Fix:** Assert on the specific pid. Hand the listening socket to the server, or retry on bind failure. Poll for a frame-count increase instead of a fixed floor. Add the three missing tests.

### IN-04: Smaller points on maintainability

**File:** `server/capture-streamd.py:179`, `322`, `416`
**Issue:** `started_at` is set in `__init__`, not at `start`, so a slow start counts toward `NO_FRAMES_TIMEOUT`. `buffer_peak` is written and never read. The single file is now about 730 lines with session logic, supervision, wire parsing and config interleaved, which makes the lock rules harder to hold in your head. Consider moving the `Session` and supervisor logic into one clearly bounded section with a short comment stating the lock invariants (who may await what while holding `self.lock`).
**Fix:** Set `started_at` in `start()`, remove `buffer_peak` or log it, and add the invariant comment.

---

_Reviewed: 2026-11-29_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: deep_
