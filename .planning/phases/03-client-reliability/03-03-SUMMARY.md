---
phase: 03-client-reliability
plan: 03
subsystem: client
tags: [swift, reconnect, network-framework, dispatch-timer, docs]
requires: [03-01, 03-02]
provides:
  - StreamClient as a thin shell over ConnectionMachine (State.reconnecting, showsStream, token-guarded callbacks, control queue and DispatchSourceTimer)
  - "state: <description>" stdout line under --log-stats
  - grey "Reconnecting…" banner; Disconnect enabled while reconnecting
  - corrected CLAUDE.md and ARCHITECTURE.md (VideoToolbox thread, queue ownership)
affects: []
key-files:
  created: []
  modified:
    - client/Sources/CaptureStream/StreamClient.swift
    - client/Sources/CaptureStream/Views.swift
    - client/Sources/CaptureStream/CaptureStreamApp.swift
    - CLAUDE.md
    - .planning/codebase/ARCHITECTURE.md
status: complete
requirements: [CLI-04, CLI-05, CLI-06, CLI-07, CLI-09]
plan_head_before: 64360387efeb297213c790a049429ad207467222
actuals:
  tasks: 2
  commits: 2
---

# Phase 3 Plan 03: StreamClient wiring  Summary

`StreamClient` now only performs the effects `ConnectionMachine` emits: every connection, receive, timer and retry callback carries the attempt token, the connection and 1 s timer run on a private `control` queue, and a lost stream shows the last frame plus a grey "Reconnecting…" banner while it retries.

## Pass A

### Commits

- 7a46960 feat(03-03): drive StreamClient from ConnectionMachine with reconnect banner
- bab6bbd docs(03-03): correct VideoToolbox callback queue and state the video queue ownership rule

(a3dadd1 `test(02)` in the range is another actor's Phase 2 server-test commit, not part of this plan.)

### What changed

- `StreamClient.swift`: `State` gains `reconnecting(Int)` and `showsStream`; `feed(_:at:)` runs `machine.handle`, performs effects, mirrors state, and feeds `.localFailure` for bind or audio errors. `bindReceivers` is idempotent and the video receiver uses `queue: video.queue`. `openConnection` starts on `controlQueue`; state, receive and timer callbacks stamp `systemUptime` there and hop to main with `DispatchQueue.main.async` + `MainActor.assumeIsolated`. Receive loop checks `machine.token == token` and `control === connection` before touching `lineBuffer`. `fatal` read as `(msg["fatal"] as? Bool) ?? false`. Every state assignment goes through `setState`, which prints `state: ...` and `fflush`es under `--log-stats`, only on change. No `Timer.scheduledTimer` left.
- `Views.swift`: `client.state.showsStream` switches views; "Reconnecting…" `Banner` in `.gray` above the warning banner. `CaptureStreamApp.swift`: Disconnect `.disabled(!client.state.showsStream)`.
- `CLAUDE.md` (one-line mention per global rule: VideoToolbox gotcha and threading gotcha corrected, `ConnectionMachine` and control-queue gotcha added, checks command added) and `.planning/codebase/ARCHITECTURE.md` (components, data flow, failure flows, threading table with `control` queue and corrected VideoToolbox row, anti-pattern retitled to the ownership rule). `.claude/CLAUDE.md` untouched.

### Verification

- `swift build -c release`: complete. `swift test`: 77 tests, 0 failures. `swift test --sanitize=thread`: 77 tests, 0 failures, no "WARNING: ThreadSanitizer" line.
- Docs: no remaining "calling (video) queue" or "normally runs on the calling" text (shown with `git diff` in the commit); `CLAUDE.md` is 34 lines.
- Real run (scratch driver, not committed; demo server on a free loopback port with a temp config, app `client/.build/release/CaptureStream --connect 127.0.0.1:<port> --mode 720p60 --log-stats`; UDP 47101/47102 were free first):
  1. Frames flow: `state: connecting`, `state: streaming`, then `fps 60.1 mbps 25.2 dropped 0 (7 total) video 2ms ...`.
  2. Server SIGTERMed: `state: reconnecting(1)` appeared immediately (EOF detected, well inside 4 s), then `reconnecting(2)`, `reconnecting(3)` while the port was dead; app stayed alive.
  3. Server restarted on the same port: `state: streaming` again within 25 s and `fps 60.0 ... video 2ms`; same app pid, no relaunch.
  4. `tools/probe.py 127.0.0.1 --port <port> --video-port <p> --audio-port <p> --seconds 3` took over: `state: failed(Streaming stopped: another client connected)`, and no further `state:` line (no `connecting`, no `reconnecting`) in the 6 s that followed or after the probe exited; app still alive. The server does not log `hello`, so "no further hello" is shown by the absence of any app state change.
  All started pids (server, restarted server, app, probe) were stopped by pid (server SIGTERM first, its recorded children killed after); `kill -0` fails for each and `lsof` shows UDP 47101/47102 free.
- `git diff --stat 64360387 -- server tools` is not empty, but the entries are `server/tests/*` changes from another actor's commit `a3dadd1` (Phase 2 tests), not this plan's. This plan touched nothing under `server/` or `tools/`.

## Deviations from Plan

- [Pass split] Per amendment 3 the e2e script, the delay comparison and their SUMMARY results are pass B. `CLAUDE.md` already points at `client/scripts/e2e-reconnect.sh`, which does not exist until pass B writes it.
- [Rule 1 note] No defect found in `ConnectionMachine`; unchanged.
- Run-time observation: the demo server had to be given about 3 s of dead port before restart; the schedule 0.5/1/2 s produced three `reconnecting(N)` lines, as designed.

## Known Stubs

None.

## Items for pass B (and CI)

First three macos-15 CI log items to read: A1 (OSAllocatedUnfairLock API in the Xcode 16.4 SDK), A2 (pipeline tests on a GPU-less runner), A3 (hardware JPEG decode on the VM; the real-decode test skips if no session can be created).

## Pass B

### Commits

- test(03-03): add end-to-end reconnect script for the client (`client/scripts/e2e-reconnect.sh`)
- test(03-03): add delay comparison script for baseline and new client builds (`client/scripts/delay-compare.sh`)

No client defect was exposed, so no client source or test changed in pass B.

### e2e-reconnect.sh (full)

Demo server on a free loopback port, `pre_start` hook sleeps 12 s on the first start only. Run twice in a row, both exit 0:

```
PASS: step 1: slow pre_start (12 s) survived, streaming after 12s (13s in run 2) with no reconnect or failure state, frames flowing
PASS: step 2: silent server (SIGSTOP) noticed: state: reconnecting(1)
PASS: step 2b: stream back after SIGCONT
PASS: step 3: frames flow again after the server restarted, same app pid
PASS: step 4: takeover reported (state: failed(Streaming stopped: another client connected)), no state change for 6 s
cleanup: every recorded pid is gone
```

After both runs `lsof -iUDP:47101 -iUDP:47102` printed nothing. Negative check: a temporary copy (not committed) restarting the server on `control_port + 1` printed `FAIL: step 3: no 'state: streaming' plus fps above 0 within 25 s of the restart` and exited 1 (not 77); cleanup still left no recorded pid running. Steps 1 to 4 map to CLI-09, CLI-04, CLI-05 and CLI-06. The script exits 77 with a SKIP line if ffmpeg or the app binary is missing, UDP 47101/47102 are in use, or the app prints no `state:` line within 20 s.

### delay-compare.sh

Baseline: `63701ab` (last commit touching client sources before the `(03-01)`/`(03-02)` commits; `git diff 63701ab 3befab2 -- client/Sources` is only the new `ConnectionMachine.swift`), built with `git archive` into the session scratch directory, not the repo. 3 interleaved rounds each (B, N, B, N, B, N), 20 s per run, first 5 s dropped, loopback demo 720p60. Upscaling on = `-upscale YES -upscaleTarget 2x` as argument-domain overrides, and the stats lines showed `metalfx 1280x720 -> 2560x1440` in every on run of both builds, so that row counts.

| row | baseline (median of run medians) | new | baseline spread | margin | result |
|---|---|---|---|---|---|
| upscaling off | 0 ms (runs -0, 0, 1) | 2 ms (2, 2, 2) | 1 ms | 3 ms | +2 ms, within margin |
| upscaling on (2x) | 4 ms (4, 4, 4) | 5 ms (5, 5, 6) | 0 ms | 3 ms | +1 ms, within margin |

Limits, plainly: on loopback the delay reads about -2 to 2 ms (it can go slightly negative from the clock offset) and stats are whole milliseconds, so a difference under the 3 ms margin cannot be told from noise. The new build reads 1 to 2 ms higher in both rows, consistently across rounds; that is inside the margin and is reported, not chased. The comparison would show added queueing of several milliseconds or more; it says nothing about Wi-Fi, a real capture card, a window-size upscale target, or a GPU under load. No repeat was triggered.

### Final gate

`swift build -c release`: complete. `swift test`: 77 tests, 0 failures. `swift test --sanitize=thread`: 77 tests, 0 failures, 0 "WARNING: ThreadSanitizer" lines. `git diff --stat 1ef1634 -- server tools` (HEAD at the start of pass B): empty.

### For the owner (cannot be checked from this Mac)

- Real capture card behaviour (MJPEG from the card, frozen-card warning during a reconnect).
- Real Wi-Fi: reconnect after a Wi-Fi drop and roam, and delay over the air against the baseline.
- Upscaling delay with the "Window size" target in a window larger than the frame, and under real GPU load (the measured row used the fixed 2x target, not a window larger than the frame).
- Sleep and wake of the Mac: the stream should show the reconnect banner and resume.
- macos-15 CI log items A1, A2, A3 listed above.

### Deviations

- [Scripts] `pre_start` hook, takeover probe and `--steps basic|full` are as planned. Step 2b (stream returns after SIGCONT) was added as its own PASS line. The app is launched without upscaling flags in the e2e script, so it uses whatever the persisted `upscale` preference is (it was on during these runs, so the stats lines also showed `metalfx`).
- [Scripts] Baseline-vs-new upscaling is selected through `-upscale` and `-upscaleTarget` in the defaults argument domain instead of `--upscale`/`--no-upscale`, because those flags write the owner's persistent preference.
- [Stats] The regex accepts a leading minus because loopback delay can read negative.

## Self-Check: PASSED

Modified files exist; commits 7a46960 and bab6bbd are in `git log`.
