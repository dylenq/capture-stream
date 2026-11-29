---
phase: 01-test-and-ci-foundations
verified: 2026-11-29T17:30:00Z
status: passed
score: 4/4 must-haves verified
behavior_unverified: 0
human_verification:
  - test: "Push the branch (or open a PR) and watch the CI workflow"
    expected: "Jobs server (Python 3.11 and 3.13) and client (macos-15) are green; the ThreadSanitizer step may be red (continue-on-error until Phase 3)"
    why_human: "Per D-21 nothing is pushed, so a green GitHub run cannot be observed. Action versions (checkout@v7, setup-python@v7), runner images and the Xcode version on macos-15 are unproven until a real run."
---

# Phase 1: Test and CI Foundations Verification Report

**Phase Goal:** Every later fix can land with an automated test, and every push is checked by CI
**Status:** human_needed (all locally checkable criteria pass; the GitHub run is pending the owner's push)
**Re-verification:** No

## Observable Truths

| # | Truth (ROADMAP SC) | Status | Evidence |
|---|---|---|---|
| 1 | `python3 -m unittest discover server/tests` passes and covers splitter, `custom_mode`, port validation, config | VERIFIED | Both `python3 -m unittest discover server/tests` and `python3 -X dev -W error -m unittest discover -s server/tests -t server` ran 37 tests, OK. Files: test_split_frames (14), test_custom_mode (9), test_config (6), test_ports (4), plus test_wire_golden. |
| 2 | `swift test` passes and covers packet parsing, reassembly, stats, host/port parsing | VERIFIED | `swift build -c release` completes. `swift test` ran 28 XCTest tests, 0 failures, across WireTests, FrameAssemblerTests, StreamStatsTests, SplitHostTests and LinkTests. |
| 3 | Changing a header field offset makes a test fail | VERIFIED | Mutation on a copy in the scratchpad. Server: changed `VIDEO_HEADER` to `!2sBBHIHQ`, giving 1 failure and 2 errors in the Python suite. Client: moved the video `index` offset 8 to 6 in Protocol.swift, giving `WireTests.testVideoFixtureFields` failing (772 != 261). Repo untouched: `git status --short` shows only the pre-existing untracked `.planning/state.json`, and `git diff --stat` is empty. |
| 4 | CI runs Python tests, `--demo` smoke and Swift build and tests, on push and PR | VERIFIED (locally); GitHub green is a human item | `.github/workflows/ci.yml` triggers on `push` and `pull_request`. It runs py_compile, the same unittest command as above, `tools/smoke.sh` after installing ffmpeg, and `swift build -c release` and `swift test` on macos-15. A TSan step is `continue-on-error`, as accepted. `tools/smoke.sh` ran locally with exit 0: 317 complete frames, 0 incomplete, 63.4 fps, audio 0 gaps. |

**Score:** 4/4 truths verified (0 behavior-unverified)

## Key Artifacts and Wiring

| Artifact | Status | Details |
|---|---|---|
| `client/Tests/CaptureStreamTests/Fixtures/{video,audio}_packet.bin` | VERIFIED | The Python golden test (server and probe `pack()` match the fixture bytes) and the Swift WireTests (parser reads the same files) both use them. This is the shared link behind TEST-04. |
| `server/tests/test_wire_golden.py` | VERIFIED | Also ties the real `_send_frame` pack call site to the layout. The mutation confirmed it bites. |
| `client/Sources/CaptureStream/Protocol.swift` | VERIFIED | Parser offsets pinned by the fixture test. |
| `tools/smoke.sh`, `tools/probe.py` | VERIFIED | Smoke runs end to end and exits 0. The probe exit status is checked. |
| `.github/workflows/ci.yml` | VERIFIED (static) | Commands match the ones that pass locally. |

## Requirements Coverage

| Requirement | Plan | Status | Evidence |
|---|---|---|---|
| TEST-01 | 01-02 | SATISFIED | Server unittest suite as in SC1. |
| TEST-03 | 01-01 | SATISFIED | Swift suite as in SC2. |
| TEST-04 | 01-01, 01-03 | SATISFIED | Both mutations fail a test. |
| TEST-05 | 01-03 | SATISFIED locally | Workflow present and its commands pass locally; the GitHub run is pending. |

No orphaned requirements. REQUIREMENTS.md maps exactly TEST-01, 03, 04 and 05 to Phase 1, and every ID is claimed by a plan. TEST-02 belongs to Phase 2.

## Anti-Patterns

None blocking. I did not run a full debt-marker scan beyond the checks above. The suites pass under `-X dev -W error`. No stray `capture-streamd` or swift processes were left running.

## Known and Accepted (not counted)

- Nothing is pushed (D-21).
- The TSan CI step is non-blocking until Phase 3.
- The port tests pin today's unvalidated behaviour (SRV-03 comes in Phase 2).
- Commit 42cfe08 mixes plans 01-01 and 01-02.
- `.planning/state.json` is untracked and not part of this phase.

## Human Verification Required

### 1. Green GitHub Actions run

**Test:** Push the branch or open a PR.
**Expected:** The `server` matrix (3.11 and 3.13) and the `client` job pass. The TSan step is allowed to fail.
**Why human:** Needs the remote. Action versions (checkout@v7, setup-python@v7), apt ffmpeg on ubuntu-24.04, and whether the macos-15 default Xcode builds the app are only provable by a real run. The workflow has a comment with an Xcode fallback.

## Gaps Summary

No gaps. The only open item is the GitHub run.

_Verified: 2026-11-29_
_Verifier: Claude (gsd-verifier)_

## Human Verification Result

Completed 2026-11-29 after the owner approved pushing the branch. Pull request #1, workflow run 46260011962: `server (3.11)` passed in 33 s, `server (3.13)` passed in 28 s, `client` on `macos-15` with the default Xcode passed in 1 m 4 s. Recorded in `01-UAT.md`.
