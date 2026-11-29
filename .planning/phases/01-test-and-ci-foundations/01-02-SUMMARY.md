---
phase: 01-test-and-ci-foundations
plan: 02
subsystem: testing
tags: [python, unittest, server, characterisation]
requires: []
provides:
  - "split_frames(buf) pure function in server/capture-streamd.py"
  - "server/tests package with loader.py (load_module, StrictTestCase, ROOT)"
affects: [phase-02-server-fixes]
tech-stack:
  added: []
  patterns: ["stdlib unittest", "sys.unraisablehook leak guard", "characterisation tests with requirement-named comments"]
key-files:
  created:
    - server/tests/__init__.py
    - server/tests/loader.py
    - server/tests/test_split_frames.py
    - server/tests/test_custom_mode.py
    - server/tests/test_config.py
    - server/tests/test_ports.py
  modified:
    - server/capture-streamd.py
key-decisions:
  - "Known bugs pinned as today's behaviour: SRV-03 (unvalidated ports, OverflowError on Infinity), SRV-08 (modes replaced)"
requirements-completed: [TEST-01]
status: complete
duration: 15min
completed: 2026-11-29
actuals:
  tasks: 2
  commits: 2
plan_head_before: 41153ca
---

# Phase 1 Plan 02: Server test scaffold Summary

Stdlib unittest scaffold for the server, with the JPEG scan extracted into a pure `split_frames` and today's `custom_mode`, `load_config` and port behaviour pinned.

## What was done

- Task 1 (tracer): `split_frames` extracted from `Streamer._video_loop`; `loader.py` with a `sys.unraisablehook` leak guard; 15 splitter tests. Commit 42cfe08.
- Task 2: `custom_mode`, `load_config` and port characterisation tests. Commit e533e70.

Result: 33 tests pass under `python3 -X dev -W error -m unittest discover -s server/tests -t server` and `python3 -m unittest discover server/tests`.

## Verification

- Fuzz check: 20000 random byte strings gave identical frames and remainders from the old inline scan and `split_frames`.
- Leak guard: a temporary test leaking a socket failed the run with "leaked:"; removed.
- Mutation: changing the 2-byte trim to 1 made 4 tests fail; reverted.

## Deviations from Plan

**1. Commit 42cfe08 also contains the other executor's staged client files**
- The index already held plan 01-01's staged `client/Package.swift` and `client/Tests/...` files. My explicit-path `git add` did not unstage them, and the commit ran in the same command as the staged-file listing, so they were swept in.
- Not rewritten: undoing it would race with the other executor in the shared index. Orchestrator should know 42cfe08 carries those 5 client files.

Otherwise none; the plan was executed as written. No stubs, no new threat surface.

## Self-Check: PASSED
