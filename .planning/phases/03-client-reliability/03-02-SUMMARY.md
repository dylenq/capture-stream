---
phase: 03-client-reliability
plan: 02
subsystem: client
tags: [swift, state-machine, reconnect, watchdog, xctest]
requires: []
provides:
  - ConnectionMachine pure reducer (State, Event, Effect, handle(_:now:))
  - ConnectionMachineTests (27 clock-free tests)
affects: [03-03]
tech-stack:
  added: []
  patterns: [pure reducer with token-guarded events, caller-supplied time]
key-files:
  created:
    - client/Sources/CaptureStream/ConnectionMachine.swift
    - client/Tests/CaptureStreamTests/ConnectionMachineTests.swift
  modified: []
decisions:
  - "Compiled reference from 03-RESEARCH.md section 4 used unchanged apart from two explanatory comments"
metrics:
  tasks: 2
  files: 2
status: complete
actuals:
  tokens: 14000
  tasks: 2
  commits: 2
plan_head_before: 1ae48faaf606262180b5b1e0e91372d3edbd5f85
plan_head_after: 98f7eec
---

# Phase 3 Plan 02: ConnectionMachine Summary

Pure, Foundation-only reconnect state machine (3 s watchdog, 10 s connect and 25 s handshake deadlines, 0.5/1/2/3 s retries inside a 30 s window, token-guarded events) with 27 tests that use no clock, socket or timer.

## Commits

- 3befab2 feat(03-02): add ConnectionMachine reducer with tracer reconnect test
- 98f7eec test(03-02): cover the ConnectionMachine transition matrix

(`git rev-list 1ae48fa..HEAD` counts 3 because the orchestrator's docs commit b589375 landed between the two; `commits: 2` counts this plan's own.)

## Verification

- `swift build -c release`: complete.
- `swift test`: 55 tests, 0 failures (27 in ConnectionMachineTests).
- `swift test --sanitize=thread`: 55 tests, 0 failures, no "WARNING: ThreadSanitizer" line.
- Mutation check: in `.stopped`, replacing `terminate(...)` with `connectionEnded(...)` failed `testNoReconnectAfterStopped` and `testTerminalPathsReleaseEverything`; reverted, `git status --short` showed only the then-uncommitted test file.

## Deviations from Plan

1. [Rule 1 - plan text vs reducer] `userConnect` emits the idempotent teardown effects (`stopTimer`, `cancelRetry`, `stopAudio`) before the four connect effects, so the tests assert the last four effects exactly and the first three separately rather than one 4-element array. The reducer is unchanged from the researched code (research documents this).
2. The acceptance grep for `Timer` in the test file would match the effect names `startTimer` and `stopTimer`, which the plan itself requires asserting. The test file has no real timer, sleep, socket or expectation; the rest of that grep prints nothing.
3. Added two comments to the reducer (pong `max` rule, window checked at attempt end) as the plan asks; no logic change.
4. Plan check amendment applied: verify commands were run without a `tail` pipe masking failures.

No reducer defect was found by the new tests.

## Known Stubs

None.

## Self-Check: PASSED

Both created files exist and both commits are in `git log`.
