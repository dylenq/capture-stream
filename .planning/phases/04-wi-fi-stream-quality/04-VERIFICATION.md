---
phase: 04-wi-fi-stream-quality
verified: 2026-11-29T16:05:21Z
status: human_needed
score: 4/4 roadmap success criteria verified on loopback and in tests; all 5 fix-round claims verified by own runs; the goal's real-link outcome is unproven (1 human item); 7 documentation warnings
covered_files:
  - .planning/phases/04-wi-fi-stream-quality/04-01-PLAN.md
  - .planning/phases/04-wi-fi-stream-quality/04-01-SUMMARY.md
  - .planning/phases/04-wi-fi-stream-quality/04-02-PLAN.md
  - .planning/phases/04-wi-fi-stream-quality/04-02-SUMMARY.md
  - .planning/phases/04-wi-fi-stream-quality/04-03-PLAN.md
  - .planning/phases/04-wi-fi-stream-quality/04-03-SUMMARY.md
  - CLAUDE.md
  - README.md
  - client/Sources/CaptureStream/FrameAssembler.swift
  - client/Sources/CaptureStream/Protocol.swift
  - client/Sources/CaptureStream/StreamClient.swift
  - client/Sources/CaptureStream/StreamStats.swift
  - client/Sources/CaptureStream/VideoPipeline.swift
  - client/Sources/CaptureStream/Views.swift
  - client/Tests/CaptureStreamTests/FrameAssemblerPackedTests.swift
  - client/scripts/delay-compare.sh
  - server/capture-streamd.py
  - server/config.example.toml
  - server/tests/pace_evidence.py
  - server/tests/test_config.py
  - server/tests/test_pacer.py
  - server/tests/test_pacer_child.py
  - server/tests/test_probe.py
  - server/tests/test_wire_golden.py
  - tools/probe.py
  - tools/smoke.sh
covered_digest: "v2:sha256:92fd0ffe251e7012277d3c11a5a7d8e2d3e9a1ab467ce485e2138d73f60db1ac"
behavior_unverified: 0
overrides_applied: 0
re_verification:
  previous_status: human_needed
  previous_score: 4/4 on loopback (written at dec9e5a)
  gaps_closed:
    - "WR-01 pacer exception left ffmpeg running with no video (d8525c3)"
    - "WR-02 stale wake could turn a wait into a spin (bc269b4)"
    - "WR-04 probe 'incomplete' counted frames that were never sent (67d0e26)"
    - "WR-03 and WR-05, IN-03: doc wording on resident memory, CPU cost, incomplete vs dropped (aca9beb, 8686f45, 235549e)"
    - "IN-04 pace_evidence could orphan ffmpeg on its kill path (67d0e26)"
  gaps_remaining: []
  regressions: []
human_verification:
  - test: "Run the two-pair Wi-Fi measurement in 04-UAT.md item 1 (pace on, off, on, off; `python3 tools/probe.py <server> --mode 1080p60 --seconds 60` from the Mac on the real link, with the Linux box's `journalctl --user -u capture-streamd` stop line)."
    expected: "Pacing lowers the network loss (incomplete plus missing, minus the pacer's own drops M) and adds a delay the owner accepts (leave it on), or does not lower it (set `pace = false` and reconsider the default)."
    why_human: "No Wi-Fi link and no capture card exist here. Loopback cannot lose packets to Wi-Fi buffers, so whether a 1080p frame survives a Wi-Fi link better with pacing is not measurable by the verifier."
---

# Phase 4: Wi-Fi stream quality Verification Report

**Phase Goal:** A 1080p frame survives a Wi-Fi link, with fewer per-frame copies and visible loss reporting
**Verified:** 2026-11-29T16:05:21Z
**Local HEAD:** 4cec9ab (the two commits after 8bd1e38 change only `.claude/CLAUDE.md`, `.planning/codebase/` and `.planning/graphs/`; no source, test, script or doc file of the phase)
**Status:** human_needed
**Re-verification:** Yes, after the fix round d8525c3 to e84e7ab. Every figure below is from this run, not from the earlier report, the review or the SUMMARY files.

## Plain statement about the goal

The mechanism is built, switchable, measured on loopback and reported, and the fix round does what its commit messages say. The goal's real-world outcome, "a 1080p frame survives a Wi-Fi link", is **unproven until the owner runs 04-UAT.md item 1**: loopback has no loss mechanism, so every loopback figure shows that pacing does what it is designed to do (spread packets, never queue), not that it helps on Wi-Fi. That is the single human verification item. Separately, the owner's procedure has two defects that could make that measurement misleading (W1 and W2 below); they are documentation fixes, not code.

## Goal Achievement: the four roadmap criteria (re-established briefly)

Real demo server (`capture-streamd.py --demo`, ffmpeg) on free loopback ports, probe and receiver on non-default `--video-port` / `--audio-port`, 1080p60.

| # | Truth | Status | Evidence (this run) |
|---|-------|--------|---------------------|
| 1 | Packets of each frame spread over part of the frame interval; a late frame is dropped or sent unpaced, never queued | VERIFIED (loopback) | Own receiver, 30 s paced: first-to-last datagram per frame median 4.48 ms (p90 4.50, max 6.50); planned 0.25 x 16.667 = 4.17 ms. Unpaced 10 s: 0.49 ms. Delay of the last datagram, first vs last quarter: 4.54 vs 4.54 ms, slope +0.0001 ms/s over 30 s (flat). Frame IDs missing after the first second: 0. Slot never holds more than one frame (stress below) |
| 2 | `pace` in the config turns pacing off and the stream behaves as before | VERIFIED | Smoke with `pace = false`: exit 0, 321 complete, 0 incomplete, 0 missing, spread 0.6 ms, delay 0.9 ms. Invalid values each exit 2 with one message line: `pace = "yes"`, `pace_fraction = 0`, `1.5`, `"0.5"`, `pace_burst = 0`, `65`, `true`. Accepted: `pace = true`, `pace_fraction = 0.9` and `0.01`, `pace_burst = 1` and `64` |
| 3 | Overlay and `--log-stats` show the count of frames lost to missing packets, separate from local drops | VERIFIED | Client code is unchanged since dec9e5a except FrameAssembler comments (diff read: comment lines only); `swift test` 116 tests, 0 failures, includes the stats and pipeline tests the earlier report exercised |
| 4 | Send without a header+payload copy; client assembles each frame in one buffer; Phase 1 golden tests and Phase 3 reassembly tests pass | VERIFIED | `sendmsg([header, view[a:b]])` at `server/capture-streamd.py:424`; `FrameAssemblerTests.swift` has 0 commits since bf02ba7; `test_wire_golden.py` since bf02ba7 only gained the payload-size tests and a fake socket with `sendmsg` in place of `sendto` (no golden byte or assertion edited); `WireTests.swift` only gained `testVideoPayloadSizeIs1380`; all pass |

**Score:** 4/4 criteria verified; 0 behavior-unverified truths. The real-link outcome is the human item.

## Test and script runs

| Check | Command | Result |
|---|---|---|
| Python suite | `perl -e 'alarm shift; exec @ARGV' 300 python3 -X dev -W error -m unittest discover -s server/tests -t server` | Ran 206 tests, OK, 0 skipped, exit 0 (was 191 at dec9e5a) |
| Swift release build | `swift build -c release` | Build complete, exit 0 |
| Swift tests | `swift test` | 116 tests, 1 skipped (the opt-in `FRAME_BENCH` benchmark), 0 failures, 0 "WARNING: ThreadSanitizer" lines |
| Swift tests, thread sanitizer | `swift test --sanitize=thread` | 116 tests, 1 skipped, 0 failures, 0 "WARNING: ThreadSanitizer" lines |
| Smoke, default config | `tools/smoke.sh` | exit 0; 297 complete, 0 incomplete, 21 missing, spread 4.4 ms, delay 4.7 ms |
| Smoke, pacing off | `SMOKE_TOML_EXTRA='pace = false' tools/smoke.sh` | exit 0; 321 complete, 0 incomplete, 0 missing, spread 0.6 ms, delay 0.9 ms |
| `pace_evidence.py` | alarm 300 | exit 0; table below |
| `client/scripts/e2e-reconnect.sh` | `lsof -nP -iUDP:47101 -iUDP:47102` empty at that moment, alarm 600 | exit 0; PASS steps 1, 2, 2b, 3, 4; "every recorded pid is gone" |
| CI | `gh pr checks 1` | server (3.11), server (3.13), client all pass, run 46281210343, for head commit 8bd1e38 (the remote head). Local HEAD 4cec9ab is 2 commits ahead and unpushed; those commits touch no source |

`pace_evidence.py` output (planned spread 4.17 ms, start-up allowance 25 frames), exit 0:

```
mode     pacing complete incompl missing   fps   Mbps dg/frame  spread    p90  delay  sent pacer-dropped server CPU %
720p60   on          715       0      23  59.6   25.8     38.7   4.40m  4.50m   4.7m   715            24         67.7
720p60   off         740       0       0  61.7   26.7     38.6   0.70m  1.00m   1.0m   741             -         70.4
1080p60  on          723       0      17  60.2   44.2     65.6   4.50m  4.50m   4.6m   723            17         78.1
1080p60  off         739       0       0  61.6   45.1     65.4   0.60m  0.70m   0.7m   740             -         75.2
pacer CPU estimate at 720p60: -2.6 percent of one core (server and ffmpeg, on minus off; includes noise of a few percent)
pacer CPU estimate at 1080p60: +2.8 percent of one core (server and ffmpeg, on minus off; includes noise of a few percent)
```

No process of mine is left (checked by pid and with `pgrep`; ports 47101 and 47102 free afterwards).

## What changed: own evidence (scratch scripts in `scratchpad/verify4b/a/`, no repo file edited)

### (a) Pacer failure ends ffmpeg and the supervisor recovers: VERIFIED

Real `Streamer` with the stand-in ffmpeg from `control_harness.py`, `pace_plan` patched to raise on the 4th frame:

| Case | Result |
|---|---|
| Wait after the failure | ffmpeg gone 0.192 s after start (returncode -9, pid no longer alive); pacer thread ended; `stop()` took 0.000 s; a second `stop()` took 0.000 s and did not raise; socket closed (`fileno() == -1`); descriptor listing equal to before; no extra thread; no child left (`waitpid` raises `ChildProcessError`). One log record "video pacer failed" with a traceback |
| `stop()` called during the failure (10 ms into the failing `pace_plan` call) | returned in 0.043 s, no hang, no raise; ffmpeg, pacer and threads gone, descriptors equal, no child |
| `stop()` called just after the failure | 0.000 s; same clean state |
| Through a real `Server`, first streamer's pacer raises | client received `ok`, then `error: capture restarted: ...` (no `fatal`); second streamer made, its own pacer sent frames (41 frames, datagrams arrived); first ffmpeg returncode -9; after shutdown no thread, no descriptor, no child left |
| Through a real `Server`, every pacer raises | `ok`, three `capture restarted` errors, then `error: ffmpeg exited: ...` with `fatal: true`; 4 streamers made (start plus 3 restarts), all ffmpeg killed (-9); nothing left |
| Ordinary send failure, destination port 0 | log "video send failed: [Errno 49] Can't assign requested address" once; after 1.5 s ffmpeg alive, pacer alive; clean stop, descriptors equal |
| Ordinary send failure, 203.0.113.1 | ffmpeg and pacer alive after 1.5 s, 124 frames sent; clean stop |

Code read: `_end_after_pacer_failure` returns when `stopping` is set (a stop is already ending ffmpeg), closes the slot, signals only when `p.poll()` is None (a reaped pid is never signalled) and tolerates `ProcessLookupError` and `PermissionError`; it never joins itself. The repository's `PacerFailureTest` and `PacerFailureSupervisedTest` (in the 206) cover the same ground with mocks.

### (b) Stale wake and the slot: VERIFIED

- Injected clock, wake set with nothing pending right after `take`: the first `pace_sleep` returned at once (stale), the wait resumed, and the five groups went out at 0.0, 1.05, 2.09, 3.13, 4.18 ms, identical to the control run without a stale wake (plan offsets 0, 1.04, 2.08, 3.12, 4.17). 24 yields in both, so no spin. With the wake made stale again after every sleep: still 4 sleeps, 24 yields, same send times.
- A real pending frame (put during the first wait) still cuts the wait: all five groups of frame 1 went out at clock 0.0, then frame 2's groups went out on their own deadlines (0.0 to 4.18 ms), 61 datagrams each, 2 frames sent.
- Stress: 50,000 puts against a taker and a third thread sampling under the slot lock 417,997 times: 3,830 taken, 46,169 dropped (sum 49,999, the one pending frame discarded by `close`), taken IDs strictly increasing, maximum frames held 1, and the invariant "`wake` is set iff a frame is pending" violated 0 times. A second run of 75,274 back-to-back real `_wait_until` calls against a producer that hammers `put` finished without a stall.
- Pacer thread CPU, 60 fps of 61-datagram frames (about 1080p size) for 6 s on loopback, three rounds: 10.7, 11.1 and 11.5 percent of one core (`time.thread_time()`), against 10.3, 9.5 and 10.8 percent for sending the same datagrams unpaced; pacing adds 0.4 to 1.6 points. Almost all of the figure is `sendmsg` cost the unpaced path pays too. No frame was dropped by the slot (360 of 360 whole).

### (c) The probe's two figures: VERIFIED

- Scripted sender (own fake control server plus UDP sender), frame IDs 1 to 120, six frames lacking exactly one datagram (10, 25, 26, 40, 41, 77), five IDs never sent (5, 6, 7, 50, 90), plus a trailing partial frame 121: probe printed `video: 109 complete frames, 6 incomplete, 5 missing` (109 = 120 - 6 - 5, and the trailing partial outside the span is not counted).
- Real demo server, pacing on, 1080p60, 32 s: probe `0 incomplete, 16 missing`; server stop line `stopped after 1922 frames, 16 dropped by the pacer`. Missing equals the pacer count and incomplete is zero. Smoke: `0 incomplete, 21 missing`. In `pace_evidence.py`: 720p60 missing 23 against pacer-dropped 24, 1080p60 17 against 17 (the probe counts only between its first and last complete frame; the script allows a slack of 3).

### (d) Documentation checked against code and measurements

Correct: defaults 0.25 and 4 and limits above 0 to 0.9 and 1 to 64 (README table, example config, `validate_config`, runtime acceptance and rejection above); 1 ms minimum gap in the plan (`pace_plan`: gaps 1.04 ms for a 4.17 ms spread, groups grow instead of shrinking the gap); added delay about 4 ms at 60 fps (measured 4.5 to 4.7 ms paced against 0.6 to 1.0 ms unpaced, so about 3.9 ms more); CPU statement "within measurement noise, a few percent of one core either way" (measured -2.6, +2.8 and +0.4 to +1.6 points); the probe line format `video: N complete frames, X incomplete, Y missing, F fps, B Mbps` and the README's meaning of incomplete, missing and dropped (matches `frame_loss` and the 6/5 test); CLAUDE.md's pacer-failure and probe notes (38 lines, under the plan's 45); the server module docstring on `capture_us` and an unchanged wire format; the FrameAssembler resident-memory comment (16 KB pages, 1 slice in 12, about 2,700 packets, 45 MB: arithmetic checks).

## Documentation warnings (non-blocking for the four criteria; fix before the owner relies on the procedure)

- **W1 (affects the owner's measurement): `pace = false` can be silently ignored.** `install.sh` copies the example config only when `config.toml` does not exist, so an owner with an earlier `config.toml` has no pace keys. Neither README nor 04-UAT says where to put the line. Appended at the end of such a file it lands inside the last `[modes.*]` table. I ran it: the server starts without a message and `load_config` gives `pace = True`. The "off" runs would then be paced. README and 04-UAT should say "put it above the first `[modes.*]` heading" and that a correct "off" run shows `video packet spread` under 1 ms.
- **W2 (affects the decision): the rule's "leave it on" branch cannot be reached with the defaults.** The rule (approved plan D-25) says set `pace = false` if pacing adds more than 3 ms and does not lower the loss, and leave it on if it lowers the loss and adds 3 ms or less. The designed cost is up to `0.25 x 16.7 = 4.17 ms` and measured +3.9 ms at 1080p60, so on a link like loopback the second branch never applies, and "lowers the loss but adds 3 to 4 ms" has no instruction. The owner should be told what to do in that case (the approved rule is silent; this is a decision for the owner or the plan, not a code defect).
- **W3: start-up drop ranges are narrower than measured.** README says 15 to 21 frames missing in the first second; 04-UAT says 19 to 21. This run saw 16, 17, 20, 21, 23 and 24 (720p60 gave 23 and 24). `START_UP_FRAMES = 25` in `pace_evidence.py` leaves a margin of one frame over the 24 seen, so the script can fail on a busier machine.
- **W4: spread figure.** README and 04-UAT say "about 4.2 ms" with pacing on; measured 4.4 to 4.5 ms (median and p90). 04-UAT's alarm threshold "well above 4.5 ms" sits right at the loopback figures, so "well above" needs a number.
- **W5: 04-UAT item 5 (first CI run) is stale.** CI already passed on Python 3.11, 3.13 and the client job for 8bd1e38 (run 46281210343); the item can be ticked.
- **W6: loss arithmetic edge.** The decision rule subtracts M (the whole run's pacer drops) from the probe's incomplete plus missing, but the probe counts only between its first and last complete frame, so M can exceed the probe's share by one or two (24 against 23 seen). 04-UAT also says "the probe counts from the first frame"; it counts from the first complete frame. No instruction for a negative result.
- **W7: smaller usability points in item 1.** The procedure never says to quit the Mac app first (it holds UDP 47101 and 47102; the probe would fail to bind, and its `hello` would take over the app's session). "Busiest thread other than ffmpeg's" is confusing because `top -H -p <server pid>` does not list ffmpeg and the threads are unnamed (the pacer is the busiest by far, and most of its figure is the send cost the unpaced path also pays). Journal command `journalctl --user -u capture-streamd` needs `-n` or `--since` to find the stop line quickly.

## Requirements Coverage

All five IDs appear in plan frontmatter and in REQUIREMENTS.md; none orphaned.

| Requirement | Status | Evidence |
|---|---|---|
| WIFI-01 spread packets, late frame never queued | SATISFIED on loopback; real-link benefit is the human item | Criterion 1, slot stress, pacer failure |
| WIFI-02 `pace` key turns pacing off | SATISFIED (see W1 for a config-placement trap) | Criterion 2 |
| WIFI-03 send without copying header and payload | SATISFIED | `sendmsg` with `memoryview`; recording-socket tests |
| WIFI-04 client assembles each frame in one buffer | SATISFIED | 116 Swift tests including the packed and fallback tests, TSan clean |
| WIFI-05 incomplete count in overlay and `--log-stats` | SATISFIED on the strings; visual fit is owner check UAT item 3 | Stats and pipeline tests pass |

## Anti-Patterns

No `TBD`, `FIXME` or `XXX` in files changed since bf02ba7 under `server/`, `tools/`, `client/Sources` and `client/scripts`. No stub in the pacer, slot, assembler or stats paths.

## Human Verification Required

### 1. Real Wi-Fi measurement (the single blocking item)

**Test:** 04-UAT.md item 1, after the fixes to W1 and W2: with the Mac app closed, on the Linux box leave `pace = true`, restart the service, run `python3 tools/probe.py <server> --mode 1080p60 --seconds 60` from the Mac and save the output; set `pace = false` above the first `[modes.*]` heading, restart, repeat; do both pairs. Record the `video:` line, the delay median, the `video packet spread` line, the stop line `stopped after N frames, M dropped by the pacer`, and the pacer thread's CPU.
**Expected:** with pacing on, incomplete plus missing minus M is lower than with it off, at a delay cost the owner accepts.
**Why human:** needs the capture card and a real Wi-Fi link.

## Owner follow-ups (not verification items)

- 04-UAT items 2 (the card's real frame size) and 3 (overlay loss line fits the window) as listed there.
- Push the two local commits (4cec9ab and d7fe532, no source change) and let CI run again if wanted.
- Decide whether to fix W1 to W7 in README and 04-UAT before running the Wi-Fi measurement; none needs a code change.

## Gaps Summary

No gap against the four roadmap success criteria, and no regression from the fix round. Status is `human_needed` because of the Wi-Fi measurement. Documentation warnings W1 and W2 are the ones that could make the owner's measurement mislead or leave them without a decision.

---

_Verified: 2026-11-29T16:05:21Z_
_Verifier: Claude (gsd-verifier)_
