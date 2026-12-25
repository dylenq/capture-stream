# Phase 2: Server reliability - Discussion Log

> **Audit trail only.** Do not use as input to planning, research, or execution agents.
> Decisions are captured in CONTEXT.md — this log preserves the alternatives considered.

**Date:** 2026-11-29
**Phase:** 2-Server reliability
**Areas discussed:** Session serialisation, Failure reporting to the client, What triggers an ffmpeg restart, Hooks on restart, Config validation, Test seams

Run in `--auto` mode: every choice below was made by Claude taking the recommended option. No questions were put to the owner.

---

## Session serialisation

| Option | Description | Selected |
|--------|-------------|----------|
| One lock across the whole transition, plus a generation number | Smallest change to a 360-line file; stale actors re-check the generation | ✓ |
| A single session-manager task fed by a queue | Removes lock-across-await hazards but rewrites the control flow | |

**User's choice:** [auto] One lock plus generation (recommended default)

---

## Failure reporting to the client

| Option | Description | Selected |
|--------|-------------|----------|
| `error` with an optional `"fatal": true` key; connection stays open | v1 clients ignore the key and still show the message | ✓ |
| Send `stopped` on a capture failure | Existing clients would treat it like a takeover and could not tell the two apart | |
| Close the connection on failure | The client would only see "Lost the connection" with no reason | |

**User's choice:** [auto] `error` with `"fatal": true` (recommended default)

---

## What triggers an ffmpeg restart

| Option | Description | Selected |
|--------|-------------|----------|
| A supervisor task that waits for ffmpeg to exit | Reacts at once; generation check makes it safe against takeover | ✓ |
| Restart from `check_frames` on the next ping (the approved plan's wording) | Waits up to a second and runs inside a client's read loop | |

**User's choice:** [auto] Supervisor task (recommended default)
**Notes:** Changes the mechanism in the approved plan, not the behaviour: three restarts with 1 s, 2 s, 4 s spacing.

---

## Hooks on restart

| Option | Description | Selected |
|--------|-------------|----------|
| Hooks run once per session | `pre_start` typically frees the card from another program; rerunning it mid-session is not needed | ✓ |
| Rerun `post_stop` and `pre_start` around each restart | Slower recovery; hooks may not be safe to repeat | |

**User's choice:** [auto] Once per session (recommended default)
**Notes:** Flagged in research as the owner's call; easy to change later.

---

## Config validation

| Option | Description | Selected |
|--------|-------------|----------|
| Merge `[modes.*]` over the built-ins; refuse to start on a bad `default_mode`, port or mode | Errors appear at startup, not at the first connect | ✓ |
| Warn and fall back to defaults | Hides a typo in the config | |

**User's choice:** [auto] Merge and fail at startup (recommended default)

---

## Test seams

| Option | Description | Selected |
|--------|-------------|----------|
| Fake streamer for protocol tests, plus a few real-child-process tests for descriptor cleanup | Fast and deterministic, with real evidence for the leak fixes | ✓ |
| Real ffmpeg in every test | Slow, and absent on some machines | |

**User's choice:** [auto] Fake streamer plus a few real-process tests (recommended default)

---

## Claude's Discretion

- Helper names, test file layout, log wording, dataclass or plain class for `Session`

## Deferred Ideas

- Stall detection for a live but silent ffmpeg
- Answering pings during `pre_start`
- Pacing (Phase 4), security (v2), `install.sh` Python path
