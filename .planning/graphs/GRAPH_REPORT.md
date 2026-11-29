# Graph Report - capture-stream  (2026-11-29)

## Corpus Check
- 39 files · ~92,212 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 7 file(s) not represented in the graph (top: (none) 3, .plist 1, .xml 1)

## Summary
- 709 nodes · 1410 edges · 29 communities (26 shown, 3 thin omitted)
- Extraction: 71% EXTRACTED · 29% INFERRED · 0% AMBIGUOUS · INFERRED: 413 edges (avg confidence: 0.94)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `e76342f1`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- VideoPipeline
- Streamer
- WebRTCBridge
- capture-streamd.py
- ControllerInput
- Upscaler
- StreamClient
- ControllerLink
- Critical Pitfalls
- ContentView
- .claude/CLAUDE.md
- Implications for Roadmap
- capture-stream — low-latency HDMI capture card streaming to your Mac
- VideoPipeline.swift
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
- Patterns to Follow
- make-app.sh
- Package.swift
- install.sh

## God Nodes (most connected - your core abstractions)
1. `ControllerLink` - 43 edges
2. `VideoPipeline` - 42 edges
3. `StreamClient` - 39 edges
4. `Streamer` - 30 edges
5. `Upscaler` - 29 edges
6. `StreamStats` - 27 edges
7. `Client (`client/Sources/CaptureStream/`)` - 25 edges
8. `Client (`client/Sources/CaptureStream/`)` - 25 edges
9. `ControllerInput` - 24 edges
10. `Server` - 21 edges

## Surprising Connections (you probably didn't know these)
- `Pitfall 21: `@testable import` of an executable target` --references--> `Wire`  [INFERRED]
  .planning/research/PITFALLS.md → client/Sources/CaptureStream/Protocol.swift
- `Pitfall 23: `partials` bounds and Upscaler in-flight cap done as separate band-aids` --references--> `Upscaler`  [INFERRED]
  .planning/research/PITFALLS.md → client/Sources/CaptureStream/Upscaler.swift
- `Pattern 3: Queue confinement instead of locks on the hot path` --references--> `VideoPipeline`  [INFERRED]
  .planning/research/ARCHITECTURE.md → client/Sources/CaptureStream/VideoPipeline.swift
- `Controller flow (PS4, optional)` --references--> `Key`  [INFERRED]
  .claude/CLAUDE.md → client/Sources/CaptureStream/VideoSettings.swift
- `Pitfall 13: Stale frame IDs after a server restart freeze the picture` --references--> `Streamer`  [INFERRED]
  .planning/research/PITFALLS.md → server/capture-streamd.py

## Import Cycles
- None detected.

## Communities (29 total, 3 thin omitted)

### Community 0 - "VideoPipeline"
Cohesion: 0.06
Nodes (43): Client (`client/Sources/CaptureStream/`), AudioPlayer, .outputLatencyMs, .queuedMs, Double, UInt32, Snapshot, StreamStats (+35 more)

### Community 1 - "Streamer"
Cohesion: 0.07
Nodes (54): Comments, Error Handling, Failure and teardown flows, Layers, Naming Patterns, Server (`server/capture-streamd.py`), Failure and teardown flows, Layers (+46 more)

### Community 2 - "WebRTCBridge"
Cohesion: 0.06
Nodes (35): Component Responsibilities, AppDelegate, Bool, Atomic, Event, closed, failed, message (+27 more)

### Community 3 - "capture-streamd.py"
Cohesion: 0.07
Nodes (38): App, argparse, asyncio, Architectural Constraints, CaptureStreamApp, AudioPacket, nowMicros(), Double (+30 more)

### Community 4 - "ControllerInput"
Cohesion: 0.08
Nodes (28): CHHapticAdvancedPatternPlayer, CHHapticEngine, ControllerInput, Int, PadState, DispatchWorkItem, Float, String (+20 more)

### Community 5 - "Upscaler"
Cohesion: 0.07
Nodes (32): Configuration, Error Handling, String, UInt16, Void, Config, Method, metalFX (+24 more)

### Community 6 - "StreamClient"
Cohesion: 0.10
Nodes (23): capture-stream, Entry Points, Commands, Constraints, Git, Gotchas, .body, State (+15 more)

### Community 7 - "ControllerLink"
Cohesion: 0.12
Nodes (18): ControllerLink, .status, Status, choosingUser, connecting, failed, off, paused (+10 more)

### Community 8 - "Critical Pitfalls"
Cohesion: 0.05
Nodes (36): Critical Pitfalls, Domain Pitfalls, Minor Pitfalls, Moderate Pitfalls, Ordering implications for the roadmap, Phase-Specific Warnings, Pitfall 10: `DispatchSource` cancel ordering and closing the fd too early, Pitfall 11: `Timer` on the main run loop stalls during menu tracking and live resize, and the pong watchdog misfires (+28 more)

### Community 9 - "ContentView"
Cohesion: 0.10
Nodes (26): SettingsView, .body, Banner, .body, ContentView, .body, .connectView, .controllerSummary (+18 more)

### Community 10 - ".claude/CLAUDE.md"
Cohesion: 0.06
Nodes (30): Anti-Patterns, Architecture, Code Style, Constraints, Controller flow (PS4, optional), Conventions, Cross-Cutting Concerns, Data Flow (+22 more)

### Community 11 - "Implications for Roadmap"
Cohesion: 0.09
Nodes (21): Architecture Approach, Confidence Assessment, Critical Pitfalls, Disagreements Between Research Files, Executive Summary, Expected Features, Gaps to Address, Implications for Roadmap (+13 more)

### Community 12 - "capture-stream — low-latency HDMI capture card streaming to your Mac"
Cohesion: 0.10
Nodes (20): Build it yourself, Can I stream my PS4 or PS5 to a MacBook with a capture card?, Can I stream over the internet?, capture-stream — low-latency HDMI capture card streaming to your Mac, Config, Does it work on Windows or iOS?, Download and install the Mac app, FAQ (+12 more)

### Community 13 - "VideoPipeline.swift"
Cohesion: 0.11
Nodes (12): AppKit, AVFoundation, CoreMedia, CoreVideo, Darwin, Foundation, ImageIO, Metal (+4 more)

### Community 14 - "LayerHostView"
Cohesion: 0.21
Nodes (5): CALayer, LayerHostView, DispatchWorkItem, NSEvent, TimeInterval

### Community 15 - "UpscaleTarget"
Cohesion: 0.14
Nodes (16): CaseIterable, ScalingFilter, .id, .label, sharp, smooth, UpscaleTarget, .id (+8 more)

### Community 16 - "Requirements: capture-stream"
Cohesion: 0.15
Nodes (12): Client reliability, Distribution, Out of Scope, Requirements: capture-stream, Security, Server sessions, Stream quality, Stream quality (+4 more)

### Community 17 - "Feature Landscape"
Cohesion: 0.15
Nodes (12): Anti-Features, Differentiators, Feature Dependencies, Feature Landscape, MVP Recommendation, Open questions, Pacing: reference values, Reconnect behaviour: reference values from comparable tools (+4 more)

### Community 18 - "capture-stream"
Cohesion: 0.17
Nodes (11): Active, capture-stream, Constraints, Context, Core Value, Evolution, Key Decisions, Out of Scope (+3 more)

### Community 19 - "Recommended Stack"
Cohesion: 0.17
Nodes (11): Alternatives Considered, CI (GitHub Actions), Installation, Lifecycle pattern (server), Pacing recommendation (server, Linux), Recommended Stack, Server (Python 3.11+, stdlib only), Server tests (stdlib) (+3 more)

### Community 20 - "Roadmap: capture-stream"
Cohesion: 0.18
Nodes (10): Overview, Parallelisation, Phase 1: Test and CI foundations, Phase 2: Server reliability, Phase 3: Client reliability, Phase 4: Wi-Fi stream quality, Phase Details, Phases (+2 more)

### Community 21 - "Project State"
Cohesion: 0.18
Nodes (10): Accumulated Context, Blockers/Concerns, Current Position, Decisions, Deferred Items, Pending Todos, Performance Metrics, Project Reference (+2 more)

### Community 22 - "Testing Patterns"
Cohesion: 0.20
Nodes (9): Common Patterns, Coverage, Fixtures and Factories, Manual Test Loop, Mocking, Test Framework, Test Structure, Test Types (+1 more)

### Community 23 - "External Integrations"
Cohesion: 0.25
Nodes (7): Authentication & Identity, CI/CD & Deployment, Data Storage, Environment Configuration, External Integrations, Monitoring & Observability, Webhooks & Callbacks

### Community 24 - "Anti-Patterns to Avoid"
Cohesion: 0.29
Nodes (7): Anti-Pattern 1: Sleeping in the thread that drains ffmpeg, Anti-Pattern 2: Releasing the lock mid-transition, Anti-Pattern 3: Per-streamer frame counters, Anti-Pattern 4: Reconnecting on `stopped`, or on mere missing video, Anti-Pattern 5: Tearing down and rebinding UDP ports per reconnect attempt, Anti-Pattern 6: Hooks per ffmpeg restart, Anti-Patterns to Avoid

### Community 25 - "Patterns to Follow"
Cohesion: 0.40
Nodes (5): Pattern 1: Pure core, effectful shell, injected effects, Pattern 2: Generation-checked asynchronous actors, Pattern 3: Queue confinement instead of locks on the hot path, Pattern 4: Latest-wins single slot, Patterns to Follow

## Knowledge Gaps
- **218 isolated node(s):** `PackageDescription`, `.queuedMs`, `.outputLatencyMs`, `CoreHaptics`, `GameController` (+213 more)
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 321 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **3 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `VideoPipeline` connect `VideoPipeline` to `Streamer`, `WebRTCBridge`, `capture-streamd.py`, `ControllerInput`, `Upscaler`, `StreamClient`, `ContentView`, `VideoPipeline.swift`, `LayerHostView`, `Patterns to Follow`?**
  _High betweenness centrality (0.112) - this node is a cross-community bridge._
- **Why does `StreamClient` connect `StreamClient` to `VideoPipeline`, `Streamer`, `WebRTCBridge`, `capture-streamd.py`, `ControllerInput`, `ContentView`, `VideoPipeline.swift`?**
  _High betweenness centrality (0.110) - this node is a cross-community bridge._
- **Why does `ControllerLink` connect `ControllerLink` to `VideoPipeline`, `Streamer`, `WebRTCBridge`, `capture-streamd.py`, `ControllerInput`, `StreamClient`, `ContentView`, `VideoPipeline.swift`?**
  _High betweenness centrality (0.101) - this node is a cross-community bridge._
- **Are the 10 inferred relationships involving `ControllerLink` (e.g. with `Client (`client/Sources/CaptureStream/`)` and `Component Responsibilities`) actually correct?**
  _`ControllerLink` has 10 INFERRED edges - model-reasoned connections that need verification._
- **Are the 14 inferred relationships involving `VideoPipeline` (e.g. with `Component Responsibilities` and `StreamClient`) actually correct?**
  _`VideoPipeline` has 14 INFERRED edges - model-reasoned connections that need verification._
- **Are the 17 inferred relationships involving `StreamClient` (e.g. with `Client (`client/Sources/CaptureStream/`)` and `Component Responsibilities`) actually correct?**
  _`StreamClient` has 17 INFERRED edges - model-reasoned connections that need verification._
- **Are the 19 inferred relationships involving `Streamer` (e.g. with `Comments` and `Component Responsibilities`) actually correct?**
  _`Streamer` has 19 INFERRED edges - model-reasoned connections that need verification._