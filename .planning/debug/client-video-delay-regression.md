---
status: diagnosed
trigger: "Measured video-delay regression of the branch's macOS client against the installed app on the owner's real server (1080p60, Wi-Fi): +12 ms with upscaling, +5 ms without"
created: 2026-11-29T23:00:00+05:30
updated: 2026-11-29T23:30:00+05:30
---

## Current Focus

hypothesis: REFUTED. The Metal completion handler's hop to the video queue is not the cause. The installed "OLD" app is the v0.3.0 build (commit 3d3da0d) and has no upscaler or sharp-pixel GPU path at all, so the brief compared a no-GPU build against GPU builds.
test: like-for-like rows (main built today, 3d3da0d built today, installed app, branch HEAD) interleaved on the real server.
expecting: the +12 / +5 ms is the GPU pass itself (MetalFX about 6-8 ms, nearest-neighbour about 4 ms), present in every build that has the feature.
next_action: none; no display-lock change made (task conditional on the hypothesis holding).

## Symptoms

expected: branch client shows frames about as fast as the installed one (12-14 ms at 1080p60 on Wi-Fi)
actual: 25-27 ms with `--upscale`, 17-18 ms with `--no-upscale` (saved scalingFilter = sharp)
errors: none
reproduction: `--connect 192.168.1.9 --mode 1080p60 --log-stats`, medians of the per-second `video NNms` after 4 s
started: measured 2026-11-29 by the orchestrator

## Eliminated

- hypothesis: the `queue.async` hop in the Metal completion handler waits for the video queue's `recv` loop and adds the delay
  evidence: temporary build timestamps handler entry and the moment the hopped block runs: median 0.03 ms, p90 1-3 ms, max about 7 ms per 120 frames (MetalFX), p90 0.05 ms (nearest). Cannot produce +8 to +12 ms at the median.
  timestamp: 2026-11-29

## Evidence

- timestamp: 2026-11-29
  checked: strings and file date of /Applications/Capture Stream.app binary
  found: no "upscale", "MetalFX", "sharpen", "scalingFilter" strings; built 22 Nov 00:19 +0530 = commit 3d3da0d "Version 0.3.0", before MetalFX (cc0a73b, 01:22). A build of 3d3da0d made today is 634976 bytes against 629488 for the installed one.
  implication: the installed app ignores `--upscale` and never touches the GPU. OLD vs NEW with upscaling compares different features.
- timestamp: 2026-11-29
  checked: main (88830dc, which has the upscaler, before the Phase 3 and 4 client work) built today, `--upscale` row, interleaved with the installed app
  found: installed 10-13 ms, main-built 18-20 ms, branch 19-21 ms
  implication: the GPU pass costs about 8 ms; the branch is about 1-2 ms above main.
- timestamp: 2026-11-29
  checked: temporary instrumentation in main-built and branch builds, last packet of a frame to frameShown (no clock offset involved)
  found: main 9.0-10.8 ms median, branch 10.3-11.7 ms median, so about +1.2 ms real; the clock offsets agreed within drift
  implication: the clock-offset change (pong stamped on a private queue) is not the source of the difference; the real extra latency is about 1 ms.
- timestamp: 2026-11-29
  checked: `--no-upscale` with scalingFilter sharp and window larger than the frame vs scalingFilter smooth, branch build
  found: sharp 16 ms (nearest GPU pass, 4 ms) against smooth 12 ms (no GPU)
  implication: the owner's +5 ms row is the nearest-neighbour pass, which the installed app does not have.

## Resolution

root_cause: baseline mismatch. The installed app predates the GPU paths (MetalFX upscaling, sharp-pixel nearest scaling); the branch's measured excess is the GPU pass itself. The Phase 3 hop adds about 1 ms at most.
fix: none applied to display code. Added `rtt` as the last `--log-stats` field (commit 981cb99).
verification: 64 interleaved 16 s runs on the real server (8 rounds; up and sharp rows main-built vs branch, smooth row installed v0.3.0 vs 3d3da0d-built vs main-built vs branch). Stable-run medians: up main 20 / branch 20-25; sharp main 15.5-19 / branch 17-21; smooth installed 13-20 / branch 14-21. About half of all runs of every build fell in a bad link period (branch 12 of 24, main-built 14 of 23, 3d3da0d-built 5 of 8, installed 3 of 8); branch bad runs show rtt 20-373 ms medians against 8-28 ms in good ones.
files_changed: [client/Sources/CaptureStream/StreamStats.swift, client/Sources/CaptureStream/StreamClient.swift, client/Tests/CaptureStreamTests/StreamStatsTests.swift]
