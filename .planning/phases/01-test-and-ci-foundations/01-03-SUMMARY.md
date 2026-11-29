---
phase: 01-test-and-ci-foundations
plan: 03
subsystem: testing
tags: [python, unittest, golden-fixtures, smoke-test, github-actions]
requires: ["01-01", "01-02"]
provides:
  - "server/tests/test_wire_golden.py: fixture bytes checked against server and probe header structs and the real _send_frame call site"
  - "tools/smoke.sh: demo server plus probe on loopback, free ports, always cleans up"
  - "probe.py exits 1 when no complete frame or no audio packet arrived"
  - ".github/workflows/ci.yml: server (py 3.11, 3.13) and client (macos-15) jobs"
affects: [phase-02-server-fixes, phase-03-client-hardening]
key-files:
  created:
    - server/tests/test_wire_golden.py
    - tools/smoke.sh
    - .github/workflows/ci.yml
  modified:
    - tools/probe.py
key-decisions:
  - "Smoke script waits for the 'listening on' log line (race-free) rather than polling the port"
requirements-completed: [TEST-04, TEST-05]
status: complete
duration: 20min
completed: 2026-11-29
actuals:
  tasks: 3
  commits: 3
plan_head_before: db93492103f3cf2182792d3ecfc54956b925b3a1
plan_head_after: fe0ed9a
commits: 3
---

# Phase 1 Plan 03: Golden wire test, smoke script and CI Summary

Golden fixture test across server, probe and the `_send_frame` call site, a loopback demo smoke script with probe exit status, and a two-job GitHub Actions workflow.

## What was done

- `test_wire_golden.py`: packs the README field values with `capture_streamd` and `probe` header structs and compares with the committed `.bin` fixtures; compares struct formats and sizes; drives `Streamer._send_frame` with a recording socket and patched `now_us` and unpacks the datagram. Fixtures untouched.
- Mutation checks (reverted): swapping `I` and `H` in server `VIDEO_HEADER` fails the test; same in `probe.py` fails it; swapping `index` and `count` in the `pack` call fails the call-site test.
- `probe.py`: `main()` returns 0 only if complete frames and audio packets arrived, else prints a stderr FAIL line and returns 1; `sys.exit(main())`. Unreachable server gives exit 1.
- `tools/smoke.sh` (mode 100755): checks ffmpeg up front, three ephemeral ports, `listen = "127.0.0.1"` temp config, background server, waits for `listening on`, runs probe for 5 s, `trap cleanup EXIT` kills and waits the server, prints the log on failure, removes the temp dir.
- `ci.yml`: `permissions: contents: read`, `push` and `pull_request`, `actions/checkout@v7`, `actions/setup-python@v7`; server job on ubuntu-24.04 (py_compile, unittest, apt ffmpeg, smoke); client job on macos-15 (release build, `swift test`, TSan step with `continue-on-error: true`, Xcode fallback as a comment). Nothing pushed (D-21).

## Verification

- `python3 -X dev -W error -m unittest discover -s server/tests -t server`: 37 tests OK (also `python3 -m unittest discover server/tests`).
- `cd client && swift test`: 28 XCTest tests, 0 failures.
- `bash tools/smoke.sh` twice: exit 0 both times (314 and 322 frames, 1071 and 1097 audio packets); no capture-streamd or ffmpeg left, no temp dir left.
- `PATH=/usr/bin:/bin bash tools/smoke.sh`: "ffmpeg not found", exit 1. `PYTHON=false`: exit 1.
- ci.yml parses (Ruby Psych) with jobs `client` and `server`; no forbidden labels or secrets.

## Deviations from Plan

None in code. One observation: after the mutation checks a same-size, same-second edit left a stale `.pyc` for `capture-streamd.py`, so the next run showed false failures. Deleting the local `__pycache__` pyc files fixed it; sources were clean (`git status` empty). Not a code issue.

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

Files exist, commits b9b1e23, ccea888, fe0ed9a present.
