---
phase: 01-test-and-ci-foundations
plan: 01
subsystem: client-tests
tags: [swift, xctest, wire-format, fixtures, frame-assembler]
requires: []
provides:
  - Swift test target CaptureStreamTests (28 tests)
  - Golden wire v1 fixtures (video_packet.bin, audio_packet.bin)
  - FrameAssembler (extracted from VideoPipeline)
  - StreamStats.reset(now:) / snapshot(now:)
  - StreamClient.split internal
affects: [01-03, phase-3-client-fixes]
tech-stack:
  added: [XCTest]
  patterns: [pure value-type extraction for testability, injectable clock]
key-files:
  created:
    - client/Sources/CaptureStream/FrameAssembler.swift
    - client/Tests/CaptureStreamTests/LinkTests.swift
    - client/Tests/CaptureStreamTests/WireTests.swift
    - client/Tests/CaptureStreamTests/FrameAssemblerTests.swift
    - client/Tests/CaptureStreamTests/StreamStatsTests.swift
    - client/Tests/CaptureStreamTests/SplitHostTests.swift
    - client/Tests/CaptureStreamTests/Fixtures/video_packet.bin
    - client/Tests/CaptureStreamTests/Fixtures/audio_packet.bin
    - client/Tests/CaptureStreamTests/Fixtures/README.md
  modified:
    - client/Package.swift
    - client/Sources/CaptureStream/VideoPipeline.swift
    - client/Sources/CaptureStream/StreamStats.swift
    - client/Sources/CaptureStream/StreamClient.swift
decisions:
  - "Tests import the executable target with @testable; no library target needed (verified)"
  - "SplitHostTests is @MainActor because StreamClient is main-actor isolated"
metrics:
  tasks: 3
status: complete
actuals:
  tasks: 3
  commits: 2
commits: 2
plan_head_before: 41153ca45e26bde2780dc2fbcf544de3634b857b
plan_head_after: 28da4d9
---

# Phase 1 Plan 01: Swift test target and client seams Summary

Swift test target with byte-exact wire v1 golden fixtures, `FrameAssembler` extracted from `VideoPipeline` with unchanged drop rules, and injectable time in `StreamStats`; `swift test` runs 28 tests, all passing (also under `--sanitize=thread`).

## Tasks

| Task | Commit | Notes |
|------|--------|-------|
| 1 Tracer: test target, fixtures, link test | 42cfe08 (see deviation) | fixtures verified byte-exact via xxd |
| 2 FrameAssembler + Wire/assembler tests | ebec7b9 | 7 WireTests, 10 FrameAssemblerTests |
| 3 Stats time injection, split, tests | 28da4d9 | 4 StreamStatsTests, 5 SplitHostTests |

Test counts: LinkTests 2, WireTests 7, FrameAssemblerTests 10, StreamStatsTests 4, SplitHostTests 5 = 28.

Verification: `swift build -c release` and `swift test` pass; mutation check (parseVideo index offset 8 to 9) made `WireTests` fail and was reverted; no sleeps and no Metal/VideoToolbox/socket references in tests. `VideoPipeline.handle` keeps `addVideoBytes` first, then `assembler.add`, `addDroppedFrames(done.skipped)`, `decodeAndShow`; no queue added.

## Deviations from Plan

**1. [Shared-tree race] Task 1 files landed in the plan 01-02 commit.** I staged the Task 1 files, but the concurrent 01-02 executor committed in the shared index before my `git commit` ran, so my staged paths went into `42cfe08 test(01-02): add server test scaffold and extract split_frames`. Content is correct and tracked; there is simply no separate `01-01` commit for Task 1. History was not rewritten (shared tree). The `commits: 2` frontmatter counts only commits that carry my own subject; `git rev-list` over the range reports 5 because it includes plan 01-02 commits.

No other deviations. No stubs. No threat flags.

## Self-Check: PASSED

All created files exist; commits ebec7b9, 28da4d9 and 42cfe08 found in history.
