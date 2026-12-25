---
phase: 02-server-reliability
plan: 03
subsystem: server
tags: [python, asyncio, supervisor, shutdown, testing]
requires: [02-01, 02-02]
provides:
  - Session object and one-lock shielded start/stop transitions (no two ffmpegs, no orphan on cancellation)
  - Per-session ffmpeg supervisor: 3 restarts per 60 s, then fatal give-up with ffmpeg's last stderr line
  - Fatal error reply for a failed start; hardened control reader; clean SIGTERM/SIGINT shutdown
  - Loopback control-protocol test suite and scripted real-process checks
affects: []
actuals:
  tokens: 40000
  tasks: 4
  commits: 4
plan_head_before: 6f133d16e3e78db9bd5d1f9e502ba3b43348ec8e
plan_head_after: 911954c04efe72e69302dbf83ae5326767aa9f86
key-files:
  created:
    - server/tests/control_harness.py
    - server/tests/test_control.py
    - server/tests/test_supervisor.py
    - server/tests/test_supervised_child.py
    - server/tests/test_demo_integration.py
  modified:
    - server/capture-streamd.py
    - server/tests/loader.py
    - server/tests/test_streamer_child.py
    - README.md
key-decisions:
  - "Transitions run as tracked tasks awaited through asyncio.shield, so a dropped client cannot abandon a half-done start or stop"
  - "Shutdown sets a closing flag under the lock, stops the session, closes tracked writers, and bounds tcp.wait_closed to 5 s; exit status 0 for SIGTERM and SIGINT"
  - "The give-up notice is sent from a tracked task started inside the supervisor, so it never holds the lock; stopped is sent only on takeover"
status: complete
requirements-completed: [SRV-01, SRV-02, SRV-03, SRV-04, SRV-05, TEST-02]
---

# Phase 2 Plan 03: Session, supervisor, shutdown, control tests Summary

The server now holds one `Session` under one lock across every transition, restarts a dead ffmpeg three times per minute with continuing counters and no hook reruns, gives up with a fatal error that carries ffmpeg's last stderr line, survives hostile control input, and exits 0 on SIGTERM/SIGINT after running `post_stop`.

## Tasks

| Task | Commit | Result |
|------|--------|--------|
| 1 Hello end to end (tracer) | 0f1e3c2 | Session, shielded transitions, `start_streamer` handoff, fatal failed start, `AsyncStrictTestCase`, harness, 7 control tests |
| 2 Supervisor | ec36078 | `_supervise`, `_give_up`, generation check, trimmed `check_frames`; 5 fake-based tests and 1 real-child crash loop |
| 3 Hardened reader, shutdown, README | 348b115 | oversize line, nested and non-object JSON, `main()` signal handling, 8 more control tests, one README sentence |
| 4 Real-process checks | 911954c | SIGTERM and SIGINT with a pinging client, ffmpeg missing from PATH, SIGKILL of the demo ffmpeg under `tools/probe.py` |

## Orchestrator rulings applied

D-14/D-27 three restarts per 60 s with the fourth exit giving up; D-23 with a `closing` flag checked under the lock, tracked writers closed at shutdown, session stopped (post_stop) before the loop ends, exit 0 on both signals (not the stop-event-then-leave-`async with` shape that hangs on 3.12+ while a client pings); D-02/D-04 each locked transition is its own shielded task; reasons have no trailing colon when empty; README gets one sentence.

## Verification

- `python3 -X dev -W error -m unittest discover -s server/tests -t server`: 112 tests, OK, 0 skipped (ffmpeg is installed here), three runs in a row, no "leaked:" lines. Run time about 12 s, of which about 10 s is the real-process module.
- `tools/smoke.sh`: exit 0, run repeatedly (twice in a row at the end).
- Real demo, SIGKILL of the ffmpeg child under `tools/probe.py`: probe exit 0, `messages: [{... 'ok' ...}, {'type': 'error', 'message': 'capture restarted'}]`, `video: 461 complete frames, 0 incomplete, 57.6 fps` (one hello, frames resumed).
- Real demo, SIGTERM while `probe.py` was streaming and pinging: server exit 0 in 0.04 s, `hooks` file `pre` then `post`, log shows `shutting down` then `running post_stop hook`; no ffmpeg left.
- ffmpeg absent from PATH: `test_hello_gets_fatal_error_and_connection_stays_open` passes (fatal `couldn't start ffmpeg: ...` reply within 10 s, then pong, server exits 0).
- Mutation: replacing the lock in `_start_transition` with a no-op context made `test_simultaneous_hellos_leave_one_streamer` fail (`AssertionError: 2 != 1`) and `test_cancelled_handler_still_ends_with_no_streamer` fail; reverted, tree clean, `__pycache__` directories removed.
- `test_wire_golden.py` and `test_split_frames.py` unmodified and passing; no packet header changed; nothing under `client/` touched.
- `pgrep -fl 'capture-streamd|ffmpeg'` empty after every run.

## Deviations from Plan

- Plan amendments 1 to 3 and 4 applied: `control_harness.py` created in Task 1 and holds the fake, fixture, client, stand-in script and `fd_listing` (with a `/proc/self/fd` fallback); `test_streamer_child.py` now imports the stand-in from it (the only change to that file); `sleep` is an instance attribute; the two-hello test asserts per client, not across clients.
- Amendment 5 (bounded polls in the integration tests) applied everywhere a condition is observable. One fixed `time.sleep(1.5)` remains in the restart test: nothing observable exists before the probe exits (its output arrives at the end), so it waits before the kill so frames arrive first. The integration tests are real-time tests exempt from D-29's 0.2 s limit, each with its own deadline.
- `FakeStreamer.start` counts a stop when it raises, because the real `Streamer.start` releases everything on failure; without it `Factory.live()` miscounted a failed restart.
- `check_frames` was written in its final form in Task 1 (needed to compile against `Session`); Task 2 holds its test.
- Task 3's shutdown (`closing`, stop, close writers) was already in Task 1 as the plan allows for the test teardown; Task 3 wired it to signals.
- Not run: Python 3.11 and 3.13 (only 3.12 here). Read the first CI run against the plan's notes (a) to (e).

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

Commits 0f1e3c2, ec36078, 348b115, 911954c exist; created test files and `control_harness.py` present.
