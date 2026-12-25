# Domain Pitfalls

**Domain:** Low-latency LAN video/audio streamer (MJPEG + PCM over UDP; Python stdlib asyncio server driving ffmpeg on Linux; Swift/VideoToolbox/MetalFX/Network.framework client)
**Milestone:** Reliability, Wi-Fi pacing, tests, CI on an existing v0.3.0 app
**Researched:** 2026-11-29
**Evidence base:** `.planning/PROJECT.md`, `.planning/codebase/CONCERNS.md` (line references are from that audit), and established behaviour of CPython, Linux, libdispatch and Network.framework. No web lookups were run. Items marked (verify) rest on platform behaviour that should be checked with a small spike before the plan relies on it.

**Work areas used for phase mapping** (the roadmap may split or merge these):

| Tag | Work area |
|-----|-----------|
| A | Server session lock, cleanup, input validation |
| B | ffmpeg supervision and restart |
| C | Client serial-queue confinement of the video pipeline |
| D | Client watchdog and auto-reconnect |
| E | UDP send pacing |
| F | Fewer per-frame copies |
| G | Unit tests |
| H | GitHub Actions CI |

---

## Critical Pitfalls

Mistakes that cause rewrites, deadlocks, or a stream that silently builds delay.

### Pitfall 1: Pacing with per-step `time.sleep` adds delay and jitter, and cannot go below about 1 ms
**What goes wrong:** The obvious fix (`sendto` a slice, `time.sleep(0.001)`, repeat) takes much longer than planned. On Linux a sleep overshoots by the timer slack (about 50 us) at best. When another Python thread is running pure-Python code, the waking thread must also win the GIL, and the default switch interval is 5 ms. A planned 1 ms sleep regularly becomes 2-6 ms. The audio thread, `buf.find` scans and the asyncio loop all compete for the same GIL. Overshoot is added once per sleep, so with 10-20 sleeps per frame the sender runs tens of milliseconds late.
**Why it happens:** Relative sleeps accumulate error. Blocking I/O (`os.read`, `sendto`) releases the GIL but a sleep wake-up still has to re-acquire it.
**Consequences:** The pacing meant to remove Wi-Fi loss adds the 12 ms-class delay the product exists to avoid. Frame send time can exceed the 16.7 ms frame interval at 60 fps, so the sender falls behind (Pitfall 2).
**Prevention:**
- Schedule against absolute monotonic deadlines. Compute `t_k = frame_start + k * gap` and sleep `max(0, t_k - time.monotonic())`. Overshoot then self-corrects instead of accumulating. If a deadline is already past, send immediately with no sleep.
- Send in groups, not single datagrams. Use roughly 8-16 datagrams (about 11-22 KB) per group, with groups 0.5-1 ms apart. Wi-Fi aggregates frames in A-MPDUs, so sub-millisecond spacing buys nothing, while smoothing at the multi-millisecond scale does help queues and receive buffers.
- Cap the whole spread at about 40-50% of the frame interval (about 7-8 ms at 60 fps, 15 ms at 30 fps) so the send always finishes before the next frame is ready. Derive the group gap from frame size, not a constant: `gap = min(budget, size / target_rate) / groups`.
- Keep the pacing schedule a pure function (frame size, interval, config -> list of (offset, slice range)). That makes it testable without sleeping (Pitfall 20).
- Do not busy-wait to get precision. It burns a core and holds the GIL, starving the audio thread.
- Consider `sys.setswitchinterval(0.001)` only if measurement shows GIL wake-up latency dominates. Measure first.
**Detection:** Log send duration per frame (first to last datagram) and the lateness of each group deadline. Warning signs are p95 send time above 50% of the frame interval, rising `late_groups`, or probe.py reporting more incomplete frames after pacing than before.
**Address in:** E (design the schedule and drop policy together), G (pure schedule function tested).

### Pitfall 2: Pacing makes the sender fall behind a 60 fps source, and the backlog becomes latency
**What goes wrong:** If a frame takes longer to send than the frame interval, the next frames wait in the ffmpeg stdout pipe (64 KB kernel buffer) and in ffmpeg and v4l2 buffers. The reader blocks, ffmpeg blocks, and delay grows while the client shows a perfectly smooth picture that is a second old. The client's "show on arrival" rule cannot repair delay that is already queued on the server.
**Why it happens:** Pacing converts a bursty sender into a rate-limited one with no back-pressure policy. At 145 Mbps a 1080p60 frame is about 300 KB, around 220 datagrams, so spreading it over 8 ms is still a very high instantaneous rate. At the high end of the stream, pacing cannot create bandwidth that Wi-Fi does not have.
**Consequences:** Latency creeps up under load, the exact failure the Core Value forbids. Dropping frames mid-send wastes the bandwidth already used.
**Prevention:**
- Decide at frame start, not mid-frame. Before sending a frame, if `now > frame_deadline` (it is already older than about one interval, or the previous send is still running), drop it whole and count it in `frames_dropped_server`. Never queue.
- Keep the reader draining the pipe at full speed on its own thread and publish into a single-slot "latest frame wins" handoff (lock plus one reference). The sender always takes the newest frame, so a slow send skips intermediates instead of building a backlog. Allocate a fresh `bytes` per frame in this handoff; reusing one buffer across threads tears frames.
- If a frame is already late when its send starts, send it unpaced (the old behaviour) rather than late and slow. Newest-wins plus unpaced-when-late bounds the worst case at today's behaviour.
- Add a stat the client can show, or at least a server log line, for frames dropped by the sender, so the 'stats overlay shows lost frames' requirement can distinguish network loss from sender drops.
- Do not add an adaptive rate loop in this milestone. It needs feedback the v1 wire format does not carry.
**Detection:** `time.monotonic()` minus the frame's capture/parse time at the moment the last datagram leaves. If that grows, there is a backlog. In a `--demo` run with an artificially slow sender, delay must plateau, not grow.
**Address in:** E, with the reader/sender handoff designed together with F so the buffer ownership is decided once.

### Pitfall 3: `asyncio.Lock` held across `to_thread` and hook subprocesses
**What goes wrong:** The fix for the orphaned-ffmpeg race (one lock across stop, hook, start, assign) means the lock is held for up to 15 s for `pre_start`, another 15 s for `post_stop`, plus `streamer.start` in a worker thread. Consequences:
- Every other `hello`, and every cleanup in a `finally`, queues behind it. A client that gives up and disconnects still waits its turn, and ping handling for other connections can stall if they `await` the lock.
- Cancelling the task that holds the lock (client disconnect, shutdown) releases the lock immediately, but the `to_thread` worker keeps running. `await asyncio.to_thread(...)` cancellation does not stop the thread. `streamer.start` completes, spawns ffmpeg, and nobody owns the result: an orphan, the exact bug being fixed.
**Why it happens:** `asyncio.to_thread` cancellation only cancels the awaiting future, not the thread. A lock makes the window long and visible.
**Consequences:** Orphaned ffmpeg holding `/dev/video0`; later sessions fail with "device busy".
**Prevention:**
- Make the start sequence two-phase and idempotently cleaned: create the `Streamer`, record it in a `pending` slot under the lock, run the slow work, then re-take (or keep) the lock and check a generation counter. If the generation changed or the task was cancelled, stop that streamer in a `finally` before returning.
- Protect the cleanup of an in-flight start with `asyncio.shield` around a dedicated `_abandon(streamer)` coroutine, so a second cancellation cannot interrupt the stop.
- Prefer a single session-manager task (an actor) that consumes a queue of commands (start, stop, takeover, supervisor-event) one at a time. Handlers `await` a future for their result. Then there is no lock to hold across awaits, cancellation of a handler only abandons the wait, and ordering is explicit. For a single-card server this is simpler to reason about than a lock plus re-checks.
- Keep hook timeouts and the client hello timeout in a deliberate order (see Pitfall 17).
**Detection:** A test with a fake slow `pre_start` hook and a fake `Streamer.start` that sleeps, then cancel the handler mid-start and assert no live fake ffmpeg and no leaked fds remain.
**Address in:** A (core), B (supervisor uses the same serialisation).

### Pitfall 4: Deadlock because a handler's `finally` calls a locked stop, or `start_session` calls `stop_session` while holding the lock
**What goes wrong:** `asyncio.Lock` is not reentrant. Once `start_session` holds the lock for the full sequence, its call into `stop_session` (which also takes the lock, per CONCERNS lines 235-249 and 299) hangs forever. Similarly a handler `finally` calling `stop_session(owner=writer)` while another coroutine holds the lock for a 15 s hook just waits, which is acceptable, but if the lock holder awaits something that depends on that handler finishing (for example `writer.wait_closed()` on the evicted connection), it is a cycle.
**Why it happens:** Splitting "public locked API" from "internal unlocked step" is skipped when adding the lock.
**Consequences:** Whole server wedges; next `hello` hangs until `systemctl restart`. No traceback.
**Prevention:**
- Two layers: `_stop_locked()` / `_start_locked()` assume the lock; public `stop_session` / `start_session` take it exactly once. Name them so misuse is obvious. Never call a public method from a locked one.
- Never `await` anything that waits on another connection's progress while holding the lock. Notifying the evicted client is a best-effort `write` plus `drain` with a short `asyncio.wait_for`, not `wait_closed`.
- Handler `finally` should schedule cleanup (`create_task` tracked in a set, or send the command to the session actor) rather than awaiting a long locked operation, and must handle `CancelledError` without swallowing it.
- Add `asyncio.timeout(...)` around the locked section as a watchdog that logs the lock holder's stack on expiry.
**Detection:** A unit test that runs hello, hello, disconnect, hello with a 100 ms fake hook under `asyncio.wait_for(..., 5)` and fails on timeout. A hung test is the symptom.
**Address in:** A, G.

### Pitfall 5: Races between a supervisor restart and a takeover
**What goes wrong:** The supervisor notices ffmpeg died and starts a replacement at the same moment a new client's `hello` evicts the session. Variants: the supervisor restarts ffmpeg for a session that was just replaced, so a second ffmpeg opens the card and streams to the old client's IP; or the takeover's stop kills the old ffmpeg while the supervisor, seeing the exit, immediately respawns it (resurrection), which then collides with the new session's ffmpeg on the capture device.
**Why it happens:** The supervisor holds a stale reference to "the session" and decides based on state it read before the takeover.
**Consequences:** Two ffmpegs, "device busy", streams to two IPs, a restart storm.
**Prevention:**
- Every session gets a monotonically increasing `epoch`. The supervisor passes its epoch with every action and the session manager rejects mismatches under the same serialisation as takeover (Pitfall 3).
- Stop is ordered: mark the session `stopping` first (the supervisor sees that and does not restart), cancel the supervisor task, await it, then kill the process group. Never cancel the supervisor from inside itself.
- Distinguish expected exit (we sent the signal) from crash by an explicit flag set before the kill, not by exit code.
- Restart is bounded: exponential backoff (for example 0.5, 1, 2, 4 s, cap 5 s), a limit of N restarts per minute, then give up with a clear `error` to the client and `post_stop`. An unplugged card makes ffmpeg exit instantly, so without a limit this is a hot loop that spams the log and the client.
- After a kill, `wait()` for the process before spawning the next one; the v4l2 device is only free once the old process is fully gone.
**Detection:** A fake ffmpeg (Pitfall 18) that crashes on demand. Tests: crash then takeover in the same tick; takeover during backoff sleep; crash loop must stop after the cap.
**Address in:** B (core), A for the shared serialisation.

### Pitfall 6: Closing a pipe read end while a thread is blocked in `os.read`; fd number reuse
**What goes wrong:** Closing a file descriptor from one thread does not wake another thread blocked in `read` on it (on Linux the blocked `read` stays blocked). The worse case: the fd number is reused by the next `open`/`pipe`/`socket`, and the old reader thread then reads from, or later closes, the wrong descriptor. With ffmpeg restarts creating a new audio pipe each time, this happens in practice: a stale audio thread eats the new pipe's data or closes the new socket.
**Why it happens:** Teardown closes resources first and joins threads later, or never.
**Consequences:** Hung `stop()`, corrupt audio, "Bad file descriptor" in an unrelated place, intermittent and hard to reproduce.
**Prevention:**
- Ownership rule: the thread that reads a descriptor closes it, in its own `finally`, after it exits its loop. `stop()` signals (kill ffmpeg so the write end closes and the read gets EOF; set a stop `threading.Event`), then `join(timeout)`. Closing from `stop()` is only a fallback after the join succeeded.
- Make sure the parent has closed its copy of the write end (the code closes `audio_w` after Popen; on the failure path it does not, per CONCERNS line 53). Otherwise there is no EOF even after ffmpeg exits.
- If a blocking read must be interruptible without killing the writer, use `select`/`poll` with a short timeout plus a stop event, or a self-pipe wakeup fd. Do not rely on close.
- Use `try/finally` around fd creation (`os.pipe`) so the failure path closes both ends.
**Detection:** After stop, `ls /proc/self/fd | wc -l` returns to baseline across 50 start/stop cycles in a test (use `os.listdir('/proc/self/fd')`, skip on macOS or use `/dev/fd`). Threads still alive after `stop()` is a failure.
**Address in:** A (session cleanup), B (restart creates new pipes), G (fd-count test).

### Pitfall 7: Closing the UDP socket while another thread is in `sendto`
**What goes wrong:** `stop()` closes the sender socket while the video thread is mid-loop. Best case `OSError: EBADF` per packet (a log line per datagram at 60+ fps, as CONCERNS notes for port 0). Worst case the fd number is reused, and `sendto` fires video datagrams out of an unrelated socket, or a file.
**Why it happens:** Same ownership error as Pitfall 6, but sockets feel safer because UDP `sendto` rarely blocks.
**Prevention:** One owner per socket. Sender threads check a stop event between groups, exit, and close in `finally`. `stop()` sets the event and joins before touching the socket. A socket created in `__init__` but never started (the failure path in CONCERNS) needs an explicit `close()` in the failure handler. Catch `OSError` once per second with a counter rather than logging per datagram, and stop the sender after N consecutive failures instead of looping.
**Detection:** Test stop under load with a fast fake source; assert no exceptions in thread excepthook (set `threading.excepthook` in tests to record).
**Address in:** A, E (the paced sender is the thread that owns the socket).

### Pitfall 8: Process-group kill mistakes and zombies
**What goes wrong:**
- `killpg` after the leader was reaped can hit a recycled pgid. Always signal while still holding an un-waited `Popen`, and ignore `ProcessLookupError`.
- Sending only SIGKILL leaves ffmpeg unable to release the v4l2 device cleanly. Send SIGTERM, wait about 1-2 s, then SIGKILL, then `wait()`.
- Forgetting `start_new_session=True` means `killpg` targets the daemon's own group.
- `proc.kill()` on a `create_subprocess_shell` hook kills only the shell; its children survive (CONCERNS line 102). Without `await proc.wait()` the shell is a zombie until the loop's child watcher happens to reap it.
- A `Popen` that is dropped without `wait()`/`poll()` is a zombie until a later Popen creation.
- Blocking `proc.wait()` or `Thread.join()` directly in the event loop freezes every connection and makes healthy clients' pings time out.
- If ffmpeg's stderr is a pipe nobody reads, ffmpeg blocks when it fills (about 64 KB) and looks like a stalled capture. Send stderr to a file or `DEVNULL`, or drain it in a thread. (verify against current `Streamer.start`.)
**Prevention:** A single `terminate_group(proc)` helper: `killpg(SIGTERM)`, bounded `wait`, `killpg(SIGKILL)`, final `wait`, all in a thread via `to_thread` when called from async code, with the helper idempotent. Hooks: spawn with `start_new_session=True`, on timeout `killpg` then `await proc.wait()`. Keep the helper in one place and reuse it for ffmpeg and hooks.
**Detection:** After the test suite, `pgrep -f fake_ffmpeg` is empty and `ps -o stat` shows no `Z` children. Add that as a CI assertion on the Linux job.
**Address in:** A (hooks, cleanup), B (restart kill path).

### Pitfall 9: Client `reset` hopped onto the video queue while old-session packets are still queued or arriving
**What goes wrong:** Confining pipeline state to one serial queue is correct, but `reset` queued with `queue.async` runs after packets already enqueued from the old session, and packets from the old session keep arriving after it, until the server has actually switched. So after `ok` the new session can see old-session frames, or a frame ID from the previous stream makes `lastShown` stale (Pitfall 13). The receivers are live before `ok` arrives (CONCERNS line 69), so this window always exists.
**Why it happens:** FIFO ordering is not session ordering. Also, calling `queue.sync` from the main actor risks a deadlock if any work on that queue ever does `DispatchQueue.main.sync`, and VideoToolbox and Metal completion handlers calling back into pipeline state from other threads reintroduce the race.
**Prevention:**
- Add a session `generation` (an `Int` owned by the queue). `reset` increments it. Every async continuation (VT output closure, Upscaler completion handler, any `queue.async` closure) captures the generation at submission and discards its result if it no longer matches.
- Use `queue.async` for reset, never `sync`. For the main actor, use an `async` wrapper (`withCheckedContinuation`) if the caller needs completion.
- All callbacks hop back onto the queue before touching state; nothing mutates state on VT's or Metal's thread. Verify with Thread Sanitizer (`swift test --sanitize=thread` in CI) once tests exist.
- Do not rely on packet-level filtering for old-session data. The header has no session field and the wire format stays v1.
- Only start counting loss and showing frames after the first frame of the new generation completes.
**Detection:** TSan clean runs; a unit test that feeds old-generation packets after reset and asserts they are ignored.
**Address in:** C (core), G (test via a library target).

### Pitfall 10: `DispatchSource` cancel ordering and closing the fd too early
**What goes wrong:** `cancel()` is asynchronous. If the code closes the socket right after `cancel()`, the event handler may still be running or the kqueue may still hold the fd. Consequences: crashes ("BUG IN CLIENT OF LIBDISPATCH"-class failures), reading from a recycled fd, or the old and new receivers fighting. Releasing a source that was created but never resumed also crashes. On reconnect, the next `bind` to port 47101/47102 can fail with `EADDRINUSE` (reported by `StreamClient.swift:52-53`) because the old socket is still open until its cancel handler runs.
**Prevention:**
- Close the fd only in the source's cancel handler, nothing else.
- Resume a source before cancelling it if it was never resumed.
- Make `stop()` awaitable: it signals a semaphore or continuation from the cancel handler, and the caller waits for it before re-binding.
- Better: keep the UDP receivers bound across reconnects. Reconnect only the TCP control channel and call pipeline `reset`. That removes the rebind problem and the cancel race from the hot reconnect path, and also avoids losing the first packets of the new session.
- If rebinding is unavoidable, set `SO_REUSEADDR` knowingly: with two UDP sockets bound to the same port, the stack picks one for delivery and the old one can swallow packets.
**Detection:** Run connect/disconnect 100 times in a loop in a test or script; any `EADDRINUSE`, EBADF or crash is a failure.
**Address in:** D (reconnect), C.

### Pitfall 11: `Timer` on the main run loop stalls during menu tracking and live resize, and the pong watchdog misfires
**What goes wrong:** `Timer.scheduledTimer` registers in the default run loop mode (CONCERNS line 119). While AppKit is in event-tracking mode (a menu is open, the window is being resized, a scroll is tracking), default-mode timers do not fire. Two bad outcomes: (1) pings stop going out, so the server drops the session after `PING_TIMEOUT = 3.0` s ("stopped pinging"); (2) a watchdog implemented as "now minus last pong > 3 s" evaluated on the first tick after tracking ends sees a large gap and declares the server dead, even though the network is fine, triggering a needless reconnect. System sleep and App Nap have the same shape.
**Why it happens:** Watchdog logic and the clock that feeds it both depend on a timer that the UI can pause.
**Prevention:**
- Drive pings and the watchdog from a `DispatchSourceTimer` on a private serial queue, not the main run loop. It keeps firing during tracking and resize.
- Record `lastPongAt` and `lastFrameAt` on the network/video queue where the packets arrive, using a monotonic clock, so the evidence of life is recorded even while the main thread is blocked.
- Also treat video frames as liveness. Declare the server dead only if both pong and video are silent for the threshold (3-5 s). Treat `.waiting` as a grace period, not an immediate failure.
- Ignore silence caused by the watchdog's own lateness. If a tick fires more than two intervals late, reset the baseline instead of counting the gap. Decide explicitly how system sleep is handled: `DispatchTime`/`ContinuousClock` differ in whether they count sleep, so after wake prefer to reconnect once, deliberately.
- Keep the 3 s server-side timeout in mind: ping interval must be well below it (for example 1 s) and the client threshold must be a bit larger than the server's, so the server never kills a healthy session first.
**Detection:** Manual check while holding a menu open or live-resizing for 10 s: no reconnect, no server "stopped pinging" log line. Add an injectable clock so the logic can be unit-tested.
**Address in:** D (core), G (clock injection).

### Pitfall 12: Network.framework `stateUpdateHandler` from a cancelled connection acts on the new connection
**What goes wrong:** After `connection.cancel()` the old connection still delivers `.cancelled` (and sometimes `.failed`) to its handler, asynchronously. If that closure calls `fail(...)` or sets state on `self`, it tears down the new connection that was created in the meantime. Receive completion handlers fire with errors after cancel for the same reason. Result: an apparent reconnect loop where each reconnect kills the next one.
**Prevention:** Capture the connection (or an attempt token) in each handler and return immediately if it is no longer the current one: `guard conn === self.connection else { return }`. Alternatively bump an `attempt` counter and compare. Keep the handler installed so `.cancelled` is delivered, and only ignore it. Clear `connection` before cancelling so the identity check works. Treat `.cancelled` on the current connection as expected only if the code initiated it.
**Detection:** Test with a stubbed connection abstraction, or log attempt number with every state callback during a manual connect/disconnect/reconnect run.
**Address in:** D.

### Pitfall 13: Stale frame IDs after a server restart freeze the picture
**What goes wrong:** The client drops frames with `frameID <= lastShown` (`VideoPipeline.swift:91`). If the server restarts ffmpeg or the daemon and the frame counter restarts at 0, every new frame is "old" and the picture freezes while the connection looks healthy. The same applies to audio `sequence` (CONCERNS line 164: the unsigned subtraction treats a reordered or reset sequence as a huge gap) and to the stats' lost-frame count, which would show a spike equal to the old ID.
**Prevention:**
- Server: keep frame and audio counters in the session-level `Streamer` state so they continue across an in-session ffmpeg restart. Do not reset them in the restart path. A new session (new hello) resets, and the client resets on `ok`.
- Client: reset `lastShown` on `ok` and on generation change (Pitfall 9). In addition add a defensive resync rule: if a packet's ID is behind `lastShown` by a large margin (for example more than 1000, or frames stopped arriving for more than 500 ms), accept it as a restart and reset state. Use wrapping-aware signed 32-bit comparison.
- Cap how far an ID may jump ahead of `lastShown` (CONCERNS: spoofed 0xFFFFFFFF freezes the stream).
- Compute loss from gaps only between consecutive frames of the same generation, so a restart does not appear as millions of lost frames.
**Detection:** Test: stream frames 1..100, reset ID to 0, assert frames resume within one frame. Demo-mode manual test: kill ffmpeg mid-session.
**Address in:** B (server counters), C and D (client), G.

### Pitfall 14: Reconnect storms
**What goes wrong:** Automatic reconnect without backoff produces a tight connect/fail loop when the server is down, rebooting, or hooks are running. Each attempt makes the server run `pre_start`/`post_stop` hooks (up to 15 s each; CONCERNS line 102), restarts ffmpeg, and floods logs. If the server is slow to start (hooks, card init), the client's attempts overlap with the previous attempt's work.
**Prevention:**
- Exponential backoff with jitter (for example 1, 2, 4, 8 s, cap 15-30 s). Reset the backoff only after the session has been streaming stably for several seconds (for example 10 s of frames), not merely on `ok`. Otherwise a server that accepts `hello` and then dies flaps every second.
- Single in-flight attempt, guarded by the attempt token (Pitfall 12), plus a cap of attempts after which the client stays in a visible `.failed` state with a manual Retry.
- Make the UI state honest: `reconnecting (attempt n, next try in s)` rather than a frozen last frame.
- Server-side, rate-limit hellos per IP lightly (for example refuse a new hello within 500 ms of the last from the same source) as a cheap guard; a full rate limit belongs to the deferred security work.
**Detection:** Point the client at a closed port or a server that accepts and immediately closes; the log should show spaced attempts, not a loop.
**Address in:** D.

### Pitfall 15: Two clients fighting after a takeover
**What goes wrong:** Client A auto-reconnects after a stall. Client B (another Mac or a second instance) was the viewer. A's hello evicts B. If B also auto-reconnects when it receives `stopped`, B evicts A and the two ping-pong forever, with hooks and ffmpeg restarts every second.
**Prevention:**
- Honour the existing decision: auto-reconnect only after a session reached streaming and never after a server-sent `stopped` (takeover), or after a user-initiated disconnect.
- Close the loophole: the `stopped` message is sent on a TCP connection that the server then closes. If the client sees the reset before it reads `stopped`, it will look like a network failure and reconnect. Server: `write`, `drain` with a short timeout, then close (do not abort). Client: drain pending lines before interpreting `.failed`/EOF.
- Add a safety valve anyway: if the client is evicted twice within a short period, stop reconnecting and tell the user.
- Distinguish error reasons the server sends (`no frames from the capture card`, `ffmpeg failed`) from takeover, so only genuine transient failures trigger reconnect.
**Detection:** Two client instances on the same Mac (note the fixed client ports in CONCERNS mean the second may fail to bind; use a second Mac, or a script client built on `tools/probe.py`) plus the real client; confirm one winner and no churn.
**Address in:** D, A (server write/drain/close order on eviction).

---

## Moderate Pitfalls

### Pitfall 16: Input validation that still lets bad types through
**What goes wrong:** Python's `bool` is an `int`, so `"video_port": true` becomes port 1. `int("1080")` and `int(3.9)` accept strings and truncate floats. `json.loads` accepts `NaN` and `Infinity`. `readline()` on the asyncio `StreamReader` has a 64 KiB default limit, so a long line raises `ValueError`/`LimitOverrunError` out of the handler, and a client that never sends a newline sits on the connection and its buffer. `UnicodeDecodeError` is not a `JSONDecodeError` (CONCERNS lines 56-64). Catching broadly with `except Exception: pass` hides real bugs.
**Prevention:**
- One `parse_hello(raw: bytes) -> Hello | ProtocolError` pure function. Require `isinstance(msg, dict)`; use strict checks (`type(x) is int`, not bool, in range); validate `mode` as `str` and membership; ports 1-65535; custom mode width/height/fps within sane bounds using ints only. Reject non-finite floats with `parse_constant`. Reply with an `error` message and then close, deterministically.
- Set an explicit `limit=` on `start_server` (for example 64 KiB), a hello timeout (`asyncio.wait_for` on the first line), and a cap on message size. Catch `(ValueError, UnicodeDecodeError, LimitOverrunError)` around the read.
- Pass only ints and fixed strings into the ffmpeg argv; never interpolate client strings.
- Log unexpected exceptions with `exc_info` at the handler top level, and never swallow `CancelledError`.
- Table-driven tests with every bad input from the audit.
**Address in:** A, G.

### Pitfall 17: Client hello timeout shorter than the server's start time makes a client evict itself
**What goes wrong:** The server may spend up to 15 s in `pre_start`, plus ffmpeg start, before replying `ok`. If the client's reconnect logic times out the hello after 5 s and sends a new one, the server treats it as a takeover of the client's own previous attempt, restarting everything, and the cycle repeats.
**Prevention:** Client hello timeout greater than the hook timeout plus startup (for example 20-25 s), or make the server send an interim `starting` message the client treats as progress. Document the relation in code comments. The watchdog must not run during connecting; it runs only from `streaming`.
**Address in:** D, A (keep the 15 s hook timeout configurable and documented).

### Pitfall 18: Tests that need a real ffmpeg, the wall clock, or real hooks
**What goes wrong:** Tests for supervision and cleanup that spawn real ffmpeg are slow, flaky, and cannot create precise failure modes (crash after N frames, hang, ignore SIGTERM, emit a truncated JPEG).
**Prevention:** Make the ffmpeg command injectable (a config key or constructor argument) and ship a tiny fake ffmpeg script in `tests/` that writes canned JPEGs and PCM, with environment-controlled behaviour (crash after N, ignore SIGTERM, hang with no output, flood stderr). Use it for the lifecycle, supervisor and cleanup tests. Reserve one smoke test using real ffmpeg `--demo` for CI, and mark it with `skipUnless(shutil.which("ffmpeg"))`. Keep fixtures of real card JPEG output for the splitter (CONCERNS line 160).
**Address in:** G (and B/A to expose the seam).

### Pitfall 19: Flaky timing-based tests
**What goes wrong:** Assertions such as "frame sent within 8 ms" or "reconnect after about 2 s" fail on loaded shared CI runners. `sleep`-then-assert loops pass locally and fail one run in twenty.
**Prevention:**
- Test logic, not wall-clock behaviour: the pacing schedule as a pure function, the backoff sequence as a generator, the watchdog with an injected clock and manual `advance()`.
- For async code, wait on events or conditions with a generous timeout (`asyncio.wait_for(event.wait(), 10)`), never fixed sleeps followed by assertions.
- Time-based integration checks (actual delay) stay out of CI; they belong to the manual `--demo` and owner Wi-Fi checks the project already scopes out of automation.
- Run the test suite repeatedly (a CI step with `-count`-style repetition, or locally 50 times) before trusting it; quarantine, don't retry-mask.
- Swift: `XCTestExpectation` with timeouts of 5-10 s; no real `Timer` in tests.
**Address in:** G, H.

### Pitfall 20: Tests that bind fixed ports
**What goes wrong:** Tests using 47100-47102 collide with a developer's running server or app, with a previous test still closing, with parallel jobs, or with TIME_WAIT. Binding `0.0.0.0` on macOS also triggers a firewall prompt locally.
**Prevention:** Bind to `127.0.0.1` and port 0, then read the assigned port back. That needs the server to accept `listen_port=0` and expose the bound ports, and the client to take ports as parameters instead of constants (`Protocol.swift:7-8`). Do the refactor as part of the first tests. Tear down sockets in `addCleanup`/`tearDown` and close before the next test.
**Address in:** G (design seams), H.

### Pitfall 21: `@testable import` of an executable target
**What goes wrong:** SwiftPM supports testing executable targets (5.5+), but it is fragile here: it needs `-enable-testing`, which is the default in debug and absent in `-c release`, so `swift test -c release` fails to compile. The test bundle links the whole app (AppKit, MetalFX, WebRTC bridge), so tests start slowly and code that touches Metal or VideoToolbox at import or init time can fail on a headless runner. An `@main` or `main.swift` entry point interacts with the renamed entry point mechanism, and mistakes show up as duplicate-symbol or missing-`main` link errors. (verify with a spike on the toolchain used in CI)
**Prevention:** Prefer the structure CONCERNS already recommends: move the pure logic (`Wire`, frame reassembly, session/backoff/watchdog logic, validation) into a library target (for example `CaptureStreamCore`) that the executable depends on, and test that. Keep the executable target a thin shell. The refactor is also what makes the serial-queue confinement testable. Keep `Package.swift` at tools 5.10 with no new dependencies, and use XCTest, matching the project decision.
**Detection:** Do the spike first: an empty XCTest case that imports the target, run in CI, before writing real tests.
**Address in:** G (first task of the test work), C (code moves with the queue confinement).

### Pitfall 22: Copy-reduction optimisations that introduce corruption
**What goes wrong:** Python: a live `memoryview` of the reassembly `bytearray` makes `del buf[:n]` raise `BufferError: Existing exports of data`; reusing one frame buffer across the reader and sender threads tears frames. Swift: if the UDP receiver reuses one receive buffer and passes an unsafe pointer or `Data(bytesNoCopy:)` into `queue.async`, the buffer is overwritten before the queued work runs, producing intermittent corrupt JPEGs (often still decodable, so it shows up as glitches, not errors). `CMBlockBuffer` or VideoToolbox reading from a buffer that is reused before the decode callback completes does the same.
**Why it matters:** At 1080p60 and 150 KB per frame a copy costs about 9 MB/s of memcpy, which is negligible next to JPEG decoding. The risk is far larger than the gain.
**Prevention:**
- Measure first (Instruments Time Profiler on the client, `cProfile` or `perf` on the server) and only remove copies that show up.
- Safe wins: server `sendmsg` with `[header, memoryview(frame)[a:b]]` to avoid concatenation (create views from an immutable `bytes` frame, never a mutated `bytearray`); remember the scan offset in the splitter instead of rescanning; a preallocated frame assembly buffer on the client sized per frame (copy each datagram payload once at its offset), not a `Data` per slice plus a final join.
- Rule: a buffer is mutated only after every consumer that references it has signalled completion. Prefer one deliberate copy at the thread boundary over shared mutable buffers.
- Pool `CVPixelBuffer`s with a bounded pool for the software decode path (CONCERNS line 138).
- Do F after C and E, so ownership is already settled.
**Detection:** A test that decodes N frames pushed through the pipeline and compares bytes to the source; ASan/TSan runs.
**Address in:** F (after C and E).

### Pitfall 23: `partials` bounds and Upscaler in-flight cap done as separate band-aids
**What goes wrong:** Capping `partials` by count while still pruning only on completion, or adding a semaphore to `Upscaler` that blocks the video queue. A blocking `semaphore.wait()` in the receive path queues packets in the socket buffer, which is exactly queued delay. Dropping on the wrong side (dropping the newest in-flight frame) shows older frames.
**Prevention:** Evict `partials` at insertion: keep only the newest K frame IDs (K about 4-8), and cap `packet.count` at a sane maximum. Upscaler: non-blocking `wait(timeout: .now())`; if the GPU is busy, drop that frame (or show it raw) immediately and count it as dropped. Never block the video queue. Be aware that showing a raw frame while an older one is still on the GPU can display out of order (CONCERNS line 167); prefer dropping to falling back, or tag frames with the generation and ID and discard late completions older than the last shown.
**Address in:** C.

### Pitfall 24: Warning banner and stats that do not reflect recovery
**What goes wrong:** The server re-sends `no frames` every second and the client never clears it (CONCERNS line 78). With supervision, a recovered session still shows a red banner, or a restart is invisible to the user.
**Prevention:** Server sends a distinct `recovered` or `restarting` message (additive fields on v1 JSON, which clients ignore if unknown) and `error` once, not per ping. Client clears `warning` on first shown frame of the current generation. Check that older clients tolerate unknown message types (compatibility constraint). Include the server-side drop and restart counts in the stats.
**Address in:** B, D.

### Pitfall 25: CI toolchain and runner drift
**What goes wrong:** `macos-latest` and `ubuntu-latest` move to newer images and compilers, so a green build turns red without a code change. Runner images are retired on a schedule, and a pinned old label can stop working. (verify the currently available labels and Xcode versions in the runner-images documentation when writing the workflow)
- Xcode/Swift version differs from local; a Swift 6 compiler on a newer image may produce new warnings (the package stays at tools 5.10 with Swift 5 language mode).
- Apple Silicon: the client targets arm64 and macOS 14; Intel-image runners will not match.
- GitHub macOS runners are VMs. Metal and hardware VideoToolbox JPEG decode may be unavailable or limited, so any test that creates a Metal device or a hardware `VTDecompressionSession` can fail only in CI. (verify)
- ubuntu runner Python is not necessarily 3.11; the code needs `tomllib` (3.11+). The project guarantees 3.11, so test it.
**Prevention:** Pin runner labels and the Xcode version explicitly (`xcode-select` or a setup-xcode action), pin Python via `actions/setup-python` with a matrix of 3.11 and the newest stable. Make GPU-dependent code paths skip when `MTLCreateSystemDefaultDevice()` returns nil. CI scope for the macOS job: `swift build` plus the XCTest suite on the core library only, no UI, no device. Add a weekly scheduled run to catch image drift early. Keep `make-app.sh` (ad-hoc codesign) out of the test job, or run it as a separate smoke step.
**Address in:** H.

### Pitfall 26: ffmpeg availability and version in CI
**What goes wrong:** The ubuntu image does not reliably include ffmpeg, so server tests that need it fail with `FileNotFoundError` (which is the unguarded `Streamer.start` bug itself, a useful test case). Different ffmpeg versions change the behaviour of `-fflags nobuffer` and `-flush_packets` (CONCERNS line 198), so a demo smoke test can pass or fail by version.
**Prevention:** Unit tests use the fake ffmpeg (Pitfall 18) and never need the binary. A single separate job (or step) installs ffmpeg with `apt-get install -y ffmpeg`, logs `ffmpeg -version`, and runs the `--demo` smoke test; mark it non-blocking at first if the version proves unstable. Skip with a clear reason when `shutil.which("ffmpeg")` is `None`. Also test the missing-ffmpeg path explicitly: the server must reply `error`, not crash.
**Address in:** H, G.

---

## Minor Pitfalls

### Pitfall 27: SIGTERM and the service stop path
**What goes wrong:** Only SIGINT is handled (CONCERNS line 85), so `systemctl stop` skips `post_stop`. When fixing it, calling the blocking stop from a signal handler, or forgetting that `loop.add_signal_handler` callbacks must schedule a coroutine, wedges shutdown. systemd then waits `TimeoutStopSec` and sends SIGKILL.
**Prevention:** `loop.add_signal_handler(SIGTERM, lambda: stop_event.set())`, then `main` awaits `stop_event`, runs the same serialised stop command used for takeover, and closes servers. Keep total shutdown below the unit's stop timeout (hook timeouts included).
**Address in:** A.

### Pitfall 28: Dedicated threads versus the default executor
**What goes wrong:** Running the long-lived sender loops through `to_thread` or `run_in_executor` consumes default-pool workers (limit about `min(32, cpu + 4)`) and makes interpreter shutdown wait on them. Blocking cleanup submitted to the same pool can starve.
**Prevention:** Long-lived loops are `threading.Thread(daemon=True)` objects owned by `Streamer`; short blocking calls (`Popen`, kill and wait) use `to_thread`.
**Address in:** A, B.

### Pitfall 29: Stats that mislead after the changes
**What goes wrong:** Server-side drops (Pitfall 2), network loss, and incomplete frames are different causes. A single 'dropped' number hides whether pacing helped. After reconnect, the clock offset logic keeps an old best RTT (CONCERNS line 176).
**Prevention:** Count incomplete frames (gap in IDs, same generation) separately from decoder drops, and reset the clock-offset state on reconnect. Use `tools/probe.py` incomplete-frame counts before and after pacing as the acceptance measure, on the owner's Wi-Fi.
**Address in:** E, D.

### Pitfall 30: Wire constants drifting during the edits
**What goes wrong:** Touching headers (frame counter continuity, version byte checks) in one of the three places breaks the others (CONCERNS line 19).
**Prevention:** Add a golden-bytes test early (fixed header bytes asserted in the Python tests and in the Swift tests) so any divergence fails CI. Do not add header fields; v1 must stay compatible.
**Address in:** G, before any protocol-touching phase.

---

## Phase-Specific Warnings

| Work area | Likely pitfall | Mitigation |
|-----------|---------------|------------|
| A: session lock and cleanup | Lock held across hook and `to_thread` (3), reentrant deadlock (4), orphan on cancel (3), fd and socket ownership (6, 7), hook kill (8) | Session actor or lock with `_locked` internals, epoch check, one owner per fd, `terminate_group` helper |
| A: input validation | bool/float/NaN/oversize line/non-UTF-8 (16) | One pure `parse_hello`, strict types, explicit stream limit and timeout, table tests |
| B: ffmpeg supervision | Supervisor vs takeover race (5), restart hot loop (5), stderr pipe stall (8), counter reset (13), device-busy on fast restart (5) | Epoch, `stopping` flag, backoff and cap, `wait()` before respawn, counters live in session state |
| C: client confinement | Reset ordering vs queued packets (9), callbacks from VT and Metal threads (9), blocking semaphore (23) | Generation token, `queue.async`, hop back before touching state, non-blocking drop |
| D: watchdog and reconnect | Main run loop timer stall (11), stale `stateUpdateHandler` (12), storm (14), takeover fight (15), self-eviction by short hello timeout (17), cancel ordering and rebind (10) | `DispatchSourceTimer` on private queue, attempt token, backoff with stable-streaming reset, keep UDP sockets bound across reconnect |
| E: pacing | Sleep granularity and GIL (1), falling behind (2), bandwidth ceiling at 145 Mbps | Absolute deadlines, grouped sends, <=50% interval budget, newest-frame-wins, drop whole frames at frame start |
| F: fewer copies | Buffer reuse corruption (22), `BufferError` from live memoryview | Profile first, immutable frames across threads, single copy at the boundary, do after C and E |
| G: unit tests | Executable target import (21), fixed ports (20), flaky timing (19), real ffmpeg (18) | Core library target, port 0 on loopback, injected clock, fake ffmpeg, pure schedule and backoff functions |
| H: CI | Runner and Xcode drift, no GPU in VM (25), ffmpeg missing (26), Python 3.11 (25) | Pin labels and versions, skip GPU paths, separate smoke job with apt ffmpeg, 3.11 matrix |

## Ordering implications for the roadmap

- Do the server serialisation (A) before supervision (B); B reuses its ordering and epoch.
- Do client confinement (C) before reconnect (D); the generation token and the attempt token are the same mechanism family, and D's tests need C's seams.
- Do the test seams (core library target, injectable clock, injectable ffmpeg path, port 0) at the start of G, ideally before A-D, so each fix lands with a regression test. A thin G-first spike (empty `@testable import` test plus golden-bytes header test in CI) de-risks Pitfalls 21 and 30 cheaply.
- Do pacing (E) before copy reduction (F), and measure both with `tools/probe.py` on the owner's Wi-Fi; that part cannot be automated.

## Research flags for phases

- E (pacing): Needs real measurement. GIL wake-up latency and Wi-Fi behaviour cannot be verified on a Mac `--demo`; plan an owner-run measurement step with `tools/probe.py`. Group size and budget are starting values, not facts.
- D (reconnect, watchdog): Verify timer stall and `.waiting` behaviour with a short manual spike; sleep/wake handling needs a decision.
- G/H: Spike the executable-target import and the macOS runner GPU availability first.
- A, B, C: Standard patterns; unlikely to need more research beyond tests.

## Sources and confidence

| Area | Confidence | Basis |
|------|------------|-------|
| Pitfalls tied to this code (A, B, C, D symptoms) | HIGH | `.planning/codebase/CONCERNS.md`, items marked Verified in that audit |
| CPython/Linux behaviour (sleep slack, GIL switch interval, `to_thread` cancellation, fd close vs blocked read, killpg) | MEDIUM-HIGH | Established documented behaviour; not re-checked against current docs in this session |
| libdispatch, Network.framework, run loop modes | MEDIUM | Established behaviour; confirm cancel-handler and `.cancelled` delivery in a spike |
| Pacing numbers (group size, 0.5-1 ms spacing, 40-50% budget) | LOW-MEDIUM | Engineering judgement and arithmetic from the stated bitrates; must be tuned on the real Wi-Fi link |
| CI runner behaviour (GPU in VM, ffmpeg presence, image labels) | LOW-MEDIUM | From memory; verify against the runner-images documentation when writing the workflow |
