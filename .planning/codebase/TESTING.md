---
last_mapped_commit: 8bd1e3836211766a6f60a18f1e81322a568ec9dd
last_mapped_at: 2026-11-29
---
# Testing Patterns

**Analysis Date:** 2026-11-29

Two suites (Python server and tools, Swift client), four shell/Python scripts for runs that need real processes, and one CI workflow. Nothing needs a capture card, a GPU, or a network beyond loopback, except where a test says it skips.

## Test Framework

**Server runner:**
- stdlib `unittest` only (no pytest, no third-party packages). Python 3.11 minimum, CI also runs 3.13.
- Tests live in `server/tests/`, discovered with the start directory `server/tests` and top-level `server`.
- `server/tests/__init__.py` puts the tests directory on `sys.path`, so test modules import helpers flat: `from loader import ...`, `from control_harness import ...`.

**Client runner:**
- XCTest, target `CaptureStreamTests` in `client/Package.swift` (path `Tests/CaptureStreamTests`, `resources: [.copy("Fixtures")]`). The test target depends on the executable target `CaptureStream`; tests use `@testable import CaptureStream`.

**Run commands:**

```bash
python3 -X dev -W error -m unittest discover -s server/tests -t server   # all server tests (the CI command; run from repo root)
python3 -X dev -W error -m unittest discover -s server/tests -t server -k pacer   # a subset by name
cd client && swift test                                                  # all client tests
cd client && swift test --sanitize=thread                                # same, under ThreadSanitizer (blocking in CI)
cd client && swift test --filter VideoPipelineTests                      # one class
cd client && FRAME_BENCH=1 swift test -c release -Xswiftc -enable-testing --filter FrameAssemblerBenchmark   # opt-in timing
bash tools/smoke.sh                                                      # end-to-end demo smoke (needs ffmpeg)
```

`-X dev -W error` turns every warning (including `ResourceWarning`, `DeprecationWarning`) into an error; keep the suite clean under it.

## Test File Organization

```
server/tests/
├── __init__.py            # sys.path insert so helpers import flat
├── loader.py              # load_module, StrictTestCase, AsyncStrictTestCase, ROOT
├── control_harness.py     # FakeStreamer, Factory, Client, ControlTest, STAND_IN, eventually, fd helpers
├── test_<topic>.py        # one topic per file (test_pacer.py, test_supervisor.py, test_config.py, ...)
└── pace_evidence.py       # NOT a test: loopback evidence script, run directly

client/Tests/CaptureStreamTests/
├── <Type>Tests.swift      # one file per type under test (ConnectionMachineTests.swift, StreamStatsTests.swift, ...)
└── Fixtures/              # video_packet.bin, audio_packet.bin, README.md (field tables)
```

- Python: file `test_<topic>.py`, class `<Topic>Test` (suffix `Test`, singular), methods `test_<what_it_proves>` as a full sentence in snake_case (`test_failed_start_is_fatal_and_connection_stays_usable`).
- Swift: file and class `<Type>Tests`, methods `test<WhatItProves>` (`testIncompleteFrameReachesStatsAndLogLine`). `// MARK: - <Section>` divides long files.
- Every module opens with a docstring (Python) or `///` class comment (Swift) saying what is covered and, where it matters, how the test avoids real time.
- Existing review/requirement IDs appear in docstrings and test names (`CR-01`, `WR-03`, `TEST-02`, `CLI-08`); add the ID when a test closes a numbered finding.

## Server Test Infrastructure

**Loading the server file** (`server/tests/loader.py`): `server/capture-streamd.py` has a hyphen, so it cannot be imported. Load it by path, once per test module, with a unique module name:

```python
from loader import StrictTestCase, load_module
srv = load_module("capture_streamd_hooks", "server/capture-streamd.py")
```

`ROOT` (repo root `Path`) is exported for locating `tools/probe.py`, fixtures and the server script. `tools/probe.py` is loaded the same way (`probe = load_module("probe", "tools/probe.py")`). Each `load_module` call executes the file fresh, so `mock.patch.object(srv, "PING_TIMEOUT", 5.0)` in one module never leaks into another.

**Leak guard** (`loader.py`): `StrictTestCase` replaces `sys.unraisablehook` to record unraisable exceptions (a `ResourceWarning` from a finalizer, an exception in `__del__`). Its `run()` clears the list, runs the test, calls `gc.collect()`, and adds a failure `leaked: ...` if anything was recorded. So a test that leaks a socket, file or transport fails even when its assertions pass.
- Base every server test on `StrictTestCase` (sync) or `AsyncStrictTestCase` (async; `StrictTestCase` must be first in the bases so its `run()` lets the async runner close the loop before the check).
- Close what you open: `self.addCleanup(sock.close)`, `self.addCleanup(tmp.cleanup)`.

**Control harness** (`server/tests/control_harness.py`), for anything that talks to `Server`:
- `FakeStreamer` stands in for `Streamer`. `start()` can be gated (`threading.Event` pushed to `factory.gates`, the start waits up to 5 s for it) or made to fail (`factory.fail_next = 1` raises `FileNotFoundError("ffmpeg")`). `crash()` simulates ffmpeg dying. `begun` is set when `start` is entered.
- `Factory` is the callable assigned to `server.streamer_factory`; it records `made`, and `live()` lists streamers started and not yet stopped.
- `ControlTest(AsyncStrictTestCase)` builds a real `srv.Server(dict(srv.DEFAULT_CONFIG, source="demo"))` listening on `127.0.0.1` port `0` (`asyncio.start_server(self.server.handle, "127.0.0.1", 0)`, port read back from `getsockname()`), replaces `run_hook` with a recorder (`self.hooks` gets `"pre_start"`, `"post_stop"`), and patches `PING_TIMEOUT` to 5.0 and `RESTART_DELAYS` to `(0.0, 0.0, 0.0)`. `asyncTearDown` closes clients, calls `server.shutdown()`, then releases gated streamers (order matters on 3.11).
- Helpers on `ControlTest`: `connect()` returns a `Client` (`send(obj)`, `raw(bytes)`, `recv(timeout=2)` returning parsed JSON or `None` on EOF, `close()`); `hello(client, **fields)` sends and returns the reply; `eventually(cond, what)` polls up to 400 times at 5 ms and calls `self.fail("timed out waiting for ...")`; `session_stopped()` waits until `server.session is None and not server.lock.locked()` (the streamer stop and `post_stop` finish under the lock).
- `fd_listing()` lists open descriptors (`/dev/fd` or `/proc/self/fd`, after `gc.collect()`); `fd_settled(before)` waits for the listing to return to `before` and returns `""` or a description of what is still open. Use the pair to prove a code path leaks no descriptors.
- `STAND_IN` is the text of a stand-in ffmpeg script (shebang is `sys.executable`). `FAKE_MODE` selects `run` (default: audio chunk plus tiny JPEG every 10 ms), `exit` (stderr line, status 1), `silent-exit`, `big` (20 KB frames), `one` (a single 20 KB frame then silence), `die-mid-frame`. It reads the audio fd from the last argument, `pipe:<fd>`. Real-child tests write it to a temp file, `chmod` it executable, then `mock.patch.object(srv, "FFMPEG", str(script))` and `mock.patch.dict(os.environ, {"FAKE_MODE": mode})` (see `ChildCase.use_stand_in` in `server/tests/test_streamer_child.py`).

**Injected seams** (production code exposes them as plain attributes with real defaults; tests overwrite them):

| Seam | Where | Default | Used in |
|------|-------|---------|---------|
| `Server.sleep` | `server/capture-streamd.py` `Server.__init__` | `asyncio.sleep` (restart backoff) | `server/tests/test_supervisor.py` (`gated_sleep`, `broken_sleep`) |
| `Streamer.clock` | `Streamer.__init__` | `time.perf_counter` | `FakeTime.install` in `server/tests/test_pacer.py` |
| `Streamer.pace_sleep` | same | `self.slot.wake.wait` | same |
| `Streamer.pace_yield` | same | `lambda: time.sleep(0)` | same |
| `Server.streamer_factory` | `Server` | `Streamer` | `Factory` in `control_harness.py` |
| `Server.run_hook` | `Server` | runs the shell hook | recorder in `ControlTest.asyncSetUp` |
| module constants | `PING_TIMEOUT`, `RESTART_DELAYS`, `HOOK_TIMEOUT`, `FFMPEG`, `SEND_TIMEOUT`, `KILL_WAIT` | see file | `mock.patch.object(srv, NAME, value)` |
| `srv.now_us` | module function | wall clock microseconds | replaced and restored with `addCleanup(setattr, srv, "now_us", original)` in `test_wire_golden.py` |

`FakeTime` in `server/tests/test_pacer.py` is the model for a fake clock: starts at 1000.0 (a tiny sleep cannot move a float near that value, which exposes naive wait loops), advances only when the pacer calls `sleep` or `yield_`, records `sleeps`, and raises `AssertionError` after 100000 yields so a hang becomes a failure. `RecordingSocket` there implements only `sendmsg` and closes the slot after `limit` datagrams so the pacer loop ends on the test thread.

## Suite Rules (server)

1. No fixed ports: bind port `0` and read the number back, or use `free_ports()` from `server/tests/test_demo_integration.py`. Never use 47100-47102 (a real server or the app may hold them).
2. No long sleeps. Wait with `eventually(...)` or a bounded `poll(cond, deadline)`, not `time.sleep(5)`. The few short fixed sleeps (`await asyncio.sleep(0.05)` to prove something did not happen) stay at 0.1 s or less.
3. No assertion on elapsed real time. Inject the clock (`FakeTime`) or assert the observable outcome inside a bounded poll. `server/tests/test_demo_integration.py` and `server/tests/test_shutdown.py` are the only files that run real processes in real time; they assert outcomes, never durations.
4. Tests that need ffmpeg skip without it: `@unittest.skipUnless(shutil.which("ffmpeg"), "ffmpeg is not installed")` (`FfmpegRestartTest`). CI installs ffmpeg after the unit-test step, so the plain unittest step runs these skipped; the smoke step covers real ffmpeg.
5. Everything is stdlib; real children are the stand-in script run by `sys.executable`, never ffmpeg.
6. No leaks: the suite runs with `-X dev -W error` and the leak guard.

## Test Structure

**Control-protocol test (async, real Server on loopback):**

```python
class HelloTest(ControlTest):
    async def test_failed_start_is_fatal_and_connection_stays_usable(self):
        self.factory.fail_next = 1
        c = await self.connect()
        reply = await self.hello(c)
        self.assertEqual(reply["type"], "error")
        self.assertIs(reply["fatal"], True)
        self.assertEqual(self.hooks, ["pre_start", "post_stop"])
        await c.send({"type": "ping"})
        self.assertEqual((await c.recv())["type"], "pong")
```

**Pure-function table test:**

```python
class RestartDelayTest(StrictTestCase):
    def test_rows(self):
        rows = [([], 100, 1.0), ([99], 100, 2.0), ([97, 98, 99], 100, None)]
        for history, now, expected in rows:
            with self.subTest(history=history):
                self.assertEqual(srv.restart_delay(history, now), expected)
```

Use `subTest` for tables and loops over bad inputs (`test_bad_port_forms` in `server/tests/test_control.py`).

**Log assertions:** `with self.assertLogs(srv.log, "WARNING") as logs:` then check `logs.output` (`server/tests/test_hooks.py`).

**Real child process:** `subprocess.run([sys.executable, SCRIPT, "--config", path], capture_output=True, text=True, timeout=20)`, assert `returncode`, no `"Traceback"` in stderr (`server/tests/test_startup_config.py`).

**Swift (value-type state machine, injected times):**

```swift
final class ConnectionMachineTests: XCTestCase {
    typealias M = ConnectionMachine
    func testTracerReconnectPath() {
        var m = M()
        var fx = m.handle(.userConnect, now: 0)
        XCTAssertEqual(m.state, .connecting)
        fx = m.handle(.tcpReady(token: m.token), now: 0.1)
        XCTAssertEqual(fx, [.sendHello, .startAudio, .sendPing])
    }
}
```

`ConnectionMachine` (`client/Sources/CaptureStream/ConnectionMachine.swift`) is a pure `struct`: `handle(_ event:, now:) -> [Effect]` with `Equatable` events and effects, so tests pass times as plain numbers and compare effect arrays. No clock, socket or timer.

**Swift (injected times, snapshot):** `StreamStats` takes `now:` and `at:` arguments (`stats.reset(now: t0)`, `stats.snapshot(now: t0.addingTimeInterval(2))`, `stats.frameShown(captureMicros:at:)`); tests build `Date(timeIntervalSince1970: 1_000)` instead of reading the clock (`client/Tests/CaptureStreamTests/StreamStatsTests.swift`). Use `XCTAssertEqual(..., accuracy:)` for floats.

**Swift (parameterised helper with call-site location):**

```swift
private func check(_ input: String, _ host: String, _ port: UInt16,
                   file: StaticString = #filePath, line: UInt = #line) { ... XCTAssertEqual(h, host, file: file, line: line) }
```

(`client/Tests/CaptureStreamTests/SplitHostTests.swift`, `@MainActor` class because `StreamClient` is main-actor.)

## Mocking and Seams

**Python:** `unittest.mock.patch.object(srv, "CONSTANT", value)` for module constants (start in `setUp` and `addCleanup(p.stop)`, or use `with`); hand-written fakes (`FakeStreamer`, `FakeWriter` with a `gate` that holds `drain()`, `RecordingSocket`, `Recorder` with `sendmsg`) for collaborators. No `MagicMock` of the server's own classes. Swap `streamer.sock` for a recorder after construction and close the real one with `addCleanup(streamer.sock.close)` (`server/tests/test_wire_golden.py`).

**Swift seams on `VideoPipeline`** (`client/Sources/CaptureStream/VideoPipeline.swift`, `init`):

```swift
init(stats: StreamStats, frameHook: ((FrameAssembler.Completed) -> Void)? = nil,
     upscaler: FrameUpscaling? = Upscaler(), showHook: ((CVImageBuffer) -> Void)? = nil,
     decodeCall: @escaping DecodeCall = { session, sample, handler in VTDecompressionSessionDecodeFrame(...) })
```

- `frameHook`: receives each completed frame and skips decode. Use it for assembly, threading and reset tests with no decoder (`testAssemblerPathAndResetFromManyThreads`).
- `showHook`: receives the buffer that would be displayed. Count and identity-check frames (`ShownLog`).
- `upscaler: FrameUpscaling?`: protocol in `client/Sources/CaptureStream/Upscaler.swift`; tests pass `FakeUpscaler` (flags `busy`, `accepts`, stores `completions` to fire late) or `nil` for no upscaling.
- `decodeCall`: replace to make the VideoToolbox call fail (`OSStatus(kVTInvalidSessionErr)`) and count sessions (`SessionLog`).
- Drive the pipeline the way `UDPReceiver` does: `pipeline.queue.async { ... pipeline.handle(Wire.VideoPacket(...)) }`, then `pipeline.queue.sync {}` to drain before asserting.

**What to mock:** time, sockets, the ffmpeg child, the decoder call, the GPU upscaler, the streamer factory, hooks. **What not to mock:** the `Server` control loop (use a real one on loopback), the wire layout (use the golden fixtures), `FrameAssembler` and `ConnectionMachine` (pure; test directly).

## Fixtures and Golden Bytes

`client/Tests/CaptureStreamTests/Fixtures/video_packet.bin` and `audio_packet.bin` are the bytes of wire format v1; `Fixtures/README.md` holds the field tables. Never edit them to make a test pass. Three consumers read them:
- Swift `WireTests` and `LinkTests`: `Bundle.module.url(forResource: "Fixtures/video_packet", withExtension: "bin")` then `Wire.parseVideo` / `Wire.parseAudio`.
- Python `server/tests/test_wire_golden.py`: `FIXTURES = ROOT / "client/Tests/CaptureStreamTests/Fixtures"`; asserts `srv.VIDEO_HEADER.pack(*VIDEO_FIELDS) + VIDEO_PAYLOAD == fixture` for the server and for `tools/probe.py`, that the two Python layouts agree, that `srv.VIDEO_PAYLOAD == 1380`, and (via `SendFrameCallSiteTest`) that `Streamer._send_frame` packs fields in the right order.
- Swift also asserts its own literal (`Wire.videoHeaderSize == 20`, payload 1380), so a change in one language fails a test in the others. This is the only mechanism tying the three header definitions together; a header change means updating the fixtures' README, the server constants, `Protocol.swift` and `tools/probe.py` together.

Generated test data stays in the test: `makeJPEG(width:height:)` in `VideoPipelineTests` draws a flat-colour JPEG with CoreGraphics and ImageIO; Python builds frames as `b"\xff\xd8\xff" + payload + b"\xff\xd9"` (`SOI` / `EOI`).

## Skips

- Swift: `throw XCTSkip("...")` when the machine lacks something, never a silent pass. Cases: no VideoToolbox JPEG decoder (`requireDecoder`, `PackedFrameDecodeTests`), no bitmap context or JPEG writer in a VM, and the opt-in benchmark: `FrameAssemblerBenchmark` skips unless `FRAME_BENCH` is set in the environment. Tests that need a decoder call `try Self.requireDecoder(...)` first.
- Python: `skipUnless(shutil.which("ffmpeg"), ...)`; scripts exit 77 when they cannot run (below).
- Do not add `XCTSkip` or `skipUnless` to hide a failing test; skip only for a missing environment capability.

## Scripts (not unit tests)

| Script | Checks | Needs | Exit status |
|--------|--------|-------|-------------|
| `tools/smoke.sh` | Starts `server/capture-streamd.py --demo` on loopback with three free ports (control TCP, video UDP, audio UDP chosen with `bind(0)`), runs `tools/probe.py` for 5 s, passes only if complete video frames and audio packets arrived. Always stops what it started. `SMOKE_TOML_EXTRA='pace = false'` appends one config line. `PYTHON=` picks the interpreter. | ffmpeg | 0 pass; non-zero fail (exit 1 also when ffmpeg is missing; it does not skip) |
| `tools/probe.py <host> [--mode] [--seconds] [--port] [--video-port] [--audio-port] [--save-frame]` | Acts like the app: hello, ping, receives, prints complete/incomplete/missing frames, fps, bitrate, audio gaps, delay, `messages:` line, packet spread | a server | 0 when its checks pass, 1 otherwise; used by `smoke.sh`, `pace_evidence.py` and `test_demo_integration.py` |
| `server/tests/pace_evidence.py [--report-only] [--seconds N]` | Loopback evidence for the pacer at 720p60 and 1080p60, paced vs unpaced: packet spread, complete frames, pacer drops vs probe's `missing`. Not collected by unittest (no `test_` prefix). Prints pids of what it starts and stops only those; SIGALRM bounds it. | ffmpeg, unthrottled timers | 0 pass, 1 check failed, 77 skipped |
| `client/scripts/e2e-reconnect.sh [--app path] [--steps basic\|full]` | The real built app against the demo server: slow `pre_start` start, SIGSTOP server shows reconnecting, SIGCONT recovers, server restart on same port recovers, takeover by `probe.py` (full only). Prints one PASS/FAIL per step. About 4 minutes worst case; every wait has a deadline. | ffmpeg, `swift build -c release` app binary, UDP 47101 and 47102 free | 0 all pass, 1 a step failed, 77 skipped |
| `client/scripts/delay-compare.sh <baseline-binary> <new-binary>` | Interleaved runs of two client builds (B,N,B,N,B,N) per upscaling setting, median `video NNms` from `--log-stats`; fails if the new build is slower than the baseline by more than max(3 ms, baseline spread) in a repeat. Env: `ROUNDS`, `RUN_SECONDS`, `DISCARD_SECONDS`, `BASE_TOML_EXTRA`, `NEW_TOML_EXTRA`, `REPORT_ONLY`, `SETTINGS`. Catches queueing (tens of ms), not a few percent; says nothing about Wi-Fi. | ffmpeg, both binaries, UDP 47101 and 47102 free | 0 measured and within margin (or not measured), 1 slower in a full repeat, 2 bad usage, 77 skipped |

Exit status 77 means skipped, not failed. The two client scripts bind the fixed ports 47101 and 47102 (the app cannot use others), so they cannot run while another client, or each other, is running; they check with `lsof` and skip. They never find or kill processes by name, only by recorded pid, because the owner may be running a real server, app or ffmpeg.

## CI

`.github/workflows/ci.yml`, name `CI`, triggers: `push` to `main` and every `pull_request`; `permissions: contents: read`.

- Job `server`: `ubuntu-24.04`, 15 min timeout, matrix Python `3.11` and `3.13` (`fail-fast: false`). Steps: `python -m py_compile server/capture-streamd.py tools/probe.py`; the unittest command above; `apt-get install ffmpeg`; `PYTHON=python bash tools/smoke.sh`.
- Job `client`: `macos-15`, 20 min timeout, working directory `client`. Steps: `swift build -c release`; `swift test`; `swift test --sanitize=thread`. The ThreadSanitizer step is blocking (a data race fails the build). A comment in the file says to select a newer Xcode with `xcode-select -s` if the default cannot build the app.
- Runner pins: `macos-15` and `ubuntu-24.04` (`macos-14` was retired). Actions used: `actions/checkout@v7`, `actions/setup-python@v7`.
- The e2e, delay-compare and `pace_evidence.py` scripts are not run in CI.

## Coverage

No coverage tool and no threshold. Coverage is by area: wire format (golden), config validation, control protocol, supervisor and restart, hooks, shutdown, pacer and frame slot, send path, `probe` loss counting (server); frame assembly, packed assembly, pipeline, connection state machine, stats, upscaler gate, host parsing (client).

Not covered by automated tests, checked by the owner or the scripts: real capture-card behaviour, real Wi-Fi loss and delay, MetalFX output quality, `AudioPlayer`, `ControllerLink` / `ControllerInput`, `WebRTCBridge`, SwiftUI views, `UDPReceiver` socket behaviour, `install.sh`, `make-app.sh`.

## How to Add Tests

**A new server test:**
1. Create `server/tests/test_<topic>.py` with a module docstring saying what is covered and that it uses no real time.
2. Control protocol or session behaviour: subclass `ControlTest`, write `async def test_...`, use `self.connect()`, `self.hello(...)`, `self.factory` (set `gates`, `fail_next`, `stderr`), `self.hooks`, `self.eventually(...)`, `self.session_stopped()`.
   ```python
   from control_harness import ControlTest, srv

   class PingTest(ControlTest):
       async def test_ping_gets_pong(self):
           c = await self.connect()
           await c.send({"type": "ping"})
           self.assertEqual((await c.recv())["type"], "pong")
   ```
3. Pure function or class: `from loader import StrictTestCase, load_module`, `srv = load_module("capture_streamd_<topic>", "server/capture-streamd.py")`, subclass `StrictTestCase`.
4. Needs a child process: copy `ChildCase` from `server/tests/test_streamer_child.py` (writes `STAND_IN`, patches `FFMPEG` and `FAKE_MODE`); add a new `FAKE_MODE` branch to `STAND_IN` if no mode fits.
5. Bind port 0, wait with `eventually`, close everything, add an `fd_listing`/`fd_settled` check if the code owns descriptors. Run the full command with `-X dev -W error`.

**A new client test:**
1. Create `client/Tests/CaptureStreamTests/<Type>Tests.swift`: `import XCTest`, `@testable import CaptureStream`, `final class <Type>Tests: XCTestCase`.
2. Prefer pure types (`ConnectionMachine`, `FrameAssembler`, `StreamStats`, `Wire`): pass times and bytes in, assert on returned values. Annotate `@MainActor` for main-actor types (`StreamClient`).
3. For pipeline work build `VideoPipeline(stats:frameHook:upscaler:showHook:decodeCall:)` with hooks and drive `pipeline.queue`; call `try Self.requireDecoder(...)` before anything that needs VideoToolbox.
4. For wire bytes, read from `Bundle.module` `Fixtures/`; never hard-code a second copy of the header layout.
5. Anything touching threads: run `swift test --sanitize=thread` before pushing. Use `DispatchQueue.concurrentPerform` with a drain (`queue.sync {}`) as in `testAssemblerPathAndResetFromManyThreads`.

**A new test seam:**
1. Make the dependency an attribute or init parameter whose default is the real behaviour: Python `self.sleep = asyncio.sleep` in `Server.__init__`, `self.clock = time.perf_counter` in `Streamer.__init__`; Swift an init parameter with a default value (`decodeCall: @escaping DecodeCall = { ... real call ... }`) or an `Optional` hook (`showHook: ((CVImageBuffer) -> Void)? = nil`). For a type with several implementations, add a small protocol (`FrameUpscaling`).
2. Pass time as an argument for pure logic (`handle(_:now:)`, `snapshot(now:)`) rather than reading a clock inside.
3. Add a comment saying it is a test seam (`# test seam for the restart backoff`), keep the production call going through it, and never add a queue or delay to the video path to make something testable.
4. Add a fake in the test file (or in `control_harness.py` when two or more files need it), and at least one test where the fake makes the unusual case happen (failure, busy, stale wake, timeout).
5. Write the test so it fails without the fix: the commit history shows tests that were tightened until they failed on the broken code (`dcc7c88`, "make the real-wake test fail when a new frame does not wake the pacer").

## Test Authoring Checklist

- Names state the behaviour; docstring or comment states why the case matters.
- Assert on messages the client would see (`{"type": "error", "message": ..., "fatal": True}`), on hooks called, on the streamer's `start_calls` / `stop_calls`, and on `server.session`.
- Never assert on elapsed time; never use a fixed port; never leave a socket open.
- Skip only for a missing capability, with a message saying what is missing.

---

*Testing analysis: 2026-11-29*
