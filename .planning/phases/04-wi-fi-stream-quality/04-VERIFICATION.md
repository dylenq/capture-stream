---
phase: 04-wi-fi-stream-quality
verified: 2026-11-29T00:00:00Z
status: human_needed
score: 4/4 roadmap success criteria verified on loopback and in tests; the goal's real-link outcome is unproven (1 human item)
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
  - server/tests/test_wire_golden.py
  - tools/probe.py
  - tools/smoke.sh
covered_digest: "v2:sha256:d2becdabae88ad49903590145c840cc09c626997c83fe050b194d609b5a1a911"
behavior_unverified: 0
overrides_applied: 0
human_verification:
  - test: "Run the two-pair Wi-Fi measurement in 04-UAT.md item 1 (pace on, off, on, off; `python3 tools/probe.py <server> --mode 1080p60 --seconds 60` from the Mac on the real link, with the Linux box's `journalctl --user -u capture-streamd` stop line)."
    expected: "Pacing lowers the incomplete count and adds 3 ms of delay or less (leave it on), or adds more than 3 ms and does not lower incomplete (set `pace = false` and reconsider the default)."
    why_human: "No Wi-Fi link and no capture card exist here. Loopback cannot lose packets to Wi-Fi buffers, so whether a 1080p frame survives a Wi-Fi link better with pacing is not measurable by the verifier."
---

# Phase 4: Wi-Fi stream quality Verification Report

**Phase Goal:** A 1080p frame survives a Wi-Fi link, with fewer per-frame copies and visible loss reporting
**Verified:** 2026-11-29
**Status:** human_needed
**Re-verification:** No, initial verification

## Plain statement about the goal

The mechanism is built, switchable, measured on loopback and reported. The goal's real-world outcome, "a 1080p frame survives a Wi-Fi link", is **unproven until the owner runs 04-UAT.md item 1** on the real link. Loopback has no loss mechanism, so every loopback figure below shows that pacing does what it is designed to do (spread packets, never queue), not that it helps on Wi-Fi. The only thing keeping this from `passed` is that owner measurement.

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Packets of each frame are spread over part of the frame interval; a late frame is dropped or sent unpaced, never queued | VERIFIED (loopback) | See "Criterion 1" below: spread 4.36 ms vs planned 4.17 ms, groups spaced about 1.05 ms, delay flat, zero frame IDs lost after the first second, slot holds at most one frame under a slow sender and a 1 ms source |
| 2 | `pace` in the config turns pacing off and the stream behaves as before | VERIFIED | `len(threads)` is 3 with `pace = false` and 4 with it on, spread 0.5 ms, bytes identical to the pre-phase format for six frame sizes, invalid values exit 2 with one message line |
| 3 | Overlay and `--log-stats` show the count of frames lost to missing packets, separate from local drops | VERIFIED | Scratch XCTest: K=7 frames missing one packet, M=5 missing entirely gives `incomplete 7`, `dropped 12`; both strings carry the two figures |
| 4 | Packets sent without a header+payload copy; client assembles each frame in one buffer; Phase 1 golden and Phase 3 reassembly tests pass | VERIFIED | `sendmsg([header, memoryview slice])`; scratch XCTest shows packed layout and fallback give bytes identical to a reference join; golden and `FrameAssemblerTests` pass |

**Score:** 4/4 criteria verified on loopback and in tests; 0 behavior-unverified truths; real-link outcome pending (human item).

### Criterion 1: pacing (own evidence, not the project's tests)

Own receiver (`scratchpad/verify4/recv.py`) on free loopback ports, demo source, 1080p60, default config, 32 s:

| Measure | Result | Reading |
|---|---|---|
| First-to-last datagram per frame, median over about 1855 steady frames | 4.36 ms (p90 4.40, max 7.3 to 7.8) | Planned `0.25 * 16.667 = 4.17 ms`; 0.2 ms over is the 50 microsecond yield plus group timing |
| Same, `pace = false` | 0.57 ms (p90 0.79) | Back to back, as before |
| Group layout of one frame (68 datagrams) | 5 groups of about 17, offsets 0.0, 1.2, 2.2, 3.2, 4.3 ms | Spaced groups, not one burst; inter-datagram gap p99 is 1.04 ms, 93 percent of gaps are under 0.05 ms (inside a group) |
| Delay of last datagram, first quarter vs last quarter | 4.46 ms vs 4.46 ms; slope -0.0012 and +0.0014 ms/s over 31 s | Flat, no drift |
| Frame IDs missing after the first second | 0 in both 32 s runs | |
| Server stop line | `stopped after 1924 frames, 21 dropped by the pacer`, and `1928 frames, 15 dropped`; all 14 missing IDs in the second run fall in the first second | The accepted demo ffmpeg start-up burst |

Late-frame behaviour, driven through the server's own `FrameSlot` and `_pace_loop` with a recording socket (`scratchpad/verify4/slot_exp.py`, no source edited):

| Case | Result |
|---|---|
| Slow sender (2 ms per datagram, a frame needs far more than the 16.7 ms interval), new frame every 16.7 ms, 180 frames | 166 dropped whole by the slot, 13 started, 12 whole and 1 cut by stop, 1 accounted for by the frame still in the slot; send order monotone; every non-last slice 1380 bytes; the slot never held more than one frame; max inter-send gap 2.76 ms equals the sender's own delay, so the pacer added no waits |
| Faster-than-pacing source, a frame every 1 ms, 3000 frames | 3 dropped by the slot, 2997 started, 2996 whole, 1 cut by stop; median frame duration 1.02 ms, so with a newer frame waiting the rest of the old frame went out at once (one max gap of 4.6 ms seen on a busy machine) |
| 60 fps source, instant sender | 180 of 180 whole, none dropped, frame duration 4.33 ms |

A late frame is dropped whole by the one-frame newest-wins slot, or finished without gaps when a newer one waits. Nothing queues.

### Criterion 2: the `pace` switch

- Thread count with the real `Streamer.start()` on the demo source: pace on gives `_video_loop`, `_audio_loop`, `_stderr_loop`, `_pace_loop` (4); pace off gives the first three (3).
- Bytes: for frame sizes 1, 1380, 1381, 2760, 138241 and 150000, the datagrams from `_send_frame` (pace off) and from `_pace_loop` (pace on) both equal the pre-phase construction `VIDEO_HEADER.pack(...) + frame[i*1380:(i+1)*1380]` exactly, with the same capture time injected. The paced path does not change the headers or the split.
- Config validation: `pace = "yes"`, `pace_fraction = 0`, `pace_fraction = 1.5`, `pace_burst = 0`, `pace_burst = 65` each exit with status 2 and one message line (`capture-streamd: pace must be true or false`, and so on, after the normal "loaded config" info line). `pace = true` and `pace_fraction = 0.9` are accepted.
- `smoke.sh` with `SMOKE_TOML_EXTRA='pace = false'`: exit 0, 321 complete, 0 incomplete, spread 0.5 ms.

### Criterion 3: loss reporting, and what each figure means

Scratch XCTest through `VideoPipeline.handle` and the real `FrameAssembler`, 100 four-slice frames, 7 missing one packet, 5 missing entirely, each followed by a complete frame: 88 shown, `incompleteTotal` 7, `droppedTotal` 12. Output strings:

- Overlay: `dropped 12/s, 12 total · incomplete 7/s, 7 total`
- `--log-stats`: `fps 0.0  mbps 70.9  dropped 12 (12 total)  incomplete 7 (7 total)  video -  audio -  gaps 0  skips 0`

How to read them (confirmed by the code and by README lines 192 to 195):

- **dropped** counts frame numbers that were never shown: frames lost entirely (M), frames lost to a missing packet (K), and frames the server's pacer dropped. It is K + M here, so it includes the incomplete frames.
- **incomplete** is the part of dropped where some packets arrived but not all (K). It is only reported when a later frame completes, so it does not move during a total outage.
- Therefore `dropped - incomplete` is whole frames that never arrived or were never sent (including pacer drops); `incomplete` points at packet loss inside a frame.

### Criterion 4: copies

- Server: `_send_datagrams` calls `self.sock.sendmsg([header, view[a:b]], (), 0, addr)` with a `memoryview` of the frame; no `header + payload` anywhere in the video path. The recording socket in `slot_exp.py` asserts exactly two buffers per call and that the second is a `memoryview`. `split_frames` still returns one `bytes` copy per frame, by design.
- Client: scratch XCTest through `FrameAssembler` with the layout indicator `isPacked` and the `packedFrames` / `fallbackFrames` counters, five-slice frames, each in order, reversed and shuffled with duplicates whose bytes differ (first copy wins):
  - conforming frame: bytes equal a straightforward join in all three orders, `packed = 1, fallback = 0`;
  - a short middle slice, and an oversize slice: bytes equal the reference in all three orders, `packed = 0, fallback = 1` (the frame is moved to per-slice storage without losing earlier slices).
- Tests untouched: `git diff bf02ba7..HEAD --stat` lists no change to `FrameAssemblerTests.swift`, `WireTests` only gained `testVideoPayloadSizeIs1380`, and `test_wire_golden.py` only gained the payload-size tests plus a fake socket that now implements `sendmsg` instead of `sendto` (a forced change, since the code under test now calls `sendmsg`; no golden byte or assertion was edited). All pass.
- `Wire.videoPayloadSize` is 1380 and the Python test ties it to `VIDEO_PAYLOAD` by reading `Protocol.swift`.

### Required Artifacts and Key Links

| Artifact / link | Status | Details |
|---|---|---|
| `server/capture-streamd.py`: `MIN_PACE_GAP`, `PACE_SPIN`, `pace_plan`, `FrameSlot`, `_send_datagrams`, `_wait_until`, `_pace_loop`, reader branch, `validate_config`, stop line | VERIFIED, wired | Reader puts a stamped tuple into the slot when `self.pace`, else `_send_frame`; the pacer thread is started only when pace is on; stop closes the slot before ffmpeg |
| `server/tests/test_pacer.py`, `test_pacer_child.py`, `pace_evidence.py` | VERIFIED | Run in the suite (191 tests) and `pace_evidence.py` run once (below) |
| `tools/probe.py` spread line | VERIFIED | Prints `video packet spread` |
| `FrameAssembler.swift` packed buffer, `have[]`, fallback | VERIFIED | `partials[id, default:]` mutates in place; Phase 3 rules intact (suite passes) |
| `StreamStats` incomplete counters, `lossText`, `logLine`; `VideoPipeline.handle` to `addIncompleteFrames`; `Views` overlay; `StreamClient` log print | VERIFIED, wired | `handle` calls `stats.addIncompleteFrames(done.incomplete)`; scratch test shows the strings |
| `client/scripts/delay-compare.sh` hooks, README, `config.example.toml`, `CLAUDE.md`, `04-UAT.md` | VERIFIED | UAT has exact commands, what to record and the decision rule |

Data flow: incomplete count flows from `FrameAssembler.Completed.incomplete` to `StreamStats` to both outputs (FLOWING; the scratch test feeds real packets, no hard-coded values).

### Test and script runs

| Check | Command (limit) | Result |
|---|---|---|
| Python suite | `python3 -X dev -W error -m unittest discover -s server/tests -t server` (alarm 300) | Ran 191 tests, OK, 0 skipped, exit 0 |
| Swift release build | `swift build -c release` | Build complete, exit 0 |
| Swift tests | `swift test` | 116 tests, 1 skipped (the opt-in `FRAME_BENCH` benchmark), 0 failures, 0 ThreadSanitizer warnings |
| Swift tests, thread sanitizer | `swift test --sanitize=thread` | 116 tests, 1 skipped, 0 failures, `WARNING: ThreadSanitizer` count 0 |
| Smoke, default config | `tools/smoke.sh` | exit 0; 303 complete, 15 incomplete (probe counting, see note), spread 4.3 ms, delay 4.6 ms |
| Smoke, pacing off | `SMOKE_TOML_EXTRA='pace = false' tools/smoke.sh` | exit 0; 321 complete, 0 incomplete, spread 0.5 ms, delay 0.7 ms |
| `server/tests/pace_evidence.py` | alarm 300 | exit 0, table below |
| `client/scripts/e2e-reconnect.sh` | ports 47101 and 47102 free (`lsof` empty), alarm 590 | exit 0; PASS steps 1, 2, 2b, 3, 4 |
| CI | `gh pr checks 1` | server (3.11), server (3.13) and client all pass, run 46279415537, head commit dec9e5a1e50cc1b4ce7e5889bc6cf14c02d2510c (equals local HEAD) |

`pace_evidence.py` output (planned spread 4.17 ms, start-up allowance 25 frames):

```
mode     pacing complete incompl   fps   Mbps dg/frame  spread    p90  delay  sent pacer-dropped server CPU %
720p60   on          725      14  60.4   26.2     38.7   4.30m  4.40m   4.5m   725            14         39.4
720p60   off         740       0  61.7   26.7     38.6   0.50m  0.60m   0.6m   741             -         43.7
1080p60  on          721      18  60.1   44.0     65.4   4.40m  4.40m   4.5m   721            18         62.2
1080p60  off         739       0  61.6   45.1     65.4   0.50m  0.70m   0.6m   740             -         64.0
pacer CPU estimate at 720p60: -4.4 percent of one core (on minus off; noise of a few percent)
pacer CPU estimate at 1080p60: -1.8 percent of one core
```

### Requirements Coverage

All five IDs appear in plan frontmatter (04-01: WIFI-01, 02, 03; 04-02: WIFI-04, 05; 04-03: all five) and in REQUIREMENTS.md; none orphaned.

| Requirement | Plans | Status | Evidence |
|---|---|---|---|
| WIFI-01 spread packets, late frame never queued | 04-01, 04-03 | SATISFIED on loopback; real-link benefit is the human item | Criterion 1 |
| WIFI-02 `pace` key turns pacing off | 04-01, 04-03 | SATISFIED | Criterion 2 |
| WIFI-03 send without copying header and payload | 04-01, 04-03 | SATISFIED | `sendmsg` with `memoryview` |
| WIFI-04 client assembles each frame in one buffer | 04-02, 04-03 | SATISFIED | Scratch packed and fallback tests; CPU saving, not delay |
| WIFI-05 incomplete count in overlay and `--log-stats` | 04-02, 04-03 | SATISFIED on the strings; visual fit of the overlay line is an owner check (UAT item 3) | Criterion 3 |

REQUIREMENTS.md still shows these as Pending with unchecked boxes; the orchestrator updates tracking.

### Anti-Patterns

A grep of the lines added since bf02ba7 in `server/`, `tools/`, `client/Sources` and `client/scripts` finds no TBD, FIXME or XXX marker; no stubs in the pacer, slot, assembler or stats paths. `.planning/phases/04-wi-fi-stream-quality/04-REVIEW.md` is untracked and belongs to the concurrent code reviewer; it was not read or touched.

### Findings and notes (non-blocking)

1. **Two meanings of "incomplete".** `tools/probe.py` prints `N incomplete`, which is the count of frame IDs missing between the first and last complete frame (`seen - complete`, line 115). The client's overlay and `--log-stats` `incomplete` means frames where some packets arrived but not all. The probe's figure matches the client's `dropped`, not its `incomplete`. This is why loopback smoke runs show 14 to 21 "incomplete" with pacing on although no frame was partly received: they are the pacer's start-up drops (my receiver saw zero partial frames and 14 missing IDs in the first second). The UAT decision rule says "does not lower the incomplete count" and reads the probe's `video:` line, so the owner should compare that figure on and off knowing it counts any frame number that never completed. Worth a one-line note in 04-UAT.md or a probe label change; not a gap against the success criteria.
2. The accepted rulings (1 ms minimum group gap, `PACE_SPIN = 0.00005`, start-up burst dropped, reported delay including pacing time of about 4 ms on loopback) behave as stated. Pacing costs about 4 ms on loopback by design and is on by default; the owner's measurement decides whether that trade is worth it.
3. Pacer CPU: the estimate is within noise (-4.4 and -1.8 percent of one core, negative values are noise).
4. Only Python 3.12 ran locally; CI ran 3.11 and 3.13 green on the head commit.

## Human Verification Required

### 1. Real Wi-Fi measurement (the single blocking item)

**Test:** 04-UAT.md item 1: on the Linux box leave `pace = true`, restart the service, run `python3 tools/probe.py <server> --mode 1080p60 --seconds 60` from the Mac and save the output; set `pace = false`, restart, repeat; do both pairs. Record the `video:` line, the delay median, the `video packet spread` line, the stop line `stopped after N frames, M dropped by the pacer`, and the busiest non-ffmpeg thread's CPU.
**Expected:** Decision rule: pacing adds more than 3 ms and does not lower the incomplete count, set `pace = false` and reconsider the default; it lowers incomplete and adds 3 ms or less, leave it on.
**Why human:** needs the capture card and a real Wi-Fi link.

## Gaps Summary

No gaps against the four roadmap success criteria. Owner follow-ups are in 04-UAT.md: item 2 (the card's real frame size), item 3 (overlay loss line fits the window, a visual check), item 5 (CI is already green on the head commit, so this is done), and the note above about the probe's `incomplete` wording.

---

_Verified: 2026-11-29_
_Verifier: Claude (gsd-verifier)_
