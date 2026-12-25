---
phase: 01-test-and-ci-foundations
reviewed: 2026-11-29T00:00:00Z
depth: standard
files_reviewed: 22
files_reviewed_list:
  - server/capture-streamd.py
  - server/tests/__init__.py
  - server/tests/loader.py
  - server/tests/test_config.py
  - server/tests/test_custom_mode.py
  - server/tests/test_ports.py
  - server/tests/test_split_frames.py
  - server/tests/test_wire_golden.py
  - tools/probe.py
  - tools/smoke.sh
  - .github/workflows/ci.yml
  - client/Package.swift
  - client/Sources/CaptureStream/FrameAssembler.swift
  - client/Sources/CaptureStream/VideoPipeline.swift
  - client/Sources/CaptureStream/StreamStats.swift
  - client/Sources/CaptureStream/StreamClient.swift
  - client/Tests/CaptureStreamTests/FrameAssemblerTests.swift
  - client/Tests/CaptureStreamTests/LinkTests.swift
  - client/Tests/CaptureStreamTests/SplitHostTests.swift
  - client/Tests/CaptureStreamTests/StreamStatsTests.swift
  - client/Tests/CaptureStreamTests/WireTests.swift
  - client/Tests/CaptureStreamTests/Fixtures/README.md
findings:
  critical: 0
  warning: 4
  info: 5
  total: 9
status: issues_found
---

# Phase 01: Code Review Report

**Reviewed:** 2026-11-29
**Depth:** standard
**Files Reviewed:** 22
**Status:** issues_found

## Summary

Verified by execution on macOS (Python 3.12, Xcode 27): the 37 Python tests pass under `-X dev -W error`, `tools/smoke.sh` exits 0 in about 5 s and leaves no ffmpeg behind, and `swift test` runs 28 tests with 0 failures. Not verified: Python 3.11, Ubuntu bash, and the pinned `macos-15` / Xcode 16.4 toolchain. The local toolchain is Xcode 27.

Both extractions preserve behaviour:
- `split_frames` is the old loop body verbatim. The search logic, the `del buf[:start]` trimming and the frame_id increment per frame are unchanged. The only difference is that every complete frame in a chunk is copied out before the first is sent (IN-01).
- `FrameAssembler.add` has the same guards, the same skipped-count arithmetic (computed before `lastShown` is updated) and the same partial purge, in the same order. `handle` still adds video bytes first, then dropped frames, then decodes.

No critical findings. The warnings are a crash path the new tests could have pinned, a timing-dependent test, missing job timeouts, and port selection in smoke.sh.

## Warnings

### WR-01: FrameAssembler traps on an out-of-range slice index when a later packet declares a larger count than the first

**File:** `client/Sources/CaptureStream/FrameAssembler.swift:25-28`
**Issue:** The bounds guard checks `packet.index < packet.count` using the current packet's count. The array was sized from the first packet seen for that frame ID. Failure scenario: packet A is (id 5, idx 0, count 2) and packet B is (id 5, idx 3, count 4). B passes the guard, then `frame.slices[3]` indexes a 2-element array and traps (process crash). Any LAN host can send this UDP datagram to the client's video port. The code is pre-existing and was moved verbatim, but it is now an isolated unit that the new tests do not cover.
**Fix:**
```swift
guard packet.frameID > lastShown, packet.index < packet.count else { return nil }
var frame = partials[packet.frameID] ?? Partial(...)
guard packet.index < frame.slices.count, frame.slices[packet.index] == nil else { return nil }
```
Also consider rejecting `packet.count != frame.slices.count`. Add a test for this case. If Phase 1 must not change behaviour, pin the crash by documenting it and fix it in the next phase.

### WR-02: testMedianVideoDelay depends on wall-clock timing

**File:** `client/Tests/CaptureStreamTests/StreamStatsTests.swift:32-42`
**Issue:** `setClockOffset` is computed from `nowMicros()`, and `frameShown` then re-reads the real clock. Each recorded delay is `delayMs + (elapsed time between the two calls)`. The median is the sample with a nominal 20 ms, so it is the third sample and carries its own elapsed error. If the runner stalls for more than 5 ms between those two calls, the assertion `accuracy: 5` fails. A loaded `macos-15` VM, or the TSan job, can do that, and the failure would be intermittent. `snapshot()` also uses the real `Date()` here.
**Fix:** Inject the clock, as was done for `now` on `reset`/`snapshot`. Add a `nowMicros` parameter to `frameShown` and `audioReceived`, or a stored clock closure. Alternatively use the exact sorted-median semantics with the clock offset set once and widen the tolerance to 50 ms or more.

### WR-03: CI has no job timeouts, and push plus pull_request both trigger every run

**File:** `.github/workflows/ci.yml:3-5, 14, 31`
**Issue:**
1. Neither job sets `timeout-minutes`. `smoke.sh` has no overall bound: `probe.py` can block, for example in `create_connection` (5 s timeout) or the control-thread write, and macOS has no `timeout(1)`. A hang would hold the runner for the 6 h default.
2. `on: push:` and `on: pull_request:` with no branch filter run the whole matrix twice for every commit on a PR branch. On macOS runners that is expensive.
**Fix:**
```yaml
on:
  push:
    branches: [main]
  pull_request:
jobs:
  server:
    timeout-minutes: 10
  client:
    timeout-minutes: 30
```
Optionally add `concurrency: { group: ci-${{ github.ref }}, cancel-in-progress: true }`.

### WR-04: smoke.sh picks TCP-bound ports and reuses them as UDP ports, with a check-then-use race

**File:** `tools/smoke.sh:34-43, 70-71`
**Issue:** The helper binds three TCP sockets (`socket.socket()` defaults to SOCK_STREAM) and closes them. Two of the numbers are then used by `probe.py` as UDP ports, which have a separate namespace. A free TCP port is not proven free for UDP. Between the helper exiting and the server or probe binding there is also a window in which another process can take the port. `probe.py` binds `""` (all interfaces), so a conflict surfaces only as a `bind` traceback, and the whole run reads as a smoke failure. Failure scenario: a flaky CI run, or a developer machine running the real app (which holds UDP 47101/47102 or random ports).
**Fix:** Pick the video and audio ports with `socket.SOCK_DGRAM`. Pick the control port with SOCK_STREAM. For example:
```python
kinds = [socket.SOCK_STREAM, socket.SOCK_DGRAM, socket.SOCK_DGRAM]
socks = [socket.socket(socket.AF_INET, k) for k in kinds]
```
Keep a bounded retry around the probe invocation if flakiness appears.

## Info

### IN-01: split_frames now copies every frame in a chunk before the first is sent

**File:** `server/capture-streamd.py:71-92, 196-198`
**Issue:** The old code sent each frame before slicing the next. The new code materialises the full list first, so a 256 KiB read holding several frames delays the first send by the cost of the copies. Memory also briefly doubles for that chunk. This is negligible and the output and ordering are identical. If `_send_frame` ever raised a non-OSError exception, the remaining frames would already have been dropped from `buf`; today the loop would die anyway. Consider making `split_frames` a generator that trims `buf` lazily if latency parity matters.

### IN-02: smoke.sh stops the server with SIGTERM, which skips Streamer.stop

**File:** `tools/smoke.sh:17-24`
**Issue:** The server has no SIGTERM handler, so `kill` terminates Python immediately. The ffmpeg child runs in its own session (`start_new_session=True`) and is only stopped if the probe's `bye` was processed first. In the race, or when the probe crashes, ffmpeg survives until its pipes break (EPIPE on the closed stdout or audio pipe). I saw no leftover process in the normal path. On a failing path, a stray `-re` demo ffmpeg can linger briefly. A comment says it "Always stops what it started", which is slightly overstated. The fix is to wait or poll for the server to exit after `bye`, or to `pkill -P` or `killpg` the recorded ffmpeg.

### IN-03: smoke pass criterion is weak

**File:** `tools/probe.py:122`
**Issue:** `ok = bool(complete) and bool(audio_seqs)` passes with one complete frame and one audio packet. A regression where most frames are incomplete, audio has many gaps, or the control `messages` contain an `error` still exits 0. This is acceptable for a foundation smoke test, but note it. A cheap tightening is to require a minimum, for example at least 0.5 times the expected fps times seconds.

### IN-04: StrictTestCase leak detection is silent outside `-X dev`, and replaces the global unraisable hook permanently

**File:** `server/tests/loader.py:10-11, 24-29`
**Issue:**
1. ResourceWarnings are ignored by default. Plain `python -m unittest` (without `-X dev` or `-W error`) never triggers the leak check, so a local run is weaker than CI.
2. `sys.unraisablehook` is overwritten at import and never restored, so it also swallows unraisable exceptions unrelated to the tests.
3. `run()` discards `super().run()`'s return value.
4. `load_module` re-executes the server and probe modules in every test file.
**Fix:** Add `warnings.simplefilter("always", ResourceWarning)` in the module, save and restore the hook, and `return` the result of `super().run`. Document the `-X dev` requirement in the README or CLAUDE.md test command.

### IN-05: CI toolchain not verified, and Python 3.11 not exercised locally

**File:** `.github/workflows/ci.yml:15-18, 35-36`
**Issue:** The client is pinned to `macos-15` (Xcode 16.4) but was only built here with Xcode 27 and Swift 6.4. The in-file comment already hedges on this. `@testable import` of an executable target, `Bundle.module` resources, and `@MainActor` XCTestCase all behave the same on Swift 6.1 as far as I know, but that is unverified, and the first PR run is the first real check. Likewise the `-X dev -W error` unit step was run only on Python 3.12; 3.11 and 3.13 run for the first time in CI. Treat the first CI run as the verification and be prepared to select a newer Xcode.

---

_Reviewed: 2026-11-29_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: standard_
