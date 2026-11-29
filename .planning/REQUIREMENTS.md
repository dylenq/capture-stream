# Requirements: capture-stream

**Defined:** 2026-11-29
**Core Value:** The picture stays live and low-delay: a frame is shown as soon as it arrives, and nothing is ever queued in a way that lets delay build up.

## v1 Requirements

Requirements for this milestone. Each maps to one roadmap phase.

### Server sessions

- [x] **SRV-01**: Two clients sending `hello` at the same moment leave exactly one ffmpeg process and one streamer running
- [x] **SRV-02**: When ffmpeg cannot be started, the client receives an `error` message with the reason, `post_stop` runs, and no file descriptor or socket is leaked
- [x] **SRV-03**: A `hello` that is not a JSON object, or that has a missing, non-numeric or out-of-range port, gets an `error` reply and never raises in the handler or a sender thread
- [x] **SRV-04**: When ffmpeg exits mid-session the server restarts it up to 3 times and the client's picture resumes without reconnecting (frame and audio counters carry on across the restart; hooks do not rerun)
- [x] **SRV-05**: When ffmpeg cannot be restarted, the client's error message includes ffmpeg's last stderr line
- [x] **SRV-06**: A stream with no JPEG frame boundary cannot grow the splitter buffer past 16 MB
- [x] **SRV-07**: A hook that times out is killed with its child processes and reaped
- [x] **SRV-08**: A config that defines extra modes keeps the built-in modes, and a `default_mode` that is not defined stops the server at startup with a clear message

### Client reliability

- [x] **CLI-01**: Frame reassembly and decoder state are only ever touched on the video queue; connecting and disconnecting repeatedly produces no ThreadSanitizer report
- [x] **CLI-02**: Memory held for incomplete frames stays bounded however many packets are lost
- [x] **CLI-03**: Video resumes on its own when the server's frame counter restarts or wraps
- [x] **CLI-04**: User sees the session marked as lost within about 3 seconds of the server going silent, and the check keeps working while a menu is open or the window is being resized
- [x] **CLI-09**: A slow `pre_start` hook on the server (up to 15 seconds) does not make the client give up on connecting
- [x] **CLI-05**: User sees the stream resume on its own when the server comes back within 30 seconds, with the last frame and a "Reconnecting…" banner shown meanwhile
- [x] **CLI-06**: The app does not reconnect after the user disconnects or after another client takes over
- [x] **CLI-07**: A late callback from an old connection cannot end a newer session
- [x] **CLI-08**: When the GPU falls behind, upscaling is skipped for that frame instead of queueing it

### Stream quality

- [ ] **WIFI-01**: Server spreads each video frame's packets over part of the frame interval instead of sending them back to back, and never lets a late frame delay the next one (a late frame is dropped or sent unpaced, not queued)
- [ ] **WIFI-02**: Operator can turn pacing off with a `pace` key in the server config
- [ ] **WIFI-03**: Server sends each packet without first copying header and payload into a new buffer
- [ ] **WIFI-04**: Client assembles each frame into one buffer instead of one allocation per packet plus a join
- [ ] **WIFI-05**: User sees the count of frames lost to missing packets in the stats overlay and in `--log-stats`

### Tests and CI

- [x] **TEST-01**: `python3 -m unittest discover server/tests` covers the JPEG splitter, `custom_mode`, port validation and config loading
- [x] **TEST-02**: Python tests drive the control protocol over a loopback socket with a fake streamer: unknown mode, bad input, ping timeout, takeover, simultaneous `hello`, failed start
- [x] **TEST-03**: `swift test` covers packet parsing, frame reassembly, stats arithmetic and host/port parsing
- [x] **TEST-04**: A test fails when the server's packet header layout and the client's parser disagree
- [x] **TEST-05**: Every push and pull request runs the Python tests, a demo-source streaming smoke test, and the Swift build and tests in GitHub Actions

## v2 Requirements

Deferred. Tracked but not in this roadmap.

### Security

- **SEC-01**: Server accepts a session only from a client that presents a shared token
- **SEC-02**: Client ignores UDP packets that do not come from the server it connected to
- **SEC-03**: The systemd unit runs with sandboxing options

### Stream quality

- **WIFI-06**: A frame survives the loss of a small number of packets (FEC or retransmit; needs wire format v2)
- **WIFI-08**: The demo source can drop a set share of packets so loss handling can be tested without a Wi-Fi link
- **WIFI-07**: The audio render thread never waits on a lock held by the network thread

### Distribution

- **DIST-01**: The Mac app is signed with a Developer ID and notarised

## Out of Scope

| Feature | Reason |
|---------|--------|
| Playback buffer or frame queue on the client | Adds delay; contradicts the core value |
| Re-encoding on the server (H.264/HEVC) | The design forwards the card's MJPEG unchanged to keep delay and CPU low |
| Multiple simultaneous viewers | One capture card, one session; not requested |
| Windows, iOS or Intel Mac clients | Not requested |
| Non-Linux servers | Depends on v4l2 and PulseAudio |
| UI redesign | Not requested |

## Traceability

Which phases cover which requirements. Filled in during roadmap creation (2026-11-29).

| Requirement | Phase | Status |
|-------------|-------|--------|
| SRV-01 | Phase 2 | Complete |
| SRV-02 | Phase 2 | Complete |
| SRV-03 | Phase 2 | Complete |
| SRV-04 | Phase 2 | Complete |
| SRV-05 | Phase 2 | Complete |
| SRV-06 | Phase 2 | Complete |
| SRV-07 | Phase 2 | Complete |
| SRV-08 | Phase 2 | Complete |
| CLI-01 | Phase 3 | Complete |
| CLI-02 | Phase 3 | Complete |
| CLI-03 | Phase 3 | Complete |
| CLI-04 | Phase 3 | Complete |
| CLI-09 | Phase 3 | Complete |
| CLI-05 | Phase 3 | Complete |
| CLI-06 | Phase 3 | Complete |
| CLI-07 | Phase 3 | Complete |
| CLI-08 | Phase 3 | Complete |
| WIFI-01 | Phase 4 | Pending |
| WIFI-02 | Phase 4 | Pending |
| WIFI-03 | Phase 4 | Pending |
| WIFI-04 | Phase 4 | Pending |
| WIFI-05 | Phase 4 | Pending |
| TEST-01 | Phase 1 | Complete |
| TEST-02 | Phase 2 | Complete |
| TEST-03 | Phase 1 | Complete |
| TEST-04 | Phase 1 | Complete |
| TEST-05 | Phase 1 | Complete |

**Coverage:**
- v1 requirements: 27 total
- Mapped to phases: 27
- Unmapped: 0

---
*Requirements defined: 2026-11-29*
*Last updated: 2026-11-29 after initial definition*
