# Graph Report - capture-stream  (2026-11-29)

## Corpus Check
- 130 files · ~412,086 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 9 file(s) not represented in the graph (top: (none) 3, .bin 2, .plist 1)

## Summary
- 2379 nodes · 5546 edges · 141 communities (125 shown, 16 thin omitted)
- Extraction: 63% EXTRACTED · 37% INFERRED · 0% AMBIGUOUS · INFERRED: 2047 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `d7fe5325`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- VideoPipeline
- Streamer
- .call
- probe.py
- Int
- Upscaler
- StreamClient
- ControllerLink
- Critical Pitfalls
- ContentView
- .claude/CLAUDE.md
- Implications for Roadmap
- capture-stream — low-latency HDMI capture card streaming to your Mac
- .check
- LayerHostView
- UpscaleTarget
- Requirements: capture-stream
- Feature Landscape
- capture-stream
- Recommended Stack
- Roadmap: capture-stream
- Project State
- Testing Patterns
- External Integrations
- Anti-Patterns to Avoid
- Architecture Patterns
- make-app.sh
- Package.swift
- install.sh
- test_pacer.py
- Server
- Phase 4: Wi-Fi stream quality - Research
- FrameAssembler
- split_frames
- parse_hello
- validate_config
- ConnectionMachine
- 04-01-PLAN.md
- .hello
- test_demo_integration.py
- loader.py
- StreamStats
- .present
- FrameAssemblerTests
- .add
- Communities (29 total, 3 thin omitted)
- fd_listing
- Client
- FakeWriter
- PaceConfigTest
- State
- .handle
- Server Test Infrastructure
- .parseVideo
- Existing tests that pin behaviour this phase changes (D-30)
- Phase 3: Client reliability - Research
- Recorder
- SupervisorFailureTest
- e2e-reconnect.sh
- Phase 4 Plan 02: Incomplete-frame count and single-buffer assembly Summary
- Phase 1: Test and CI foundations - Research
- pace_evidence.py
- StrictTestCase
- SplitFramesTest
- ConnectionMachineTests
- .tick
- ChildCase
- Phase 4 Plan 01: Server pacer Summary
- test_probe.py
- test_kill_wait.py
- InFlightCounter
- Implementation Decisions
- Phase 2 Plan 03: Session, supervisor, shutdown, control tests Summary
- Goal Achievement
- ParseHelloTest
- StartupConfigTest
- Event
- Wire
- Info
- AudioPlayer
- Phase 3 Plan 01: Video pipeline races and bounds Summary
- WireTests
- Goal Achievement
- PacerFailureTest
- Session
- delay-compare.sh
- Foundation
- postOffer
- Codebase Concerns
- Phase 1: Test and CI Foundations Verification Report
- Phase 3: Client reliability - Context
- Phase 3: Client reliability - Discussion Log
- LoadConfigTest
- SessionLog
- ControlTest
- Graph Report - capture-stream  (2026-11-29)
- Phase 1: Test and CI foundations - Context
- Phase 2: Server reliability - Context
- Phase 2: Server reliability - Discussion Log
- Goal Achievement
- Info
- Phase 4: Wi-Fi stream quality - Discussion Log
- Owner items
- Phase 1: Test and CI foundations - Discussion Log
- Common Pitfalls
- 04-03-PLAN.md
- Phase 4 Plan 03: Scripts, docs, final runs and UAT Summary
- Phase 4: Wi-Fi stream quality - Context
- AppDelegate
- WebRTCBridge
- Phase 3 Plan 02: ConnectionMachine Summary
- Coding Conventions
- Technology Stack
- Locked Decisions
- Status
- .init
- Phase 1 Plan 03: Golden wire test, smoke script and CI Summary
- Architecture Patterns
- Common Pitfalls
- Warnings
- Phase 2 Plan 02: Streamer lifecycle, buffer cap, hook kill Summary
- Pass B
- Architecture Patterns
- Anti-Patterns
- 01-UAT.md
- Implementation Decisions
- Warnings
- HostileInputTest
- LifetimeTest
- HookTest
- capture-stream
- Validation Architecture
- Method
- Golden wire fixtures
- Sources
- Sources
- SecondSignalTest
- .userContentController
- Standard Stack
- smoke.sh

## God Nodes (most connected - your core abstractions)
1. `StreamClient` - 92 edges
2. `VideoPipeline` - 79 edges
3. `FrameAssembler` - 73 edges
4. `Streamer` - 69 edges
5. `StreamStats` - 64 edges
6. `ConnectionMachine` - 60 edges
7. `Server` - 54 edges
8. `Upscaler` - 53 edges
9. `ConnectionMachineTests` - 49 edges
10. `ControllerLink` - 47 edges

## Surprising Connections (you probably didn't know these)
- `Deviations from Plan` --references--> `ConnectionMachine`  [INFERRED]
  .planning/phases/03-client-reliability/03-03-SUMMARY.md → client/Sources/CaptureStream/ConnectionMachine.swift
- `Don't Hand-Roll` --references--> `ConnectionMachine`  [INFERRED]
  .planning/phases/03-client-reliability/03-RESEARCH.md → client/Sources/CaptureStream/ConnectionMachine.swift
- `Code Examples` --references--> `FrameAssembler`  [INFERRED]
  .planning/phases/01-test-and-ci-foundations/01-RESEARCH.md → client/Sources/CaptureStream/FrameAssembler.swift
- `Phase 1 record` --references--> `FrameAssembler`  [INFERRED]
  .planning/phases/03-client-reliability/03-CONTEXT.md → client/Sources/CaptureStream/FrameAssembler.swift
- `Applicable ASVS Categories` --references--> `FrameAssembler`  [INFERRED]
  .planning/phases/03-client-reliability/03-RESEARCH.md → client/Sources/CaptureStream/FrameAssembler.swift

## Import Cycles
- None detected.

## Communities (141 total, 16 thin omitted)

### Community 0 - "VideoPipeline"
Cohesion: 0.12
Nodes (21): AVSampleBufferVideoRenderer, Client (`client/Sources/CaptureStream/`), UDPReceiver, PictureState, Bool, CVImageBuffer, NSObjectProtocol, String (+13 more)

### Community 1 - "Streamer"
Cohesion: 0.11
Nodes (25): Function and Module Design, Known Bugs and Behavioural Gaps, Function and Module Design, Amendments from plan check (these override the task text above where they differ), Artifacts this phase produces (this plan), STRIDE Threat Register, Trust Boundaries, Established Patterns (+17 more)

### Community 2 - ".call"
Cohesion: 0.19
Nodes (8): Event, closed, failed, message, offer, open, Any, String

### Community 3 - "probe.py"
Cohesion: 0.09
Nodes (17): argparse, Artifacts this phase produces (this plan), Source coverage (whole phase, audit), STRIDE Threat Register, Trust Boundaries, Python smoke test: what happened, IN-02: smoke.sh stops the server with SIGTERM, which skips Streamer.stop, IN-03: smoke pass criterion is weak (+9 more)

### Community 4 - "Int"
Cohesion: 0.13
Nodes (18): CHHapticAdvancedPatternPlayer, CHHapticEngine, ControllerInput, Int, PadState, DispatchWorkItem, Float, String (+10 more)

### Community 5 - "Upscaler"
Cohesion: 0.16
Nodes (16): Config, Bool, CVPixelBuffer, Void, Upscaler, .isBusy, CVMetalTexture, CVMetalTextureCache (+8 more)

### Community 6 - "StreamClient"
Cohesion: 0.13
Nodes (21): StreamClient, Any, DispatchWorkItem, NSObjectProtocol, String, TimeInterval, DispatchSourceTimer, NWConnection (+13 more)

### Community 7 - "ControllerLink"
Cohesion: 0.18
Nodes (10): ControllerLink, .status, Any, DispatchWorkItem, Double, String, UInt16, UInt32 (+2 more)

### Community 8 - "Critical Pitfalls"
Cohesion: 0.06
Nodes (35): Critical Pitfalls, Domain Pitfalls, Minor Pitfalls, Moderate Pitfalls, Ordering implications for the roadmap, Phase-Specific Warnings, Pitfall 10: `DispatchSource` cancel ordering and closing the fd too early, Pitfall 11: `Timer` on the main run loop stalls during menu tracking and live resize, and the pong watchdog misfires (+27 more)

### Community 9 - "ContentView"
Cohesion: 0.10
Nodes (25): App, CaptureStreamApp, .body, SettingsView, .body, Banner, .body, ContentView (+17 more)

### Community 10 - ".claude/CLAUDE.md"
Cohesion: 0.06
Nodes (33): Adding a queue to the video path, Anti-Patterns, Architecture, Capture failure and restart (server), Closing a stream or socket from another thread, Code Style, Comments, Commit and Branch Style (+25 more)

### Community 11 - "Implications for Roadmap"
Cohesion: 0.09
Nodes (21): Architecture Approach, Confidence Assessment, Critical Pitfalls, Disagreements Between Research Files, Executive Summary, Expected Features, Gaps to Address, Implications for Roadmap (+13 more)

### Community 12 - "capture-stream — low-latency HDMI capture card streaming to your Mac"
Cohesion: 0.09
Nodes (21): Build it yourself, Can I stream my PS4 or PS5 to a MacBook with a capture card?, Can I stream over the internet?, capture-stream — low-latency HDMI capture card streaming to your Mac, Config, Does it work on Windows or iOS?, Download and install the Mac app, FAQ (+13 more)

### Community 13 - ".check"
Cohesion: 0.09
Nodes (18): AppKit, AVFoundation, CaptureStream, SplitHostTests, String, UInt16, CoreGraphics, CoreMedia (+10 more)

### Community 14 - "LayerHostView"
Cohesion: 0.14
Nodes (10): CALayer, LayerHostView, DispatchWorkItem, TimeInterval, VideoView, WebViewHost, Context, NSEvent (+2 more)

### Community 15 - "UpscaleTarget"
Cohesion: 0.10
Nodes (21): CaseIterable, Key, ScalingFilter, .id, .label, sharp, smooth, UpscaleTarget (+13 more)

### Community 16 - "Requirements: capture-stream"
Cohesion: 0.17
Nodes (11): Client reliability, Distribution, Out of Scope, Requirements: capture-stream, Security, Server sessions, Stream quality, Stream quality (+3 more)

### Community 17 - "Feature Landscape"
Cohesion: 0.15
Nodes (12): Anti-Features, Differentiators, Feature Dependencies, Feature Landscape, MVP Recommendation, Open questions, Pacing: reference values, Reconnect behaviour: reference values from comparable tools (+4 more)

### Community 18 - "capture-stream"
Cohesion: 0.18
Nodes (10): Active, capture-stream, Constraints, Core Value, Evolution, Key Decisions, Out of Scope, Requirements (+2 more)

### Community 19 - "Recommended Stack"
Cohesion: 0.14
Nodes (10): Alternatives Considered, CI (GitHub Actions), Installation, Pacing recommendation (server, Linux), Recommended Stack, Server (Python 3.11+, stdlib only), Server tests (stdlib), Sources (+2 more)

### Community 20 - "Roadmap: capture-stream"
Cohesion: 0.18
Nodes (10): Overview, Parallelisation, Phase 1: Test and CI foundations, Phase 2: Server reliability, Phase 3: Client reliability, Phase 4: Wi-Fi stream quality, Phase Details, Phases (+2 more)

### Community 21 - "Project State"
Cohesion: 0.18
Nodes (10): Accumulated Context, Blockers/Concerns, Current Position, Decisions, Deferred Items, Pending Todos, Performance Metrics, Project Reference (+2 more)

### Community 22 - "Testing Patterns"
Cohesion: 0.22
Nodes (7): CI, Coverage, Scripts (not unit tests), Test Authoring Checklist, Test File Organization, Test Framework, Testing Patterns

### Community 23 - "External Integrations"
Cohesion: 0.25
Nodes (7): Authentication & Identity, CI/CD & Deployment, Data Storage, Environment Configuration, External Integrations, Monitoring & Observability, Webhooks & Callbacks

### Community 24 - "Anti-Patterns to Avoid"
Cohesion: 0.29
Nodes (7): Anti-Pattern 1: Sleeping in the thread that drains ffmpeg, Anti-Pattern 2: Releasing the lock mid-transition, Anti-Pattern 3: Per-streamer frame counters, Anti-Pattern 4: Reconnecting on `stopped`, or on mere missing video, Anti-Pattern 5: Tearing down and rebinding UDP ports per reconnect attempt, Anti-Pattern 6: Hooks per ffmpeg restart, Anti-Patterns to Avoid

### Community 25 - "Architecture Patterns"
Cohesion: 0.13
Nodes (14): Architecture Patterns, Client Connection State Machine, Client (XCTest; requires a package split), Open Questions for Phase Research, Pattern 1: Pure core, effectful shell, injected effects, Pattern 2: Generation-checked asynchronous actors, Pattern 3: Queue confinement instead of locks on the hot path, Pattern 4: Latest-wins single slot (+6 more)

### Community 29 - "test_pacer.py"
Cohesion: 0.05
Nodes (22): math, Mutation checks (each reverted; `git status --short` showed no source changes afterwards), random, FrameSlotTest, clear(), groups(), jpeg(), old_datagrams() (+14 more)

### Community 30 - "Server"
Cohesion: 0.08
Nodes (49): Server (`server/capture-streamd.py`), Capture failure and restart (server), Data Flow, Primary request path (connect and stream), Server (`server/capture-streamd.py`), Where to Add New Code, Amendments from plan check (these override the task text above where they differ), Artifacts this phase produces (this plan) (+41 more)

### Community 31 - "Phase 4: Wi-Fi stream quality - Research"
Cohesion: 0.04
Nodes (48): Alternatives Considered, Anti-patterns to avoid, Applicable ASVS categories, Architecture Patterns, Assumptions Log, Claude's Discretion, Code Examples, Common Pitfalls (+40 more)

### Community 32 - "FrameAssembler"
Cohesion: 0.09
Nodes (35): Completed, FrameAssembler, Partial, .isPacked, Bool, Data, UInt32, UInt64 (+27 more)

### Community 33 - "split_frames"
Cohesion: 0.09
Nodes (39): AnyObject, Component Responsibilities, Naming Patterns, FrameUpscaling, Component Responsibilities, Naming Patterns, Artifacts this phase produces (this plan), Source coverage (this plan) (+31 more)

### Community 34 - "parse_hello"
Cohesion: 0.06
Nodes (38): Architectural Constraints, Error Handling, Teardown and takeover, Architectural Constraints, Error Handling, Teardown and takeover, Deviations from Plan, Known Stubs (+30 more)

### Community 35 - "validate_config"
Cohesion: 0.07
Nodes (37): Error Handling, Pattern Overview, collections, Exception, logging, Architecture, Cross-Cutting Concerns, Entry Points (+29 more)

### Community 36 - "ConnectionMachine"
Cohesion: 0.09
Nodes (34): Client reconnect, ConnectionMachine, .isReconnecting, Effect, allowDisplaySleep, bindReceivers, cancelRetry, closeConnection (+26 more)

### Community 37 - "04-01-PLAN.md"
Cohesion: 0.10
Nodes (30): Gotchas, Performance Bottlenecks, Input validation (SRV-03), Assumptions Log, Input validation (SRV-03), Artifacts this phase produces, STRIDE Threat Register, Trust Boundaries (+22 more)

### Community 38 - ".hello"
Cohesion: 0.06
Nodes (36): Security Considerations, Network Protocols (project-internal), Claude's Discretion, Config (SRV-08), Failed start (SRV-02), ffmpeg supervision (SRV-04, SRV-05), Hooks (SRV-07), Implementation Decisions (+28 more)

### Community 39 - "test_demo_integration.py"
Cohesion: 0.10
Nodes (19): Suite Rules (server), IN-02: `e2e-reconnect.sh` has dead code, and the delay gate cannot see the consistent offset, Pitfall 16: Input validation that still lets bad types through, FfmpegMissingTest, FfmpegRestartTest, free_ports(), Lines, poll() (+11 more)

### Community 40 - "loader.py"
Cohesion: 0.14
Nodes (20): asyncio, gc, importlib_util, pathlib, Shared fixtures for the control-protocol tests: a fake streamer, a real Server…, Test helpers: load hyphen-named scripts by path and fail tests that leak…, Control protocol over loopback with a fake streamer (TEST-02): hello, takeover,…, Server.run_hook: a hung hook dies with its children; a failing hook never… (+12 more)

### Community 41 - "StreamStats"
Cohesion: 0.15
Nodes (16): nowMicros(), Double, Snapshot, StreamStats, .logLine, .lossText, Double, String (+8 more)

### Community 42 - ".present"
Cohesion: 0.18
Nodes (11): FakeUpscaler, .isBusy, ShownLog, .count, Bool, CVImageBuffer, CVPixelBuffer, Data (+3 more)

### Community 43 - "FrameAssemblerTests"
Cohesion: 0.14
Nodes (5): FrameAssemblerTests, UInt32, UInt64, UInt8, 2. FrameAssembler (D-06 to D-08), compiled and tested

### Community 44 - ".add"
Cohesion: 0.22
Nodes (7): FrameAssemblerPackedTests, SplitMix64, UInt32, UInt64, UInt8, .first, Mutation checks (each reverted; `git status --short` showed no client changes afterwards)

### Community 45 - "Communities (29 total, 3 thin omitted)"
Cohesion: 0.07
Nodes (27): Communities (29 total, 3 thin omitted), Community 0 - "VideoPipeline", Community 10 - ".claude/CLAUDE.md", Community 11 - "Implications for Roadmap", Community 12 - "capture-stream — low-latency HDMI capture card streaming to your Mac", Community 13 - "VideoPipeline.swift", Community 14 - "LayerHostView", Community 15 - "UpscaleTarget" (+19 more)

### Community 46 - "fd_listing"
Cohesion: 0.18
Nodes (10): Amendments from plan check (these override the task text above where they differ), Item 4: stop and failure behaviour (real child), fd_listing(), Open descriptors of this process (macOS has /dev/fd, Linux /proc/self/fd)., assert_no_child(), PacerChildCase, SendErrorTest, StartTest (+2 more)

### Community 47 - "Client"
Cohesion: 0.11
Nodes (10): Client, fd_settled(), Wait for the descriptor listing to return to `before`; asyncio closes…, PacerFailureSupervisedTest, factory(), hook(), The session supervisor treats a dead pacer like any other ffmpeg exit., RestartMidFrameTest (+2 more)

### Community 48 - "FakeWriter"
Cohesion: 0.12
Nodes (10): errno, json, BoundedSendTest, ConnectionFailureTest, FakeTransport, FakeWriter, feed(), Control sends: bounded in time (CR-01) and serialised per writer (WR-03),… (+2 more)

### Community 50 - "State"
Cohesion: 0.09
Nodes (20): State, connecting, failed, idle, .logDescription, reconnecting, .showsStream, streaming (+12 more)

### Community 51 - ".handle"
Cohesion: 0.15
Nodes (12): .framesShownTotal, T, CVPixelBuffer, Data, UInt64, CMSampleBuffer, CMVideoFormatDescription, Deviations from Plan (+4 more)

### Community 52 - "Server Test Infrastructure"
Cohesion: 0.11
Nodes (7): Server Test Infrastructure, Factory, FakeStreamer, Stands in for Streamer: start can be gated or made to fail, crash() simulates…, FakeTime, A clock that only moves when the pacer sleeps or yields. It starts at 1000.0 on…, gated_sleep()

### Community 53 - ".parseVideo"
Cohesion: 0.13
Nodes (16): T, LinkTests, Fixtures and Golden Bytes, CI, Claude's Discretion, Golden header fixtures, Implementation Decisions, Swift test target (+8 more)

### Community 54 - "Existing tests that pin behaviour this phase changes (D-30)"
Cohesion: 0.19
Nodes (4): Existing tests that pin behaviour this phase changes (D-30), CustomModeTest, req(), PortsTest

### Community 55 - "Phase 3: Client reliability - Research"
Cohesion: 0.10
Nodes (19): Alternatives Considered, Appendix: compiled `ConnectionMachineTests.swift` (15 tests, 0.002 s, no sleeps or sockets), Applicable ASVS Categories, Architectural Responsibility Map, CI change (D-28), Code Examples, Core (all system frameworks, already imported), Don't Hand-Roll (+11 more)

### Community 56 - "Recorder"
Cohesion: 0.22
Nodes (7): BufferCapTest, CountersTest, LoopCase, make(), Streamer reader loops: shared counters, bounded splitter buffer, send errors…, Recorder, SendErrorTest

### Community 57 - "SupervisorFailureTest"
Cohesion: 0.17
Nodes (5): An unexpected exception must end the session the way a give-up does, never…, SupervisorFailureTest, failing(), broken_sleep(), SupervisorTest

### Community 58 - "e2e-reconnect.sh"
Cohesion: 0.22
Nodes (13): alive(), cleanup(), fail(), line_count(), new_lines(), p_early_trouble(), pass(), e2e-reconnect.sh script (+5 more)

### Community 59 - "Phase 4 Plan 02: Incomplete-frame count and single-buffer assembly Summary"
Cohesion: 0.12
Nodes (14): FrameAssemblerBenchmark, PackedFrameDecodeTests, Skips, Benchmark (opt-in, skipped by default), Deviations from Plan, Final gate, Known Stubs, Memory bound (+6 more)

### Community 60 - "Phase 1: Test and CI foundations - Research"
Cohesion: 0.11
Nodes (17): Architectural Responsibility Map, Assumptions Log, Code Examples, Environment Availability, Metadata, Open Questions (RESOLVED), Package Legitimacy Audit, Phase 1: Test and CI foundations - Research (+9 more)

### Community 61 - "pace_evidence.py"
Cohesion: 0.24
Nodes (16): resource, children_of(), cpu_seconds(), free_ports(), is_ffmpeg(), log(), main(), on_signal() (+8 more)

### Community 62 - "StrictTestCase"
Cohesion: 0.12
Nodes (7): Fails a test that leaks a socket or file (a ResourceWarning in a finalizer is…, StrictTestCase, FrameLossTest, restart_delay: 1, 2, 4 seconds, then give up; only restarts inside the 60 s…, RestartDelayTest, Ties the real pack() call in Streamer._send_frame (argument order) to the…, SendFrameCallSiteTest

### Community 65 - ".tick"
Cohesion: 0.20
Nodes (3): TimeInterval, M, 6. Timer (D-20), compiled, ran end to end

### Community 66 - "ChildCase"
Cohesion: 0.28
Nodes (4): Verification, ChildCase, FailedStartTest, LifecycleTest

### Community 67 - "Phase 4 Plan 01: Server pacer Summary"
Cohesion: 0.13
Nodes (10): Known Stubs, Measurements (this Mac, demo source, free loopback ports, 12 s per run, Python 3.12), Phase 4 Plan 01: Server pacer Summary, Self-Check: PASSED, Threat Flags, Verification, re, GoldenFixtureTest (+2 more)

### Community 68 - "test_probe.py"
Cohesion: 0.15
Nodes (9): free_udp_port(), ProbeLineTest, tools/probe.py frame-loss counting: incomplete (some datagrams arrived) and…, Run the real probe against a scripted sender and read the `video:` line it…, A bad config stops the real script before it binds: exit status 2, one message…, socket, subprocess, sys (+1 more)

### Community 69 - "test_kill_wait.py"
Cohesion: 0.14
Nodes (8): HangingProc, HookKillTest, spawn(), A child that cannot be killed must never block the server for good (CR-03):…, A Popen stand-in that never exits. An unbounded wait is a test failure, not a…, StuckProcess, TerminateTest, signal

### Community 70 - "InFlightCounter"
Cohesion: 0.30
Nodes (8): InFlightCounter, .isFull, UpscalerGateTests, Amendments from plan check (these override the task text above where they differ), Artifacts this phase produces (this plan), STRIDE Threat Register, Artifacts this phase produces (this plan), IN-06: The Upscaler gate is tested only through the counter, not through `upscale`

### Community 71 - "Implementation Decisions"
Cohesion: 0.12
Nodes (14): Codebase Structure, Directory Layout, Directory Purposes, Naming Conventions, Special Directories, Claude's Discretion, Configuration (WIFI-02), Fewer copies on the client (WIFI-04) (+6 more)

### Community 73 - "Phase 2 Plan 03: Session, supervisor, shutdown, control tests Summary"
Cohesion: 0.15
Nodes (7): Known Stubs, Orchestrator rulings applied, Phase 2 Plan 03: Session, supervisor, shutdown, control tests Summary, Self-Check: PASSED, Threat Flags, Verification, HelloTest

### Community 74 - "Goal Achievement"
Cohesion: 0.14
Nodes (13): 1. Real Wi-Fi measurement (the single blocking item), Anti-Patterns, Criterion 1: pacing (own evidence, not the project's tests), Criterion 3: loss reporting, and what each figure means, Findings and notes (non-blocking), Gaps Summary, Goal Achievement, Human Verification Required (+5 more)

### Community 77 - "Event"
Cohesion: 0.15
Nodes (13): Event, error, localFailure, ok, pong, retryFired, stopped, tcpClosed (+5 more)

### Community 78 - "Wire"
Cohesion: 0.26
Nodes (12): AudioPacket, UInt16, UInt32, UInt64, UInt8, UnsafeRawBufferPointer, VideoPacket, Wire (+4 more)

### Community 79 - "Info"
Cohesion: 0.15
Nodes (12): IN-01: Groups are not re-spaced after a late wake, which contradicts "never closer than 1 ms", IN-02: With jittery sources the "rest of the old frame goes out at once" rule defeats pacing, IN-03: README says `incomplete` is a subset of `dropped`; it is not always, IN-04: `pace_evidence.py` can orphan ffmpeg on its fallback kill path, IN-05: Benchmark comment and claimed saving, IN-06: Minor Python/Linux notes, Info, Phase 4: Code Review Report (+4 more)

### Community 80 - "AudioPlayer"
Cohesion: 0.21
Nodes (7): AudioPlayer, .outputLatencyMs, .queuedMs, Double, UInt32, Assumptions Log, UnsafeMutableAudioBufferListPointer

### Community 81 - "Phase 3 Plan 01: Video pipeline races and bounds Summary"
Cohesion: 0.17
Nodes (7): Commits, Deviations from Plan, Known Stubs, Phase 3 Plan 01: Video pipeline races and bounds Summary, Self-Check: PASSED, Threat Flags, Verification

### Community 82 - "WireTests"
Cohesion: 0.27
Nodes (3): Data, String, WireTests

### Community 83 - "Goal Achievement"
Cohesion: 0.17
Nodes (11): Anti-Patterns Found, Commands run, Criterion 3 mechanism (menu open or window resize), Gaps Summary, Goal Achievement, Human verification, Open observations (not gaps), Owner follow-ups (not blocking) (+3 more)

### Community 84 - "PacerFailureTest"
Cohesion: 0.27
Nodes (4): PacerFailureTest, clock(), An exception that ends the pacer must not leave ffmpeg running with no one to…, A streamer that is never started, with only its socket to close.

### Community 85 - "Session"
Cohesion: 0.18
Nodes (11): Layers, Key File Locations, Deviations from Plan, Claude's Discretion, IN-01: A failing `sendto` makes `check_frames` report a misleading "no frames from the capture card", IN-02: `validate_config` docstring promises "never raises anything else", IN-03: Test fragility, IN-04: Smaller points on maintainability (+3 more)

### Community 86 - "delay-compare.sh"
Cohesion: 0.44
Nodes (10): alive(), cleanup(), measure(), median(), run_one(), delay-compare.sh script, skip(), stop_plain() (+2 more)

### Community 87 - "Foundation"
Cohesion: 0.18
Nodes (6): ConnectionMachine.Event, .token, Darwin, Foundation, Network, QuartzCore

### Community 88 - "postOffer"
Cohesion: 0.20
Nodes (9): OfferError, badResponse, .errorDescription, http, postOffer(), UInt16, LocalizedError, APIs & External Services (+1 more)

### Community 89 - "Codebase Concerns"
Cohesion: 0.25
Nodes (8): Codebase Concerns, Dependencies at Risk, Fragile Areas, Missing Critical Features, Scaling Limits, Test Coverage Gaps, What is and is not tested, ffmpeg input and video-codec arguments for the configured source.

### Community 90 - "Phase 1: Test and CI Foundations Verification Report"
Cohesion: 0.18
Nodes (10): 1. Green GitHub Actions run, Anti-Patterns, Gaps Summary, Human Verification Required, Human Verification Result, Key Artifacts and Wiring, Known and Accepted (not counted), Observable Truths (+2 more)

### Community 91 - "Phase 3: Client reliability - Context"
Cohesion: 0.18
Nodes (10): Canonical References, Code, Deferred Ideas, Phase 1 record, Phase 3: Client reliability - Context, Phase Boundary, Research, Scope and requirements (+2 more)

### Community 92 - "Phase 3: Client reliability - Discussion Log"
Cohesion: 0.18
Nodes (10): Bounding reassembly, Claude's Discretion, Deferred Ideas, Driving pings and the watchdog, Fixing the pipeline race, GPU back-pressure, Phase 3: Client reliability - Discussion Log, Retry schedule (+2 more)

### Community 94 - "SessionLog"
Cohesion: 0.27
Nodes (7): Atomic, Bool, SessionLog, .count, .distinct, VTDecompressionSession, Sendable

### Community 95 - "ControlTest"
Cohesion: 0.24
Nodes (5): How to Add Tests, ControlTest, A real Server on 127.0.0.1 with a fake streamer factory and a recording…, Wait until the session is gone and its stop has finished. The session is…, ShutdownDuringStartTest

### Community 96 - "Graph Report - capture-stream  (2026-11-29)"
Cohesion: 0.20
Nodes (9): Community Hubs (Navigation), Corpus Check, God Nodes (most connected - your core abstractions), Graph Freshness, Graph Report - capture-stream  (2026-11-29), Import Cycles, Knowledge Gaps, Suggested Questions (+1 more)

### Community 97 - "Phase 1: Test and CI foundations - Context"
Cohesion: 0.20
Nodes (9): Canonical References, Codebase map, Deferred Ideas, Phase 1: Test and CI foundations - Context, Phase Boundary, Research, Scope and requirements, Specific Ideas (+1 more)

### Community 98 - "Phase 2: Server reliability - Context"
Cohesion: 0.20
Nodes (9): Canonical References, Code, Deferred Ideas, Phase 1 record, Phase 2: Server reliability - Context, Phase Boundary, Research, Scope and requirements (+1 more)

### Community 99 - "Phase 2: Server reliability - Discussion Log"
Cohesion: 0.20
Nodes (9): Claude's Discretion, Config validation, Deferred Ideas, Failure reporting to the client, Hooks on restart, Phase 2: Server reliability - Discussion Log, Session serialisation, Test seams (+1 more)

### Community 100 - "Goal Achievement"
Cohesion: 0.20
Nodes (9): Anti-Patterns Found, Behavioral Spot-Checks, Gaps Summary, Goal Achievement, Human Verification Required, Known limitations (accepted, not gaps), Observable Truths (ROADMAP success criteria), Phase 2: Server reliability Verification Report (+1 more)

### Community 101 - "Info"
Cohesion: 0.20
Nodes (9): Critical Issues, IN-01: Stats-hop adds one queue wait on the upscaled path (reasoned), IN-03: `state:` lines now appear in the `--log-stats` output, IN-05: Closures that run off the main actor are declared main-actor-isolated, IN-07: The new blocking ThreadSanitizer CI step has only been run on one local toolchain, Info, Phase 3: Code Review Report, Summary (+1 more)

### Community 102 - "Phase 4: Wi-Fi stream quality - Discussion Log"
Cohesion: 0.20
Nodes (9): Claude's Discretion, Deferred Ideas, Pacing defaults, Phase 4: Wi-Fi stream quality - Discussion Log, Single-buffer assembly on the client, What happens to a late frame, What the loss counter counts, Where pacing runs (+1 more)

### Community 103 - "Owner items"
Cohesion: 0.20
Nodes (9): 1. Wi-Fi measurement on the real link, 2. The card's real frame size, 3. Stats overlay text fits, 4. Scripts to rerun when UDP 47101 and 47102 are free, 5. First CI run, Earlier owner follow-ups still open, Owner items, Phase 4 UAT: Wi-Fi stream quality (+1 more)

### Community 104 - "Phase 1: Test and CI foundations - Discussion Log"
Cohesion: 0.22
Nodes (8): Characterising current behaviour, CI shape, Claude's Discretion, Deferred Ideas, Golden header fixtures, Phase 1: Test and CI foundations - Discussion Log, Pure extractions, Swift test target

### Community 105 - "Common Pitfalls"
Cohesion: 0.22
Nodes (9): Common Pitfalls, Pitfall 1: The VideoToolbox handler does not run on the video queue, Pitfall 2: A stale frame sneaks in between flush and generation bump, Pitfall 3: Fresh assembler cannot accept a high first ID, Pitfall 4: `@MainActor` class statics are main-actor-isolated, Pitfall 5: Forgetting that closed-by-peer never shows in the state handler, Pitfall 6: Added hops and the "no queue on the video path" rule, Pitfall 7: Receiver teardown and rebind (+1 more)

### Community 106 - "04-03-PLAN.md"
Cohesion: 0.25
Nodes (6): Amendments from plan check (these override the task text above where they differ), Artifacts this phase produces, STRIDE Threat Register, Trust Boundaries, CrossLanguagePayloadSizeTest, The server's slice size and the client's Wire.videoPayloadSize must be the same…

### Community 107 - "Phase 4 Plan 03: Scripts, docs, final runs and UAT Summary"
Cohesion: 0.22
Nodes (8): Commits, Deviations from Plan, Final runs (this Mac; UDP 47101 and 47102 were free, checked with lsof before each), Known Stubs, Phase 4 Plan 03: Scripts, docs, final runs and UAT Summary, Self-Check: PASSED, Threat Flags, What changed

### Community 108 - "Phase 4: Wi-Fi stream quality - Context"
Cohesion: 0.22
Nodes (8): Canonical References, Deferred Ideas, Earlier phases, Phase 4: Wi-Fi stream quality - Context, Phase Boundary, Research, Scope and requirements, Specific Ideas

### Community 109 - "AppDelegate"
Cohesion: 0.25
Nodes (6): Entry Points, AppDelegate, Bool, Notification, NSApplication, NSApplicationDelegate

### Community 110 - "WebRTCBridge"
Cohesion: 0.36
Nodes (6): Void, WeakMessageHandler, WebRTCBridge, NSObject, WKScriptMessageHandler, WKWebView

### Community 111 - "Phase 3 Plan 02: ConnectionMachine Summary"
Cohesion: 0.25
Nodes (6): Commits, Deviations from Plan, Known Stubs, Phase 3 Plan 02: ConnectionMachine Summary, Self-Check: PASSED, Verification

### Community 112 - "Coding Conventions"
Cohesion: 0.25
Nodes (7): Code Style, Coding Conventions, Comments, Commit and Branch Style, Import Organization, Logging, Prescriptive Summary

### Community 113 - "Technology Stack"
Cohesion: 0.25
Nodes (7): Configuration, Frameworks, Key Dependencies, Languages, Platform Requirements, Runtime, Technology Stack

### Community 114 - "Locked Decisions"
Cohesion: 0.25
Nodes (8): Bounded reassembly (CLI-02, CLI-03), Claude's Discretion, Deferred Ideas (OUT OF SCOPE), Locked Decisions, Queue confinement (CLI-01), Tests and CI, Upscaler back-pressure (CLI-08), User Constraints (from CONTEXT.md)

### Community 115 - "Status"
Cohesion: 0.29
Nodes (7): Status, choosingUser, connecting, failed, off, paused, ready

### Community 116 - ".init"
Cohesion: 0.29
Nodes (6): String, UInt16, Void, DispatchQueue, Int32, Queue confinement (CLI-01)

### Community 117 - "Phase 1 Plan 03: Golden wire test, smoke script and CI Summary"
Cohesion: 0.29
Nodes (6): Deviations from Plan, Known Stubs, Phase 1 Plan 03: Golden wire test, smoke script and CI Summary, Self-Check: PASSED, Threat Flags, Verification

### Community 118 - "Architecture Patterns"
Cohesion: 0.29
Nodes (7): Architecture Patterns, GitHub Actions specifics, Golden fixtures, Recommended Project Structure, Server: module loading by path, Swift test target: the stanza that worked, System Architecture Diagram

### Community 119 - "Common Pitfalls"
Cohesion: 0.29
Nodes (7): Common Pitfalls, Pitfall 1: `discover -s server/tests -t server` needs `server/tests/__init__.py`, and `import loader` needs help, Pitfall 2: `-X dev -W error` does not fail a test that leaks a socket or file, Pitfall 3: a "frame" with a 3-byte SOI directly followed by EOI is not a frame, Pitfall 4: `StreamClient.split` from a nonisolated test, Pitfall 6: Resource directory contents, Pitfall 7: fixture and Package edit ordering

### Community 120 - "Warnings"
Cohesion: 0.29
Nodes (6): Phase 01: Code Review Report, Summary, Warnings, WR-01: FrameAssembler traps on an out-of-range slice index when a later packet declares a larger count than the first, WR-03: CI has no job timeouts, and push plus pull_request both trigger every run, WR-04: smoke.sh picks TCP-bound ports and reuses them as UDP ports, with a check-then-use race

### Community 121 - "Phase 2 Plan 02: Streamer lifecycle, buffer cap, hook kill Summary"
Cohesion: 0.29
Nodes (6): Deviations from Plan, Known Stubs, Phase 2 Plan 02: Streamer lifecycle, buffer cap, hook kill Summary, Self-Check: PASSED, Tasks, Threat Flags

### Community 122 - "Pass B"
Cohesion: 0.29
Nodes (7): Commits, delay-compare.sh, Deviations, e2e-reconnect.sh (full), Final gate, For the owner (cannot be checked from this Mac), Pass B

### Community 123 - "Architecture Patterns"
Cohesion: 0.29
Nodes (7): 4. ConnectionMachine (D-10 to D-21), compiled, 15 tests pass, 7. Network.framework behaviour (item 7), 8. Upscaler in-flight cap (D-22), compiled, Anti-Patterns to Avoid, Architecture Patterns, Recommended Project Structure, System Architecture Diagram

### Community 124 - "Anti-Patterns"
Cohesion: 0.33
Nodes (6): Adding a queue to the video path, Anti-Patterns, Closing a stream or socket from another thread, Duplicated wire constants, Reconnect logic in `StreamClient`, Touching video state or the renderer off the video queue

### Community 125 - "01-UAT.md"
Cohesion: 0.33
Nodes (5): 1. CI is green on GitHub, Current Test, Gaps, Summary, Tests

### Community 126 - "Implementation Decisions"
Cohesion: 0.33
Nodes (6): Bounded reassembly (CLI-02, CLI-03), Claude's Discretion, Implementation Decisions, Tests and CI, Upscaler back-pressure (CLI-08), Views

### Community 127 - "Warnings"
Cohesion: 0.33
Nodes (6): Warnings, WR-01: A hello the server rejects ends as "The server did not answer." after 25 s, and the real reason is lost (reasoned, server code verified), WR-02: Automatic reconnect can take the stream back from a client that legitimately took over during the outage (reasoned), WR-03: A dead video session is never detected, so a frozen picture stays "streaming" (reasoned, partly pre-existing), WR-05: The e2e step 2 deadline can fail on a healthy build (reasoned from the timing), WR-06: While waiting to connect the user has no way to cancel (reasoned)

### Community 131 - "capture-stream"
Cohesion: 0.40
Nodes (4): capture-stream, Commands, Constraints, Git

### Community 132 - "Validation Architecture"
Cohesion: 0.40
Nodes (5): Phase Requirements to Test Map, Sampling Rate, Test Framework, Validation Architecture, Wave 0 Gaps

### Community 133 - "Method"
Cohesion: 0.50
Nodes (4): Method, metalFX, nearest, Float

### Community 134 - "Golden wire fixtures"
Cohesion: 0.50
Nodes (3): audio_packet.bin (24 bytes, struct `!2sBBIQ` + payload), Golden wire fixtures, video_packet.bin (24 bytes, struct `!2sBBIHHQ` + payload)

### Community 135 - "Sources"
Cohesion: 0.50
Nodes (4): Primary (HIGH), Secondary (MEDIUM), Sources, Tertiary (LOW)

### Community 136 - "Sources"
Cohesion: 0.50
Nodes (4): Primary (HIGH confidence), Secondary (MEDIUM confidence), Sources, Tertiary (LOW confidence)

### Community 139 - "Standard Stack"
Cohesion: 0.67
Nodes (3): Alternatives Considered, Core, Standard Stack

## Knowledge Gaps
- **562 isolated node(s):** `PackageDescription`, `.queuedMs`, `.outputLatencyMs`, `idle`, `connecting` (+557 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 923 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **16 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `StrictTestCase` connect `StrictTestCase` to `HookTest`, `probe.py`, `test_pacer.py`, `Server`, `split_frames`, `parse_hello`, `test_demo_integration.py`, `loader.py`, `fd_listing`, `PaceConfigTest`, `Server Test Infrastructure`, `Existing tests that pin behaviour this phase changes (D-30)`, `Recorder`, `SplitFramesTest`, `ChildCase`, `Phase 4 Plan 01: Server pacer Summary`, `test_probe.py`, `test_kill_wait.py`, `ParseHelloTest`, `StartupConfigTest`, `LoadConfigTest`, `ControlTest`, `04-03-PLAN.md`, `Common Pitfalls`?**
  _High betweenness centrality (0.181) - this node is a cross-community bridge._
- **Why does `How to Add Tests` connect `ControlTest` to `FrameAssembler`, `split_frames`, `Streamer`, `ChildCase`, `ConnectionMachine`, `StreamClient`, `StreamStats`, `.present`, `Wire`, `fd_listing`, `Client`, `Testing Patterns`, `StrictTestCase`, `Server`?**
  _High betweenness centrality (0.103) - this node is a cross-community bridge._
- **Why does `Streamer` connect `Streamer` to `Critical Pitfalls`, `.claude/CLAUDE.md`, `UpscaleTarget`, `Server`, `Phase 4: Wi-Fi stream quality - Research`, `split_frames`, `parse_hello`, `validate_config`, `04-01-PLAN.md`, `.hello`, `fd_listing`, `Server Test Infrastructure`, `Existing tests that pin behaviour this phase changes (D-30)`, `Implementation Decisions`, `Session`, `postOffer`, `Codebase Concerns`, `Graph Report - capture-stream  (2026-11-29)`, `Technology Stack`, `Phase 2 Plan 02: Streamer lifecycle, buffer cap, hook kill Summary`?**
  _High betweenness centrality (0.080) - this node is a cross-community bridge._
- **Are the 61 inferred relationships involving `StreamClient` (e.g. with `Client (`client/Sources/CaptureStream/`)` and `Component Responsibilities`) actually correct?**
  _`StreamClient` has 61 INFERRED edges - model-reasoned connections that need verification._
- **Are the 45 inferred relationships involving `VideoPipeline` (e.g. with `Component Responsibilities` and `Function and Module Design`) actually correct?**
  _`VideoPipeline` has 45 INFERRED edges - model-reasoned connections that need verification._
- **Are the 58 inferred relationships involving `FrameAssembler` (e.g. with `Client (`client/Sources/CaptureStream/`)` and `Component Responsibilities`) actually correct?**
  _`FrameAssembler` has 58 INFERRED edges - model-reasoned connections that need verification._
- **Are the 47 inferred relationships involving `Streamer` (e.g. with `Component Responsibilities` and `Function and Module Design`) actually correct?**
  _`Streamer` has 47 INFERRED edges - model-reasoned connections that need verification._