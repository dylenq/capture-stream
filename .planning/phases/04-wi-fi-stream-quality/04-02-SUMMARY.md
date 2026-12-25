---
phase: 04-wi-fi-stream-quality
plan: 02
subsystem: client
tags: [swift, frame-assembly, stats, overlay, log-stats]
requires:
  - phase: 03-client-reliability
    provides: FrameAssembler rules (8 partials, eviction order, resync, capped skip)
provides:
  - Frames lost to missing packets counted apart from dropped frames, in the overlay and the --log-stats line
  - Single-buffer frame assembly with a per-slice fallback
affects: [04-03]
actuals:
  tokens: 9600
  tasks: 3
  commits: 3
  # commits counted by hand: the other executor committed 4ce1699 (04-01) between mine, so rev-list from the base would read 4
status: complete
key-files:
  created:
    - client/Tests/CaptureStreamTests/FrameAssemblerPackedTests.swift
    - client/Tests/CaptureStreamTests/PackedFrameDecodeTests.swift
  modified:
    - client/Sources/CaptureStream/Protocol.swift
    - client/Sources/CaptureStream/FrameAssembler.swift
    - client/Sources/CaptureStream/StreamStats.swift
    - client/Sources/CaptureStream/VideoPipeline.swift
    - client/Sources/CaptureStream/Views.swift
    - client/Sources/CaptureStream/StreamClient.swift
    - client/Tests/CaptureStreamTests/StreamStatsTests.swift
    - client/Tests/CaptureStreamTests/VideoPipelineTests.swift
    - client/Tests/CaptureStreamTests/WireTests.swift
key-decisions:
  - "Opt-in benchmark lives in FrameAssemblerPackedTests.swift (a second class), because a separate file is not in files_modified"
  - "No maxPackedSlices cap; the 45,219,840-byte bound is documented and tested instead"
---

# Phase 4 Plan 02: Incomplete-frame count and single-buffer assembly Summary

Frames lost to missing packets now show next to local drops (WIFI-05), and each frame is assembled in one buffer with no per-packet array copy (WIFI-04). Wire format v1 is unchanged.

## Outcome

WIFI-04 is "single-buffer assembly and no per-packet array copy". The join alone was not the cost: most of the gain is removing the copy-on-write of the slice array on every packet. It saves CPU on the video queue, not delay.

Commits (one per task):
- e39a84d feat(04-02): count frames lost to missing packets apart from dropped frames
- 52a717d perf(04-02): assemble each video frame in one buffer with a per-slice fallback
- 2ff51c6 feat(04-02): show incomplete frames in the overlay and the --log-stats line

## New text

Overlay (`Snapshot.lossText`, pinned in `StreamStatsTests.testLossTextAndLogLineFormat`):

    dropped 3/s, 120 total · incomplete 2/s, 80 total

`--log-stats` line (`Snapshot.logLine`, same test; `metalfx` suffix still appended by the caller):

    fps 59.9  mbps 44.5  dropped 3 (120 total)  incomplete 2 (80 total)  video 5ms  audio -  gaps 1  skips 0

`testLogLineKeepsTheFieldsTheScriptsParse` pins what `delay-compare.sh` (` video NNms`) and `e2e-reconnect.sh` (`fps`, then a number above 0) read. Incomplete is only reported when a later frame completes, so it does not move during a total outage.

## Memory bound

Worst case for partial frames: 8 partials x 4096 slices x 1380 bytes = 45,219,840 bytes (about 45 MB), zero-filled pages not resident until written. Stated in the `FrameAssembler` doc comment; held by `testEightPartialsClaiming4096SlicesStayWithinTheBound` (12 forged 4096-slice first packets leave exactly 8 partials, and the product is asserted to equal 45,219,840).

## Benchmark (opt-in, skipped by default)

`FRAME_BENCH=1 swift test -c release -Xswiftc -enable-testing --filter FrameAssemblerBenchmark`, median per frame including all `add` work, in-order packets:

| Frame | Packed (1380 B slices) | Per-slice fallback (1379 B slices) |
|-------|-----------------------:|-----------------------------------:|
| 40 slices | 6.9 us | 13.6 us |
| 100 slices | 17.2 us | 37.8 us |
| 220 slices | 35.1 us | 71.9 us |

The per-slice column is the new fallback code, which also avoids the per-packet array copy. The old code's figure (161.6 us for 100 slices) comes from the research and was not re-measured here, since the old assembler is no longer in the tree.

## Mutation checks (each reverted; `git status --short` showed no client changes afterwards)

1. Every frame forced down the fallback path (`fits` returns false): fails `testInOrderFrameIsPackedAndTrimmed`, `testDuplicateIsIgnoredFirstCopyWinsAndStaysPacked`, `testFrameOf4096SlicesInReverseOrderCompletes`, `testBreakInTheMiddleKeepsSlicesAlreadyReceived`, `testCountMismatchAndBadIndexAreIgnoredOnAPackedFrame` and the packed-count assertion of the 400-frame oracle test.
2. A short non-last slice allowed to stay packed (`length <= 1380`): fails `testBreakInTheMiddleKeepsSlicesAlreadyReceived` and `testFourHundredRandomFramesMatchThePerSliceOracle` (wrong bytes). A bound-breaking mutation (copying a slice longer than 1380 into the buffer) was not run on purpose, since it would write out of bounds.
3. `stats.addIncompleteFrames(done.incomplete)` deleted: fails `VideoPipelineTests.testIncompleteFrameReachesStatsAndLogLine`.
4. `mbps` moved before `fps` in the log line: fails `testLogLineKeepsTheFieldsTheScriptsParse` and `testLossTextAndLogLineFormat`. (A first, cruder variant that also broke the format arguments failed the same tests.)

## Final gate

`swift build -c release && swift test && swift test --sanitize=thread`: exit 0. 116 XCTests in each test run, 0 failures, 1 skipped (the opt-in benchmark, no FRAME_BENCH). The real-decode tests, including the new `PackedFrameDecodeTests`, ran and were not skipped on this Mac. No "WARNING: ThreadSanitizer" line. Baseline before this plan was 94 tests in the research's count; 25 existing `FrameAssemblerTests` cases pass unmodified and that file has no diff.

## Deviations from Plan

**1. [Rule 3 - Blocking] Benchmark placed in FrameAssemblerPackedTests.swift.** A separate `FrameAssemblerBenchmark.swift` is not in `files_modified`, so the opt-in class sits at the end of the packed-tests file.

**2. [Plan amendment 1] Layout indicator.** `FrameAssembler` has `isPacked(_:)`, `packedFrames` and `fallbackFrames` (internal, read-only outside, updated only on the video queue; one increment per completed frame). Tests use them to tell the packed path from the fallback.

**3. Test-expectation fix.** The eight-partials test expects `incomplete == 20` (12 evicted plus the 8 still partial when frame 21 completes), not the research's 12; the research figure counted only the evicted ones.

No Views constraint needed relaxing: the overlay has no fixed width or line limit.

## Known Stubs

None.

## Threat Flags

None. T-04-05 to T-04-08 are mitigated as planned: index checked below count before any write; a non-last slice must be exactly 1380 bytes and the last 1 to 1380, so every write ends inside `count x 1380`; count mismatch is rejected before `store`; the partial is mutated in the dictionary.

## Self-Check: PASSED

Files and commits e39a84d, 52a717d, 2ff51c6 exist; tests above pass.
