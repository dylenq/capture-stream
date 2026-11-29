import Foundation
import Network

/// Owns one streaming session: the TCP control connection to capture-streamd, the two UDP
/// receivers, and the video/audio pipelines.
@MainActor
final class StreamClient: ObservableObject {
    enum State: Equatable {
        case idle
        case connecting
        case streaming
        /// The link was lost after a stream had been running; the client is trying again by itself.
        case reconnecting(Int)
        case failed(String)

        /// The stream view stays up (last frame, banner) while reconnecting.
        var showsStream: Bool {
            switch self {
            case .streaming, .reconnecting: return true
            default: return false
            }
        }

        fileprivate var logDescription: String {
            switch self {
            case .idle: return "idle"
            case .connecting: return "connecting"
            case .streaming: return "streaming"
            case .reconnecting(let attempt): return "reconnecting(\(attempt))"
            case .failed(let message): return "failed(\(message))"
            }
        }
    }

    @Published private(set) var state: State = .idle
    @Published private(set) var warning: String?
    @Published private(set) var snapshot = StreamStats.Snapshot()
    @Published private(set) var modes = ["720p60", "1080p30", "1080p60"]
    @Published var showStats = false
    var logStats = false

    let stats = StreamStats()
    lazy var video = VideoPipeline(stats: stats)
    private lazy var audio = AudioPlayer(stats: stats)

    private var control: NWConnection?
    private var videoReceiver: UDPReceiver?
    private var audioReceiver: UDPReceiver?
    private var machine = ConnectionMachine()
    private var host = ""
    private var mode = ""
    /// Connection callbacks and the 1 s timer run here, not on the main queue, so their arrival
    /// times are stamped even while the main thread is busy (menu tracking, window resize).
    private let controlQueue = DispatchQueue(label: "control", qos: .userInitiated)
    private var timer: DispatchSourceTimer?
    private var retry: DispatchWorkItem?
    private var sessionInfo = (width: 1280, height: 720)
    private var lineBuffer = Data()
    private var bestRTT = Double.infinity
    private var displaySleepActivity: NSObjectProtocol?

    func connect(host: String, mode: String) {
        let host = host.trimmingCharacters(in: .whitespaces)
        guard !host.isEmpty else { feed(.userDisconnect); return }
        self.host = host
        self.mode = mode
        stats.reset()
        feed(.userConnect)
    }

    func disconnect() {
        feed(.userDisconnect)
    }

    /// Seconds on a clock that keeps counting while the Mac sleeps (clock_gettime(3): CLOCK_MONOTONIC continues
    /// to increment while the system is asleep; CLOCK_UPTIME_RAW and `systemUptime` do not), so the machine
    /// can see a long suspension as a long gap between ticks.
    private nonisolated static func clock() -> TimeInterval {
        TimeInterval(clock_gettime_nsec_np(CLOCK_MONOTONIC)) / 1_000_000_000
    }

    /// The only way anything reaches the machine: it decides, this performs its effects.
    private func feed(_ event: ConnectionMachine.Event, at now: TimeInterval = StreamClient.clock()) {
        let effects = machine.handle(event, now: now)
        var failure: String?
        for effect in effects {
            if let message = perform(effect) { failure = message; break }
        }
        setState(Self.publicState(machine.state))
        if let failure { feed(.localFailure(failure)) }
    }

    private static func publicState(_ s: ConnectionMachine.State) -> State {
        switch s {
        case .idle: return .idle
        case .connecting: return .connecting
        case .streaming: return .streaming
        case .reconnecting(let attempt): return .reconnecting(attempt)
        case .failed(let message): return .failed(message)
        }
    }

    private func setState(_ new: State) {
        guard new != state else { return }
        state = new
        if logStats {
            print("state: \(new.logDescription)")
            fflush(stdout)
        }
    }

    /// Returns a message when the effect failed locally (receive ports, audio), which ends the session.
    private func perform(_ effect: ConnectionMachine.Effect) -> String? {
        switch effect {
        case .bindReceivers:
            return bindReceivers()
        case .releaseReceivers:
            videoReceiver?.stop()
            audioReceiver?.stop()
            videoReceiver = nil
            audioReceiver = nil
        case .openConnection(let token):
            openConnection(token)
        case .closeConnection(let sayBye):
            if sayBye { send(["type": "bye"]) }
            control?.cancel()
            control = nil
            lineBuffer.removeAll()
        case .sendHello:
            sendHello()
        case .sendPing:
            send(["type": "ping", "t": Date().timeIntervalSince1970])
        case .startTimer:
            startTimer(machine.token)
        case .stopTimer:
            timer?.cancel()
            timer = nil
        case .scheduleRetry(let delay, let token):
            retry?.cancel()
            let item = DispatchWorkItem { [weak self] in
                MainActor.assumeIsolated { self?.feed(.retryFired(token: token)) }
            }
            retry = item
            DispatchQueue.main.asyncAfter(deadline: .now() + delay, execute: item)
        case .cancelRetry:
            retry?.cancel()
            retry = nil
        case .startAudio:
            do { try audio.start() } catch { return "Couldn't start audio: \(error.localizedDescription)" }
        case .stopAudio:
            audio.stop()
        case .preventDisplaySleep:
            preventDisplaySleep()
        case .allowDisplaySleep:
            allowDisplaySleep()
        case .resetPipeline:
            video.reset(width: sessionInfo.width, height: sessionInfo.height)
        case .refreshStats:
            refreshStats()
        case .setWarning(let message):
            warning = message
        }
        return nil
    }

    /// Idempotent: the receivers stay bound across a reconnect.
    private func bindReceivers() -> String? {
        guard videoReceiver == nil else { return nil }
        do {
            let video = self.video, audio = self.audio
            videoReceiver = try UDPReceiver(port: Wire.videoPort, receiveBufferBytes: 1 << 20, label: "video", queue: video.queue) {
                if let p = Wire.parseVideo($0) { video.handle(p) }
            }
            audioReceiver = try UDPReceiver(port: Wire.audioPort, receiveBufferBytes: 1 << 16, label: "audio") {
                if let p = Wire.parseAudio($0) { audio.handle(p) }
            }
        } catch {
            videoReceiver?.stop()
            videoReceiver = nil
            return "Couldn't open the receive ports \(Wire.videoPort)/\(Wire.audioPort): \(error.localizedDescription)"
        }
        return nil
    }

    private func openConnection(_ token: Int) {
        bestRTT = .infinity
        lineBuffer.removeAll()
        let (hostPart, port) = Self.split(host)
        let connection = NWConnection(host: NWEndpoint.Host(hostPart), port: port, using: .tcp)
        control = connection
        connection.stateUpdateHandler = { [weak self] newState in
            let at = Self.clock()
            DispatchQueue.main.async {
                MainActor.assumeIsolated { self?.controlStateChanged(newState, token, at) }
            }
        }
        connection.start(queue: controlQueue)
    }

    private func controlStateChanged(_ newState: NWConnection.State, _ token: Int, _ at: TimeInterval) {
        switch newState {
        case .ready:
            feed(.tcpReady(token: token), at: at)
        case .failed(let error):
            feed(.tcpFailed(token: token, message: "Connection failed: \(error.localizedDescription)"), at: at)
        case .waiting(let error):
            feed(.tcpFailed(token: token, message: "Can't reach the server: \(error.localizedDescription)"), at: at)
        default:
            break
        }
    }

    private func sendHello() {
        var hello: [String: Any] = ["type": "hello", "mode": mode,
                                    "video_port": Int(Wire.videoPort), "audio_port": Int(Wire.audioPort)]
        if mode == "custom" {
            let custom = VideoSettings.customMode()
            hello["width"] = custom.width
            hello["height"] = custom.height
            hello["fps"] = custom.fps
        }
        send(hello)
        if let control { receive(machine.token, control) }
    }

    private func startTimer(_ token: Int) {
        timer?.cancel()
        let source = DispatchSource.makeTimerSource(queue: controlQueue)
        source.schedule(deadline: .now() + 1, repeating: 1, leeway: .milliseconds(20))
        source.setEventHandler { [weak self] in
            let at = Self.clock()
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self else { return }
                    self.feed(.tick(token: token, framesShown: self.stats.framesShownTotal), at: at)
                }
            }
        }
        source.resume()
        timer = source
    }

    /// Keep the Mac display awake while a stream is playing; without input the normal
    /// idle display-sleep timer fires mid-game. Released when the session ends for good.
    private func preventDisplaySleep() {
        guard displaySleepActivity == nil else { return }
        displaySleepActivity = ProcessInfo.processInfo.beginActivity(
            options: .idleDisplaySleepDisabled,
            reason: "Capture Stream is showing a live stream")
    }

    private func allowDisplaySleep() {
        if let token = displaySleepActivity {
            ProcessInfo.processInfo.endActivity(token)
            displaySleepActivity = nil
        }
    }

    private func refreshStats() {
        snapshot = stats.snapshot()
        // Audio is heard after it also waits in the jitter buffer and the output device.
        snapshot.audioDelayMs = snapshot.audioDelayMs.map { $0 + audio.queuedMs + audio.outputLatencyMs }
        if logStats {
            let s = snapshot
            print(String(format: "fps %.1f  mbps %.1f  dropped %d (%d total)  video %@  audio %@  gaps %d  skips %d",
                         s.fps, s.mbps, s.droppedLastSecond, s.droppedTotal,
                         s.videoDelayMs.map { String(format: "%.0fms", $0) } ?? "-",
                         s.audioDelayMs.map { String(format: "%.0fms", $0) } ?? "-",
                         s.audioGaps, s.audioSkips)
                  + (video.upscaleStatus.map { "  metalfx \($0)" } ?? ""))
            fflush(stdout)
        }
    }

    /// The completion runs on `controlQueue`, so the arrival times are taken before the hop to main.
    private func receive(_ token: Int, _ connection: NWConnection) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 65536) { [weak self] data, _, isComplete, error in
            let at = Self.clock()
            let wall = Date().timeIntervalSince1970
            DispatchQueue.main.async {
                MainActor.assumeIsolated {
                    guard let self, self.machine.token == token, self.control === connection else { return }
                    if let data {
                        self.lineBuffer.append(data)
                        self.processLines(token, at, wall)
                    }
                    guard self.machine.token == token, self.control === connection else { return }
                    if isComplete || error != nil {
                        self.feed(.tcpClosed(token: token), at: at)
                        return
                    }
                    self.receive(token, connection)
                }
            }
        }
    }

    private func processLines(_ token: Int, _ at: TimeInterval, _ wall: TimeInterval) {
        while machine.token == token, let newline = lineBuffer.firstIndex(of: 0x0A) {
            let line = lineBuffer[..<newline]
            lineBuffer.removeSubrange(...newline)
            guard let msg = try? JSONSerialization.jsonObject(with: line) as? [String: Any],
                  let type = msg["type"] as? String else { continue }
            handle(type, msg, token, at, wall)
        }
    }

    private func handle(_ type: String, _ msg: [String: Any], _ token: Int, _ at: TimeInterval, _ wall: TimeInterval) {
        switch type {
        case "ok":
            if let m = msg["modes"] as? [String] { modes = m }
            sessionInfo = (msg["width"] as? Int ?? 1280, msg["height"] as? Int ?? 720)
            feed(.ok(token: token), at: at)
        case "pong":
            feed(.pong(token: token), at: at)
            // Keep the offset from the fastest round trip: it has the least queueing error.
            guard let sent = msg["t"] as? Double, let server = msg["server_t"] as? Double else { return }
            let rtt = wall - sent
            if rtt <= bestRTT {
                bestRTT = rtt
                stats.setClockOffset(micros: (server - (sent + wall) / 2) * 1_000_000)
            }
        case "error":
            feed(.error(token: token, message: msg["message"] as? String ?? "server error",
                        fatal: (msg["fatal"] as? Bool) ?? false), at: at)
        case "stopped":
            feed(.stopped(token: token, reason: msg["reason"] as? String ?? "server stopped"), at: at)
        default:
            break
        }
    }

    private func send(_ obj: [String: Any]) {
        guard let control, var data = try? JSONSerialization.data(withJSONObject: obj) else { return }
        data.append(0x0A)
        control.send(content: data, completion: .contentProcessed { _ in })
    }

    /// Accepts "host" or "host:port".
    static func split(_ host: String) -> (String, NWEndpoint.Port) {
        if let colon = host.lastIndex(of: ":"), let port = UInt16(host[host.index(after: colon)...]),
           !host.contains("]") || host.hasSuffix("]:\(port)") {
            return (String(host[..<colon]), NWEndpoint.Port(rawValue: port)!)
        }
        return (host, NWEndpoint.Port(rawValue: Wire.defaultControlPort)!)
    }
}
