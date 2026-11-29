import XCTest
@testable import CaptureStream

final class ConnectionMachineTests: XCTestCase {
    typealias M = ConnectionMachine

    func testTracerReconnectPath() {
        var m = M()
        var fx = m.handle(.userConnect, now: 0)
        XCTAssertEqual(m.state, .connecting)
        // The idempotent teardown of a previous session comes first; the connect effects follow.
        XCTAssertEqual(fx.prefix(3), [.stopTimer, .cancelRetry, .stopAudio])
        XCTAssertEqual(Array(fx.suffix(4)), [.setWarning(nil), .bindReceivers, .openConnection(token: m.token), .startTimer])

        fx = m.handle(.tcpReady(token: m.token), now: 0.1)
        XCTAssertEqual(fx, [.sendHello, .startAudio, .sendPing])

        fx = m.handle(.ok(token: m.token), now: 0.2)
        XCTAssertEqual(m.state, .streaming)
        XCTAssertEqual(fx, [.resetPipeline, .setWarning(nil), .preventDisplaySleep])

        // Silence: no pong. 2.9 s after ok nothing happens, 3.0 s after ok the link is lost.
        _ = m.handle(.tick(token: m.token, framesShown: 0), now: 3.1)
        XCTAssertEqual(m.state, .streaming)
        fx = m.handle(.tick(token: m.token, framesShown: 0), now: 3.2)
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
}
