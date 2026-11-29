import XCTest
@testable import CaptureStream

/// Every test passes times as plain numbers: no clock, no socket, no real timer.
final class ConnectionMachineTests: XCTestCase {
    typealias M = ConnectionMachine

    // MARK: - Helpers

    /// Connects and reaches streaming, with the ok arriving at `t`.
    private func streaming(at t: TimeInterval = 100) -> M {
        var m = M()
        _ = m.handle(.userConnect, now: t - 2)
        _ = m.handle(.tcpReady(token: m.token), now: t - 1)
        _ = m.handle(.ok(token: m.token), now: t)
        XCTAssertEqual(m.state, .streaming)
        return m
    }

    /// Loses the connection at `t`; the machine is then reconnecting with a retry scheduled.
    @discardableResult
    private func lose(_ m: inout M, at t: TimeInterval) -> [M.Effect] {
        let fx = m.handle(.tcpClosed(token: m.token), now: t)
        if case .reconnecting = m.state {} else { XCTFail("expected reconnecting, got \(m.state)") }
        return fx
    }

    private func tick(_ m: inout M, _ t: TimeInterval, frames: Int = 0) -> [M.Effect] {
        m.handle(.tick(token: m.token, framesShown: frames), now: t)
    }

    private func hasRetry(_ fx: [M.Effect]) -> Bool {
        fx.contains { if case .scheduleRetry = $0 { return true } else { return false } }
    }

    // MARK: - Happy path and watchdog

    func testTracerReconnectPath() {
        var m = M()
        var fx = m.handle(.userConnect, now: 0)
        XCTAssertEqual(m.state, .connecting)
        // The idempotent teardown of a previous session comes first; the connect effects follow.
        XCTAssertEqual(fx.prefix(3), [.stopTimer, .cancelRetry, .stopAudio])
        XCTAssertEqual(Array(fx.suffix(4)),
                       [.setWarning(nil), .bindReceivers, .openConnection(token: m.token), .startTimer])

        fx = m.handle(.tcpReady(token: m.token), now: 0.1)
        XCTAssertEqual(fx, [.sendHello, .startAudio, .sendPing])

        fx = m.handle(.ok(token: m.token), now: 0.2)
        XCTAssertEqual(m.state, .streaming)
        XCTAssertEqual(fx, [.resetPipeline, .setWarning(nil), .preventDisplaySleep])

        // No pong: 2.9 s after the ok nothing happens, 3.0 s after it the link is lost.
        _ = tick(&m, 3.1)
        XCTAssertEqual(m.state, .streaming)
        fx = tick(&m, 3.2)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))
        XCTAssertTrue(fx.contains(.closeConnection(sayBye: false)))
        XCTAssertTrue(fx.contains(.stopTimer))
        XCTAssertTrue(fx.contains(.stopAudio))
        XCTAssertTrue(fx.contains(.scheduleRetry(after: 0.5, token: m.token)))
        XCTAssertFalse(fx.contains(.releaseReceivers))
        XCTAssertFalse(fx.contains(.allowDisplaySleep))
        XCTAssertFalse(fx.contains(.resetPipeline))

        fx = m.handle(.retryFired(token: m.token), now: 3.7)
        XCTAssertEqual(fx, [.openConnection(token: m.token), .startTimer])
        _ = m.handle(.tcpReady(token: m.token), now: 3.8)
        fx = m.handle(.ok(token: m.token), now: 3.9)
        XCTAssertEqual(m.state, .streaming)
        XCTAssertTrue(fx.contains(.resetPipeline))
    }

    func testHappyPathEffects() {
        var m = M()
        var fx = m.handle(.userConnect, now: 0)
        XCTAssertEqual(Array(fx.suffix(4)),
                       [.setWarning(nil), .bindReceivers, .openConnection(token: m.token), .startTimer])
        fx = m.handle(.tcpReady(token: m.token), now: 0.1)
        XCTAssertEqual(fx, [.sendHello, .startAudio, .sendPing])
        fx = m.handle(.ok(token: m.token), now: 0.2)
        XCTAssertEqual(fx, [.resetPipeline, .setWarning(nil), .preventDisplaySleep])
        fx = tick(&m, 1.2)
        XCTAssertEqual(fx, [.sendPing, .refreshStats])
    }

    func testWatchdogFiresAtThreeSecondsNotBefore() {
        var m = streaming(at: 100)
        _ = m.handle(.pong(token: m.token), now: 101)
        let early = tick(&m, 103.99)
        XCTAssertEqual(m.state, .streaming)
        XCTAssertFalse(early.contains(.stopAudio))
        XCTAssertFalse(hasRetry(early))

        let fx = tick(&m, 104)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))
        XCTAssertTrue(fx.contains(.closeConnection(sayBye: false)))
        XCTAssertTrue(fx.contains(.scheduleRetry(after: 0.5, token: m.token)))
        XCTAssertFalse(fx.contains(.allowDisplaySleep))
        XCTAssertFalse(fx.contains(.releaseReceivers))
        XCTAssertFalse(fx.contains(.resetPipeline))
    }

    func testFirstPongDeadlineStartsAtOk() {
        var m = streaming(at: 100)
        _ = tick(&m, 102.9)
        XCTAssertEqual(m.state, .streaming)
        _ = tick(&m, 103)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))

        // A pong at 102.5 moves the deadline to 105.5.
        var n = streaming(at: 100)
        _ = n.handle(.pong(token: n.token), now: 102.5)
        _ = tick(&n, 103)
        _ = tick(&n, 105.4)
        XCTAssertEqual(n.state, .streaming)
        _ = tick(&n, 105.5)
        XCTAssertEqual(n.state, .reconnecting(attempt: 1))
    }

    func testPongTimeIsArrivalTimeNotProcessingTime() {
        // The main thread stalled; the pong arrived at 104.5 and is processed before the 105 tick.
        var m = streaming(at: 100)
        _ = m.handle(.pong(token: m.token), now: 104.5)
        _ = tick(&m, 105)
        XCTAssertEqual(m.state, .streaming)

        // A pong that arrived earlier but is processed later never moves the deadline backwards.
        var n = streaming(at: 100)
        _ = n.handle(.pong(token: n.token), now: 102)
        _ = n.handle(.pong(token: n.token), now: 101)
        _ = tick(&n, 104.5)
        XCTAssertEqual(n.state, .streaming)
        _ = tick(&n, 105)
        XCTAssertEqual(n.state, .reconnecting(attempt: 1))
    }

    // MARK: - Connect and handshake deadlines

    func testHandshakeTimeoutAt25Seconds() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        _ = m.handle(.tcpReady(token: m.token), now: 1)
        _ = tick(&m, 15)
        XCTAssertEqual(m.state, .connecting)      // a 15 s pre_start hook is not given up on
        _ = tick(&m, 25.9)
        XCTAssertEqual(m.state, .connecting)
        let fx = tick(&m, 26)
        XCTAssertEqual(m.state, .failed("The server did not answer."))
        XCTAssertFalse(hasRetry(fx))
    }

    func testConnectTimeoutWhenSynsAreDropped() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        XCTAssertFalse(tick(&m, 5).contains(.sendPing))   // TCP is not up yet
        _ = tick(&m, 9.9)
        XCTAssertEqual(m.state, .connecting)
        let fx = tick(&m, 10)
        XCTAssertEqual(m.state, .failed("Can't reach the server: the connection timed out."))
        XCTAssertFalse(hasRetry(fx))
    }

    func testTcpReadyClearsConnectDeadline() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        _ = m.handle(.tcpReady(token: m.token), now: 9)
        _ = tick(&m, 10)
        XCTAssertEqual(m.state, .connecting)
    }

    func testConnectTimeoutDuringReconnectSchedulesNextRetry() {
        var m = streaming()
        lose(&m, at: 200)
        _ = m.handle(.retryFired(token: m.token), now: 200.5)
        _ = tick(&m, 210.4)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))
        let fx = tick(&m, 210.5)
        XCTAssertEqual(m.state, .reconnecting(attempt: 2))
        XCTAssertTrue(fx.contains(.scheduleRetry(after: 1, token: m.token)))
    }

    // MARK: - Retry schedule

    func testRetryScheduleAndGiveUp() {
        var m = streaming()
        var t = 200.0
        var fx = lose(&m, at: t)
        var delays: [TimeInterval] = []
        while case .reconnecting = m.state {
            guard case .scheduleRetry(let after, let tok)? = fx.last(where: {
                if case .scheduleRetry = $0 { return true } else { return false } }) else { XCTFail(); return }
            delays.append(after)
            t += after
            fx = m.handle(.retryFired(token: tok), now: t)
            if case .failed = m.state { break }
            XCTAssertEqual(fx, [.openConnection(token: m.token), .startTimer])
            fx = m.handle(.tcpFailed(token: m.token, message: "refused"), now: t)
        }
        XCTAssertEqual(Array(delays.prefix(5)), [0.5, 1, 2, 3, 3])
        XCTAssertEqual(m.state, .failed(M.lostMessage))
        XCTAssertGreaterThanOrEqual(t - 200, 30)
        XCTAssertLessThan(t - 200, 34)
        XCTAssertTrue(fx.contains(.releaseReceivers))
        XCTAssertTrue(fx.contains(.allowDisplaySleep))
    }

    func testFailureWhileReconnectingSchedulesNextRetry() {
        var m = streaming()
        lose(&m, at: 200)
        _ = m.handle(.retryFired(token: m.token), now: 200.5)
        let fx = m.handle(.tcpFailed(token: m.token, message: "refused"), now: 200.6)
        XCTAssertEqual(m.state, .reconnecting(attempt: 2))
        XCTAssertTrue(fx.contains(.scheduleRetry(after: 1, token: m.token)))
    }

    func testWindowRestartsOnlyAfterTenSecondsOfStreaming() {
        var m = streaming()
        var t = 200.0
        lose(&m, at: t)
        func reconnect(after delay: TimeInterval) {
            t += delay
            _ = m.handle(.retryFired(token: m.token), now: t)
            _ = m.handle(.tcpReady(token: m.token), now: t)
            _ = m.handle(.ok(token: m.token), now: t)
            XCTAssertEqual(m.state, .streaming)
        }
        reconnect(after: 0.5)
        t += 5                                               // streamed 5 s: not stable yet
        _ = m.handle(.pong(token: m.token), now: t)
        _ = tick(&m, t)
        lose(&m, at: t)
        XCTAssertEqual(m.state, .reconnecting(attempt: 2))   // the schedule and window continue
        reconnect(after: 1)
        for _ in 0..<10 {                                    // stream 10 s with pongs
            t += 1
            _ = m.handle(.pong(token: m.token), now: t)
            _ = tick(&m, t)
        }
        lose(&m, at: t)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))   // fresh window, first delay again
    }

    // MARK: - Cases that must never reconnect

    func testNoReconnectAfterUserDisconnect() {
        var m = streaming()
        let fx = m.handle(.userDisconnect, now: 110)
        XCTAssertEqual(m.state, .idle)
        XCTAssertFalse(hasRetry(fx))
        XCTAssertTrue(fx.contains(.closeConnection(sayBye: true)))
    }

    func testNoReconnectAfterStopped() {
        var m = streaming()
        let fx = m.handle(.stopped(token: m.token, reason: "another client connected"), now: 110)
        XCTAssertEqual(m.state, .failed("Streaming stopped: another client connected"))
        XCTAssertFalse(hasRetry(fx))
        XCTAssertTrue(fx.contains(.closeConnection(sayBye: false)))
    }

    func testNoReconnectAfterFatalError() {
        var m = streaming()
        let fx = m.handle(.error(token: m.token, message: "ffmpeg exited", fatal: true), now: 110)
        XCTAssertEqual(m.state, .failed("ffmpeg exited"))
        XCTAssertFalse(hasRetry(fx))
        XCTAssertTrue(fx.contains(.closeConnection(sayBye: true)))
    }

    func testNoReconnectAfterTcpFailureBeforeFirstOk() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        let fx = m.handle(.tcpFailed(token: m.token, message: "Can't reach the server"), now: 1)
        XCTAssertEqual(m.state, .failed("Can't reach the server"))
        XCTAssertFalse(hasRetry(fx))
    }

    func testNoReconnectAfterCloseBeforeFirstOk() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        _ = m.handle(.tcpReady(token: m.token), now: 1)
        let fx = m.handle(.tcpClosed(token: m.token), now: 2)
        XCTAssertEqual(m.state, .failed(M.lostMessage))
        XCTAssertFalse(hasRetry(fx))
    }

    func testNoReconnectAfterLocalFailure() {
        var m = streaming()
        let fx = m.handle(.localFailure("Couldn't open the receive ports"), now: 110)
        XCTAssertEqual(m.state, .failed("Couldn't open the receive ports"))
        XCTAssertFalse(hasRetry(fx))
        XCTAssertTrue(fx.contains(.releaseReceivers))
        XCTAssertTrue(fx.contains(.allowDisplaySleep))
    }

    func testUserDisconnectWhileConnectingReturnsToIdleAndReleasesEverything() {
        let release: [M.Effect] = [.allowDisplaySleep, .releaseReceivers, .stopTimer, .cancelRetry,
                                   .stopAudio, .setWarning(nil), .closeConnection(sayBye: true)]
        // Before the TCP connection is up, and while waiting for the ok after the hello.
        for tcpUp in [false, true] {
            var m = M()
            _ = m.handle(.userConnect, now: 0)
            if tcpUp { _ = m.handle(.tcpReady(token: m.token), now: 1) }
            let pending = m.token
            let fx = m.handle(.userDisconnect, now: 2)
            XCTAssertEqual(m.state, .idle)
            for effect in release { XCTAssertTrue(fx.contains(effect), "tcpUp \(tcpUp): missing \(effect)") }
            XCTAssertFalse(hasRetry(fx))
            // Nothing from the cancelled attempt can revive it, and its deadlines are gone.
            XCTAssertEqual(m.handle(.ok(token: pending), now: 3), [])
            XCTAssertEqual(m.handle(.tcpClosed(token: pending), now: 3), [])
            XCTAssertEqual(m.state, .idle)
        }
    }

    // MARK: - Suspension (WR-02)

    /// Streaming with a pong and a tick every second up to `until`.
    private func streamingWithTicks(until: TimeInterval) -> M {
        var m = streaming(at: 100)
        var t = 101.0
        while t <= until {
            _ = m.handle(.pong(token: m.token), now: t)
            _ = tick(&m, t)
            t += 1
        }
        return m
    }

    func testLongGapBetweenTicksEndsTheSessionInsteadOfReconnecting() {
        var m = streamingWithTicks(until: 105)
        let fx = tick(&m, 140)                          // the Mac slept for 35 s; no pong since 105
        XCTAssertEqual(m.state, .failed(M.lostMessage))
        XCTAssertFalse(hasRetry(fx))
        XCTAssertTrue(fx.contains(.releaseReceivers))
        XCTAssertTrue(fx.contains(.allowDisplaySleep))
        XCTAssertTrue(fx.contains(.closeConnection(sayBye: false)))
    }

    func testGapJustOverTheWindowEndsAndJustUnderReconnects() {
        var over = streamingWithTicks(until: 105)
        _ = tick(&over, 135.1)
        XCTAssertEqual(over.state, .failed(M.lostMessage))
        var under = streamingWithTicks(until: 105)
        _ = tick(&under, 134.9)
        XCTAssertEqual(under.state, .reconnecting(attempt: 1))
    }

    func testLongGapWithAFreshPongKeepsStreaming() {
        var m = streamingWithTicks(until: 105)
        _ = m.handle(.pong(token: m.token), now: 139.9)  // the link survived the stall
        _ = tick(&m, 140)
        XCTAssertEqual(m.state, .streaming)
    }

    func testShortStallStillReconnects() {
        var m = streamingWithTicks(until: 105)
        _ = tick(&m, 109)                                // 4 s with no pong and no tick
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))
    }

    func testConnectionClosedAfterALongSuspensionEndsTheSession() {
        var m = streamingWithTicks(until: 105)
        let fx = m.handle(.tcpClosed(token: m.token), now: 200)
        XCTAssertEqual(m.state, .failed(M.lostMessage))
        XCTAssertFalse(hasRetry(fx))
    }

    func testReconnectInProgressGivesUpAtOnceAfterALongGap() {
        var m = streamingWithTicks(until: 105)
        _ = m.handle(.tcpClosed(token: m.token), now: 105.5)
        _ = m.handle(.retryFired(token: m.token), now: 106)
        _ = tick(&m, 107)
        XCTAssertEqual(m.state, .reconnecting(attempt: 1))
        let fx = tick(&m, 140)
        XCTAssertEqual(m.state, .failed(M.lostMessage))
        XCTAssertFalse(hasRetry(fx))
        XCTAssertTrue(fx.contains(.releaseReceivers))
    }

    func testNewConnectAfterAnIdleHourIsNotTreatedAsASuspension() {
        var m = streamingWithTicks(until: 105)
        _ = m.handle(.userDisconnect, now: 106)
        _ = m.handle(.userConnect, now: 4000)
        _ = m.handle(.tcpReady(token: m.token), now: 4000.1)
        _ = m.handle(.ok(token: m.token), now: 4000.2)
        _ = m.handle(.pong(token: m.token), now: 4001)
        _ = tick(&m, 4001)
        XCTAssertEqual(m.state, .streaming)
    }

    // MARK: - Stale tokens and user actions during reconnect

    func testStaleTokenIgnoredForEveryEventKind() {
        var m = streaming()
        let old = m.token
        lose(&m, at: 150)                                    // the token moves on
        let state = m.state
        let events: [M.Event] = [
            .tcpReady(token: old),
            .tcpFailed(token: old, message: "late"),
            .tcpClosed(token: old),
            .ok(token: old),
            .error(token: old, message: "late", fatal: true),
            .stopped(token: old, reason: "late"),
            .pong(token: old),
            .tick(token: old, framesShown: 0),
            .retryFired(token: old),
        ]
        for event in events {
            XCTAssertEqual(m.handle(event, now: 151), [], "\(event)")
            XCTAssertEqual(m.state, state, "\(event)")
        }
        // A late close from the old connection cannot end the new session either.
        _ = m.handle(.retryFired(token: m.token), now: 151)
        _ = m.handle(.tcpReady(token: m.token), now: 151.1)
        _ = m.handle(.ok(token: m.token), now: 151.2)
        XCTAssertEqual(m.handle(.tcpClosed(token: old), now: 152), [])
        XCTAssertEqual(m.state, .streaming)
    }

    func testUserConnectDuringReconnectCancelsRetry() {
        var m = streaming()
        lose(&m, at: 200)
        let pending = m.token
        let fx = m.handle(.userConnect, now: 201)
        XCTAssertTrue(fx.contains(.cancelRetry))
        XCTAssertEqual(m.state, .connecting)
        XCTAssertEqual(m.handle(.retryFired(token: pending), now: 201.5), [])
        XCTAssertEqual(m.state, .connecting)
    }

    func testUserDisconnectDuringReconnectCancelsRetry() {
        var m = streaming()
        lose(&m, at: 200)
        let pending = m.token
        XCTAssertTrue(m.handle(.userDisconnect, now: 201).contains(.cancelRetry))
        XCTAssertEqual(m.handle(.retryFired(token: pending), now: 201.5), [])
        XCTAssertEqual(m.state, .idle)
    }

    // MARK: - Warnings

    func testNonFatalErrorKeepsStateAndSetsWarning() {
        var m = streaming()
        let fx = m.handle(.error(token: m.token, message: "capture restarted", fatal: false), now: 101)
        XCTAssertEqual(fx, [.setWarning("capture restarted")])
        XCTAssertEqual(m.state, .streaming)
    }

    func testNonFatalErrorBeforeFirstOkEndsTheAttemptWithTheServersMessage() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        _ = m.handle(.tcpReady(token: m.token), now: 1)
        let fx = m.handle(.error(token: m.token, message: "unknown mode", fatal: false), now: 2)
        XCTAssertEqual(m.state, .failed("unknown mode"))
        XCTAssertFalse(hasRetry(fx))
        XCTAssertTrue(fx.contains(.closeConnection(sayBye: true)))
        XCTAssertTrue(fx.contains(.releaseReceivers))
        XCTAssertTrue(fx.contains(.allowDisplaySleep))
    }

    func testNonFatalErrorWhileReconnectingEndsTheSessionWithTheServersMessage() {
        var m = streaming()
        lose(&m, at: 200)
        _ = m.handle(.retryFired(token: m.token), now: 200.5)
        _ = m.handle(.tcpReady(token: m.token), now: 200.6)
        let fx = m.handle(.error(token: m.token, message: "unknown mode", fatal: false), now: 200.7)
        XCTAssertEqual(m.state, .failed("unknown mode"))
        XCTAssertFalse(hasRetry(fx))
        XCTAssertTrue(fx.contains(.releaseReceivers))
        XCTAssertTrue(fx.contains(.allowDisplaySleep))
    }

    func testNonFatalErrorAfterOkStillOnlyWarns() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        _ = m.handle(.tcpReady(token: m.token), now: 1)
        _ = m.handle(.ok(token: m.token), now: 2)
        let fx = m.handle(.error(token: m.token, message: "no frames from the capture card", fatal: false), now: 3)
        XCTAssertEqual(fx, [.setWarning("no frames from the capture card")])
        XCTAssertEqual(m.state, .streaming)
    }

    func testWarningClearsOnFrameShownAfterError() {
        var m = streaming()
        _ = m.handle(.error(token: m.token, message: "capture restarted", fatal: false), now: 101)
        _ = m.handle(.pong(token: m.token), now: 101.9)
        // The first tick only records the baseline, so a frame shown before the error cannot clear it.
        XCTAssertFalse(tick(&m, 102, frames: 50).contains(.setWarning(nil)))
        _ = m.handle(.pong(token: m.token), now: 102.9)
        XCTAssertFalse(tick(&m, 103, frames: 50).contains(.setWarning(nil)))
        _ = m.handle(.pong(token: m.token), now: 103.9)
        XCTAssertTrue(tick(&m, 104, frames: 51).contains(.setWarning(nil)))
        _ = m.handle(.pong(token: m.token), now: 104.9)
        XCTAssertFalse(tick(&m, 105, frames: 52).contains(.setWarning(nil)))   // cleared once only
    }

    func testWarningClearsAfterFiveSecondsWithoutFrames() {
        var m = streaming()
        _ = m.handle(.error(token: m.token, message: "frozen", fatal: false), now: 110)
        var clearedAt: Int?
        for s in 1...8 {
            let t = 110 + Double(s)
            _ = m.handle(.pong(token: m.token), now: t)
            if tick(&m, t, frames: 51).contains(.setWarning(nil)) { clearedAt = s; break }
        }
        XCTAssertEqual(clearedAt, 5)
    }

    // MARK: - Session ending

    func testLocalFailureEndsSessionWithMessage() {
        var m = M()
        _ = m.handle(.userConnect, now: 0)
        let fx = m.handle(.localFailure("Couldn't start audio"), now: 1)
        XCTAssertEqual(m.state, .failed("Couldn't start audio"))
        XCTAssertTrue(fx.contains(.releaseReceivers))
        XCTAssertTrue(fx.contains(.allowDisplaySleep))
    }

    func testTerminalPathsReleaseEverything() {
        let release: [M.Effect] = [.allowDisplaySleep, .releaseReceivers, .stopTimer, .cancelRetry,
                                   .stopAudio, .setWarning(nil)]
        func check(_ name: String, _ fx: [M.Effect], file: StaticString = #filePath, line: UInt = #line) {
            for effect in release {
                XCTAssertTrue(fx.contains(effect), "\(name) is missing \(effect)", file: file, line: line)
            }
        }
        var m = streaming()
        check("userDisconnect", m.handle(.userDisconnect, now: 110))
        m = streaming()
        check("localFailure", m.handle(.localFailure("x"), now: 110))
        m = streaming()
        check("stopped", m.handle(.stopped(token: m.token, reason: "x"), now: 110))
        m = streaming()
        check("fatal error", m.handle(.error(token: m.token, message: "x", fatal: true), now: 110))
        m = M()
        _ = m.handle(.userConnect, now: 0)
        check("tcpFailed before ok", m.handle(.tcpFailed(token: m.token, message: "x"), now: 1))
        // Giving up after the window.
        m = streaming()
        var t = 200.0
        var fx = lose(&m, at: t)
        while case .reconnecting = m.state {
            guard case .scheduleRetry(let after, let tok)? = fx.last(where: {
                if case .scheduleRetry = $0 { return true } else { return false } }) else { XCTFail(); return }
            t += after
            fx = m.handle(.retryFired(token: tok), now: t)
            if case .failed = m.state { break }
            fx = m.handle(.tcpFailed(token: m.token, message: "refused"), now: t)
        }
        check("give up", fx)
    }
}
