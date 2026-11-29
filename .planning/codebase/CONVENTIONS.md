---
last_mapped_commit: 88830dc4d94b660e01c61e5b40a5941a3bb0e533
last_mapped_at: 2026-11-29
---
# Coding Conventions

**Analysis Date:** 2026-11-29

No formatter, linter, or editorconfig is configured (no `.swiftformat`, `.swiftlint.yml`, `pyproject.toml`, `ruff.toml`). Style is held by hand; match the surrounding file.

## Naming Patterns

**Files:**
- Swift: one primary type per file, file named after it in UpperCamelCase (`StreamClient.swift`, `UDPReceiver.swift`, `VideoPipeline.swift`). Grouping files without a single type use a topic noun (`Protocol.swift` holds `Wire`, `Views.swift` holds SwiftUI views).
- Python: lowercase with hyphens for executables (`server/capture-streamd.py`), lowercase single word for tools (`tools/probe.py`). Both carry `#!/usr/bin/env python3`.
- Shell: lowercase hyphenated (`client/make-app.sh`, `server/install.sh`).

**Functions:**
- Python: `snake_case`; private helpers/methods get a leading underscore (`_inputs`, `_send_frame`, `_video_loop`); public lifecycle methods are bare (`start`, `stop`, `alive`). Async server handlers are plain verbs (`handle`, `serve_client`, `start_session`).
- Swift: `lowerCamelCase`, verbs for actions (`connect`, `disconnect`, `fail`, `processLines`), `private` by default; `private func` for everything not used outside the type.

**Variables:**
- Python: `snake_case`; module constants `UPPER_SNAKE` at the top (`PROTOCOL_VERSION`, `VIDEO_HEADER`, `PING_TIMEOUT`, `SOI`). Short local names are fine in tight loops (`m`, `f`, `t`, `fd`, `buf`).
- Swift: `lowerCamelCase`; units go in the name (`captureMicros`, `audioDelayMs`, `receiveBufferBytes`).

**Types:**
- Swift: `UpperCamelCase`. Caseless `enum` as a namespace for constants and pure functions (`Wire` in `client/Sources/CaptureStream/Protocol.swift`); nested `enum Key` for UserDefaults keys (`VideoSettings.Key`); raw-value `String` enums with `CaseIterable, Identifiable` for picker options (`VideoSettings.UpscaleTarget`).
- Python: `UpperCamelCase` classes (`Streamer`, `Server`).

## Code Style

**Formatting:**
- Python: 4-space indent, double quotes, f-strings, trailing-comma style as in `server/capture-streamd.py`. Lines up to about 115 characters (longest in the file is 113); wrap long calls with a hanging indent. `tools/probe.py` has a couple of ~130-character lines; avoid adding more.
- Swift: 4-space indent, K&R braces, double quotes. Lines usually under 120 characters, with a hard ceiling around 120-130 (a few lines in `client/Sources/CaptureStream/` reach ~212, mostly doc comments and the shader string; do not copy that). Single-expression `guard ... else { return }` on one line is normal.
- Python tuples/lists of ffmpeg arguments are grouped per logical flag on one line (see `Streamer._inputs`).

**Linting:**
- None. Swift builds with default `swift build`; Python is run directly. Keep Python stdlib-only (see `server/capture-streamd.py` docstring: "Python 3.11+, standard library only") and Swift free of third-party packages (`client/Package.swift` has no dependencies).

## Import Organization

**Order (Python):** stdlib only, alphabetical, plain `import x` lines first then `from x import y` (`from pathlib import Path` last), no blank-line groups.

**Order (Swift):** one import per line, alphabetical (`import Darwin` before `import Foundation`; `import AppKit` before `import SwiftUI`). No path aliases or barrel files; all sources are in the single module `CaptureStream`.

## Error Handling

**Python (server):**
- Catch narrow exceptions at I/O boundaries and keep going: `except OSError as e: log.warning("video send failed: %s", e)` in `Streamer._send_frame`; `except (ConnectionError, asyncio.IncompleteReadError): pass` in `Server.handle`.
- Bad client input never raises: malformed JSON is skipped (`except json.JSONDecodeError: continue`), invalid modes return `None` from `custom_mode` and the server replies `{"type": "error", "message": ...}`.
- Tell the client in-band (`{"type": "error", ...}` / `{"type": "stopped", ...}`) rather than raising or closing silently.
- Cleanup goes in `finally` (`Server.handle`) and escalates SIGTERM to SIGKILL on a timeout (`Streamer.stop`).
- Top level swallows only `KeyboardInterrupt` (`if __name__ == "__main__"` block).

**Swift (client):**
- Throwing initialisers for resource acquisition (`UDPReceiver.init ... throws`), caught once in the owner and turned into a user-facing string: `fail("Couldn't open the receive ports ...: \(error.localizedDescription)")` in `StreamClient.connect`.
- Failures surface as state, not exceptions: `StreamClient.State.failed(String)`; `fail(_:)` calls `disconnect()` then sets the state. Non-fatal server problems go to `warning`.
- Optional-return parsers for untrusted bytes (`Wire.parseVideo` returns `VideoPacket?`); malformed packets are dropped silently.
- `try?` is used for best-effort JSON and Metal setup (`JSONSerialization`, `device.makeLibrary`); degrade gracefully (Metal failure disables upscaling) instead of crashing. No `fatalError` or `precondition` in the code.
- Force unwrap appears only on provably valid values (`NWEndpoint.Port(rawValue: Wire.defaultControlPort)!`).

## Logging

**Python:** stdlib `logging`; module logger `log = logging.getLogger("capture-streamd")`, configured in `main()` with `format="%(levelname)s %(message)s"` at INFO. Use lazy `%` formatting, lowercase messages without trailing period: `log.info("client %s gone", peer_ip)`. `log.warning` for recoverable failures. `tools/probe.py` uses `print` because it is a report tool.

**Swift:** no logging framework. Diagnostics are opt-in `print` to stdout followed by `fflush(stdout)`, gated by launch flags (`--log-stats` -> `StreamClient.logStats`; `ControllerLink.log(_:)` prefixes `controller: `). Do not add `NSLog`/`os.Logger` unless introducing it everywhere.

## Comments

**When to Comment:**
- Comment the why and the non-obvious constraint, in plain sentences, not the what. Examples: `# MJPEG needs even dimensions for 4:2:0.` (`server/capture-streamd.py`), `// Drain everything that's queued so a burst never sits in the socket buffer.` (`client/Sources/CaptureStream/UDPReceiver.swift`).
- Python comments are lowercase-or-sentence, `#` with one space; trailing `#` comments for byte sizes on constants (`# 20 bytes`).
- Wire-format changes must be mirrored in three places with matching comments: the module docstring and constants in `server/capture-streamd.py`, `client/Sources/CaptureStream/Protocol.swift`, and `tools/probe.py`.

**Docstrings / doc comments:**
- Python: every module has a top docstring (what it does, wire format, requirements; `tools/probe.py` includes a usage line). Classes and non-trivial helpers get a one- or two-line `"""..."""` (`Streamer`, `custom_mode`, `Server.stop_session`). Small methods have none.
- Swift: `///` doc comments on types and non-obvious properties/functions (`/// Owns one streaming session: ...`, `/// Accepts "host" or "host:port".`). Use `// MARK: - Section` to divide long files (`ControllerLink.swift`). Property docs state units and value meaning (`/// 0 is off; up to 1 ...`).
- Prose style: no emoji, no exclamation marks, no temporal language.

## Function Design

**Size:** Python methods stay short, with long-running loops split into `_video_loop` / `_audio_loop`. Swift files are 55-300 lines; the largest are `VideoPipeline.swift` and `ControllerLink.swift`.

**Parameters:** Plain positional parameters in Python; Swift uses labelled parameters and default arguments for injectable dependencies (`load(_ defaults: UserDefaults = .standard)`).

**Return Values:** Python returns `None` for "invalid" (`custom_mode`); Swift returns optionals or tuples with named elements (`(width: Int, height: Int, fps: Int)`).

## Module Design

**Concurrency (Swift):** UI-facing state owners are `@MainActor final class ...: ObservableObject` with `@Published private(set)` state (`StreamClient`). Callbacks from `Network`/AppKit hop to the main actor with `Task { @MainActor in ... }` and capture `[weak self]`. Real-time paths use `os_unfair_lock` with `defer` unlock (`client/Sources/CaptureStream/AudioPlayer.swift`) and dedicated `DispatchQueue`s (`UDPReceiver`).

**Concurrency (Python):** asyncio for the control channel; blocking work moves off the loop with `asyncio.to_thread(streamer.start)`; streaming I/O uses daemon `threading.Thread`s plus a `threading.Event` for stop. Shared session state is guarded by `asyncio.Lock`.

**Settings:** Persisted values live in `UserDefaults` via `@AppStorage` or `VideoSettings.Key` constants; reuse the key constants, do not retype literals in new code.

**Exports / Barrel Files:** Not applicable. Swift classes are `final` unless subclassing is needed. Python scripts are single files; there is no package or `__init__.py`.

**Launch flags:** Debug and automation switches are CLI flags parsed in `CaptureStreamApp.applyLaunchArguments` (`--connect`, `--mode`, `--controller`, `--upscale`, `--no-upscale`, `--show-stats`, `--log-stats`); add new ones there and document them in its doc comment.

---

*Convention analysis: 2026-11-29*
