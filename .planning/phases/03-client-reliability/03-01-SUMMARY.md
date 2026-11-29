---
phase: 03-client-reliability
plan: 01
subsystem: client
tags: [swift, concurrency, threadsanitizer, framereassembly, metal, ci]
requires: []
provides:
  - VideoPipeline.queue confinement, generation and sequence checks, frameHook and showHook seams
  - Bounded, restart-aware FrameAssembler with Completed.incomplete
  - InFlightCounter and FrameUpscaling seam, GPU cap of 2
  - StreamStats.framesShownTotal on OSAllocatedUnfairLock
  - Blocking ThreadSanitizer CI step
affects: [03-03]
tech-stack:
  added: []
  patterns: [single serial queue owns pipeline state, generation token for deferred work, locked result box for a foreign-thread callback]
key-files:
  created:
    - client/Tests/CaptureStreamTests/VideoPipelineTests.swift
    - client/Tests/CaptureStreamTests/UpscalerGateTests.swift
  modified:
    - client/Sources/CaptureStream/UDPReceiver.swift
    - client/Sources/CaptureStream/VideoPipeline.swift
    - client/Sources/CaptureStream/FrameAssembler.swift
    - client/Sources/CaptureStream/StreamStats.swift
    - client/Sources/CaptureStream/Upscaler.swift
    - client/Sources/CaptureStream/StreamClient.swift
    - client/Tests/CaptureStreamTests/FrameAssemblerTests.swift
    - client/Tests/CaptureStreamTests/StreamStatsTests.swift
    - .github/workflows/ci.yml
decisions:
  - "VideoToolbox output handler only fills a locked box; the video queue reads it after DecodeFrame returns (flags must stay empty)"
  - "Busy GPU is checked before upscale is called, so a busy frame is shown raw without touching the status text"
  - "FrameUpscaling protocol lets tests stand in for the GPU; showHook lets tests observe what reaches the display"
metrics:
  tasks: 3
  files: 11
status: complete
actuals:
  tokens: 40000
  tasks: 3
  commits: 3
plan_head_before: 5d9a01d7c59f6ec0062ba3808932f47d9bbe9bf7
plan_head_after: 396638ee4c99db68b8d5610d59d0a80d1df58373
---

# Phase 3 Plan 01: Video pipeline races and bounds Summary

The video pipeline now has one owner queue for reassembly, decoder and renderer state, the reassembler cannot trap or grow past 8 partials, the GPU is capped at 2 frames with a raw-frame fallback, and a ThreadSanitizer report now fails CI.

## Commits

- a1e4d52 fix(03-01): confine video pipeline state to one serial queue
- c921859 fix(03-01): bound and harden FrameAssembler, heap lock in StreamStats
- 396638e feat(03-01): cap Upscaler in-flight frames at 2 and block CI on data races

## Verification

- `swift build -c release`, `swift test`, `swift test --sanitize=thread` all pass: 77 tests, 0 failures, 0 skipped on this Mac (the real-decode test ran because a decoder exists here; it skips with a message naming A3 when VideoToolbox cannot make a session).
- ThreadSanitizer log of the fixed tree: exit 0, `grep -c "WARNING: ThreadSanitizer"` prints 0.
- Race detection evidence: the stress shape (packets on a private serial queue, `reset` from `concurrentPerform` threads) run against the pre-plan tree (`git archive 5d9a01d`, scratch at `/private/tmp/claude-501/-Users-dylenquyn-Documents-capture-stream/b0153d37-5db9-4dbe-8441-1172c32d408b/scratchpad/phase3-race`) exits 1 with 39 reports, including:
  ```
  WARNING: ThreadSanitizer: Swift access race (pid=508)
    Modifying access of Swift variable at 0x000109d0e120 by thread T11:
      #0 VideoPipeline.handle(_:) VideoPipeline.swift
    Previous modifying access of Swift variable at 0x000109d0e120 by thread T8:
      #0 VideoPipeline.reset(width:height:) VideoPipeline.swift
  SUMMARY: ThreadSanitizer: Swift access race VideoPipeline.swift in VideoPipeline.handle(_:)
  ```
  (also `data race ... FrameAssembler.reset()` against `FrameAssembler.add` at FrameAssembler.swift:31). The committed test cannot run against the old tree (no `queue` or `frameHook`), so the scratch used an equivalent old-API test.
- Mutation checks, each reverted (`git status --short` clean of source changes afterwards):
  - `maxPartials = 8` changed to 100000: `testAtMostEightPartialsAndEvictionOrder` failed ("frame 1 should be evicted" and so on).
  - Count-mismatch guard `frame.slices.count == packet.count` removed: the test process died with `Fatal error: Index out of range` (signal 5) in the FrameAssemblerTests run, which includes `testCountMismatchRejectedWithoutTrapping`.
  - Busy branch disabled (`if false && upscaler.isBusy`): `testBusyUpscalerShowsRawFrameWithoutCallingIt` failed ("a busy GPU must not be asked to take another frame": 1 is not equal to 0).
- Real run against the demo server: release binary, `python3 server/capture-streamd.py --demo` with a temp config on a free loopback control port, `CaptureStream --connect 127.0.0.1:<port> --mode 720p60 --log-stats`, UDP 47101 and 47102 were free beforehand. About 14 s of stats lines, for example:
  ```
  fps 60.0  mbps 24.9  dropped 0 (8 total)  video -1ms  audio 41ms  gaps 0  skips 11
  fps 61.0  mbps 26.9  dropped 0 (8 total)  video -1ms  audio 32ms  gaps 0  skips 11
  ```
  The first second showed fps 48.6 with 8 dropped frames (stream start); after that fps held at 59 to 61 with no further drops. The video delay reads about 0 ms on loopback (the figure is the median after clock-offset correction, so it can show -1 ms). App and server were stopped by their pids and port 47101 was free afterwards. Upscaling was off in this run, so the Metal hop and GPU cap were not exercised by the app; the before and after delay comparison with upscaling on is plan 03-03's.

## Deviations from Plan

1. [Plan arithmetic] `testWrapAt2To32TakesNormalPath`: the plan says the frame with ID 1 after `UInt32.max - 1` completes with `skipped == 3`; the specified formula (`frameID &- lastShown &- 1`) gives 2, which is also what the researched test asserts. The test asserts 2 and no restart.
2. [Plan amendment 3] The busy decision sits behind a `FrameUpscaling` protocol (conformed to by `Upscaler`) injected through `VideoPipeline.init(upscaler:)`, plus a `showHook` that replaces the display layer in tests. The busy check runs before `upscale` is called, not after it returns false, so a test can assert the GPU was not asked. `present` became internal (not private) so tests can drive it through `queue.sync`. Five seam tests cover busy, no upscaler, idle, older-upscaled-frame-after-raw, and upscaled-frame-after-reset.
3. [Rule 1 - bug found while testing] Adding `upscaler:` and `showHook:` after `frameHook:` in the init made a trailing closure bind to `showHook`, so the stress test silently counted zero completions. The tests now pass `frameHook:` and `showHook:` with labels.
4. Added one extra assembler test, `testBoundaryAtSixHundredHoldsAcrossTheWrap` (600 late, 601 restart in wrapping order), as the plan's behavior list asks for the boundary across the wrap. FrameAssemblerTests now has 19 tests; the ten originals pass unchanged.
5. The plan's automated verify commands pipe into `tail`; they were run with `set -o pipefail` or without the pipe, per the plan-check amendment.
6. `StreamClient.swift` has the single-line change the plan documents (`queue: video.queue`, 1 insertion and 1 deletion). Its line is about 130 characters, over the usual 120, to keep the one-line diff the acceptance criterion asks for.
7. Plan 03-01's Pitfall 1 correction: CLAUDE.md still says the VideoToolbox callback runs on the calling queue; it runs on a VideoToolbox thread and the code now relies only on the documented return-after-callback guarantee. Left for plan 03-03 as instructed.

## Known Stubs

None.

## Threat Flags

None. The new surface (count and index validation, partial cap, generation checks) only narrows what the existing UDP port accepts.

## Self-Check: PASSED

All created files exist and the three commits are in `git log`.
