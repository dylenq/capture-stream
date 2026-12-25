---
phase: 04-wi-fi-stream-quality
plan: 03
subsystem: scripts-docs
tags: [delay-compare, docs, uat, pacing]
requires: [04-01, 04-02]
provides:
  - "delay-compare.sh options BASE_TOML_EXTRA, NEW_TOML_EXTRA, REPORT_ONLY, SETTINGS"
  - "CrossLanguagePayloadSizeTest tying 1380 across Python and Swift"
  - "Pacing documentation (README Wi-Fi section, example config, server docstring, CLAUDE.md) and 04-UAT.md"
affects: []
key-files:
  created:
    - .planning/phases/04-wi-fi-stream-quality/04-UAT.md
  modified:
    - client/scripts/delay-compare.sh
    - server/tests/test_wire_golden.py
    - server/capture-streamd.py
    - server/config.example.toml
    - README.md
    - CLAUDE.md
key-decisions:
  - "Pacing cost is recorded, not gated: REPORT_ONLY keeps exit 0 when the paced side reads higher"
requirements-completed: [WIFI-01, WIFI-02, WIFI-03, WIFI-04, WIFI-05]
status: complete
commits: 3
plan_head_before: 878f0fe8520308a94b039b92a54c1d38dd0fedff
actuals:
  tokens: 14000
  tasks: 3
  commits: 3
---

# Phase 4 Plan 03: Scripts, docs, final runs and UAT Summary

The delay script can now compare pacing on against pacing off with one binary, the 1380-byte slice size is tied across Python and Swift by a test, pacing is documented where an operator looks, and the owner's Wi-Fi procedure is in `04-UAT.md`.

## Commits

- ee57216 feat(04-03): compare pacing on and off in delay-compare.sh and tie the 1380 payload size across languages
- 7c7fe70 docs(04-03): document pacing in the README, example config, server docstring and CLAUDE.md
- b0e6419 docs(04-03): record the final runs and the owner's Wi-Fi procedure in 04-UAT.md

## What changed

- `delay-compare.sh`: `BASE_TOML_EXTRA` and `NEW_TOML_EXTRA` append one line to the demo server config for the baseline and new runs; `REPORT_ONLY` keeps a difference above the margin from setting exit 1 (the row says so); `SETTINGS` selects `off`, `on` or both and exits 2 on any other word. With none set the script is as before. The header documents the pacing invocation and the expected 3 to 4 ms.
- `CrossLanguagePayloadSizeTest`: reads `Protocol.swift` for `static let videoPayloadSize = N`, asserts N equals `VIDEO_PAYLOAD`, `MAX_DATAGRAM - VIDEO_HEADER.size` and 1380; a second test shows the pattern rejects a non-numeric value and a different name.
- Server docstring: only three lines added, saying `capture_us` is stamped when the frame is read so delay figures include pacing and that the wire format is unchanged. `git diff` of `server/capture-streamd.py` for this plan shows only those lines.
- `server/config.example.toml`: `pace = true`, `pace_fraction = 0.25`, `pace_burst = 4`, before the first `[modes.*]` table; it loads and passes `validate_config`. Limits stated match `validate_config`: `pace_fraction` above 0 and at most 0.9, `pace_burst` 1 to 64, boolean `pace`.
- README: three config rows, a `### Wi-Fi` section (what pacing does and costs, at least 1 ms between groups, `pace_fraction` gives more and smaller groups, delay now includes pacing, `pace = false` and the restart command, the demo's start-up drops, `dropped` against `incomplete`, the five-step probe procedure), and two cross references.
- `CLAUDE.md`: 37 lines. One-frame slot exception, pacer thread and shutdown order, injected clock tests, four-way tie, delay includes pacing, `FrameAssembler` fallback, exit 77 rule, `pace_evidence.py`. `.claude/CLAUDE.md` not touched.

## Final runs (this Mac; UDP 47101 and 47102 were free, checked with lsof before each)

- pace_evidence: exit 0. Paced spread 4.30 to 4.40 ms (planned 4.17), unpaced 0.60 to 0.70 ms, 16 and 21 frames dropped by the pacer at start-up, pacer CPU on minus off +1.4 and -1.6 percent of one core (noise). The 04-01 figure of 14 percent is superseded by the `PACE_SPIN = 0.00005` change.
- e2e-reconnect: exit 0, steps 1, 2, 2b, 3 and 4 PASS.
- pacing delay comparison: exit 0 (report-only). Baseline 2 ms, paced 6 ms, difference 4 ms, new higher in 3 of 3 rounds in both passes. Recorded as the pacing cost, not gated.
- Python suite under `-X dev -W error`: 191 tests, OK, no skips.
- `tools/smoke.sh`: exit 0 with the default config (303 complete, 17 incomplete, spread 4.3 ms, delay 4.6 ms) and with `pace = false` (321 complete, 0 incomplete, spread 0.7 ms, delay 1.1 ms).
- `swift build -c release && swift test && swift test --sanitize=thread`: exit 0, 116 tests in each test run, 1 skipped (opt-in benchmark), no ThreadSanitizer warning.

## Deviations from Plan

None. The plan's first-task verify ran with its short settings (`ROUNDS=2 RUN_SECONDS=12`, difference 4 ms, exit 0), and the longer default-length run was repeated in Task 3 as the plan allows. The pacer CPU figure in the README is the re-measured one, not 04-01's.

## Known Stubs

None.

## Threat Flags

None. No process this plan did not start was signalled; no 77 occurred.

## Self-Check: PASSED

Commits ee57216, 7c7fe70 and b0e6419 exist; `04-UAT.md` carries the three status lines, the owner procedure and the 3 ms decision rule.
