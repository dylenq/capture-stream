---
last_mapped_commit: 8bd1e3836211766a6f60a18f1e81322a568ec9dd
last_mapped_at: 2026-11-29
---
# Coding Conventions

**Analysis Date:** 2026-11-29

Constraints that shape every convention: server is Python 3.11+ standard library only (one file, `server/capture-streamd.py`); client is Swift 5.10 with no third-party packages; wire format v1 stays compatible; nothing may add a queue to the video path (a frame is shown when complete or dropped).

## Naming Patterns

**Files:**
- Swift: one primary type per file, UpperCamelCase, file named after it (`client/Sources/CaptureStream/StreamClient.swift`, `ConnectionMachine.swift`, `UDPReceiver.swift`). Topic-noun files hold groups (`Protocol.swift` holds `Wire`, `Views.swift` holds the SwiftUI views).
- Python: executables lowercase with hyphens (`server/capture-streamd.py`), single lowercase word for tools (`tools/probe.py`). Test modules `server/tests/test_<topic>.py`; shared helpers are plain modules (`loader.py`, `control_harness.py`).
- Shell: lowercase hyphenated (`tools/smoke.sh`, `client/scripts/e2e-reconnect.sh`, `client/scripts/delay-compare.sh`, `client/make-app.sh`, `server/install.sh`).
- Swift tests: `<Type>Tests.swift` in `client/Tests/CaptureStreamTests/`.

**Functions and methods:**
- Python: `snake_case`; leading underscore for private (`_send_frame`, `_video_loop`, `_warn_once`); lifecycle methods bare (`start`, `stop`, `alive`); async handlers plain verbs (`handle`, `shutdown`). Pure helpers are module-level functions (`split_frames`, `pace_plan`, `restart_delay`, `parse_hello`, `custom_mode`, `validate_config`, `load_config`).
- Swift: `lowerCamelCase`, `private` by default; the pure state machine handles events via `handle(_:now:)`.

**Variables and constants:**
- Python module constants `UPPER_SNAKE` in one block near the top of `server/capture-streamd.py` (`PROTOCOL_VERSION`, `MAX_DATAGRAM`, `PING_TIMEOUT`, `SEND_TIMEOUT`, `HOOK_TIMEOUT`, `KILL_WAIT`, `RESTART_DELAYS`, `RESTART_WINDOW`, `MIN_PACE_GAP`, `PACE_SPIN`). Each tunable gets a trailing comment with its unit or purpose (`KILL_WAIT = 5.0  # longest to wait for a child to disappear after SIGKILL before abandoning it`). Tests patch these by name, so keep them module-level, not buried in methods.
- Swift: units in the name (`captureMicros`, `audioDelayMs`, `receiveBufferBytes`); timing constants are `static let` on the owning type with a doc comment (`ConnectionMachine.watchdog`, `connectTimeout`, `handshakeTimeout`, `giveUpWindow`, `stableStreaming`).
- Short locals are fine in tight loops (`m`, `f`, `t`, `fd`, `buf`).

**Types:**
- Swift `UpperCamelCase`. Caseless `enum` as a namespace (`Wire`); nested `enum Key` for `UserDefaults` keys; `enum State/Event/Effect: Equatable` inside a state machine (`ConnectionMachine`); a small protocol where a test double is needed (`FrameUpscaling`).
- Python classes `UpperCamelCase` (`Streamer`, `Server`, `Session`, `FrameSlot`, `Counters`, `ConfigError`).

## Code Style

**Formatting:**
- No formatter or linter is configured. Match the surrounding file.
- Python: 4-space indent, double quotes, f-strings, lines to about 115 characters (one line over 115 in `server/capture-streamd.py`; do not add more). Hanging indent for wrapped calls.
- Swift: 4-space indent, K&R braces, double quotes, lines normally under 120 (17 lines in `client/Sources/CaptureStream/` exceed 120, mostly the shader string and doc comments; do not copy that). One-line `guard ... else { return }` is normal.
- Server stays standard library only; client stays dependency-free (`client/Package.swift` lists no packages).

**Compile check:** CI runs `python -m py_compile server/capture-streamd.py tools/probe.py`; keep both files compiling on 3.11 (no 3.12-only syntax or APIs; `send` in `server/capture-streamd.py` catches the builtin `TimeoutError`, which `asyncio.wait_for` raises from 3.11).

## Import Organization

Python: stdlib only, one import per line, alphabetical (`import argparse`, `import asyncio`, ... `import tomllib`, `import weakref`, `from pathlib import Path`). Tests: stdlib first, then `from unittest import mock`, then local helpers (`from loader import ...`, `from control_harness import ...`); the server module is loaded by path, never imported (`srv = load_module(...)`).
Swift: system frameworks first, one per line, then `@testable import CaptureStream` in tests. No path aliases.

## Error Handling

**Server (`server/capture-streamd.py`):**
- One bounded send path for control messages: `send(writer, obj)` waits for `drain()` for at most `SEND_TIMEOUT` (2 s), serialises sends per writer with a lock (two tasks inside `drain()` on one transport raise `AssertionError` on 3.11), aborts the transport and re-raises on timeout. Use `send` for anything that may wait; `queue_reply` for fire-and-forget (swallows `OSError`/`RuntimeError`); `send_quietly` when a stalled or gone client is to be skipped. Never call `writer.write` + `drain` directly.
- Errors reach the client as messages, not exceptions or silent closes: `{"type": "error", "message": ..., "fatal": True}` for fatal ones (failed start, unknown mode, bad port, shutting down, gave up after restarts), `{"type": "stopped", ...}` on takeover. Messages are short lowercase sentences without a trailing period (`unknown mode 4k`, `video_port must be a whole number from 1 to 65535`, `couldn't start ffmpeg: ...`, `capture restarted: <last stderr>`). A failed start leaves the connection usable (the client may send `ping` or another `hello`).
- Bad client input never raises: malformed JSON lines are skipped, over-size control lines drop the client with one warning, parsers return `None` (`custom_mode`) or an error reply (`parse_hello`).
- Config errors: `validate_config` raises `ConfigError` with a one-line message and nothing else; `run()` prints `capture-streamd: <message>` to stderr and `sys.exit(2)`, with no traceback, before any port is bound. `is_int` rejects `bool` on purpose. `load_config` is a plain loader (it does not validate); `main()` validates.
- Log once per stream: `Streamer._warn_once(kind, message, *args)` records `kind` in `self._warned`, so a dead socket logs one `video send failed` or `audio send failed`, one `overflow`, not one per datagram. Use it for anything inside the per-frame or per-datagram loops.
- Narrow `except` at I/O boundaries (`except OSError as e:`); log and keep going. Cleanup in `finally`; child processes get SIGTERM to the process group, SIGKILL after a timeout, and are abandoned after `KILL_WAIT` rather than waited on forever. Hooks run under `HOOK_TIMEOUT`; a hung hook is killed with its children and a failing hook never raises (`log.warning("%s hook timed out", name)`).
- Frame data is never queued: a one-frame slot (`FrameSlot`) holds the newest frame, the pacer takes it, an older frame is dropped whole and counted.

**Client:**
- Failures become state: `StreamClient.State.failed(String)`; non-fatal server problems set `warning`. The connection logic is the pure `ConnectionMachine` returning `[Effect]` (`ConnectionMachine.swift`); events carry the attempt `token` and a stale token is ignored; `StreamClient` performs the effects.
- Time comes in as an argument (`now:`), from a clock that keeps counting while the Mac sleeps (`StreamClient.clock`).
- Untrusted bytes are parsed by optional-returning functions (`Wire.parseVideo`, `Wire.parseAudio`); a malformed packet is dropped silently. Forged far-ahead frame IDs must not stall reassembly (`FrameAssembler`).
- `try?` only for best-effort setup (JSON, Metal); degrade, do not crash (Metal failure disables upscaling; hardware JPEG decode falls back to ImageIO after 3 consecutive failures; a decode call that fails drops the session and rebuilds it). No `fatalError` or `precondition`; force unwrap only on provably valid constants.

**Scripts:** `set -euo pipefail` (`tools/smoke.sh`) or `set -u` with explicit checks (`client/scripts/e2e-reconnect.sh`); always clean up through a `trap ... EXIT`; record pids and kill only those, never by name; print `SKIP: <reason>` and exit 77 when the environment cannot run the check; exit 2 for bad usage.

## Logging

- Server: `logging` with `log = logging.getLogger("capture-streamd")`, configured once in `main()` with `format="%(levelname)s %(message)s"` at `INFO`. `log.info` for lifecycle, `log.warning` for recoverable faults. Use `%s` arguments, not f-strings, in log calls. Config errors go to stderr via `print` and exit 2, not through `log`.
- Client: `print` for the opt-in `--log-stats` / state lines (`state: ...`, the stats line, `controller: ...`); `os` logging elsewhere. Stats lines are machine-read by `client/scripts/delay-compare.sh` (`video NNms`) and `client/scripts/e2e-reconnect.sh`; keep their text stable.
- `tools/probe.py` prints a fixed report format that `smoke.sh`, `pace_evidence.py` and `test_demo_integration.py` parse (`video: N`, `messages:`, `incomplete`, `missing`); keep the labels.

## Comments

- Comment why and the non-obvious constraint, in plain sentences: `# a frame that never ends must not grow the buffer without bound`, `# the lock is free: a takeover or a disconnect may run now`. Python trailing comments carry byte sizes and units (`# 20 bytes`).
- Mark test seams where they are declared (`# Test seams for the pacer: a clock, a wait that a new frame or a stop interrupts, and a yield.`, `self.sleep = asyncio.sleep  # test seam for the restart backoff`).
- State measured facts as measured and quote the number with its condition (the pacer's CPU cost, start-up drops, the packed buffer's worst case); commits `8686f45`, `aca9beb` and `235549e` corrected comments that overstated.
- Docstrings: every Python module has a top docstring (what it does, wire format or usage); classes and non-trivial helpers get one or two lines. Swift: `///` on types and non-obvious members, units and meaning stated; `// MARK: - Section` for long files.
- Wire-format changes are mirrored by hand in three places with matching comments: `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, `tools/probe.py`; `server/tests/test_wire_golden.py` and the Swift `WireTests` fail if they drift from the fixtures.
- Prose: no emoji, no exclamation marks, no temporal language ("now", "no longer") in comments or docs.

## Function and Module Design

- Keep logic that can be pure pure: `split_frames`, `pace_plan`, `restart_delay`, `frame_loss` (probe), `FrameAssembler`, `ConnectionMachine`. Side effects live in thin wrappers (`Streamer`, `Server`, `StreamClient`).
- Time, sleeping and construction are injectable attributes with real defaults (`Server.sleep`, `Server.streamer_factory`, `Server.run_hook`, `Streamer.clock`, `pace_sleep`, `pace_yield`); Swift uses defaulted init parameters (`VideoPipeline`'s `frameHook`, `upscaler`, `showHook`, `decodeCall`).
- Threads: server shared state is touched by one writer (`Server.session` only on the event loop; counters single-writer). Client reassembly and decoder state belong to the `"video"` queue only; settings cross threads through locks (`OSAllocatedUnfairLock`, `NSLock`, `os_unfair_lock`); take the audio ring lock before the stats lock, never the reverse.
- Exports: Swift is a single module, internal visibility; mark things `private` unless a test or another type needs them (tests use `@testable import`). Python has no `__all__`; the server is a script with `run()` under `if __name__ == "__main__":`.
- No barrel files.

## Commit and Branch Style

From `git log --oneline -40`: `<type>(<scope>): <lowercase imperative sentence>` with no trailing period. Types seen: `docs` (17), `fix` (12), `feat` (5), `test` (4), `perf` (2). Scope is the phase number, optionally with the plan number (`fix(04): ...`, `feat(04-01): ...`, `test(03-03): ...`, `docs(phase-04): update tracking after execution`). Subjects say what the code now does or what was corrected (`fix(03): drop the video session when the decode call itself fails`, `perf(04): shorten the pacer's yield before each group to 50 microseconds`). One logical change per commit; a code fix and its test may share a commit, a test-only change uses `test(...)`. Author is `dylenq`; no Claude attribution in commits or PRs. Work on a branch (current: `reliability-wifi-tests`), not `main`.

## Prescriptive Summary

1. New server behaviour: one bounded send path, errors to the client as messages, `_warn_once` for repeating faults, constants at the top with a comment.
2. New config key: add to `DEFAULT_CONFIG`, validate in `validate_config` with a one-line message, document in `server/config.example.toml`, test in `server/tests/test_config.py` and `test_startup_config.py` (exit 2, one line).
3. New wire field: change all three definitions, the fixtures' README, and both golden test suites together; keep version 1 compatible; new server events are safe because clients ignore unknown control types.
4. New time-dependent logic: take time as an argument or an injected attribute, add a test that never reads the real clock.
5. Never queue video; drop and count instead.

---

*Convention analysis: 2026-11-29*
