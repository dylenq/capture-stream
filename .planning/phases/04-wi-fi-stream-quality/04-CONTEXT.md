# Phase 4: Wi-Fi stream quality - Context

**Gathered:** 2026-11-29
**Status:** Ready for planning

<domain>
## Phase Boundary

The server spreads each video frame's datagrams over a short part of the frame interval instead of sending them back to back, without ever letting a late frame delay the next one. Both ends stop copying each frame more often than needed. The client shows how many frames were lost to missing packets. Wire format v1 is unchanged. No FEC, no retransmits, no adaptive bitrate, no security work.

</domain>

<decisions>
## Implementation Decisions

### Pacing shape (WIFI-01)
- **D-01:** The thread that reads ffmpeg's stdout never sleeps. It splits frames, stamps each with its capture time and frame ID, and hands it to a separate pacer thread through a one-frame slot. Sleeping in the reader would stop it draining ffmpeg's pipe and build delay where nobody can see it.
- **D-02:** The slot holds at most one waiting frame and the newest wins. If a frame is still waiting when the next one arrives, the waiting frame is dropped whole and counted. A frame is never queued behind another.
- **D-03:** If the pacer is still sending frame N when frame N+1 arrives, it sends the rest of N at once with no further gaps, then starts N+1. So a slow frame costs its own pacing, never the next frame's.
- **D-04:** Frame IDs and capture timestamps are assigned by the reader when the frame is split, not when it is sent. A frame the pacer drops therefore shows up on the client as a skipped frame ID, and the time spent pacing shows up in the client's video delay figure instead of being hidden.
- **D-05:** The schedule is a pure function, `pace_plan(count, frame_interval, fraction, burst) -> list of (first_index, last_index_exclusive, offset_seconds)`: datagrams go out in groups of `burst`, the groups evenly spread so the last group starts no later than `fraction * frame_interval` after the first. A frame of `burst` datagrams or fewer is one group at offset 0.
- **D-06:** Defaults: `fraction = 0.25` and `burst = 4`. At 60 fps that spreads a frame over at most about 4.2 ms. These are the approved plan's figures; research suggested up to 0.4. — **Reversibility:** reversible — both are config values.
- **D-07:** The pacer waits for each group's time with an absolute deadline on `time.perf_counter()`: sleep until about 0.3 ms before the deadline, then yield in a short loop. It never sleeps per datagram and never accumulates drift from one group to the next. If it wakes late it sends the overdue groups immediately.
- **D-08:** Audio is not paced: it is 200 small datagrams a second already evenly spaced.
- **D-09:** Stopping: `Streamer.stop` wakes the pacer through the slot so it exits promptly; the pacer is joined before the socket closes, like the other threads (Phase 2 D-20). The pacer thread is the only video sender.

### Configuration (WIFI-02)
- **D-10:** Config key `pace` (boolean, default `true`). With `pace = false` the reader sends each frame itself, back to back, exactly as before this phase, and no pacer thread is started.
- **D-11:** Two optional tuning keys, `pace_fraction` (number above 0 and at most 0.9, default 0.25) and `pace_burst` (whole number from 1 to 64, default 4). `validate_config` checks all three and exits with status 2 and one line on a bad value, like the other keys.
- **D-12:** `server/config.example.toml` documents the three keys, and the README gets a short "Wi-Fi" note: what pacing does, that it adds up to a quarter of a frame interval of delay to reduce whole-frame loss, how to turn it off, and how to compare with `tools/probe.py`.

### Fewer copies on the server (WIFI-03)
- **D-13:** Each datagram is sent with `socket.sendmsg([header, payload_view], [], 0, address)` where `payload_view` is a `memoryview` slice of the frame. No `header + payload` concatenation and no per-datagram `bytes` slice.
- **D-14:** The golden-bytes tests from Phase 1 must still pass: the bytes on the wire are identical. A test with a recording fake socket asserts the concatenation of each `sendmsg` call's buffers equals what `sendto(header + payload)` produced before.
- **D-15:** `split_frames` keeps returning `bytes` per frame (one copy out of the read buffer, which is needed because the buffer is reused). Removing that copy is not in scope.

### Fewer copies on the client (WIFI-04)
- **D-16:** `FrameAssembler` assembles each frame into one buffer: on a frame's first packet it allocates `Data(count: count * Wire.videoPayloadSize)` and each slice is copied to `index * Wire.videoPayloadSize`; the frame's length is trimmed to the real total when the last slice is known. `Wire.videoPayloadSize` is a new constant, 1380 (the 1400-byte datagram cap minus the 20-byte header), with a comment tying it to the server's `VIDEO_PAYLOAD`.
- **D-17:** That layout requires every slice except the last to be exactly 1380 bytes, which this server always produces but wire format v1 does not promise. A frame that breaks the rule (a short slice that is not the last, or a slice longer than 1380) falls back to the existing per-slice path, so any conforming v1 sender still works. Both paths are tested, and the bounds from Phase 3 (8 partials, 4096 packets, count mismatch, restart gap) hold on both.
- **D-18:** The golden-bytes test gains a check that the server's `VIDEO_PAYLOAD` and the client's `Wire.videoPayloadSize` agree (the Python side asserts 1380; the Swift side asserts 1380).
- **D-19:** The copy into the decoder's `CMBlockBuffer` stays. Handing the assembled buffer to VideoToolbox without a copy needs a custom block source and is not worth the risk in this phase.

### Loss reporting (WIFI-05)
- **D-20:** `StreamStats` gains `incompleteLastSecond` and `incompleteTotal`, fed from `FrameAssembler`'s `incomplete` count (frames of which some packets arrived but not all), kept separate from the existing dropped count (frame IDs never shown, which also includes frames lost whole and frames the server's pacer dropped).
- **D-21:** The stats overlay line becomes `dropped N/s, M total · incomplete N/s, M total`, and the `--log-stats` line gains `incomplete %d (%d total)` after the dropped figures. The existing fields keep their order so the Phase 3 scripts that parse `fps` and `video` keep working; `client/scripts/delay-compare.sh` and `e2e-reconnect.sh` are run again at the end of the phase.
- **D-22:** The server logs, when a stream stops, how many frames it sent and how many the pacer dropped, so an operator can tell server-side drops from network loss.
- **D-23:** `tools/probe.py` already reports complete and incomplete frames; it gains nothing except, if cheap, the median spread between a frame's first and last packet arrival, which makes pacing visible from the receive side. Its exit status and existing output lines do not change.

### Measurement
- **D-24:** On this Mac, with the demo source: `tools/smoke.sh` passes with pacing on and off; `tools/probe.py` at 1080p60 shows the same complete-frame count either way on loopback; `client/scripts/delay-compare.sh` between `pace = false` and `pace = true` reports the added delay, which is expected to be a few milliseconds and is recorded, not gated.
- **D-25:** Whether pacing actually reduces lost frames can only be measured on the owner's Wi-Fi with the real card. The phase ends with a written procedure for the owner (two `tools/probe.py --mode 1080p60 --seconds 60` runs, pacing on and off, and what to compare) as a UAT item. The approved plan's rule stands: if pacing adds more than 3 ms of video delay on the real link and does not reduce incomplete frames, the owner sets `pace = false`, and the default is reconsidered.

### Tests
- **D-26:** Python: `pace_plan` (group sizes, offsets, a frame smaller than one burst, fraction and burst limits); the slot (newest wins, dropped count, wake on stop); the pacer with an injected clock and sleep so no test waits in real time (late wake sends overdue groups at once; a new frame makes the rest of the current one go out without gaps); `pace = false` sends exactly as before; `sendmsg` gather equals the old bytes; config validation for the three keys; stop with a frame in the slot and a pacer mid-frame leaves no thread and no descriptor (real-child test under the leak guard).
- **D-27:** Swift: single-buffer assembly equals per-slice assembly byte for byte for in-order, out-of-order and duplicate packets; the fallback path for a non-conforming frame; `StreamStats` incomplete counters; the log line format.
- **D-28:** After every plan: the full Python suite, `tools/smoke.sh`, and `cd client && swift build -c release && swift test && swift test --sanitize=thread`.

### Claude's Discretion
- Names of the slot and pacer helpers, and whether the pacer is a method of `Streamer` or a small class.
- The exact spin-versus-sleep threshold in D-07, within "about 0.3 ms".
- Wording of the README note and log lines.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Scope and requirements
- `.planning/ROADMAP.md` § Phase 4 — goal and four success criteria
- `.planning/REQUIREMENTS.md` — WIFI-01 to WIFI-05
- `.planning/PROJECT.md` § Core Value and Constraints — nothing may queue video; wire format v1; stdlib only

### Research
- `.planning/research/ARCHITECTURE.md` — the reader/slot/pacer split and why the reader must not sleep
- `.planning/research/PITFALLS.md` — pacing pitfalls (sleep granularity, the GIL, falling behind a 60 fps source), copy reduction risks
- `.planning/research/STACK.md` — `sendmsg` with memoryview, deadline pacing with `perf_counter`
- `.planning/research/FEATURES.md` — how comparable streamers pace, and the anti-features list

### Code
- `server/capture-streamd.py` — `Streamer` (`_video_loop`, `_send_frame`, `start`, `_release`, `stop`), `Counters`, `validate_config`, `DEFAULT_CONFIG`
- `server/tests/` — `control_harness.py`, `test_streamer_child.py`, `test_wire_golden.py` and the leak guard in `loader.py`
- `client/Sources/CaptureStream/FrameAssembler.swift`, `Protocol.swift`, `StreamStats.swift`, `VideoPipeline.swift` (`handle`), `Views.swift` (`StatsOverlay`), `StreamClient.swift` (the `--log-stats` line)
- `client/scripts/delay-compare.sh`, `client/scripts/e2e-reconnect.sh` — they parse the `--log-stats` line
- `tools/probe.py`, `tools/smoke.sh`

### Earlier phases
- `.planning/phases/02-server-reliability/02-CONTEXT.md` D-20 (thread and descriptor hygiene), and `02-REVIEW.md`
- `.planning/phases/03-client-reliability/03-CONTEXT.md` D-06 to D-08 (assembler bounds), `03-03-SUMMARY.md` (delay comparison method and its limits), and `03-REVIEW.md` when present

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `Counters` (frame ID and audio sequence, shared across ffmpeg restarts within a session): the reader keeps incrementing it.
- `FrameAssembler.Completed.incomplete`: Phase 3 already counts frames lost to missing packets; nothing displays it yet.
- `client/scripts/delay-compare.sh`: interleaved before/after delay measurement, reusable for pacing on versus off by pointing both runs at servers with different configs.
- `tools/probe.py`: receive-side counts of complete and incomplete frames.
- `StrictTestCase` / `AsyncStrictTestCase` leak guard, `fd_listing`, the stand-in ffmpeg script.

### Established Patterns
- Reader threads own and close their streams; `stop` joins threads before closing the socket; one warning per stream and kind through `_warn_once`.
- Module constants in capitals; config validated at startup with one-line errors and exit status 2.
- Test seams are injectable attributes with real defaults (for example `Server.sleep`).
- The client's per-packet path takes no lock and does no work beyond the copy of the slice.

### Integration Points
- `Streamer._video_loop` → slot → pacer → `_send_frame` (or straight to `_send_frame` when `pace = false`)
- `Streamer._release` (wake and join the pacer)
- `validate_config`, `DEFAULT_CONFIG`, `server/config.example.toml`, `README.md`
- `FrameAssembler.add`, `Wire`, `VideoPipeline.handle` (pass `incomplete` to stats), `StreamStats.Snapshot`, `StatsOverlay`, the log line in `StreamClient`

</code_context>

<specifics>
## Specific Ideas

- Pacing trades delay for loss by design: up to a quarter of a frame interval (about 4 ms at 60 fps) on the last datagram of a large frame. That is a third of the product's 12 ms figure, so it is switchable and its cost is visible in the client's own delay number.
- The demo source at 720p60 produces about 27 Mbps (roughly 40 datagrams a frame); 1080p60 is around 100 or more. Pacing matters most at 1080p.
- A check worth scripting: with `pace = true`, the spread between a frame's first and last datagram seen by `tools/probe.py` is close to the planned spread; with `pace = false` it is near zero.

</specifics>

<deferred>
## Deferred Ideas

- FEC or retransmits (v2, WIFI-06; needs wire format v2).
- Kernel pacing (`SO_TXTIME`, `fq` qdisc): not reachable from the standard library on a default Ubuntu qdisc.
- A packet-loss option on the demo source (v2, WIFI-08), which would let loss handling be tested without Wi-Fi.
- Zero-copy hand-off of the assembled frame to VideoToolbox.
- Round-trip time and jitter in the overlay.
- Adaptive spread based on observed loss.

</deferred>

---

*Phase: 4-Wi-Fi stream quality*
*Context gathered: 2026-11-29*
