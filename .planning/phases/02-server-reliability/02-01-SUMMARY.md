---
phase: 02-server-reliability
plan: 01
subsystem: server
tags: [python, config-validation, hello-parsing, tomllib]
requires: []
provides:
  - validate_config with exit status 2 and a one-line message at startup
  - parse_hello (never raises) wired into Server.start_session
  - strict custom_mode, restart_delay, merged load_config, run() wrapper
  - module constants FFMPEG, MAX_FRAME_BUFFER, HOOK_TIMEOUT, RESTART_DELAYS, RESTART_WINDOW, STDERR_LINES, MIN/MAX size and fps
affects: [02-02, 02-03]
actuals:
  tokens: 9000
  tasks: 3
  commits: 3
plan_head_before: c8f13b977bc0177769815b87ac6e8af3972280f3
plan_head_after: 6aabc08e437baa9663df751e44b20e2d4a2e5a5f
key-files:
  created:
    - server/tests/test_startup_config.py
    - server/tests/test_parse_hello.py
    - server/tests/test_restart_delay.py
  modified:
    - server/capture-streamd.py
    - server/config.example.toml
    - server/tests/test_config.py
    - server/tests/test_custom_mode.py
    - server/tests/test_ports.py
key-decisions:
  - "load_config stays a plain loader; main() wraps TOML and read errors in ConfigError and calls validate_config before binding"
  - "ffmpeg restarts: 3 per 60 s window, the 4th exit gives up (restart_delay returns None)"
  - "Strict type(v) is int checks everywhere; a client sending \"1280\" gets an error"
requirements-completed: [SRV-03, SRV-08]
status: complete
---

# Phase 2 Plan 01: Config validation, parse_hello, restart_delay Summary

Startup config validation (exit 2, one stderr line, no traceback), a never-raising `parse_hello` used by the running server, strict `custom_mode`, a pure `restart_delay`, and a `[modes.*]` merge that keeps the built-in modes.

## Tasks

| Task | Commit | Result |
|------|--------|--------|
| 1 Startup validation (tracer) | 7321140 | validate_config, ConfigError, run(), constants; 7 subprocess tests plus unit rows |
| 2 parse_hello / custom_mode / restart_delay | 252d1ab | table tests; start_session uses parse_hello |
| 3 load_config merge, example config | 6aabc08 | merge, override, aliasing and non-table tests |

## Verification

- `python3 -X dev -W error -m unittest discover -s server/tests -t server`: 69 tests, OK.
- `bash tools/smoke.sh`: exit 0 (319 frames, 0 incomplete, 0 audio gaps).
- `test_wire_golden.py` and `test_split_frames.py` unmodified and passing.
- Tracer gate: bad-config subprocess tests re-run end to end before Tasks 2 and 3; all passed.
- No server process left running (`pgrep -fl capture-streamd` empty).

## Deviations from Plan

- [Rule 2 - Missing critical] `main()` also converts `OSError` while reading the config (for example a directory path) into `ConfigError`, so it exits 2 with one line instead of a traceback.
- `parse_hello` returns an error for a non-dict hello rather than raising, as specified; plan amendments (non-string `default_mode`, non-table `modes`, non-table mode entry) are covered by validate_config and tests.
- The plan's per-plan commit ledger file was not created; `commits:` was measured with `git rev-list --count c8f13b9..HEAD` (3).

## Known Stubs

None.

## Threat Flags

None.

## Self-Check: PASSED

Commits 7321140, 252d1ab, 6aabc08 exist; created test files present.
