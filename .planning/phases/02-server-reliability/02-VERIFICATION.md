---
phase: 02-server-reliability
verified: 2026-11-29T18:00:00Z
status: passed
score: 6/6 must-haves verified
covered_files:
  - .planning/phases/02-server-reliability/02-01-PLAN.md
  - .planning/phases/02-server-reliability/02-01-SUMMARY.md
  - .planning/phases/02-server-reliability/02-02-PLAN.md
  - .planning/phases/02-server-reliability/02-02-SUMMARY.md
  - .planning/phases/02-server-reliability/02-03-PLAN.md
  - .planning/phases/02-server-reliability/02-03-SUMMARY.md
  - server/capture-streamd.py
  - server/config.example.toml
  - server/tests/__init__.py
  - server/tests/control_harness.py
  - server/tests/loader.py
  - server/tests/test_config.py
  - server/tests/test_control.py
  - server/tests/test_custom_mode.py
  - server/tests/test_demo_integration.py
  - server/tests/test_hooks.py
  - server/tests/test_kill_wait.py
  - server/tests/test_parse_hello.py
  - server/tests/test_ports.py
  - server/tests/test_restart_delay.py
  - server/tests/test_send.py
  - server/tests/test_shutdown.py
  - server/tests/test_split_frames.py
  - server/tests/test_startup_config.py
  - server/tests/test_streamer_child.py
  - server/tests/test_streamer_loops.py
  - server/tests/test_supervised_child.py
  - server/tests/test_supervisor.py
  - server/tests/test_wire_golden.py
covered_digest: "v2:sha256:8ff388e7729dd06145bcfa4ed5f4a3f57d133a937e834861a3b45577b0a9eb1a"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: human_needed
  previous_score: 5/6
  gaps_closed:
    - "Criterion 2: lines that are not JSON objects now get an error reply (9200c9e)"
  gaps_remaining: []
  regressions: []
---

# Phase 2: Server reliability Verification Report

**Phase Goal:** The server survives bad input, races and ffmpeg failures without leaking processes, descriptors or sockets, and tells the client why
**Verified:** 2026-11-29
**Status:** passed
**Re-verification:** Yes. The previous report (commit f50127a) was human_needed 5/6; this one is for HEAD 91625b3 and every item was re-run, not carried over.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Two simultaneous `hello` leave one ffmpeg and one streamer; failed start gives `error` with reason, runs `post_stop`, leaks nothing | VERIFIED | Real `--demo` server, 25 rounds of two clients released by a barrier: `pgrep -P <server>` was always 1 child, at least one `ok` each round; 0 children after the clients closed. With PATH lacking ffmpeg: `{"type":"error","message":"couldn't start ffmpeg: [Errno 2] No such file or directory: 'ffmpeg'","fatal":true}`; log shows `running post_stop hook`; 60 further failed hellos on one connection: 61 replies, lsof descriptor count 35 before, 34 after, 0 children. |
| 2 | A malformed `hello` (not an object, missing, non-numeric or out-of-range port) gets an `error` reply and the server keeps serving | VERIFIED | Lines `[1,2]`, `"hello"`, `null`, `123`, invalid UTF-8, `{}`, `not json`, `{"type":5}`: 8 sent, 8 `error` replies (`expected a JSON object with a "type"`), then a ping on the same connection got `pong`. Hello forms (string, 70000, 0, 1.5, true, NaN, Infinity port; null audio_port; `1e999` width; non-string mode; unknown mode; undersized custom mode): 12 sent, 12 `error` replies. A second client then got `ok` and 561 UDP frames; no traceback in the log. A missing port defaults to 47101/47102 (D-09, accepted). |
| 3 | Killing ffmpeg mid-session restarts it up to 3 times, picture resumes without a new hello; failed restart error carries ffmpeg's last stderr | VERIFIED | SIGKILL of the server's own ffmpeg child PID, 4 times on one connection (with pings): after kills 1 to 3 a new child appeared, frames resumed, frame ids kept counting (70, 248, 429, 608), client got `capture restarted` each time; the 4th kill gave `{"type":"error","message":"ffmpeg exited","fatal":true}` with no child left and the connection still open. Restart with ffmpeg removed: fatal `ffmpeg exited: [Errno 2] No such file or directory: 'ffmpeg'`. Stderr-line carry-over is covered by `test_supervisor.py` and was shown in the previous run with a fake ffmpeg. |
| 4 | No-boundary stream stays under 16 MB splitter buffer; timed-out hook is killed with children and reaped | VERIFIED | Cap code at `_video_loop` (`MAX_FRAME_BUFFER`, clears and warns once) with a unit test; resident peak can transiently reach cap plus one 256 KiB read. Real hook test: `pre_start` spawned `sleep 7311 &`, `sh -c 'sleep 7322 & sleep 7333'`, `nohup sleep 7344 &`; after the 15 s timeout `pgrep` found no leftover sleeps, the log has `pre_start hook timed out`, and the hello was then answered `ok`. |
| 5 | Extra modes keep built-ins; undefined `default_mode` stops startup with a clear message | VERIFIED | `[modes.x]`: `ok` with `modes: ['720p60','1080p30','1080p60','x']`, hello for `x` and for built-in `1080p30` both served. `default_mode="nope"`: exit 2, stderr one `INFO loaded config` line plus `capture-streamd: default_mode 'nope' is not a defined mode`, no traceback. |
| 6 | Loopback control-protocol tests pass under `-X dev -W error`; Phase 1 port and config tests include the new cases | VERIFIED | `perl -e 'alarm shift; exec @ARGV' 240 python3 -X dev -W error -m unittest discover -s server/tests -t server`: Ran 138 tests in 13.9 s, OK. Suite covers unknown mode, bad ports, junk lines, ping timeout, takeover, simultaneous hello, failed start (`test_control.py`), plus `test_ports.py`, `test_config.py`, `test_send.py`, `test_shutdown.py`, `test_kill_wait.py`, `test_supervisor.py`. |

**Score:** 6/6 truths verified.

### Fix-round claims

| Claim | Status | Evidence |
|-------|--------|----------|
| CR-01: a client that floods pings and never reads is dropped in bounded time; SIGTERM still exits promptly | VERIFIED | Real process, client with a 1 KB receive buffer sending 1.1 MB of pings, never reading: its send failed with a broken pipe after 2.8 s, the server reset the connection, ffmpeg child gone at once, a new client was served (`ok`, 560 frames). Second run: 0.4 s flood (818 KB), then SIGTERM with the client attached: exit 0 in 2.47 s, no child left. Code: `send()` bounds every send by `SEND_TIMEOUT` (2 s) and aborts the transport; `test_send.py` covers it. |
| CR-02: a restart that cannot start does not strand the session | VERIFIED | Wrapper `ffmpeg` removed after the first start, running child killed: client got `capture restarted`, then fatal `ffmpeg exited: [Errno 2] ...`; no child left. A second client during the outage got a fatal `couldn't start ffmpeg` reply (server alive); after ffmpeg was restored a new client got `ok` and frames, and the first client's re-hello was also served. `_supervise` catches unexpected exceptions and calls `_give_up`; `test_supervisor.py` covers factory failure and an unexpected supervisor exception. I did not inject EMFILE into the real process. |
| CR-03: no wait after SIGKILL is unbounded | VERIFIED (code and tests) | Waits in `capture-streamd.py`: `_terminate` uses `wait(timeout=3)` then `wait(timeout=KILL_WAIT)` and logs `abandoning it`; `run_hook` uses `wait_for` with `HOOK_TIMEOUT` then `KILL_WAIT`; thread joins have `timeout=2`; `send` and `readline` are timed. `test_kill_wait.py` exercises an unkillable ffmpeg and hook. The one unbounded call is `wait_exit` (`self.proc.wait()`), run on a worker thread outside the lock, so it cannot hold the transition lock; see Known limitations. |
| Reply ordering: `ok` always precedes `stopped` | VERIFIED | 25 rounds of two clients sending `hello` at the same instant; 25 clients received both messages, 0 had `stopped` before `ok`. |
| Existing v1 client view | VERIFIED | `tools/probe.py 127.0.0.1 --mode 720p60` (default ports, unchanged) against the server: 197 complete frames, 0 incomplete, audio 691 packets, 0 gaps. `tools/smoke.sh`: 320 complete frames, 0 incomplete, 64.0 fps, audio 1096 packets, 0 gaps. |

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Unit and loopback tests | `python3 -X dev -W error -m unittest discover -s server/tests -t server` | 138 tests OK | PASS |
| Demo stream end to end | `tools/smoke.sh` | 0 incomplete frames, 0 audio gaps | PASS |
| Cleanup | `pgrep -fl "capture-streamd\|ffmpeg"` after every scenario | none left | PASS |

### Requirements Coverage

| Requirement | Status | Evidence |
|-------------|--------|----------|
| SRV-01 | SATISFIED | Truth 1, 25 rounds |
| SRV-02 | SATISFIED | Truth 1, fatal error, `post_stop`, descriptor count flat |
| SRV-03 | SATISFIED | Truth 2, non-object lines now answered; nothing raised |
| SRV-04 | SATISFIED | Truth 3, ids continue, no new hello |
| SRV-05 | SATISFIED | Truth 3, tests and fake-ffmpeg run |
| SRV-06 | SATISFIED | Cap and unit test (transient peak cap plus 256 KiB) |
| SRV-07 | SATISFIED | Truth 4, real nested tree reaped |
| SRV-08 | SATISFIED | Truth 5 |
| TEST-02 | SATISFIED | Truth 6 |

No orphaned IDs: all nine are claimed by the plans. REQUIREMENTS.md still shows them `[ ]` / Pending; update the tracking when closing the phase.

### Anti-Patterns Found

No `TBD`, `FIXME` or `XXX` markers in `server/` or `tools/`. No stubs.

### Known limitations (accepted, not gaps)

- WR-06: a `hello` flood from one connection churns ffmpeg; rate limiting and authentication are out of this milestone.
- WR-07: a microsecond pid-reuse window.
- `Streamer.wait_exit` calls `proc.wait()` without a timeout on a worker thread. If a child ever became unkillable (kernel D state), that thread would outlive its session and delay interpreter exit; a second signal forces `os._exit(1)`. It cannot hold the transition lock.
- CI: PR #1, run 46265686080 on 03f6f4e, `server (3.11)`, `server (3.13)` and `client` pass (confirmed with `gh pr checks 1`). Python 3.12 only was available locally.
- Real capture-card (v4l2, PulseAudio) and Wi-Fi behaviour is not exercised here; the demo source stood in. This is a milestone UAT item for the owner; no success criterion needed it to be judged.

### Human Verification Required

None.

### Gaps Summary

No gaps. The one open item from the previous report (non-object control lines) is closed by real-process evidence, and the three critical review fixes hold under a real server process.

---

_Verified: 2026-11-29_
_Verifier: Claude (gsd-verifier)_
