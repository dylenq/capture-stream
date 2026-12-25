# Phase 1: Test and CI foundations - Context

**Gathered:** 2026-11-29
**Status:** Ready for planning

<domain>
## Phase Boundary

Test scaffolds for the Python server and the Swift client, a golden packet-header check shared by both, and a GitHub Actions workflow that runs them on every push and pull request. Two pure extractions make the code testable. Nothing a user or a client on the wire can observe changes in this phase: no bug fixes, no new behaviour.

</domain>

<decisions>
## Implementation Decisions

### Swift test target
- **D-01:** Add `.testTarget(name: "CaptureStreamTests", dependencies: ["CaptureStream"], path: "Tests/CaptureStreamTests")` to `client/Package.swift` and test the existing executable target with `@testable import CaptureStream`. Do not split out a library target.
- **D-02:** The first Swift test written is a trivial one that only proves `@testable import` links. If it fails on the CI toolchain, fall back to a `CaptureStreamCore` library target holding `Protocol.swift`, the frame assembler and `StreamStats`, with the executable product name unchanged. — **Reversibility:** costly — moving files to a library later means marking every type the app uses `public`.
- **D-03:** No Swift test may touch Metal, MetalFX, VideoToolbox, AVAudioEngine or a real socket. Hosted macOS runners may have no GPU.

### Pure extractions (no behaviour change)
- **D-04:** Server: move the SOI/EOI scan out of `Streamer._video_loop` into a module-level pure function `split_frames(buf: bytearray) -> list[bytes]` that removes and returns every complete frame and leaves the remainder in `buf`. `_video_loop` calls it. Byte-for-byte the same frames as today, including the `del buf[:max(0, len(buf) - 2)]` trim when no SOI is found.
- **D-05:** Client: move reassembly state (`partials`, `lastShown`, the `Partial` struct) out of `VideoPipeline` into a `struct FrameAssembler` in a new file `client/Sources/CaptureStream/FrameAssembler.swift`. Its `mutating func add(_ packet: Wire.VideoPacket) -> Completed?` returns the JPEG `Data`, `captureMicros` and the number of frames skipped since the last one shown; `mutating func reset()` clears it. `VideoPipeline.handle` keeps the stats calls and the decode. Same drop rules as today.
- **D-06:** `StreamClient.split(_:)` changes from `private static` to `static` (internal) so it can be tested. No other visibility changes.
- **D-07:** Bounds, frame-ID restart handling and the queue fix are NOT done here; they belong to Phase 3. The extraction keeps today's behaviour, including its unbounded `partials`.

### Golden header fixtures
- **D-08:** Golden bytes live in `client/Tests/CaptureStreamTests/Fixtures/` as two files, `video_packet.bin` and `audio_packet.bin`, each a full header plus a short payload, with a `README.md` beside them giving the field values. They are committed, not generated at test time. — **Reversibility:** one-way — these bytes are the published wire format v1; changing them means breaking deployed clients and servers.
- **D-09:** A Python test packs the same field values with the server's `VIDEO_HEADER` / `AUDIO_HEADER` and asserts equality with the fixture bytes, and does the same with `tools/probe.py`'s structs. A Swift test parses the fixtures with `Wire.parseVideo` / `Wire.parseAudio` and asserts every field. Any one of the three layouts drifting fails a test.
- **D-10:** Field values use distinct non-symmetric numbers (for example frame ID `0x01020304`, index `5`, count `9`, capture time `0x1112131415161718`) so a swapped or shifted field cannot pass.

### Python tests
- **D-11:** Tests live in `server/tests/`, use only `unittest`, and are run with `python3 -X dev -W error -m unittest discover -s server/tests -t server`. A helper `server/tests/loader.py` loads `capture-streamd.py` and `tools/probe.py` by path with `importlib.util.spec_from_file_location`.
- **D-12:** Phase 1 tests characterise behaviour as it is today: `split_frames` (frame with EOI, frame ended by the next SOI, frame split across two reads, garbage before SOI, no SOI at all), `custom_mode` (limits, odd sizes rounded down, missing and non-numeric fields), and `load_config` (missing file gives defaults, a file overrides keys). Where today's behaviour is a known bug that Phase 2 fixes (a config with `[modes.x]` replaces the built-in modes; ports are not validated), the test asserts today's behaviour and carries a comment naming the requirement that will change it (`SRV-08`, `SRV-03`).
- **D-13:** `probe.py` is importable today only because its work is inside `main()`; keep it that way and do not restructure it beyond what loading needs.

### Swift tests
- **D-14:** Cover `Wire.parseVideo` / `parseAudio` (valid, too short, wrong magic, header-only packet rejected), `FrameAssembler` (in order, out of order, duplicate packet, older frame dropped once a newer one completed, `index >= count` rejected, skipped-frame count), `StreamStats` (fps and Mbps arithmetic, dropped counters reset per snapshot while the total persists, median delay), and `StreamClient.split` (`host`, `host:port`, bracketed IPv6 with and without a port).
- **D-15:** `StreamStats.snapshot()` reads `Date()` directly. Give it an injectable time source with a default (`snapshot(now: Date = Date())` and the same for `reset`) so the arithmetic is testable without sleeping.

### CI
- **D-16:** One workflow, `.github/workflows/ci.yml`, triggered on `push` and `pull_request`, with two jobs.
- **D-17:** `server` job on `ubuntu-24.04`, matrix Python 3.11 and 3.13: `py_compile` on `server/capture-streamd.py` and `tools/probe.py`, the unit tests, then `sudo apt-get install -y ffmpeg` and a smoke test.
- **D-18:** The smoke test is a script, `tools/smoke.sh`, usable locally and in CI: start `python3 server/capture-streamd.py --demo` with a temp config that binds `127.0.0.1`, wait for the port, run `python3 tools/probe.py 127.0.0.1 --mode 720p60 --seconds 5`, fail unless complete video frames and audio packets were received, and always stop the server. If `probe.py` has no machine-readable result, add a non-zero exit status when no complete frame arrived rather than parsing its text.
- **D-19:** `client` job on `macos-15`: `swift build -c release` then `swift test` in `client/`. A second step runs `swift test --sanitize=thread`; it is `continue-on-error: true` in this phase because the known data race is fixed in Phase 3, which then makes it blocking.
- **D-20:** Pin action major versions (`actions/checkout@v7`, `actions/setup-python@v7`). No caching, no artifacts, no release automation.
- **D-21:** The workflow is committed on the working branch. Pushing the branch and opening a pull request is the owner's call; the phase is verified locally with `tools/smoke.sh`, the Python tests and `swift test`, and CI is confirmed green after the owner pushes.

### Claude's Discretion
- Test file names and how cases are grouped into classes.
- The exact wording of `Fixtures/README.md`.
- Whether `tools/smoke.sh` waits for the port with a retry loop or by reading the server log.

</decisions>

<canonical_refs>
## Canonical References

**Downstream agents MUST read these before planning or implementing.**

### Scope and requirements
- `.planning/ROADMAP.md` § Phase 1 — goal and success criteria
- `.planning/REQUIREMENTS.md` — TEST-01, TEST-03, TEST-04, TEST-05
- `.planning/PROJECT.md` § Constraints — stdlib only, no Swift packages, wire format v1

### Research
- `.planning/research/SUMMARY.md` — recommended test setup, CI runner pins, disagreements and their resolution
- `.planning/research/STACK.md` — `@testable import` of the executable target, fixtures with `resources: [.copy("Fixtures")]`, `IsolatedAsyncioTestCase`, action versions
- `.planning/research/PITFALLS.md` — CI and test pitfalls (fixed ports, timing-based tests, runner toolchains)

### Codebase map
- `.planning/codebase/TESTING.md` — the manual test loop that exists today
- `.planning/codebase/CONVENTIONS.md` — Python and Swift style to match
- `.planning/codebase/STRUCTURE.md` — where new files go

### Wire format
- `server/capture-streamd.py` lines 8-34 — the header layouts and constants
- `client/Sources/CaptureStream/Protocol.swift` — the client's parser
- `README.md` — protocol section

</canonical_refs>

<code_context>
## Existing Code Insights

### Reusable Assets
- `tools/probe.py`: already a full receive-side client that counts complete and incomplete frames; the smoke test drives it instead of writing a new receiver.
- `--demo` source in `Streamer._inputs`: lavfi test pattern and tone, runs wherever ffmpeg is installed (including macOS and CI).
- `Wire.parseVideo` / `Wire.parseAudio` in `Protocol.swift`: already pure functions over `UnsafeRawBufferPointer`.
- `custom_mode(msg)` and `load_config(path)` in the server: already module-level and pure enough to test directly.

### Established Patterns
- The server is one file with a hyphen in its name; it cannot be imported with `import` and must be loaded by path.
- `VideoPipeline.handle` mixes stats, reassembly and decode in one method; `Wire.VideoPacket.payload` is an `UnsafeRawBufferPointer` valid only during the call, so the assembler must copy what it keeps (as the code does today).
- Swift files use `///` doc comments on types and non-obvious members, no `// MARK:` clutter, 4-space indent; Python uses module-level functions, short docstrings and `log.info`.

### Integration Points
- `Streamer._video_loop` → `split_frames`
- `VideoPipeline.handle` → `FrameAssembler.add`
- `VideoPipeline.reset` → `FrameAssembler.reset`
- `client/Package.swift` → new test target with a `Fixtures` resource directory
- `.gitignore` already ignores `.build/` and `__pycache__/`

</code_context>

<specifics>
## Specific Ideas

- Run Python tests with `-X dev -W error` so a leaked socket or file descriptor is a test failure. This matters most in Phase 2 but the command is fixed now so CI does not change later.
- `macos-14` was retired on 2026-11-02; do not use it. `macos-latest` and `ubuntu-latest` float, so pin the labels.

</specifics>

<deferred>
## Deferred Ideas

- A packet-loss option on the demo source for testing loss handling on a Mac (tracked as v2 requirement WIFI-08).
- Making the ThreadSanitizer step blocking: Phase 3, once the pipeline race is fixed.
- Control-protocol tests over loopback with a fake streamer: Phase 2 (TEST-02).
- Lint and format tooling (ruff, swift-format): not requested.

</deferred>

---

*Phase: 1-Test and CI foundations*
*Context gathered: 2026-11-29*
