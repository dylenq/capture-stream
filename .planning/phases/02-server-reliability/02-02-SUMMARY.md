---
phase: 02-server-reliability
plan: 02
subsystem: server
tags: [python, subprocess, descriptors, threads, hooks]
requires: [02-01]
provides:
  - Streamer lifecycle that releases every descriptor, thread and child on a failed start and on stop
  - Counters, with_reason, wait_exit, last_stderr, stderr_tail, buffer_peak
  - Server.run_hook that kills a timed-out hook with its children
affects: [02-03]
actuals:
  tokens: 14000
  tasks: 3
  commits: 3
plan_head_before: 2ef6d48
plan_head_after: de580983e4b1f027955a1f1cfc4189660c8178a7
key-files:
  created:
    - server/tests/test_streamer_child.py
    - server/tests/test_streamer_loops.py
    - server/tests/test_hooks.py
  modified:
    - server/capture-streamd.py
key-decisions:
  - "Reader loops take file objects and close them in finally; start() hands a stream over only after its thread started"
  - "Send errors of any type drop the datagram and warn once per stream and kind; they never end a thread or use a restart"
  - "Warn-once state is a set of kinds on the Streamer rather than one boolean per kind"
requirements-completed: [SRV-02, SRV-05, SRV-06, SRV-07]
status: complete
---

# Phase 2 Plan 02: Streamer lifecycle, buffer cap, hook kill Summary

A failed or stopped `Streamer` leaves no descriptors, threads or zombies; ffmpeg's last stderr line is captured; the splitter buffer is capped; send errors cannot kill a thread; a timed-out hook dies with its children.

## Tasks

| Task | Commit | Result |
|------|--------|--------|
| 1 Streamer lifecycle (tracer) | 1b2fa7b | start/_terminate/_release/stop order, stderr drain, wait_exit, last_stderr, with_reason; 8 real-child tests |
| 2 Counters, cap, send errors | 72bb890 | tests for the code introduced with Task 1 (see deviations) |
| 3 Hook process group | de58098 | run_hook with start_new_session, group SIGKILL, returns status or None; 4 tests |

## Verification

- `python3 -X dev -W error -m unittest discover -s server/tests -t server`: 87 tests, OK, no "leaked:" lines.
- `tools/smoke.sh` exit 0 twice in a row; `pgrep -fl 'capture-streamd|ffmpeg'` empty afterwards.
- `test_wire_golden.py` and `test_split_frames.py` unmodified and passing.
- Tracer gate: the full suite was re-run end to end before Tasks 2 and 3.
- Leak test checked against the old behaviour: temporarily removing the cleanup in `Streamer.start`'s except block (mutation, reverted) made `test_missing_binary_ten_times_leaks_nothing` fail (`4 != -1`, unclosed socket, fd listing grew), `test_thread_start_failure_releases_everything` fail (reader thread still alive, unclosed pipe file) and `test_exit_reports_last_stderr_line` fail on the fd listing. The research measured 11 leaked descriptors after 5 failed starts on the old code.
- `server/__pycache__` and `server/tests/__pycache__` deleted after the mutation run.

## Deviations from Plan

- The Streamer rewrite in Task 1 included the Counters, buffer cap, `buffer_peak` and Exception-level send handling, because they live in the same loop bodies; Task 2's commit therefore holds only its tests. Behaviour matches the plan; the tests were written first for the descriptor behaviour and after the code for the loop behaviour, so Task 2 is not strict TDD.
- Plan amendment 1 applied: loops take file objects (`os.read(stream.fileno(), n)`), closed by the loop itself.
- Warn-once uses `_warn_once(kind, ...)` with a `_warned` set instead of boolean attributes (same behaviour).
- `grep "except OSError"` still matches one line, in `main`'s config-read handler, not in Streamer.
- Not run: Python 3.11 / 3.13 (only 3.12 locally), and `/dev/fd` listing on Linux (assumption A3 stays for CI); the "tests need no ffmpeg" check with `PATH=/nonexistent` was not run separately, but the child tests use `sys.executable` and absolute paths only.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

Commits 1b2fa7b, 72bb890, de58098 exist; test files present.
