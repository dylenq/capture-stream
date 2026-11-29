# Phase 1: Test and CI foundations - Research

**Researched:** 2026-11-29
**Domain:** unittest and XCTest scaffolds, two pure extractions, golden wire-format fixtures, GitHub Actions
**Confidence:** HIGH (everything below was read or run in this repo today; the one gap is the macos-15 default toolchain, Xcode 16.4, which could not be run here)

<user_constraints>
## User Constraints (from CONTEXT.md)

### Locked Decisions
- **D-01:** Add `.testTarget(name: "CaptureStreamTests", dependencies: ["CaptureStream"], path: "Tests/CaptureStreamTests")` to `client/Package.swift` and test the existing executable target with `@testable import CaptureStream`. Do not split out a library target.
- **D-02:** The first Swift test written is a trivial one that only proves `@testable import` links. If it fails on the CI toolchain, fall back to a `CaptureStreamCore` library target holding `Protocol.swift`, the frame assembler and `StreamStats`, with the executable product name unchanged. (costly to reverse)
- **D-03:** No Swift test may touch Metal, MetalFX, VideoToolbox, AVAudioEngine or a real socket. Hosted macOS runners may have no GPU.
- **D-04:** Server: move the SOI/EOI scan out of `Streamer._video_loop` into a module-level pure function `split_frames(buf: bytearray) -> list[bytes]` that removes and returns every complete frame and leaves the remainder in `buf`. `_video_loop` calls it. Byte-for-byte the same frames as today, including the `del buf[:max(0, len(buf) - 2)]` trim when no SOI is found.
- **D-05:** Client: move reassembly state (`partials`, `lastShown`, the `Partial` struct) out of `VideoPipeline` into a `struct FrameAssembler` in a new file `client/Sources/CaptureStream/FrameAssembler.swift`. Its `mutating func add(_ packet: Wire.VideoPacket) -> Completed?` returns the JPEG `Data`, `captureMicros` and the number of frames skipped since the last one shown; `mutating func reset()` clears it. `VideoPipeline.handle` keeps the stats calls and the decode. Same drop rules as today.
- **D-06:** `StreamClient.split(_:)` changes from `private static` to `static` (internal) so it can be tested. No other visibility changes.
- **D-07:** Bounds, frame-ID restart handling and the queue fix are NOT done here; they belong to Phase 3. The extraction keeps today's behaviour, including its unbounded `partials`.
- **D-08:** Golden bytes live in `client/Tests/CaptureStreamTests/Fixtures/` as two files, `video_packet.bin` and `audio_packet.bin`, each a full header plus a short payload, with a `README.md` beside them giving the field values. Committed, not generated at test time. (one-way: these bytes are wire format v1)
- **D-09:** A Python test packs the same field values with the server's `VIDEO_HEADER` / `AUDIO_HEADER` and asserts equality with the fixture bytes, and does the same with `tools/probe.py`'s structs. A Swift test parses the fixtures with `Wire.parseVideo` / `Wire.parseAudio` and asserts every field.
- **D-10:** Field values use distinct non-symmetric numbers (for example frame ID `0x01020304`, index `5`, count `9`, capture time `0x1112131415161718`).
- **D-11:** Tests live in `server/tests/`, use only `unittest`, and are run with `python3 -X dev -W error -m unittest discover -s server/tests -t server`. A helper `server/tests/loader.py` loads `capture-streamd.py` and `tools/probe.py` by path with `importlib.util.spec_from_file_location`.
- **D-12:** Phase 1 tests characterise behaviour as it is today: `split_frames` (frame with EOI, frame ended by the next SOI, frame split across two reads, garbage before SOI, no SOI at all), `custom_mode` (limits, odd sizes rounded down, missing and non-numeric fields), and `load_config` (missing file gives defaults, a file overrides keys). Where today's behaviour is a known bug that Phase 2 fixes (a config with `[modes.x]` replaces the built-in modes; ports are not validated), the test asserts today's behaviour and carries a comment naming the requirement that will change it (`SRV-08`, `SRV-03`).
- **D-13:** `probe.py` is importable today only because its work is inside `main()`; keep it that way and do not restructure it beyond what loading needs.
- **D-14:** Cover `Wire.parseVideo` / `parseAudio` (valid, too short, wrong magic, header-only packet rejected), `FrameAssembler` (in order, out of order, duplicate packet, older frame dropped once a newer one completed, `index >= count` rejected, skipped-frame count), `StreamStats` (fps and Mbps arithmetic, dropped counters reset per snapshot while the total persists, median delay), and `StreamClient.split` (`host`, `host:port`, bracketed IPv6 with and without a port).
- **D-15:** `StreamStats.snapshot()` reads `Date()` directly. Give it an injectable time source with a default (`snapshot(now: Date = Date())` and the same for `reset`) so the arithmetic is testable without sleeping.
- **D-16:** One workflow, `.github/workflows/ci.yml`, triggered on `push` and `pull_request`, with two jobs.
- **D-17:** `server` job on `ubuntu-24.04`, matrix Python 3.11 and 3.13: `py_compile` on `server/capture-streamd.py` and `tools/probe.py`, the unit tests, then `sudo apt-get install -y ffmpeg` and a smoke test.
- **D-18:** The smoke test is a script, `tools/smoke.sh`, usable locally and in CI: start `python3 server/capture-streamd.py --demo` with a temp config that binds `127.0.0.1`, wait for the port, run `python3 tools/probe.py 127.0.0.1 --mode 720p60 --seconds 5`, fail unless complete video frames and audio packets were received, and always stop the server. If `probe.py` has no machine-readable result, add a non-zero exit status when no complete frame arrived rather than parsing its text.
- **D-19:** `client` job on `macos-15`: `swift build -c release` then `swift test` in `client/`. A second step runs `swift test --sanitize=thread`; it is `continue-on-error: true` in this phase.
- **D-20:** Pin action major versions (`actions/checkout@v7`, `actions/setup-python@v7`). No caching, no artifacts, no release automation.
- **D-21:** The workflow is committed on the working branch. Pushing the branch and opening a pull request is the owner's call; the phase is verified locally with `tools/smoke.sh`, the Python tests and `swift test`, and CI is confirmed green after the owner pushes.

### Claude's Discretion
- Test file names and how cases are grouped into classes.
- The exact wording of `Fixtures/README.md`.
- Whether `tools/smoke.sh` waits for the port with a retry loop or by reading the server log.

### Deferred Ideas (OUT OF SCOPE)
- A packet-loss option on the demo source (WIFI-08).
- Making the ThreadSanitizer step blocking: Phase 3.
- Control-protocol tests over loopback with a fake streamer: Phase 2 (TEST-02).
- Lint and format tooling (ruff, swift-format).
</user_constraints>

<phase_requirements>
## Phase Requirements

| ID | Description | Research Support |
|----|-------------|------------------|
| TEST-01 | `python3 -m unittest discover server/tests` covers the JPEG splitter, `custom_mode`, port validation and config loading | "Python server" sections: exact `split_frames` body, `custom_mode` and `load_config` behaviour table, what "port validation" can honestly cover, the `__init__.py` requirement |
| TEST-03 | `swift test` covers packet parsing, frame reassembly, stats arithmetic and host/port parsing | "Swift client" sections: `FrameAssembler` skeleton compiled and run, `StreamStats` time injection, the `@MainActor` hazard on `split`, working `Package.swift` stanza |
| TEST-04 | A test fails when the server's header layout and the client's parser disagree | Golden fixtures section: Python side checks server and probe structs, Swift side checks the parser, all against the same committed bytes |
| TEST-05 | Every push and PR runs Python tests, a demo smoke test, Swift build and tests in Actions | `probe.py` exit-status change, `tools/smoke.sh` design, workflow notes |
</phase_requirements>

## Project Constraints (from CLAUDE.md)

- Server: Python 3.11+, standard library only. Client: no third-party Swift packages, macOS 14+, swift-tools 5.10.
- Wire format is version 1 and stays compatible; changing a header is not allowed.
- Never add a queue to the video path (the extractions must not buffer anything new).
- The packet header is defined three times (`server/capture-streamd.py`, `client/.../Protocol.swift`, `tools/probe.py`); the fixtures are the first thing that ties them together.
- CI runners: pin `macos-15` and `ubuntu-24.04` (`macos-14` retired 2026-11-02).
- Git: work on a branch (current branch is `reliability-wifi-tests`), commit as `dylenq`, no Claude attribution in commits or PRs.
- Swift style: `///` doc comments on types and non-obvious members, 4-space indent, no `// MARK:`. Python: module-level functions, short docstrings, `log.info`.

## Summary

Every piece of the plan was tried in a scratch copy (`/private/tmp/claude-501/-Users-dylenquyn-Documents/b0153d37-5db9-4dbe-8441-1172c32d408b/scratchpad`); the repo was not touched. The Swift test target on the executable target works as decided (D-01) with one catch the CONTEXT did not anticipate: `StreamClient` is `@MainActor`, so its `static func split` is main-actor-isolated even after `private` is removed, and a plain XCTest method cannot call it (compile error). Mark the test method `@MainActor`; that was run and passes. No library split is needed.

The Python side needs three things beyond the CONTEXT: (1) `server/tests/__init__.py` must exist, or `discover -s server/tests -t server` fails with "Start directory is not importable"; (2) `-X dev -W error` does NOT turn a leaked socket or file into a test failure (verified: the run prints `ResourceWarning` as "Exception ignored" and still ends `OK`), so D-11's stated purpose is not met unless a `sys.unraisablehook` guard is added to `loader.py` (verified working, code below); (3) `probe.py` exits 0 whatever it received, so one small edit (return an int from `main()`) is required for the smoke test. Importing both `capture-streamd.py` and `probe.py` by path runs nothing and starts no threads (verified on Python 3.12 and 3.15 under `-X dev -W error`). The smoke test works end to end today with `--demo`, a `127.0.0.1` bind and non-default ports: 313 complete frames, 0 incomplete, 1070 audio packets in 5 s.

**Primary recommendation:** do the two extractions and the probe exit status first, commit the golden fixtures with the README, then write the tests; use the code skeletons below, which compiled and ran.

## Architectural Responsibility Map

| Capability | Primary Tier | Secondary Tier | Rationale |
|------------|-------------|----------------|-----------|
| JPEG frame splitting | Server process (`split_frames`, pure) | none | Called by the ffmpeg-pipe reader thread; pure so tests need no ffmpeg |
| Packet header layout | Wire format shared by three files | Golden fixtures in `client/Tests/.../Fixtures` | Fixtures are the single source tying server, probe and client together |
| Frame reassembly | Client video receive queue (`FrameAssembler`, value type) | none | Owned by one queue; extraction keeps that ownership |
| Stats arithmetic | Client (`StreamStats`) | none | Time injected so tests need no sleeping |
| Smoke test | `tools/smoke.sh` (local and CI) | `probe.py` as receiver | Uses the real server and the real receive-side client |
| CI orchestration | GitHub Actions | none | Two independent jobs, no shared state |

## Standard Stack

No packages are installed. Everything is stdlib, XCTest and SwiftPM. [VERIFIED: ran `python3 -m unittest`, `swift test` locally]

| Tool | Version | Purpose |
|------|---------|---------|
| Python `unittest` | 3.11, 3.13 on CI; 3.12.14 locally | Server tests |
| XCTest via SwiftPM | Xcode 27.2 / Swift 6.4.2 locally; Xcode 16.4 (default) on `macos-15` | Client tests |
| `actions/checkout` | `@v7` (latest v7.0.1, 2026-07-20) | [VERIFIED: `gh api repos/actions/checkout/releases/latest` today] |
| `actions/setup-python` | `@v7` (latest v7.1.0, 2026-10-22) | [VERIFIED: `gh api repos/actions/setup-python/releases/latest` today] |
| ffmpeg | `apt-get install -y ffmpeg` on ubuntu-24.04 | The Ubuntu 24.04 image readme (image 20261122.23.1) lists no ffmpeg, so install it. [VERIFIED: grep of the runner-images readme returned no `ffmpeg` line] |

### Package Legitimacy Audit

No external packages are installed in this phase (stdlib, XCTest, SwiftPM, Apple tools, `apt` ffmpeg from the Ubuntu archive). Audit table: not applicable. `apt` ffmpeg is a distro package, not an npm/PyPI/crates dependency.

## Architecture Patterns

### System Architecture Diagram

```
 push / pull_request
        |
        v
 .github/workflows/ci.yml
   |                                  |
   v                                  v
 job server (ubuntu-24.04, py 3.11 + 3.13)      job client (macos-15, Xcode 16.4 default)
   py_compile  server + probe                      swift build -c release
   python -X dev -W error -m unittest discover     swift test
     server/tests  --reads-->  client/Tests/.../Fixtures/*.bin   <--reads--  Swift tests
   apt install ffmpeg                              swift test --sanitize=thread (continue-on-error)
   tools/smoke.sh:
     pick 3 free ports -> temp config (listen 127.0.0.1)
     capture-streamd.py --demo --config tmp  (ffmpeg lavfi -> MJPEG on a pipe)
        |  video/audio UDP on 127.0.0.1
        v
     probe.py --port P --video-port V --audio-port A --seconds 5   -> exit 0 only if frames and audio arrived
     trap: stop server, remove temp dir
```

### Recommended Project Structure

```
server/tests/__init__.py            # required; adds its own dir to sys.path (see Pitfall 1)
server/tests/loader.py              # load_module(), StrictTestCase (unraisable guard)
server/tests/test_split_frames.py
server/tests/test_custom_mode.py
server/tests/test_config.py
server/tests/test_wire_golden.py    # fixture bytes vs VIDEO_HEADER / AUDIO_HEADER / probe structs
client/Sources/CaptureStream/FrameAssembler.swift
client/Tests/CaptureStreamTests/{LinkTests,WireTests,FrameAssemblerTests,StreamStatsTests,SplitHostTests}.swift
client/Tests/CaptureStreamTests/Fixtures/{video_packet.bin,audio_packet.bin,README.md}
tools/smoke.sh
.github/workflows/ci.yml
```

### Server: exact current behaviour of `_video_loop`

[VERIFIED: read `server/capture-streamd.py:163-191` this session] The scan, verbatim:

```python
            buf += chunk
            while True:
                start = buf.find(SOI)
                if start < 0:
                    del buf[:max(0, len(buf) - 2)]
                    break
                if start:
                    del buf[:start]
                end = buf.find(EOI, 3)
                next_start = buf.find(SOI, 3)
                if end >= 0 and (next_start < 0 or end < next_start):
                    frame_end = end + 2
                elif next_start >= 0:
                    frame_end = next_start
                else:
                    break
                frame_id = (frame_id + 1) & 0xFFFFFFFF
                self._send_frame(frame_id, bytes(buf[:frame_end]))
                del buf[:frame_end]
```

Constants [VERIFIED: `server/capture-streamd.py:38-39`]: `SOI = b"\xff\xd8\xff"` and `EOI = b"\xff\xd9"`.

Branches: (a) no SOI: keep only the last 2 bytes of the buffer (so a SOI split across reads survives), break; (b) SOI not at 0: delete the garbage before it; (c) EOI found at or after index 3 and before any second SOI: frame ends just after the EOI; (d) otherwise a second SOI at or after index 3: frame ends at that SOI (EOI-less cards); (e) neither: break and wait for more data (buffer grows without bound, a Phase 2 item); anything between an EOI and the next SOI is left in `buf` and removed as garbage by branch (b) on the next pass. Frame IDs are assigned and `_send_frame` called per frame; `_send_frame` does not touch `buf`, so moving the sends after the scan loop is behaviour-identical (only the sends happen after the scan of the whole chunk, not interleaved).

Extraction that was run against the cases below (byte-for-byte same logic):

```python
def split_frames(buf):
    """Remove and return every complete JPEG in buf; leave the unfinished remainder."""
    frames = []
    while True:
        start = buf.find(SOI)
        if start < 0:
            del buf[:max(0, len(buf) - 2)]
            break
        if start:
            del buf[:start]
        end = buf.find(EOI, 3)
        next_start = buf.find(SOI, 3)
        if end >= 0 and (next_start < 0 or end < next_start):
            frame_end = end + 2
        elif next_start >= 0:
            frame_end = next_start
        else:
            break
        frames.append(bytes(buf[:frame_end]))
        del buf[:frame_end]
    return frames
```

and in `_video_loop`: `buf += chunk` then `for frame in split_frames(buf): frame_id = (frame_id + 1) & 0xFFFFFFFF; self._send_frame(frame_id, frame)`.

Observed results (S=`b"\xff\xd8\xff"`, E=`b"\xff\xd9"`; run, not assumed) for characterisation tests:

| Input | Frames returned | Remainder in `buf` |
|-------|-----------------|--------------------|
| `S+b"AB"+E` | `[S+b"AB"+E]` | `b""` |
| `S+b"AB"+E+b"xx"` | `[S+b"AB"+E]` | `b"xx"` |
| `S+b"A"+E+S+b"B"+E` | two frames | `b""` |
| `S+b"A"+S+b"B"` (no EOI) | `[S+b"A"]` | `S+b"B"` |
| `S+b"A"+S+b"B"+E` (EOI after next SOI) | `[S+b"A"]`, `[S+b"B"+E]` | `b""` |
| `b"zz"+S+b"A"+E` | `[S+b"A"+E]` | `b""` |
| `S+b"A"+E+b"junk"+S+b"B"+E` | two frames, `junk` dropped | `b""` |
| `b"abcdef"` (no SOI) | `[]` | `b"ef"` |
| `b"a"` | `[]` | `b"a"` |
| `b"abc\xff\xd8"` | `[]` | `b"\xff\xd8"` |
| `S+b"AB"` (unfinished) | `[]` | `S+b"AB"` |
| `S+b"\xd9"` (4 bytes `ff d8 ff d9`) | `[]` | unchanged | 

The last row is a quirk to pin: EOI is searched from index 3, so the 4-byte string `ff d8 ff d9` is not a complete frame. Test frames must have at least one body byte between the SOI and the EOI. Frame split across two reads: call `split_frames` on the first half (returns `[]`, remainder kept), append the second half to the same `bytearray`, call again (returns the frame). Also pin that the function mutates `buf` in place (same object).

Also noted (not for Phase 1 tests): an EXIF thumbnail inside a JPEG would contain its own EOI and split the frame early. The code comment says EOI "can't occur inside JPEG data"; capture-card MJPEG normally has no thumbnails. [ASSUMED]

### Server: `custom_mode` and `load_config` behaviour (run today)

[VERIFIED: read `server/capture-streamd.py:322-331` and `60-68`]. `custom_mode`:

```python
    try:
        width, height, fps = int(msg["width"]), int(msg["height"]), int(msg["fps"])
    except (KeyError, TypeError, ValueError):
        return None
    if not (160 <= width <= 4096 and 160 <= height <= 4096 and 1 <= fps <= 240):
        return None
    # MJPEG needs even dimensions for 4:2:0.
    return {"width": width & ~1, "height": height & ~1, "fps": fps}
```

Observed (run): `{"width":161,"height":721,"fps":60}` gives `{'width': 160, 'height': 720, 'fps': 60}`; `160,160,1` and `4096,4096,240` are accepted as is (boundaries); `159`, `4097`, `fps 0`, `fps 241` give `None`; `{"width":"1280","height":720.9,"fps":"60"}` gives `{1280, 720, 60}` (strings and floats coerced); `"abc"`, `None`, `{}`, `"1e3"` (string) give `None`; `True` becomes 1 and gives `None`; float `1e3` gives `{'width': 1000, ...}`; float `nan` gives `None`; a non-dict `msg` (`None`, `[1]`) gives `None` (TypeError caught). **Bug found:** float `inf` (reachable because `json.loads` accepts `Infinity`) raises `OverflowError: cannot convert float infinity to integer`, which is not caught. Pin with `assertRaises(OverflowError)` and a comment naming SRV-03 (a malformed `hello` must not raise in the handler), or leave it out; the planner should pick one and note it in the test.

`load_config(path)`: `config = dict(DEFAULT_CONFIG)` is a shallow copy, then `config.update(tomllib.load(f))` when `path and Path(path).exists()`. Observed: `load_config(None)` and `load_config("/nonexistent/x.toml")` both `== DEFAULT_CONFIG` but not `is` it, and `load_config(None)["modes"] is DEFAULT_CONFIG["modes"]` is True, so **tests must never mutate the returned `modes`**. A file with `control_port = 99999` and `[modes.x]` gives `control_port == 99999`, `list(modes) == ['x']` (built-ins gone, SRV-08) and `default_mode == '720p60'` (now undefined). `control_port = "abc"` is returned as the string `"abc"` (unvalidated). Invalid TOML raises `tomllib.TOMLDecodeError`. In tests, write the temp TOML with `with open(...)` (a bare `open(...).write(...)` leaks a file under `-X dev`).

### What the "port validation" test can honestly cover in Phase 1

[VERIFIED: grep and read of the server] No function validates ports today. Ports appear in exactly two places: `int(msg.get("video_port", 47101)), int(msg.get("audio_port", 47102))` inline inside the async `Server.start_session` (lines 301-302, which also spawns ffmpeg and cannot be unit-called without a fake), and `config["control_port"]` passed straight to `asyncio.start_server`. CONTEXT forbids new extractions beyond `split_frames` and `FrameAssembler`. What can be tested honestly, as characterisation with an `SRV-03` / `SRV-08` comment:

1. `load_config` passes `control_port` through unvalidated (`99999` and `"abc"` come back unchanged), and the default is `47100`.
2. `Streamer(config, mode, "127.0.0.1", 99999, -5)` stores `video_addr == ("127.0.0.1", 99999)` and `audio_addr == ("127.0.0.1", -5)` with no error (verified; its constructor opens a UDP socket, so `addCleanup(streamer.sock.close)`).
3. Constants: `PROTOCOL_VERSION`, `MAX_DATAGRAM`, `VIDEO_PAYLOAD == MAX_DATAGRAM - VIDEO_HEADER.size`, the default ports `47100/47101/47102` appear in `DEFAULT_CONFIG`, `start_session` defaults and `probe.py` defaults.

The planner should state in the plan that TEST-01's "port validation" is satisfied as "ports are accepted unvalidated today", and that the real validation tests arrive with SRV-03 in Phase 2 (Phase 2 criterion 6 already says the Phase 1 port tests gain the new cases).

### Server: module loading by path

[VERIFIED: ran under `python3 -X dev -W error` on 3.12.14 and 3.15.2] Module import of `capture-streamd.py` executes only imports, constants, `DEFAULT_CONFIG`, `log = logging.getLogger(...)` and definitions; the `main()` call is under `if __name__ == "__main__"`. `threading.active_count()` stays 1 after importing both files. `probe.py` likewise (its work is inside `main()`). Loader:

```python
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

def load_module(name, relpath):
    spec = importlib.util.spec_from_file_location(name, ROOT / relpath)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
```

`server/tests/loader.py` is `parents[2]` from the repo root (tests -> server -> repo). Name modules `capture_streamd` and `probe` (no hyphen). `VIDEO_HEADER == probe.VIDEO_HEADER` is False because `struct.Struct` has no `__eq__`; compare `.format` and `.size`.

### Golden fixtures

[VERIFIED: wire layout read from `capture-streamd.py:30-31` and `Protocol.swift:11-13,29-47`; byte packing run]

```python
VIDEO_HEADER = struct.Struct("!2sBBIHHQ")  # 20 bytes
AUDIO_HEADER = struct.Struct("!2sBBIQ")  # 16 bytes
```

Swift offsets: video `frameID` at 4 (u32), `index` at 8 (u16), `count` at 10 (u16), `captureMicros` at 12 (u64), payload from 20; audio `sequence` at 4, `captureMicros` at 8, payload from 16. `parseVideo` requires `p.count > videoHeaderSize` (header alone is rejected, so a fixture needs at least one payload byte).

Suggestions beyond D-10: use u16 values with both bytes non-zero (for example `index = 0x0105`, `count = 0x0209`), because `5` and `9` would make a u16 endianness swap show as `0x0500`, which is caught, but a one-byte shift between `index` and `count` is only caught reliably when both bytes differ. Keep version `1` and flags `0` so the fixture is what a v1 server actually emits (the parser ignores them; the Python test checks them). Fixture bytes that were generated and parsed successfully in the scratch run: video `!2sBBIHHQ` with `b"CV",1,0,0x01020304,5,9,0x1112131415161718` plus payload `ff d8 ff d9`; audio `b"CA",1,0,0x0A0B0C0D,0x2122232425262728` plus 8 payload bytes. The Python test builds the bytes with each of the three structs and `assertEqual`s against `Path(...).read_bytes()` located via `ROOT / "client/Tests/CaptureStreamTests/Fixtures"`.

Optional strengthening (cheap): also call `Streamer._send_frame` with `s.sock` replaced by a recorder and `capture_streamd.now_us` patched to a constant, then `VIDEO_HEADER.unpack_from` the first datagram. That ties the real `pack(...)` call site (positional argument order) to the layout, which a fixture comparison of the struct alone does not. Not required by the CONTEXT.

### Swift client: what must move and what must change

[VERIFIED: read all six files this session]

- `VideoPipeline.swift:15-21`: `private struct Partial { var slices: [Data?]; var received = 0; let captureMicros: UInt64 }`, `private var partials: [UInt32: Partial] = [:]`, `private var lastShown: UInt32 = 0` move into `FrameAssembler` unchanged. `VideoPipeline.reset` (lines 75-78: `partials.removeAll()`, `lastShown = 0`) becomes `assembler.reset()`.
- `handle` (lines 89-112) today:
  ```swift
  stats.addVideoBytes(packet.payload.count + Wire.videoHeaderSize)
  guard packet.frameID > lastShown, packet.index < packet.count else { return }
  ...
  stats.addDroppedFrames(Int(packet.frameID &- lastShown &- 1))
  ```
  becomes: `stats.addVideoBytes(...)` first (unchanged, counts every packet even rejected ones), then `guard let done = assembler.add(packet) else { return }`, `stats.addDroppedFrames(done.skipped)`, `decodeAndShow(done.jpeg, captureMicros: done.captureMicros)`. Same order as today.
- Drop rules to preserve exactly: a packet with `frameID <= lastShown` is dropped (so frame ID 0 is never accepted and a restarted counter is ignored until it passes `lastShown`, Phase 3); `index >= count` is rejected (so `count == 0` is rejected); the first packet of a frame fixes `captureMicros` and the slice count; a duplicate slice is ignored; on completion `skipped = Int(frameID &- lastShown &- 1)` (counts frame IDs never seen as well as partial ones), partials with a lower ID are discarded, then `lastShown = frameID`. A frame whose later packet has `index` in range of its own `count` but beyond the slice array of the first packet (inconsistent `count` within one frame) would crash today; do not test it, Phase 3 bounds it.
- `Wire.VideoPacket.payload` is an `UnsafeRawBufferPointer` valid only during the call; the assembler copies with `Data(packet.payload)` as today. Tests build packets with `bytes.withUnsafeBytes { Wire.VideoPacket(frameID:..., index:..., count:..., captureMicros:..., payload: $0) }`; the memberwise init is internal and reachable with `@testable`.
- A compiled and run `FrameAssembler` (with the two tests in the scratch package passing):

  ```swift
  /// Rebuilds JPEG frames from video packets. Nothing is queued: a frame is returned the moment
  /// its last slice arrives, and any older frame still partial is dropped.
  struct FrameAssembler {
      /// A finished frame and how many frame IDs were skipped since the last one returned.
      struct Completed {
          let jpeg: Data
          let captureMicros: UInt64
          let skipped: Int
      }
      private struct Partial { var slices: [Data?]; var received = 0; let captureMicros: UInt64 }
      private var partials: [UInt32: Partial] = [:]
      private var lastShown: UInt32 = 0

      mutating func add(_ packet: Wire.VideoPacket) -> Completed? {
          guard packet.frameID > lastShown, packet.index < packet.count else { return nil }
          var frame = partials[packet.frameID]
              ?? Partial(slices: Array(repeating: nil, count: packet.count), captureMicros: packet.captureMicros)
          guard frame.slices[packet.index] == nil else { return nil }
          frame.slices[packet.index] = Data(packet.payload)
          frame.received += 1
          guard frame.received == frame.slices.count else {
              partials[packet.frameID] = frame
              return nil
          }
          partials.removeValue(forKey: packet.frameID)
          let skipped = Int(packet.frameID &- lastShown &- 1)
          partials.keys.filter { $0 < packet.frameID }.forEach { partials.removeValue(forKey: $0) }
          lastShown = packet.frameID
          var jpeg = Data(capacity: frame.slices.reduce(0) { $0 + ($1?.count ?? 0) })
          frame.slices.forEach { jpeg.append($0!) }
          return Completed(jpeg: jpeg, captureMicros: frame.captureMicros, skipped: skipped)
      }

      mutating func reset() { partials.removeAll(); lastShown = 0 }
  }
  ```
  In `VideoPipeline`, `private var assembler = FrameAssembler()`.
- **Visibility.** `Wire` is `enum Wire` (internal), `VideoPacket`/`AudioPacket` fields are internal `let`s, `StreamStats` and its `Snapshot` fields and methods are internal, so `@testable import` reaches them with no changes. Only `StreamClient.split` is `private static` (line 207, `private static func split(_ host: String) -> (String, NWEndpoint.Port)`); changing it to `static func split` is all D-06 needs for visibility.
- **Main-actor catch (verified, build fails otherwise).** `StreamClient` is `@MainActor final class`, so `split` is main-actor-isolated. The compile error from a plain test method was: `call to main actor-isolated static method 'split' in a synchronous nonisolated context`. Fix in the test: `@MainActor func testSplit() { ... }` (or mark the test class `@MainActor`). Do not construct a `StreamClient` in tests (`lazy var video = VideoPipeline(...)` creates a Metal-backed `Upscaler`). Changing `split` to `nonisolated static` would also work but is a second visibility-type change beyond D-06; prefer `@MainActor` on the tests.
- `split` observed results [VERIFIED: ran `StreamClient.split` in the scratch package on 8 inputs]: `"host"` gives `("host", 47100)`; `"host:1234"` gives `("host", 1234)`; `"[::1]:47100"` gives `("[::1]", 47100)` (the brackets stay in the host string); `"[::1]:5"` gives `("[::1]", 5)`; `"[::1]"` gives `("[::1]", 47100)`; `"host:99999"` (not a `UInt16`) gives `("host:99999", 47100)`; `"host:"` gives `("host:", 47100)`; unbracketed `"::1"` gives host `":"` and port `1` (quirk: split at the last colon; pin it with a Phase-3-or-later comment or skip it). Compare `NWEndpoint.Port.rawValue`.
- **Test-ability limits.** `VideoPipeline` cannot be constructed in tests (creates `AVSampleBufferDisplayLayer`, `Upscaler`, a `UserDefaults` observer); that is why the assembler is extracted. `StreamStats()` can be constructed.
- `@testable import` of the `@main` executable target works: [VERIFIED: ran `swift test` with the unchanged `@main struct CaptureStreamApp` in `CaptureStreamApp.swift`]. The only top-level declarations in the other files are `func nowMicros()`, `func postOffer(...)`, `func toggleFullScreen()`, `func exitFullScreen()` (grep); there is no top-level code, so nothing blocks the testable import.

### `StreamStats` time injection and arithmetic

[VERIFIED: read `StreamStats.swift`, applied the change in scratch, test passed] Edit: `func reset(now: Date = Date())` assigning `lastSnapshot = now`, and `func snapshot(now: Date = Date()) -> Snapshot` with the `let now = Date()` line removed. Existing callers (`StreamClient.tick`, `connect`) compile unchanged. Test that passed: `reset(now: t0)`, `addVideoBytes(250_000)`, 60 `frameShown` calls, `snapshot(now: t0 + 2 s)` gives `fps == 30` and `mbps == 1.0` (accuracy 0.001). Seconds are clamped with `max(..., 0.001)`, so a zero-length interval does not divide by zero.

Delay is not covered by `now:`: `delayMs` calls `nowMicros()` (wall clock). For the median-delay test use `setClockOffset(micros:)` so the delay is known, with a tolerance: choose `capture = 1_000_000_000` and `offset = capture + D*1000 - nowMicros()`, then the delay is `D` plus the microseconds elapsed; assert with `accuracy: 5` ms and use values 10/20/30 ms (median 20; `median` returns `values.sorted()[count / 2]`). `snapshot` returns `videoDelayMs == nil` when no frames. Dropped counters: `addDroppedFrames(n)` with `n > 0` bumps both counters; after `snapshot` the per-second one is 0 and `droppedTotal` persists; `reset()` clears the total.

### Swift test target: the stanza that worked

[VERIFIED: built and ran in the scratch copy on Xcode 27.2 / Swift 6.4.2]

```swift
// swift-tools-version:5.10
import PackageDescription

let package = Package(
    name: "CaptureStream",
    platforms: [.macOS(.v14)],
    targets: [
        .executableTarget(
            name: "CaptureStream",
            path: "Sources/CaptureStream"
        ),
        .testTarget(
            name: "CaptureStreamTests",
            dependencies: ["CaptureStream"],
            path: "Tests/CaptureStreamTests",
            resources: [.copy("Fixtures")]
        ),
    ]
)
```

Fixture lookup that passed: `Bundle.module.url(forResource: "Fixtures/video_packet", withExtension: "bin")`. The compiler ran in Swift 5 language mode (`-swift-version 5` in the failed-command line). `make-app.sh` runs `swift build -c release` and `swift build -c release --show-bin-path` (lines 7-8); a test target does not affect either (release build verified).

Timings on this Mac (Apple Silicon, Xcode 27.2), clean `.build` each: `swift build` 9.5 s; `swift build -c release` 7.1 s; `swift test` 8.7 s (incremental re-run 2.4 s); `swift test --sanitize=thread` 8.0 s. Hosted runners will be slower; no timeout concerns.

### Python smoke test: what happened

[VERIFIED: ran today] Server: `python3 server/capture-streamd.py --demo --config <tmp>/smoke.toml` with `listen = "127.0.0.1"` and `control_port = 47210`. Log: `INFO listening on 127.0.0.1:47210`. Probe: `python3 tools/probe.py 127.0.0.1 --port 47210 --video-port 47211 --audio-port 47212 --mode 720p60 --seconds 5`. Output:

```
messages: [{'type': 'ok', 'mode': '720p60', 'modes': ['720p60', '1080p30', '1080p60'], 'width': 1280, 'height': 720, 'fps': 60}]
video: 313 complete frames, 0 incomplete, 62.6 fps, 27.0 Mbps
audio: 1070 packets (5.4 s of sound), 0 gaps
```

Process ran 5.05 s; the shell saw no leftover `capture-streamd` or `ffmpeg` afterwards (`pgrep` empty). Killing the server with SIGTERM mid-session also left no ffmpeg, and made the probe exit 1 with `BrokenPipeError`; a server that is unreachable makes `create_connection` raise, exit 1.

Facts about `probe.py` [VERIFIED: read `tools/probe.py`]: it prints `messages`, clock offset, video line, delay lines (only when at least 31 samples exist, `pairs[30:]`), audio line; it never calls `sys.exit`, so the exit status is 0 whenever it does not raise, including when the server answered `error` for a bad mode and zero frames arrived. Options: `--port` (default 47100), `--video-port` (47101), `--audio-port` (47102), `--mode`, `--seconds` (default 10: how long both receive loops run, and the divisor for fps and Mbps), `--save-frame`. The receive sockets bind `("", port)`; the server only sends from an unbound ephemeral UDP socket, so **server and probe coexist on one host and nothing in the server binds 47101 or 47102**. The probe's default ports collide only with another receiver (the Mac app, another probe). Therefore `smoke.sh` should pick three free ports (for example `python3 -c 'import socket; ...bind(("127.0.0.1",0))'` three times) rather than use defaults, so a real server or app on the owner's Mac does not break it.

Minimal change giving a reliable pass/fail (D-18): add `import sys`; at the end of `main()` add

```python
    ok = bool(complete) and bool(audio_seqs)
    if not ok:
        print("FAIL: no complete video frame" if not complete else "FAIL: no audio packets", file=sys.stderr)
    return 0 if ok else 1
```

and change the guard to `sys.exit(main())`. Loading as a module is unaffected (still nothing runs at import). Do not move any other code (D-13).

`tools/smoke.sh` design (Claude's discretion on waiting; the server logs `listening on` after `start_server` is bound, so grepping the log is race-free): `set -euo pipefail`; `tmp=$(mktemp -d)`; `trap cleanup EXIT` where cleanup kills the server PID if alive, `wait`s for it, prints the server log when the script failed, and removes `tmp`; write the config with `listen = "127.0.0.1"` and `control_port`; start the server in the background with output to `$tmp/server.log`; loop up to about 10 s on `grep -q "listening on" "$tmp/server.log"`, failing if the server PID died; run the probe (its exit status becomes the script's); the probe's `bye` stops the session before the server is killed. Use `${PYTHON:-python3}`. Do not use `pkill -f` patterns. `mktemp -d` and `kill`/`wait` behave the same on macOS and ubuntu.

### GitHub Actions specifics

- Labels: `ubuntu-24.04` (x64) and `macos-15` (arm64) are current labels. [VERIFIED: runner-images README, fetched today]. `macos-latest` is macos-26 and floats; do not use it.
- `macos-15` image 20261123: OS 15.8.2; default Xcode **16.4** (build 16F6, `/Applications/Xcode.app` symlink); also Xcode 26.3, 26.2, 26.1.1, 26.0.1 and 16.0 to 16.3 installed. Xcode 27 is not on the macos-15 list. [VERIFIED: macos-15-arm64-Readme.md]
- To select another Xcode if 16.4 fails to build the app: step `sudo xcode-select -s /Applications/Xcode_26.3.app` before the Swift steps (plain step, no third-party action). Note Xcode 16.4 is the default, so the first CI run exercises a toolchain two major versions older than the one the code was developed on. The sources use `OSAllocatedUnfairLock`, `AVSampleBufferDisplayLayer.sampleBufferRenderer`, MetalFX and VideoToolbox APIs that exist in the macOS 15.5 SDK, but compile success on Xcode 16.4 is [ASSUMED]; the CONTEXT already plans CI confirmation after the owner pushes (D-21). Recommended in the plan: write the xcode-select line as a documented fallback comment, not an active step.
- Swift test sanitizer: `swift test --sanitize=thread` needs no extra step or flag; it ran locally against the XCTest target. TSan on a hosted macOS VM could not be tried; the step is `continue-on-error: true` anyway. [ASSUMED for the hosted VM]
- Metal: the VM may have no GPU; the planned tests never touch Metal (D-03). `swift build -c release` only compiles, so it does not need a device.
- Workflow shape: `on: [push, pull_request]` (or the map form); `jobs.server.strategy.matrix.python: ["3.11", "3.13"]`; `actions/setup-python@v7` with `python-version: ${{ matrix.python }}`; `sudo apt-get update && sudo apt-get install -y ffmpeg`; client job `defaults.run.working-directory: client`. Set `permissions: contents: read` at workflow level (least privilege). Add `concurrency` only if desired; D-16 does not ask for it.
- Python commands in CI: `python -m py_compile server/capture-streamd.py tools/probe.py`, then `python -X dev -W error -m unittest discover -s server/tests -t server`, then `bash tools/smoke.sh`. `py_compile` writes under `__pycache__` (gitignored).

### Anti-Patterns to Avoid

- Do not add `@main`-related workarounds or a library split (D-01); the executable target already imports under test.
- Do not construct `VideoPipeline`, `StreamClient`, `AudioPlayer` or `UDPReceiver` in a test.
- Do not time-sleep in stats tests (inject `now:`).
- Do not bind probe to the default 47101/47102 inside `smoke.sh` on a developer Mac.
- Do not change `split_frames` semantics "while moving it" (EOI index 3, the 2-byte trim); the characterisation tests pin them.

## Don't Hand-Roll

| Problem | Don't Build | Use Instead | Why |
|---------|-------------|-------------|-----|
| Loading a hyphenated module | A `sys.path` hack or `__import__` | `importlib.util.spec_from_file_location` | Documented stdlib route; verified |
| Free ports in smoke.sh | A fixed port or a random-number guess | Bind port 0 and read it back | Avoids collisions with a real server or app |
| Test fixtures at runtime | Generating golden bytes in the test | Committed `.bin` files | Generating them makes the test compare the code with itself |
| Leak detection | A custom fd counter | A `sys.unraisablehook` guard (below) | `-X dev -W error` alone does not fail tests |
| Wire parsing for Swift tests | A second parser in the test | `Wire.parseVideo` / `parseAudio` | The point is to test the real one |

## Common Pitfalls

### Pitfall 1: `discover -s server/tests -t server` needs `server/tests/__init__.py`, and `import loader` needs help
**What goes wrong:** Without `__init__.py`, discovery fails: `ImportError: Start directory is not importable` (verified). With `__init__.py` and `-t server`, test modules import as `tests.test_x` and `server/tests` is not on `sys.path`, so `import loader` fails. The Phase-1 success criterion invokes the other form (`python3 -m unittest discover server/tests`, no `-t`), where `server/tests` is the top-level directory and `import loader` works.
**How to avoid:** Create `server/tests/__init__.py` containing `import os, sys` and `sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))`; test files then use `from loader import ...`. Verified in scratch: both `discover -s tests -t .` and `discover tests` ran the tests and reported the leak failure. Plan acceptance checks should run both forms.
**Warning signs:** `ImportError: Start directory is not importable`; `ModuleNotFoundError: loader`.

### Pitfall 2: `-X dev -W error` does not fail a test that leaks a socket or file
**What goes wrong:** A `ResourceWarning` is raised in the object's finalizer, so Python prints `Exception ignored in: <socket...>` and the run still ends `OK` (verified with two deliberately leaking tests, on 3.12.14). D-11's intent ("a leaked socket or file descriptor is a test failure") is not achieved by the flags alone.
**How to avoid:** In `loader.py` install `sys.unraisablehook` that records, and a `StrictTestCase` base class whose `run()` calls `gc.collect()` after the test and adds a failure when anything was recorded. This ran and made the leaking test fail (`AssertionError: leaked: ResourceWarning: unclosed <socket.socket ...>`) in both discovery forms:
```python
import gc, sys, unittest
_unraisable = []
sys.unraisablehook = lambda u: _unraisable.append(f"{u.exc_type.__name__}: {u.exc_value}")

class StrictTestCase(unittest.TestCase):
    """Fails a test that leaks a socket or file (a ResourceWarning in a finalizer is otherwise ignored)."""
    def run(self, result=None):
        _unraisable.clear()
        super().run(result)
        gc.collect()
        if _unraisable and result is not None:
            result.addFailure(self, (AssertionError, AssertionError("leaked: " + "; ".join(_unraisable)), None))
```
Use `StrictTestCase` as the base for all server tests so Phase 2 inherits it. Keep the flags regardless (they also turn real warnings raised in test code into errors). The `-X dev` flag was verified on 3.12 and 3.15 only; 3.11 and 3.13 (the CI matrix) are not installed locally. [ASSUMED same behaviour]

### Pitfall 3: a "frame" with a 3-byte SOI directly followed by EOI is not a frame
**What goes wrong:** `ff d8 ff d9` is not split (EOI searched from index 3). A test using the shortest possible frame fails or, worse, is "fixed" by changing the scan.
**How to avoid:** Build test frames as `SOI + b"body" + EOI`.

### Pitfall 4: `StreamClient.split` from a nonisolated test
**What goes wrong:** compile error (see above), which also breaks `swift build` of the test target in CI.
**How to avoid:** `@MainActor` on the test method or class.

### Pitfall 5: `StreamStats` delay tests flaking
**What goes wrong:** delay is computed from the live clock.
**How to avoid:** use `setClockOffset` as above, values at least 10 ms apart, `accuracy: 5`. Under `--sanitize=thread` execution is slower still; keep tolerances generous.

### Pitfall 6: Resource directory contents
**What goes wrong:** `resources: [.copy("Fixtures")]` copies everything in the directory, including `README.md`; that is fine, but the directory must exist or `swift build` warns/errors about a missing resource path.
**How to avoid:** commit the fixtures and README in the same task that edits `Package.swift`, or the test target breaks for anyone who checks out in between.

### Pitfall 7: fixture and Package edit ordering
`git` does not track empty directories; the `Tests/CaptureStreamTests` directory exists only once at least one file is committed. Create the first test file and fixtures together with the `Package.swift` change.

## Code Examples

Swift fixture test (ran and passed in scratch):

```swift
func testFixtureLoads() throws {
    let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/video_packet", withExtension: "bin"))
    let data = try Data(contentsOf: url)
    let p = try XCTUnwrap(data.withUnsafeBytes { Wire.parseVideo($0) })
    XCTAssertEqual(p.frameID, 0x01020304)
    XCTAssertEqual(p.captureMicros, 0x1112131415161718)
}
```

Trivial link test (D-02): `XCTAssertEqual(Wire.videoHeaderSize, 20)`.

Packet builder for assembler tests (ran and passed): see the `packet(_:_:_:_:_:)` helper in the `FrameAssembler` section; it uses `bytes.withUnsafeBytes { body(Wire.VideoPacket(... payload: $0)) }`.

## State of the Art

| Old | Current | Impact |
|-----|---------|--------|
| `macos-14` runner | retired 2026-11-02; `macos-15` pinned | do not use `macos-14` or float on `macos-latest` |
| `actions/checkout@v4` era | `@v7` | per CONTEXT D-20 |

## Runtime State Inventory

Not a rename or migration phase. Omitted.

## Assumptions Log

| # | Claim | Section | Risk if Wrong |
|---|-------|---------|---------------|
| A1 | The app target compiles on Xcode 16.4 (default on `macos-15`); only Xcode 27.2 was available here | GitHub Actions | First CI run fails; fall back to `xcode-select` to Xcode 26.3 (installed on the image) |
| A2 | `swift test --sanitize=thread` runs on a hosted macOS VM without extra setup | GitHub Actions | The step fails; it is `continue-on-error: true` so CI stays green |
| A3 | `-X dev` finalizer behaviour matches on Python 3.11 and 3.13 | Pitfall 2 | Guard may differ; verify on the first CI run |
| A5 | EXIF thumbnails would split frames early | Server | None for Phase 1 (not tested) |
| A6 | `sudo apt-get update` before `apt-get install` avoids a stale index failure | GitHub Actions | A transient 404 on a cold runner |

## Open Questions (RESOLVED)

RESOLVED: question 1 (pin the `custom_mode` Infinity crash) is adopted in 01-02-PLAN.md. Question 2 (Xcode 16.4 on `macos-15`) is handled in 01-03-PLAN.md with an `xcode-select` fallback comment and is confirmed by the first CI run after the owner pushes (D-21).

1. **Pin the `custom_mode` `inf` crash or leave it out?**
   - Known: `custom_mode({"width": float("inf"), ...})` raises `OverflowError` today.
   - Recommendation: pin it with `assertRaises(OverflowError)` and a `# SRV-03 will change this` comment, so Phase 2's fix shows up as a deliberate test edit.
2. **Does Xcode 16.4 build the app?** Only CI can say. Recommendation: the plan treats the first CI run as the check (D-21) and documents the `xcode-select` fallback.

## Environment Availability

| Dependency | Required By | Available | Version | Fallback |
|------------|------------|-----------|---------|----------|
| python3 | tests, smoke | yes | 3.12.14 (also 3.15.2) | none needed; 3.11 and 3.13 only on CI |
| ffmpeg | smoke test, `--demo` | yes | 9.0.2 at `/opt/homebrew/bin/ffmpeg` | `apt install` on CI |
| swift / Xcode | client build, tests | yes | Swift 6.4.2, Xcode 27.2 | none |
| gh CLI | version lookups | yes | n/a | n/a |
| GitHub-hosted runners | CI | not exercised here | see above | CI confirmed by the owner after push (D-21) |

Ports 47100-47102 were free when checked; the smoke test should use ephemeral ports anyway.

## Validation Architecture

Skipped: `workflow.nyquist_validation` is `false` in `.planning/config.json`. Per-requirement checks the planner can use as acceptance commands: `python3 -X dev -W error -m unittest discover -s server/tests -t server`; `python3 -m unittest discover server/tests`; `cd client && swift test`; `bash tools/smoke.sh`; mutation checks for TEST-04: temporarily change `VIDEO_HEADER` to `"!2sBBIHHQ"` with two fields swapped, and an offset in `Wire.parseVideo` (for example `at: 8` to `at: 10`), and confirm the matching test fails, then revert.

## Security Domain

`security_enforcement` is true (ASVS level 1), but this phase adds tests and CI only and no network-facing code.

| ASVS Category | Applies | Control |
|---------------|---------|---------|
| V2 Authentication / V3 Session / V4 Access Control | no | none added |
| V5 Input Validation | no new inputs | `custom_mode` and port characterisation tests document today's lack of validation (fixed in Phase 2) |
| V6 Cryptography | no | none |
| Supply chain (CI) | yes | pin action majors (D-20), `permissions: contents: read`, no third-party actions, no secrets used |

| Threat | STRIDE | Mitigation |
|--------|--------|------------|
| Smoke test exposing a streaming server | Information disclosure | temp config binds `127.0.0.1` only (D-18) |
| Workflow token over-scoped | Elevation of privilege | `permissions: contents: read` |
| Temp files left behind | Tampering | `trap` cleanup, `mktemp -d` |

## Sources

### Primary (HIGH confidence, read or run in this session)
- `server/capture-streamd.py` (all), `tools/probe.py` (all), `client/Package.swift`, `Protocol.swift`, `StreamStats.swift`, `VideoPipeline.swift`, `StreamClient.swift`, `CaptureStreamApp.swift`, `client/make-app.sh` lines 7-8
- Scratch experiments: Swift test target build, `swift test`, `swift test --sanitize=thread`, release build; Python import-by-path, behaviour table, leak guard, both discovery forms; demo server plus probe runs
- `https://raw.githubusercontent.com/actions/runner-images/main/README.md` and `images/macos/macos-15-arm64-Readme.md`, `images/ubuntu/Ubuntu2404-Readme.md` (fetched 2026-11-29)
- `gh api repos/actions/checkout|setup-python/releases/latest` (v7.0.1 and v7.1.0)

### Secondary / Tertiary
- None. No web search was needed.

## Metadata

**Confidence breakdown:**
- Standard stack: HIGH (nothing to install; versions read)
- Architecture and extractions: HIGH (code compiled and tests ran in scratch)
- CI on hosted runners: MEDIUM (labels and Xcode list read, never run on a runner)
- Pitfalls: HIGH (each reproduced)

**Research date:** 2026-11-29
**Valid until:** about 2026-12-29; the runner image list changes monthly, so re-read the macos-15 Xcode table if the first CI run fails on toolchain.
