# Phase 3: Client reliability - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-29
**Phase:** 3-Client reliability
**Areas discussed:** Fixing the pipeline race, Bounding reassembly, What triggers a reconnect, Retry schedule, What the user sees while reconnecting, Driving pings and the watchdog, GPU back-pressure

Run in `--auto` mode: every choice below was made by Claude taking the recommended option. No questions were put to the owner.

---

## Fixing the pipeline race

| Option | Description | Selected |
|--------|-------------|----------|
| Confine pipeline state to one serial queue, with a generation number | No lock on the per-packet path; old-session work is discarded by generation | ✓ |
| Add a lock around the shared state | Simple, but takes a lock for every packet and still lets an old-session frame through | |

**User's choice:** [auto] Serial queue plus generation (recommended default)

---

## Bounding reassembly

| Option | Description | Selected |
|--------|-------------|----------|
| Cap at 8 partial frames and 4096 packets per frame, evict oldest | Fixed worst-case memory; 4096 packets is 5.6 MB per frame | ✓ |
| Evict by age (time since first packet) | Needs a clock on the per-packet path | |

**User's choice:** [auto] Cap by count (recommended default)

---

## What triggers a reconnect

| Option | Description | Selected |
|--------|-------------|----------|
| Pong silence or TCP loss, only after the session streamed | If pongs flow the server is alive and handles capture recovery itself | ✓ |
| Also reconnect when video stops | Would restart a healthy session while the server is already restarting ffmpeg | |

**User's choice:** [auto] Pong silence or TCP loss (recommended default)

---

## Retry schedule

| Option | Description | Selected |
|--------|-------------|----------|
| 0.5 s, 1 s, 2 s, then every 3 s for 30 s (the approved plan) | Quick recovery from a blip; gives up in reasonable time | ✓ |
| Backoff to 8 s with jitter over 60 s (research suggestion) | Jitter matters with many clients; this app has one | |

**User's choice:** [auto] The approved plan's schedule (recommended default)

---

## What the user sees while reconnecting

| Option | Description | Selected |
|--------|-------------|----------|
| Last frame stays, grey "Reconnecting…" banner, audio stopped | Clear that the picture is not live, without leaving the stream view | ✓ |
| Return to the connect form | Loses full screen and the user's place | |
| Dim the last frame | A visual change beyond this phase's scope | |

**User's choice:** [auto] Last frame plus banner (recommended default)

---

## Driving pings and the watchdog

| Option | Description | Selected |
|--------|-------------|----------|
| `DispatchSourceTimer` on a private queue | Keeps firing during menu tracking and window resize | ✓ |
| Keep the main run loop `Timer` | Pings stop while a menu is open, and the server drops the session after 3 s | |

**User's choice:** [auto] `DispatchSourceTimer` (recommended default)

---

## GPU back-pressure

| Option | Description | Selected |
|--------|-------------|----------|
| Count frames in flight; skip upscaling at 2 | Never blocks the video queue; a frame is shown un-upscaled instead of late | ✓ |
| Semaphore that waits for a free slot | Blocks the receive queue and builds delay | |

**User's choice:** [auto] Count and skip (recommended default)

---

## Claude's Discretion

- Event, effect and helper names; retry schedule as array or function; banner wording other than "Reconnecting…"

## Deferred Ideas

- Lost-frame count in the overlay (Phase 4), single-buffer assembly (Phase 4), round-trip time in the overlay, manual reconnect button, audio render-thread lock (v2), sender-address filter (v2)
