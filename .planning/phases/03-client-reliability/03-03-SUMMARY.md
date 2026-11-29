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
status: pass-a-complete
requirements: [CLI-04, CLI-05, CLI-06, CLI-07, CLI-09]
plan_head_before: 64360387efeb297213c790a049429ad207467222
actuals:
  tasks: 2
  commits: 2
---

# Phase 3 Plan 03: StreamClient wiring (pass A done, pass B pending) Summary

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

<!-- Pass B executor: fill in below. -->

- e2e-reconnect.sh (full) result:
- delay-compare.sh medians (baseline and new, upscaling off and on), margin and verdict:
- Final gate (`swift build -c release && swift test && swift test --sanitize=thread`):
- Deviations:

## Self-Check: PASSED

Modified files exist; commits 7a46960 and bab6bbd are in `git log`.
