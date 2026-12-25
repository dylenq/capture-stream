# Technology Stack

**Project:** capture-stream (milestone: reliability, Wi-Fi pacing, fewer copies, tests, CI)
**Researched:** 2026-11-29
**Scope:** only what is new to this milestone. The existing stack (Python 3.11+ stdlib server, SwiftPM tools 5.10 client, ffmpeg) is in `.planning/codebase/STACK.md` and is not re-researched.

Items marked "verified here" were run on this Mac (Xcode 27.2 / Swift 6.4.2, Python 3.12.14) or read from official GitHub/Python sources on 2026-11-29.

## Recommended Stack

### Server (Python 3.11+, stdlib only)

| API | Use for | Why | Confidence |
|-----|---------|-----|------------|
| `socket.sendmsg([header, memoryview(frame)[a:b]], (), 0, addr)` | Sending each UDP datagram | One syscall that gathers header and payload slice with no `header + payload` concatenation. The payload slice is a zero-copy `memoryview` of the frame. Creating a 20-byte header per packet is the only allocation left. Per the Python docs, buffers are gathered into a single message, so a datagram stays one datagram. The documented limit is `SC_IOV_MAX` (about 1024 on Linux), and 2 buffers is far below it. | HIGH |
| `struct.Struct.pack_into(buf, offset, ...)` on a reusable `bytearray(20)` | Header build | Removes the per-packet header allocation. Patch only `index` between packets (`frame_id`, `count` and `captured` are constant within a frame). Note `sendmsg` accepts the bytearray directly, but never mutate it while a send is pending. That is safe here because sends are synchronous. | HIGH |
| `memoryview` over the frame `bytes` | Slicing payloads | `frame[a:b]` on `bytes` copies. A `memoryview` slice does not. Build the frame once as `bytes(buf[:frame_end])` (one unavoidable copy out of the reader's rolling `bytearray`). | HIGH |
| `os.readv` / `readinto` into a preallocated `bytearray` | Pipe reads (optional, second pass) | Removes the `os.read` allocation (256 KB per call) and the `buf += chunk` copy. Do this only after the sender change. It has the worst complexity-to-gain ratio of the copy fixes. | MEDIUM |
| `time.perf_counter_ns()` deadline loop, hybrid sleep | Packet pacing | See "Pacing recommendation" below. | MEDIUM |
| `asyncio.Lock` held across the whole start, stop and takeover sequence | Session lifecycle | Fixes the audited bug where `start_session` releases its lock mid-sequence. See "Lifecycle pattern". | HIGH |
| `asyncio.to_thread` | Blocking `Streamer.start/stop` called from the event loop | `Popen`, `proc.wait` and `killpg` block. Run them off-loop but inside the lock. Available since 3.9. | HIGH |
| `asyncio.timeout()` (3.11+) | Bounded waits for hooks and process exit | Cleaner than `wait_for`. Python 3.11 is the floor, so it is safe to use. | HIGH |
| `os.killpg(proc.pid, SIGTERM)` then `SIGKILL` | Stopping ffmpeg | `start_new_session=True` is already used, so the group kill also reaps ffmpeg's children. Always follow with `proc.wait()` to avoid zombies and leaked pipe fds. | HIGH |

### Server tests (stdlib)

| API | Use for | Why | Confidence |
|-----|---------|-----|------------|
| `unittest` + `unittest.IsolatedAsyncioTestCase` | Everything in `server/tests/` | A fresh event loop per test, `asyncSetUp`/`asyncTearDown`, and `addAsyncCleanup`. `enterAsyncContext` is new in 3.11 and is available on the floor version. | HIGH |
| `asyncio.start_server(handler, "127.0.0.1", 0)` | Control-protocol tests | Port 0 gives an ephemeral port, so there are no CI port conflicts. Read the port from `server.sockets[0].getsockname()[1]`. Connect with `asyncio.open_connection`. | HIGH |
| `socket.socket(AF_INET, SOCK_DGRAM)` bound to `127.0.0.1:0` | Receiving real video/audio datagrams in tests | Test the real send path and the real Swift-compatible header layout. Set `settimeout(2)` so a failure cannot hang CI. | HIGH |
| `importlib.util.spec_from_file_location` + `module_from_spec` + `sys.modules[name] = mod` + `spec.loader.exec_module(mod)` | Loading `capture-streamd.py` (hyphen, not importable) | See snippet below. Registering in `sys.modules` before `exec_module` is required if the module ever uses `dataclasses` or `pickle`. The `if __name__ == "__main__"` guard already exists, so import has no side effects. | HIGH |
| Fake `ffmpeg` shell script in a temp dir prepended to `PATH` | Streamer lifecycle and crash-recovery tests | Writes canned MJPEG bytes then `exit 1` for crash tests, or `sleep` for stop and takeover tests. No real ffmpeg needed for unit tests. | HIGH |
| `unittest.mock.patch` / `AsyncMock` | Hook and clock isolation | Standard library. | HIGH |
| `python -X dev -W error -m unittest discover -s server/tests -v` | Runner | `-X dev` turns on asyncio debug mode and `ResourceWarning`. With `-W error`, unclosed sockets and un-awaited coroutines fail the test. This directly enforces the "no leaked fds/sockets" requirement. | HIGH |

Loader snippet (put in `server/tests/_load.py`):

```python
import importlib.util, sys
from pathlib import Path

def load_server():
    path = Path(__file__).resolve().parents[1] / "capture-streamd.py"
    spec = importlib.util.spec_from_file_location("capture_streamd", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["capture_streamd"] = mod
    spec.loader.exec_module(mod)
    return mod
```

### Client (Swift, tools 5.10, no third-party packages)

| Technology | Use for | Why | Confidence |
|------------|---------|-----|------------|
| XCTest, `.testTarget` depending directly on the `.executableTarget` | Client tests | Verified here: with the existing `@main` in `CaptureStreamApp.swift` and the unchanged `executableTarget`, `swift test` builds and runs and `@testable import CaptureStream` reaches internal types such as `Wire`. No library split is needed. SwiftPM renames the executable entry point for testability, so `@main` does not conflict. | HIGH |
| `Bundle.module` with `resources: [.copy("Fixtures")]` | Test fixtures (JPEG samples, captured packet dumps) | Verified here: `Bundle.module.url(forResource: "Fixtures/a", withExtension: "txt")` resolves. Use `.copy` for a directory that must keep its layout. Use `.process` only for files that need Xcode-style handling. Generate small fixtures in code where possible, because binary fixtures bloat the repo. | HIGH |
| `swift test --sanitize=thread` | Race detection in the video pipeline | Verified here: the flag works with SwiftPM and the XCTest target on Apple Silicon. TSan only finds races that tests exercise, so write a test that drives `handle` and `reset` from different queues. Run it as a separate CI step because it is slower and cannot be combined with ASan. | HIGH |
| `swiftSettings: [.enableExperimentalFeature("StrictConcurrency")]` | Finding isolation bugs at compile time | Verified here: on the current client this reports 64 warnings under Swift 6.4 in language mode 5. That is a ready-made audit list for the `reset`/`handle` race. Keep it as warnings (not errors) in CI. Do not move to Swift 6 language mode (`swift-tools-version:6.0`), which would raise the tools floor and force a large Sendable migration. | HIGH |
| Serial `DispatchQueue` confinement (`UDPReceiver` video queue owns `partials`, reassembly and decoder state) | Per-packet state | Matches the key decision already in PROJECT.md. Confinement means no lock on the hot path and makes the race a structural impossibility. Enforce with `dispatchPrecondition(condition: .onQueue(q))` at the top of `handle`/`reset` (debug builds only) so a regression fails in tests. `reset()` from the main actor must hop with `queue.async`, never touch state directly. | HIGH |
| `OSAllocatedUnfairLock<State>` (`import os`, macOS 13+) | The few cross-thread shared values (stats counters, audio jitter buffer) | Replaces the `var lock = os_unfair_lock()` stored property found in `AudioPlayer.swift` and `StreamStats.swift`. A stored `os_unfair_lock` struct can be moved or copied by Swift, which is undefined behaviour. `OSAllocatedUnfairLock` heap-allocates the lock and enforces scoped `withLock`. The deployment target is macOS 14, so it is available. Use locks only where the audio render callback or stats readers need them, and confinement elsewhere. | HIGH |
| In-flight cap via `OSAllocatedUnfairLock<Int>` counter, drop on overflow | Bounding Metal command buffers in `Upscaler.upscale` | Check the counter before `makeCommandBuffer()`. At the cap (use 2), return `false` and drop the frame so the caller shows the previous one. Decrement in `addCompletedHandler` unconditionally, including `.error` status (the current handler only acts on `.completed`, and a decrement tied to success would leak slots on GPU errors). Never block the video queue waiting for a slot, because blocking adds queued delay. | HIGH |
| `MTLCommandQueue` `maxCommandBufferCount` | Not the bound | `makeCommandQueue(maxCommandBufferCount:)` makes `makeCommandBuffer()` wait or fail when exceeded and defaults to 64, so it neither drops nor keeps delay low. Keep the default and rely on the explicit counter. | MEDIUM |

Package.swift target shape:

```swift
// swift-tools-version:5.10
.executableTarget(name: "CaptureStream", path: "Sources/CaptureStream",
                  swiftSettings: [.enableExperimentalFeature("StrictConcurrency")]),
.testTarget(name: "CaptureStreamTests", dependencies: ["CaptureStream"],
            path: "Tests/CaptureStreamTests", resources: [.copy("Fixtures")]),
```

Pitfalls verified or known for this setup:
- `@testable` needs a debug build. `swift test` defaults to debug, so use it as is. Do not run `swift test -c release` for coverage of internal types. (Here release also passed, but it is not guaranteed to keep internal symbols.)
- Do not add test code that references `CaptureStreamApp`, `NSApplication` or SwiftUI scenes. Test pure logic (`Wire.parseVideo`, reassembly, the JPEG splitter port, settings clamping). Anything touching VideoToolbox hardware decode, MetalFX or `GameController` must stay out of CI tests because hosted macOS runners are virtual machines with no guaranteed GPU or hardware decoder.
- Extract logic into plain types (a `FrameReassembler` with injected clock and a callback) rather than testing through `VideoPipeline`. This also makes the TSan test practical.

### Pacing recommendation (server, Linux)

Use a **hybrid sleep plus short spin on `time.perf_counter_ns()`**, in the sender thread, with a per-frame budget, not a fixed per-packet delay.

- Design: spread a frame's N datagrams across a fraction of the frame interval (for example 40 to 50 percent of 1/fps, capped so the added delay is bounded and constant, about 7 ms at 60 fps). Compute `deadline_i = t0 + i * gap_ns`. For each packet: `remaining = deadline - perf_counter_ns()`. If `remaining > 300_000` then `time.sleep((remaining - 200_000) / 1e9)`. Then spin until the deadline, then `sendmsg`. If a packet is already late, send immediately (never accumulate drift, and never sleep to "catch up").
- Why not plain `time.sleep` per packet: since Python 3.11 `time.sleep` uses `clock_nanosleep()` (docs, 1 ns nominal resolution), but real wake-up latency on Linux is the scheduler plus the 50 us default timer slack, typically 60 to 150 us, with worse tails under load. On this Mac the median overshoot for `sleep(0.0002)` was 254 us (verified here, a different OS, so treat only as a sign that small sleeps overshoot). A 1080p frame is about 100 datagrams, so a gap of roughly 70 us does not exist as a sleepable quantity. Pace in bursts: send 2 to 4 datagrams per slot and sleep between slots. That makes the gap 150 to 300 us, which is sleepable, and still removes the single 100-packet burst that overflows Wi-Fi AP buffers.
- Why not pure busy-wait: it pins a core per sender thread and, under the GIL, starves the video reader and control threads. The spin window is limited to roughly 200 us per slot.
- Why not `SO_TXTIME` / `SO_MAX_PACING_RATE`: no `socket` module constants (confirmed absent on this Mac's Python 3.12, and I could not confirm their presence in Linux builds from the docs). They would have to be raw integers (`SO_TXTIME=61`, `SO_MAX_PACING_RATE=47` on generic Linux) and `sendmsg` ancillary data. They only take effect with an `fq` or `etf` qdisc, and Ubuntu and Debian default to `fq_codel`, which ignores the hint. The installer runs as a user service and cannot change qdiscs. Behaviour would silently differ per box, and the owner is the only person who can test Wi-Fi. Reject.
- Two knobs to expose in config: `pace_fraction` (default about 0.4, 0 disables pacing) and `pace_burst` (datagrams per slot, default 4). Keep pacing off the audio path.
- Lower the socket send buffer concerns: set `SO_SNDBUF` to at least 1 MB so a paced frame never blocks in `sendmsg`. Verify with `getsockopt` because Linux doubles and clamps the value to `net.core.wmem_max`.
- Confidence: MEDIUM. The mechanism is sound and standard, but the best gap and fraction depend on the owner's Wi-Fi and cannot be tested in CI. Treat the defaults as tunable and validate on the real link.

### Lifecycle pattern (server)

```python
async def start_session(self, writer, peer_ip, msg):
    async with self.lock:                      # one lock, held for the whole sequence
        await self._stop_locked(replaced_by=peer_ip)
        await self.run_hook("pre_start")
        try:
            self.streamer = Streamer(...)
            await asyncio.to_thread(self.streamer.start)
        except BaseException:
            await self._stop_locked()          # never leave a half-started session
            raise
```

- One `asyncio.Lock` covers stop, hook, start and takeover. `stop_session` called by the disconnect path takes the same lock via a `_stop_locked` helper, so the two cannot interleave. Do not nest acquisition (asyncio locks are not reentrant), so split public (locking) and `_locked` internal functions.
- Compare a session token (monotonic counter) when a client disconnects, so a stale handler cannot stop a newer owner's session. This replaces the `owner=None` pattern.
- Cleanup in `finally` and `except BaseException` so `CancelledError` also tears down. Wrap the teardown awaits in `asyncio.shield` only if cancellation during teardown has been observed. `async with lock` already releases on cancel.
- Hooks: keep `asyncio.create_subprocess_shell`, but wrap `await proc.wait()` in `asyncio.timeout(N)` and kill on timeout.
- ffmpeg crash detection: the reader threads see EOF. Post it back with `loop.call_soon_threadsafe(...)` to a single async supervisor that takes the lock, reports the reason to the client and restarts or ends the session. Do not run restart logic on the reader thread.

### CI (GitHub Actions)

| Item | Pin | Why | Confidence |
|------|-----|-----|------------|
| macOS client job | `runs-on: macos-15` (Apple Silicon) | `macos-14` was retired on 2026-11-02 (GitHub changelog), so it must not be used. `macos-15` has Xcode 16.4 as default (Swift 6.1.x) and also 26.x versions available. It builds a tools 5.10 package with a macOS 14 deployment target and the MetalFX SDK. `macos-latest` is now macos-26, which moves under you, so pin `macos-15` as the primary job. | HIGH (labels and Xcode list read from the runner-images repo today) |
| Optional second client leg | `runs-on: macos-26` | Catches new-SDK breakage early (default Xcode 26.6). Run as `continue-on-error: true` initially. | MEDIUM |
| Server job | `runs-on: ubuntu-24.04`, matrix Python `3.11` and `3.13` | `ubuntu-latest` is now 26.04 and will keep moving, so pin 24.04. Python 3.11 is the supported floor, so test it explicitly. | HIGH |
| ffmpeg on Ubuntu | `sudo apt-get update && sudo apt-get install -y ffmpeg` | Not in the runner's documented software list (the image readme does not list it), so install it explicitly. Needed only for the `--demo` smoke test, not for unit tests that use the fake ffmpeg script. | MEDIUM |
| `actions/checkout` | `@v7` (latest v7.0.1, 2026-07-20) | Current major. | HIGH |
| `actions/setup-python` | `@v7` (latest v7.1.0, 2026-10-22) | Current major. Use `python-version: ${{ matrix.python }}`. | HIGH |
| `actions/cache` | `@v6` (latest v6.1.0) | Only if caching `.build`. Likely not worth it for a 13-file package. Skip at first. | HIGH |
| `actions/upload-artifact` | `@v7` (latest v7.0.2) | Upload `.xcresult` or TSan logs on failure. | HIGH |
| Swift selection | Default Xcode on `macos-15`. If a specific Xcode is needed, `sudo xcode-select -s /Applications/Xcode_16.4.app` | Avoids a third-party action. The `maxim-lobanov/setup-xcode@v1` action (v1.7.0) exists, but a plain `xcode-select` step has no dependency. | HIGH |

CI steps for the client: `swift build -c release` (mirrors `make-app.sh`), `swift test`, then `swift test --sanitize=thread` as its own step. Add `bash -n server/install.sh client/make-app.sh` and `python -m py_compile tools/probe.py` as cheap lint steps.

Smoke test worth adding to the Ubuntu job: start `capture-streamd.py --demo`, run `tools/probe.py` against it for a few seconds and assert frames were received. This exercises the real ffmpeg lavfi path with the real wire format. Keep it in a separate job step with a hard `timeout-minutes`.

## Alternatives Considered

| Category | Recommended | Alternative | Why Not |
|----------|-------------|-------------|---------|
| Python test runner | `unittest` | pytest | Adds a dependency, and the owner's decision (PROJECT.md) is stdlib only. |
| Server import in tests | `importlib` loader | Rename the file to `capture_streamd.py` | Breaks `install.sh` and the systemd unit, and changes the installed layout for no gain. |
| Server import in tests | `importlib` loader | `runpy.run_path` | Returns a dict, not a module. `mock.patch` targets and `sys.modules` registration become awkward. |
| Pacing | Hybrid sleep plus spin, bursts of 2 to 4 | `SO_TXTIME` / fq pacing | Needs a qdisc the user service cannot control, and no stdlib constants. |
| Pacing | Hybrid sleep plus spin | Pure `time.sleep` per packet | Wake-up latency exceeds the needed 70 us gap, so it paces badly and delays frames. |
| Pacing | Hybrid sleep plus spin | Pure busy-wait | Burns a core and contends for the GIL with the readers. |
| Pacing | Per-frame budget | `asyncio` `call_later` pacing | Event-loop timers have about 1 ms granularity and run on the control loop, which would couple control latency to video. |
| Client tests | Test target on the executable | Split into `CaptureStreamCore` library + thin executable | Works and is the more conventional layout, but verified unnecessary. Revisit only if tests start needing to build without SwiftUI (for example Linux CI), which Darwin sockets and VideoToolbox rule out anyway. |
| Client tests | XCTest | swift-testing (`import Testing`) | Needs a Swift 6 toolchain. `macos-15` has Xcode 16.4, which does include it, but XCTest is lower risk, and the owner decided on XCTest. Also lacks UI/perf metric APIs only matter little here. |
| Per-packet state | Serial queue confinement | Lock around reassembly | A lock on every packet adds contention between the receive and main actor, and hides ownership. Confinement is already the recorded decision. |
| Mutex | `OSAllocatedUnfairLock` | `NSLock` / `os_unfair_lock` stored property | `NSLock` is fine but heavier on the audio render path. A stored `os_unfair_lock` can be relocated by Swift. |
| Metal bound | Counter plus drop | `DispatchSemaphore.wait()` | Blocking the video queue adds delay and violates the core value. Use `wait(timeout: .now())` only if a semaphore is preferred, and drop on timeout. |
| macOS runner | `macos-15` | `macos-14` | Retired 2026-11-02. |
| macOS runner | `macos-15` | `macos-latest` | Now macos-26 and floats, so builds change without a commit. |
| Xcode selection | `xcode-select` | Third-party setup-xcode action | Extra supply-chain surface for a one-line step. |

## Installation

No packages to install. Everything is stdlib, XCTest and SwiftPM.

```bash
# Server tests (any Python 3.11+)
python3 -X dev -W error -m unittest discover -s server/tests -v

# Client tests (macOS 14+, Swift 5.10+ toolchain)
cd client && swift test
cd client && swift test --sanitize=thread

# CI Ubuntu only
sudo apt-get update && sudo apt-get install -y ffmpeg
```

## What NOT to use

- `macos-14` runner label (retired), `macos-latest` as a pin (floats to macos-26).
- `SO_TXTIME`, `SO_MAX_PACING_RATE`, `ctypes`/`prctl` timer-slack tricks or `SCHED_FIFO` for pacing. They are platform-dependent, need privileges or qdiscs, and cannot be checked from a Mac.
- `time.sleep(0)` or `asyncio.sleep` for sub-millisecond pacing. Neither gives the needed resolution.
- `socket.sendto(header + payload)` with a slice of `bytes`. It copies twice per packet.
- `DispatchSemaphore.wait()` or any blocking wait on the video queue.
- Swift 6 language mode or `swift-tools-version:6.0`. It raises the toolchain floor and forces a large concurrency migration unrelated to this milestone.
- Real GPU, VideoToolbox or MetalFX calls inside CI tests (hosted macOS runners are VMs).
- pytest, coverage.py, tox or any pip dependency for the server tests.

## Sources

- GitHub runner-images README (labels, `ubuntu-latest` = 26.04, `macos-latest` = macos-26, `macos-15` arm64): https://github.com/actions/runner-images (HIGH, read 2026-11-29)
- macos-15 arm64 image (macOS 15.8.2, default Xcode 16.4, Xcode 26.0.1 to 26.3 also installed): https://raw.githubusercontent.com/actions/runner-images/main/images/macos/macos-15-arm64-Readme.md (HIGH)
- macos-26 arm64 image (default Xcode 26.6, ffmpeg not listed): https://raw.githubusercontent.com/actions/runner-images/main/images/macos/macos-26-arm64-Readme.md (HIGH)
- Ubuntu 24.04 image (Python 3.11.18 cached, ffmpeg not listed, Swift present): https://raw.githubusercontent.com/actions/runner-images/main/images/ubuntu/Ubuntu2404-Readme.md (HIGH)
- macOS 14 retirement on 2026-11-02: https://github.blog/changelog/2026-10-01-github-actions-macos-14-runner-image-retirement (HIGH)
- Latest action releases (checkout v7.0.1, setup-python v7.1.0, cache v6.1.0, upload-artifact v7.0.2, setup-xcode v1.7.0) via `gh api repos/<repo>/releases/latest` (HIGH)
- Python `time.sleep` (clock_nanosleep since 3.11): https://docs.python.org/3/library/time.html#time.sleep (HIGH)
- Python `socket.sendmsg`: https://docs.python.org/3/library/socket.html#socket.socket.sendmsg (HIGH)
- Local experiments in a scratch copy of `client/`: `swift test` with `@main` executable target, `Bundle.module` fixture lookup, `--sanitize=thread`, StrictConcurrency warning count (HIGH, Swift 6.4.2 / Xcode 27.2). Not yet run on Xcode 16.4, so confirm on the first CI run.
- Linux `fq`/`etf` behaviour of `SO_TXTIME` and `SO_MAX_PACING_RATE`, default qdisc `fq_codel` on Ubuntu, and typical `clock_nanosleep` wake-up latency: from kernel and distro knowledge, not re-verified in this session (LOW to MEDIUM). Measure on the owner's Linux box before tuning pacing.
