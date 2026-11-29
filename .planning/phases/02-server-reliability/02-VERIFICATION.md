---
phase: 02-server-reliability
verified: 2026-11-29T12:50:00Z
status: passed
score: 5/6 must-haves verified
covered_files:
  - server/capture-streamd.py
  - server/config.example.toml
  - server/tests/control_harness.py
  - server/tests/test_config.py
  - server/tests/test_control.py
  - server/tests/test_demo_integration.py
  - server/tests/test_hooks.py
  - server/tests/test_parse_hello.py
  - server/tests/test_ports.py
  - server/tests/test_streamer_child.py
  - server/tests/test_streamer_loops.py
  - server/tests/test_supervised_child.py
  - server/tests/test_supervisor.py
covered_digest: "v2:sha256:3b477edb366ef8e6dea7b9b02aa20be9cc23627dc3d0ec6f38e962792920d334"
behavior_unverified: 0
overrides_applied: 0
human_verification:
  - test: "Decide whether a JSON line that is not an object (for example [1,2], \"hello\", null) must get an error reply"
    expected: "ROADMAP SC2 and SRV-03 read 'a hello that is not a JSON object ... gets an error reply'. CONTEXT D-10 chose to ignore such lines silently, so the server sends nothing and the client waits. Either accept D-10 as an override or add an error reply in serve_client."
    why_human: "Roadmap wording and a locked CONTEXT decision disagree; only the developer can pick one."
  - test: "Confirm CI is green for the final commit f50127a on reliability-wifi-tests (Python 3.11 and 3.13 on Linux)"
    expected: "All jobs pass. Latest listed run was green (46263710841) but predates or may not include f50127a."
    why_human: "Only 3.12 on macOS was available locally."
---

# Phase 2: Server reliability Verification Report

**Phase Goal:** The server survives bad input, races and ffmpeg failures without leaking processes, descriptors or sockets, and tells the client why
**Verified:** 2026-11-29
**Status:** human_needed
**Re-verification:** No, initial verification
**Commit verified:** f50127a (HEAD; it landed while verification ran, so every check below was re-run against it)

## Goal Achievement

### Observable Truths (ROADMAP success criteria)

| # | Truth | Status | Evidence |
|---|-------|--------|----------|
| 1 | Two simultaneous `hello` leave one ffmpeg and one streamer; failed start gives `error` with reason, runs `post_stop`, leaks nothing | VERIFIED | Real server with `--demo`: two clients released by a barrier, 10 rounds, `pgrep -P <server>` always 1 child; the loser got `stopped`. After closing both clients, 0 children. With PATH lacking ffmpeg: reply in 0.01 s `{"type":"error","message":"couldn't start ffmpeg: [Errno 2] No such file or directory: 'ffmpeg'","fatal":true}`, connection stays open, `post_stop` hook ran (log: `running post_stop hook`), lsof descriptor count 34 before and after 40 further failed hellos. |
| 2 | A malformed `hello` (not an object, missing, non-numeric or out-of-range port) gets an `error` reply and the server keeps serving | UNCERTAIN | Error replies confirmed for: string port, 70000, 0, 1.5, true, NaN, null audio_port, `Infinity` and `1e999` width in custom mode, non-string mode, unknown mode. A 12-message burst on one connection got 12 replies, then a well-formed hello on a new connection got `ok` and video; no traceback. But lines `[1,2]`, `"hello"`, `null` get NO reply (silently ignored, `serve_client` filters non-dict before `parse_hello`; CONTEXT D-10). A missing port is defaulted to 47101/47102 (D-09), not an error. Literal roadmap text is not met for a non-object line. |
| 3 | Killing ffmpeg mid-session restarts it up to 3 times and the picture resumes without reconnecting; failed restart error carries ffmpeg's last stderr line | VERIFIED | Killed the specific ffmpeg PID with SIGKILL 4 times on one connection: after each of the first 3 a new child appeared, UDP frames resumed, frame IDs continued (1..8 then 8..350 then 350..746 then 748..1012). Client received `capture restarted` x3, then `{"type":"error","message":"ffmpeg exited","fatal":true}` on the 4th, no new hello. With a fake `ffmpeg` that prints `Cannot open /dev/video0: Device busy` and exits: `capture restarted: Cannot open /dev/video0: Device busy` x3 then fatal `ffmpeg exited: Cannot open /dev/video0: Device busy`. |
| 4 | No-boundary stream stays under 16 MB splitter buffer; timed-out hook is killed with its children and reaped | VERIFIED (note) | `_video_loop` clears the buffer when `len(buf) > MAX_FRAME_BUFFER` (16 MiB) and warns once; test asserts peak <= cap + 262144 (one read chunk), so the resident peak can transiently be 16 MiB + 256 KiB. Hook: set `HOOK_TIMEOUT=0.6`, hook spawned a nested tree (`sleep 731`, `sh -c "sleep 732 & sleep 733"`, `nohup sleep 734`); `run_hook` returned None after 0.61 s, `pgrep` found none, `os.waitpid(-1, WNOHANG)` raised ChildProcessError (nothing unreaped), under `-X dev -W error`. |
| 5 | Extra modes keep built-ins; undefined `default_mode` stops startup with a clear message | VERIFIED | Config with `[modes.x]`: `ok` reply `modes: ['720p60','1080p30','1080p60','x']`, built-in 1080p30 also served. `default_mode="nope"`: exit 2, stderr `capture-streamd: default_mode 'nope' is not a defined mode` preceded by one INFO "loaded config" log line, no traceback. TOML syntax error: exit 2, one `capture-streamd: cannot parse ...` line. |
| 6 | Loopback control-protocol tests pass under `-X dev -W error`; Phase 1 port and config tests include the new cases | VERIFIED | `python3 -X dev -W error -m unittest discover -s server/tests -t server`: Ran 112 tests, OK (twice, once before and once after f50127a). `test_control.py` covers unknown mode, bad ports, junk lines, ping timeout, takeover, simultaneous hellos, failed start, shutdown; `test_ports.py` and `test_config.py` have the added validate_config and merge cases. |

**Score:** 5/6 truths verified (1 uncertain, routed to human)

### Behavioral Spot-Checks

| Behavior | Command | Result | Status |
|----------|---------|--------|--------|
| Demo stream end to end | `tools/smoke.sh` | 319 complete frames, 0 incomplete, 63.8 fps, audio 1089 packets 0 gaps (also passed before f50127a) | PASS |
| Ping timeout drops session | silent client after hello, 4 s | ffmpeg child gone, client sees EOF | PASS |
| SIGTERM with live session | `kill -TERM` server | exit 0 in 0.02 s, ffmpeg gone, no traceback | PASS |
| Cleanup | `ps` for capture-streamd / ffmpeg / my sleeps after all runs | 0 processes | PASS |

### Requirements Coverage

| Requirement | Description | Status | Evidence |
|-------------|-------------|--------|----------|
| SRV-01 | Simultaneous hello leaves one ffmpeg and streamer | SATISFIED | 10 real-process rounds, 1 child each |
| SRV-02 | Failed start gives error with reason, post_stop, no leak | SATISFIED | See truth 1 |
| SRV-03 | Non-object, missing, non-numeric or out-of-range port gets error, never raises | PARTIAL | Error reply for all hello forms with a `type`; no reply for non-object lines (D-10); missing port defaults. Nothing raised, no traceback. Needs developer decision |
| SRV-04 | ffmpeg exit mid-session restarts up to 3 times, counters continue, hooks do not rerun | SATISFIED | Truth 3; frame IDs carried on |
| SRV-05 | Failed restart error includes last stderr line | SATISFIED | Truth 3, fake ffmpeg run |
| SRV-06 | Splitter buffer cannot grow past 16 MB | SATISFIED (note) | Cap enforced; transient peak cap + one 256 KiB read |
| SRV-07 | Timed-out hook killed with children and reaped | SATISFIED | Truth 4 |
| SRV-08 | Extra modes keep built-ins; undefined default_mode stops startup | SATISFIED | Truth 5 |
| TEST-02 | Loopback control tests with fake streamer | SATISFIED | Truth 6; all nine IDs appear in the plans' requirements and ROADMAP |

No orphaned requirement IDs: all nine are claimed by the plans. REQUIREMENTS.md still shows these nine as `[ ]` / "Pending" and ROADMAP shows Phase 2 "In Progress"; tracking should be updated once the status is settled.

### Anti-Patterns Found

No TBD, FIXME or XXX markers examined as blockers; no stubs found in the server code paths exercised. Hardening risks from the untracked `02-REVIEW.md` (not part of the success criteria, not independently confirmed by me):

| Item | Severity | Note |
|------|----------|------|
| CR-01: `send()` has no write timeout, a client that stops reading could wedge its handler and keep ffmpeg running | Warning | Review says reproduced. My flood attempt (1.6 MB of pings, 1 KB receive buffer) got a broken pipe and the session ended, so I could not reproduce it with that setup |
| CR-02: an exception in `_supervise` (for example EMFILE in the streamer constructor) leaves a dead session and the client never hears why | Warning | Review says reproduced; bears on "tells the client why" under resource exhaustion; not covered by the six criteria |
| CR-03: `_terminate` and `run_hook` wait with no timeout after SIGKILL while the lock is held | Warning | Reasoned only |
| WR-01..WR-08, IN-01..IN-04 | Info/Warning | See `02-REVIEW.md`; `02-REVIEW.md` is untracked in git |

### Human Verification Required

1. **Non-object JSON lines get no reply.** Send `[1,2]`, `"hello"` or `null` as a control line. Expected by ROADMAP SC2 and SRV-03: an `error` reply. Actual: nothing, by design in CONTEXT D-10. Either accept with an override or change `serve_client` to answer. If accepted, add to frontmatter:

```yaml
overrides:
  - must_have: "A malformed hello (not an object ...) gets an error reply"
    reason: "A line that is not a JSON object carries no type, so it is not identifiable as a hello; CONTEXT D-10 ignores it and keeps the connection"
    accepted_by: "{name}"
    accepted_at: "{ISO timestamp}"
```

2. **CI for final commit f50127a.** Confirm the Linux jobs (Python 3.11 and 3.13) are green. Not a gap, an item to confirm.

3. **Review findings CR-01 to CR-03.** Decide whether to fix now or defer; they are outside the six criteria.

### Gaps Summary

No blocking gaps. The server behaved correctly in every real-process scenario run: one ffmpeg under a simultaneous hello race, errors for malformed hellos with other clients still served, ffmpeg restart with frames resuming, fatal errors carrying a reason, clean hook kill, config merge and startup exit. The single open question is the literal wording of success criterion 2 for non-object lines.

---

_Verified: 2026-11-29_
_Verifier: Claude (gsd-verifier)_

## Resolution of Open Items

Completed 2026-11-29, after this report was written at commit `f50127a`.

1. **Criterion 2 / SRV-03 (lines that are not JSON objects got no reply).** Changed in `9200c9e`: a control line that fails to decode, is not an object, or has no string `type` is answered with `{"type": "error", "message": "expected a JSON object with a \"type\""}`. This supersedes decision D-10. Covered by new rows in `server/tests/test_control.py` (`[1,2]`, `"hello"`, `null`, `123`, a non-UTF-8 line, `{}`). A missing port still defaults to 47101/47102 by design (D-09).
2. **Code review criticals.** CR-01 (stalled client wedging its handler) fixed in `3d116ad`, CR-02 (unguarded supervisor) in `7eae72d`, CR-03 (unbounded wait after SIGKILL) in `599c1ee`; warnings WR-01 to WR-05 and WR-08 fixed in `eaf4f63`, `5b19a62`, `931af67`, `fa15ed0`, `a9661bd`. WR-06 (`hello` flood from one connection) and WR-07 (pid-reuse window) are not fixed: see `02-REVIEW.md`.
3. **Two reply-ordering faults found by CI on Linux**, fixed in `f50127a` and `03f6f4e`: every `hello` reply is now queued while the session lock is held.
4. **CI.** Pull request #1, run 46265686080 on commit `03f6f4e`: `server (3.11)`, `server (3.13)` and `client` all passed. The suite is 138 tests.
