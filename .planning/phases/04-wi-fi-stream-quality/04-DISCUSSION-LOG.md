# Phase 4: Wi-Fi stream quality - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-29
**Phase:** 4-Wi-Fi stream quality
**Areas discussed:** Where pacing runs, What happens to a late frame, Pacing defaults, Where timestamps are taken, Single-buffer assembly on the client, What the loss counter counts

Run in `--auto` mode: every choice below was made by Claude taking the recommended option. No questions were put to the owner.

---

## Where pacing runs

| Option | Description | Selected |
|--------|-------------|----------|
| Separate pacer thread fed by a one-frame slot | The reader keeps draining ffmpeg's pipe; nothing queues | ✓ |
| Sleep between groups in the reader thread | Simpler, but a sleeping reader lets delay build up unseen in the pipe | |

**User's choice:** [auto] Separate pacer thread (recommended default)

---

## What happens to a late frame

| Option | Description | Selected |
|--------|-------------|----------|
| Finish the current frame without gaps; drop a frame still waiting when a newer one arrives | A slow frame costs only its own pacing | ✓ |
| Queue frames and send each paced | Delay grows whenever the sender falls behind | |
| Abandon the current frame mid-send | Guarantees a lost frame at the client | |

**User's choice:** [auto] Finish without gaps, newest wins (recommended default)

---

## Pacing defaults

| Option | Description | Selected |
|--------|-------------|----------|
| On by default, a quarter of the frame interval, groups of 4 | The approved plan's figures; about 4 ms at 60 fps | ✓ |
| On by default, 0.4 of the frame interval | Research's midpoint; about 7 ms at 60 fps | |
| Off by default | No added delay, no benefit until someone turns it on | |

**User's choice:** [auto] The approved plan's figures (recommended default)
**Notes:** The approved plan's fallback rule is kept: if the owner's Wi-Fi measurement shows more than 3 ms added delay with no fewer incomplete frames, pacing goes off.

---

## Where timestamps are taken

| Option | Description | Selected |
|--------|-------------|----------|
| Capture time and frame ID assigned by the reader | Pacing delay and pacer drops are visible on the client | ✓ |
| Assigned at send time (as today) | Would hide the delay pacing adds | |

**User's choice:** [auto] Assigned by the reader (recommended default)

---

## Single-buffer assembly on the client

| Option | Description | Selected |
|--------|-------------|----------|
| One buffer sized `count × 1380`, with a fallback for frames that do not fit the layout | Fast path for this server; any v1 sender still works | ✓ |
| Require 1380-byte slices | Would reject valid v1 senders | |
| Keep per-slice allocation | Leaves WIFI-04 undone | |

**User's choice:** [auto] One buffer with a fallback (recommended default)

---

## What the loss counter counts

| Option | Description | Selected |
|--------|-------------|----------|
| "incomplete": frames with some packets missing, shown beside the existing dropped count | Separates network loss from frames never sent or lost whole | ✓ |
| Rename "dropped" to "lost" and merge everything | Loses the distinction pacing is judged by | |

**User's choice:** [auto] A separate incomplete count (recommended default)

---

## Claude's Discretion

- Helper names, spin-versus-sleep threshold, README and log wording

## Deferred Ideas

- FEC or retransmits, kernel pacing, a loss option on the demo source, zero-copy hand-off to the decoder, round-trip time and jitter in the overlay, adaptive spread
