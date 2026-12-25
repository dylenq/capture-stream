import Foundation

/// The control connection's life cycle as a pure value: events and the time they happened in,
/// effects out. No sockets, timers or clocks, so every transition is unit-tested directly.
/// `now` must come from a clock that keeps counting while the Mac sleeps (see `StreamClient.clock`).
/// `StreamClient` feeds it events, performs the effects and mirrors `state` to the views.
struct ConnectionMachine {
    enum State: Equatable {
        case idle
        case connecting
        case streaming
        case reconnecting(attempt: Int)
        case failed(String)
    }

    /// Everything that comes from a connection or a timer carries the token of the attempt that
    /// produced it; an event whose token is no longer current is ignored.
    enum Event: Equatable {
        case userConnect
        case userDisconnect
        /// Something local broke (receive ports, audio engine); ends the session.
        case localFailure(String)
        case tcpReady(token: Int)
        case tcpFailed(token: Int, message: String)
        case tcpClosed(token: Int)
        case ok(token: Int)
        case error(token: Int, message: String, fatal: Bool)
        case stopped(token: Int, reason: String)
        /// `now` is when the pong arrived, not when it was processed.
        case pong(token: Int)
        case tick(token: Int, framesShown: Int)
        case retryFired(token: Int)
    }

    enum Effect: Equatable {
        case bindReceivers          // idempotent
        case releaseReceivers
        case openConnection(token: Int)
        case closeConnection(sayBye: Bool)
        case sendHello
        case sendPing
        case startTimer             // 1 s ticks while a connection is up
        case stopTimer
        case scheduleRetry(after: TimeInterval, token: Int)
        case cancelRetry
        case startAudio
        case stopAudio
        case preventDisplaySleep
        case allowDisplaySleep
        case resetPipeline          // on ok: new session, flush the display
        case refreshStats
        case setWarning(String?)
    }

    static let watchdog: TimeInterval = 3
    /// A host that drops our SYNs leaves NWConnection in `.preparing` indefinitely (no `.waiting`, no `.failed`).
    static let connectTimeout: TimeInterval = 10
    static let handshakeTimeout: TimeInterval = 25
    static let giveUpWindow: TimeInterval = 30
    static let stableStreaming: TimeInterval = 10
    static let warningLifetime: TimeInterval = 5
    static let retryDelays: [TimeInterval] = [0.5, 1, 2]
    static let steadyRetryDelay: TimeInterval = 3
    static let lostMessage = "Lost the connection to the server."

    private(set) var state = State.idle
    /// The current connection attempt. Read it right after `handle` to stamp new callbacks.
    private(set) var token = 0

    private var linkUp = false
    private var tcpUp = false
    private var connectDeadline: TimeInterval?
    private var handshakeDeadline: TimeInterval?
    private var lastPong: TimeInterval = 0
    private var streamingSince: TimeInterval?
    /// When the link was lost; the 30 s give-up window runs from here until it is restarted.
    private var windowStart: TimeInterval?
    /// When the previous tick was seen. A gap longer than the give-up window means the Mac slept or the
    /// process was stopped, and the server has long since dropped us (and may have a new owner).
    private var lastTick: TimeInterval?
    private var attempt = 0
    private var warning: (shownAt: TimeInterval, baseline: Int?)?

    mutating func handle(_ event: Event, now: TimeInterval) -> [Effect] {
        var out: [Effect] = []
        if let eventToken = event.token, eventToken != token { return out }

        switch event {
        case .userConnect:
            tearDown(&out, bye: true)
            token += 1
            state = .connecting
            windowStart = nil
            attempt = 0
            warning = nil
            lastTick = nil
            linkUp = true
            connectDeadline = now + Self.connectTimeout
            out += [.setWarning(nil), .bindReceivers, .openConnection(token: token), .startTimer]

        case .userDisconnect:
            terminate(.idle, &out, bye: true)

        case .localFailure(let message):
            terminate(.failed(message), &out, bye: true)

        case .tcpReady:
            guard state == .connecting || isReconnecting, linkUp else { break }
            tcpUp = true
            connectDeadline = nil
            handshakeDeadline = now + Self.handshakeTimeout
            out += [.sendHello, .startAudio, .sendPing]

        case .tcpFailed(_, let message):
            connectionEnded(message, now, &out)

        case .tcpClosed:
            connectionEnded(Self.lostMessage, now, &out)

        case .ok:
            guard state == .connecting || isReconnecting else { break }
            state = .streaming
            handshakeDeadline = nil
            lastPong = now
            streamingSince = now
            warning = nil
            out += [.resetPipeline, .setWarning(nil), .preventDisplaySleep]

        case .error(_, let message, let fatal):
            if fatal || state == .connecting || isReconnecting {
                // Before the first ok, a non-fatal error is the server refusing our hello (bad mode, custom
                // size out of range) and it keeps the connection open: say why now instead of timing out.
                terminate(.failed(message), &out, bye: true)
            } else {
                warning = (now, nil)
                out.append(.setWarning(message))
            }

        case .stopped(_, let reason):
            terminate(.failed("Streaming stopped: \(reason)"), &out, bye: false)

        case .pong:
            // `now` is the arrival time, so a stalled main thread that processes a late pong after a
            // newer tick cannot move the deadline backwards; max keeps the latest arrival.
            if state == .streaming { lastPong = max(lastPong, now) }

        case .tick(_, let framesShown):
            guard linkUp else { break }
            defer { lastTick = now }
            if isReconnecting, suspended(now) {
                terminate(.failed(Self.lostMessage), &out, bye: false)
                break
            }
            if tcpUp { out.append(.sendPing) }
            if let w = warning {
                if let baseline = w.baseline {
                    if framesShown > baseline || now - w.shownAt >= Self.warningLifetime {
                        warning = nil
                        out.append(.setWarning(nil))
                    }
                } else {
                    warning = (w.shownAt, framesShown)
                }
            }
            switch state {
            case .streaming:
                if now - lastPong >= Self.watchdog {
                    connectionEnded(Self.lostMessage, now, &out)
                    break
                }
                if windowStart != nil, let since = streamingSince, now - since >= Self.stableStreaming {
                    windowStart = nil
                    attempt = 0
                }
                out.append(.refreshStats)
            case .connecting, .reconnecting:
                if let deadline = connectDeadline, now >= deadline {
                    connectionEnded("Can't reach the server: the connection timed out.", now, &out)
                } else if let deadline = handshakeDeadline, now >= deadline {
                    connectionEnded("The server did not answer.", now, &out)
                }
            default:
                break
            }

        case .retryFired:
            guard isReconnecting, !linkUp else { break }
            if let start = windowStart, now - start >= Self.giveUpWindow {
                terminate(.failed(Self.lostMessage), &out, bye: false)
                break
            }
            token += 1
            linkUp = true
            connectDeadline = now + Self.connectTimeout
            out += [.openConnection(token: token), .startTimer]
        }
        return out
    }

    private var isReconnecting: Bool {
        if case .reconnecting = state { return true }
        return false
    }

    /// More than the give-up window has passed since the previous tick, which arrive every second.
    private func suspended(_ now: TimeInterval) -> Bool {
        guard let last = lastTick else { return false }
        return now - last > Self.giveUpWindow
    }

    /// The connection is gone or unusable. Only a session that reached streaming comes back.
    private mutating func connectionEnded(_ message: String, _ now: TimeInterval, _ out: inout [Effect]) {
        switch state {
        case .streaming where suspended(now):
            // Reconnecting after a long suspension could take the stream back from a client that connected
            // meanwhile; the user decides instead.
            terminate(.failed(Self.lostMessage), &out, bye: false)
        case .streaming:
            tearDown(&out, bye: false)
            token += 1
            if windowStart == nil { windowStart = now; attempt = 0 }
            scheduleRetry(now, &out)
        case .reconnecting:
            tearDown(&out, bye: false)
            token += 1
            scheduleRetry(now, &out)
        case .connecting:
            terminate(.failed(message), &out, bye: false)
        case .idle, .failed:
            break
        }
    }

    /// The give-up window is checked when an attempt fails or a retry fires, never mid-attempt, so an
    /// attempt whose TCP is up and whose server is running a slow `pre_start` hook is not cut off.
    private mutating func scheduleRetry(_ now: TimeInterval, _ out: inout [Effect]) {
        if let start = windowStart, now - start >= Self.giveUpWindow {
            terminate(.failed(Self.lostMessage), &out, bye: false)
            return
        }
        attempt += 1
        state = .reconnecting(attempt: attempt)
        let delay = attempt <= Self.retryDelays.count ? Self.retryDelays[attempt - 1] : Self.steadyRetryDelay
        out.append(.scheduleRetry(after: delay, token: token))
    }

    /// Closes the connection and its timer and stops audio. Keeps the receivers, the display
    /// and sleep prevention, which a reconnect needs to leave alone.
    private mutating func tearDown(_ out: inout [Effect], bye: Bool) {
        if linkUp { out.append(.closeConnection(sayBye: bye)) }
        out += [.stopTimer, .cancelRetry, .stopAudio]
        linkUp = false
        tcpUp = false
        connectDeadline = nil
        handshakeDeadline = nil
        streamingSince = nil
    }

    /// Ends the session for good: nothing is kept and nothing comes back by itself.
    private mutating func terminate(_ end: State, _ out: inout [Effect], bye: Bool) {
        tearDown(&out, bye: bye)
        token += 1
        out += [.allowDisplaySleep, .releaseReceivers, .setWarning(nil)]
        state = end
        windowStart = nil
        lastTick = nil
        attempt = 0
        warning = nil
    }
}

private extension ConnectionMachine.Event {
    var token: Int? {
        switch self {
        case .userConnect, .userDisconnect, .localFailure: return nil
        case .tcpReady(let t), .tcpFailed(let t, _), .tcpClosed(let t), .ok(let t), .error(let t, _, _),
             .stopped(let t, _), .pong(let t), .tick(let t, _), .retryFired(let t): return t
        }
    }
}
