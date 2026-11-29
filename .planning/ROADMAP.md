# Roadmap: capture-stream

## Overview

A brownfield reliability milestone for a working low-delay streamer. Phases are organised by component, not vertical slice. Test seams and CI come first so every later fix lands with a test. Server and client reliability then proceed independently, and Wi-Fi stream quality comes last because it touches both ends. All work stays inside wire format v1, adds no dependencies, and never adds queued delay to the video path.

## Phases

- [x] **Phase 1: Test and CI foundations** - Test scaffolds, golden header check and CI, with no behaviour change (completed 2026-11-29)
- [x] **Phase 2: Server reliability** - Session start, stop, takeover and ffmpeg crash recovery become safe (completed 2026-11-29)
- [x] **Phase 3: Client reliability** - Race-free, bounded video pipeline with watchdog and auto-reconnect (completed 2026-11-29)
- [ ] **Phase 4: Wi-Fi stream quality** - Paced video packets, fewer copies, and a lost-frame counter

## Phase Details

### Phase 1: Test and CI foundations

**Goal**: Every later fix can land with an automated test, and every push is checked by CI
**Depends on**: Nothing (first phase)
**Requirements**: TEST-01, TEST-03, TEST-04, TEST-05
**Success Criteria** (what must be TRUE):
  1. Running `python3 -m unittest discover server/tests` passes locally and covers the JPEG splitter, `custom_mode`, port validation and config loading as they behave today
  2. Running `swift test` in `client/` passes locally and covers packet parsing, frame reassembly, stats arithmetic and host/port parsing
  3. Changing a field offset in the server's packet header, or in the client's parser, makes a test fail (golden header bytes shared by both sides)
  4. A push or pull request on GitHub runs the Python tests, a `--demo` streaming smoke test and the Swift build and tests, and shows a green result

**Plans**: TBD
- [x] 01-01-PLAN.md
- [x] 01-02-PLAN.md
- [x] 01-03-PLAN.md

### Phase 2: Server reliability

**Goal**: The server survives bad input, races and ffmpeg failures without leaking processes, descriptors or sockets, and tells the client why
**Depends on**: Phase 1
**Requirements**: SRV-01, SRV-02, SRV-03, SRV-04, SRV-05, SRV-06, SRV-07, SRV-08, TEST-02
**Success Criteria** (what must be TRUE):
  1. Two clients sending `hello` at once leave exactly one ffmpeg process and one streamer; a failed ffmpeg start gives the client an `error` with the reason, runs `post_stop`, and leaks no descriptor or socket
  2. A malformed `hello` (not an object, missing, non-numeric or out-of-range port) gets an `error` reply and the server keeps serving other connections
  3. Killing ffmpeg mid-session makes the server restart it up to 3 times and the picture resumes without the client reconnecting; if restart fails, the client's error includes ffmpeg's last stderr line
  4. A stream with no JPEG boundary stays under 16 MB of splitter buffer, and a timed-out hook is killed with its children and reaped
  5. A config with extra modes keeps the built-ins, and an undefined `default_mode` stops the server at startup with a clear message
  6. The loopback control-protocol tests (unknown mode, bad input, ping timeout, takeover, simultaneous `hello`, failed start) pass under `-X dev -W error`, and the port-validation and config tests from Phase 1 include the new cases

**Plans**: TBD
- [x] 02-01-PLAN.md
- [x] 02-02-PLAN.md
- [x] 02-03-PLAN.md

### Phase 3: Client reliability

**Goal**: The client video pipeline is race-free and bounded, notices a silent server, and recovers on its own without fighting a takeover
**Depends on**: Phase 1 (independent of Phase 2; can run in parallel with it, since it touches only `client/`)
**Requirements**: CLI-01, CLI-02, CLI-03, CLI-04, CLI-05, CLI-06, CLI-07, CLI-08, CLI-09
**Success Criteria** (what must be TRUE):
  1. Connecting and disconnecting repeatedly under `swift test --sanitize=thread` produces no ThreadSanitizer report, and memory for incomplete frames stays bounded however many packets are lost
  2. Video resumes by itself when the server's frame counter restarts or wraps
  3. When the server goes silent the session is marked lost within about 3 seconds, including while a menu is open or the window is being resized
  4. When the server returns within 30 seconds the stream resumes on its own, with the last frame and a "Reconnecting..." banner shown meanwhile; a slow `pre_start` hook (up to 15 s) does not make the client give up
  5. After the user disconnects, or another client takes over, the app does not reconnect, and a late callback from an old connection cannot end a newer session
  6. When the GPU falls behind, a frame is shown without upscaling instead of being queued

**Plans**: TBD
- [x] 03-01-PLAN.md
- [x] 03-02-PLAN.md
- [x] 03-03-PLAN.md

### Phase 4: Wi-Fi stream quality

**Goal**: A 1080p frame survives a Wi-Fi link, with fewer per-frame copies and visible loss reporting
**Depends on**: Phase 2 and Phase 3 (needs the server thread structure and the client frame assembler)
**Requirements**: WIFI-01, WIFI-02, WIFI-03, WIFI-04, WIFI-05
**Success Criteria** (what must be TRUE):
  1. Each video frame's packets are spread over part of the frame interval, and a late frame is dropped or sent unpaced so delay never builds up (pace schedule verified by unit test; real values measured by the owner on the Wi-Fi link with `tools/probe.py`)
  2. Setting `pace` in the server config turns pacing off, and the stream behaves as before
  3. The stats overlay and `--log-stats` show the count of frames lost to missing packets, separate from local drops
  4. Packets are sent without first copying header and payload into a new buffer, and the client assembles each frame into one buffer; the Phase 1 golden header and reassembly tests still pass

**Plans**: TBD
- [x] 04-01-PLAN.md
- [x] 04-02-PLAN.md
- [x] 04-03-PLAN.md

## Parallelisation

Phases 2 and 3 touch different languages and files (`server/` vs `client/`) and can run in parallel after Phase 1. Phase 4 waits for both.

## Progress

| Phase | Plans Complete | Status | Completed |
|-------|----------------|--------|-----------|
| 1. Test and CI foundations | 3/3 | Complete    | 2026-11-29 |
| 2. Server reliability | 3/3 | Complete    | 2026-11-29 |
| 3. Client reliability | 3/3 | Complete    | 2026-11-29 |
| 4. Wi-Fi stream quality | 3/3 | In Progress | - |
