import XCTest
@testable import CaptureStream

final class StreamStatsTests: XCTestCase {
    func testFpsAndMbps() {
        let stats = StreamStats()
        let t0 = Date(timeIntervalSince1970: 1_000)
        stats.reset(now: t0)
        stats.addVideoBytes(250_000)
        for _ in 0..<60 { stats.frameShown(captureMicros: 1) }
        let s = stats.snapshot(now: t0.addingTimeInterval(2))
        XCTAssertEqual(s.fps, 30, accuracy: 0.001)
        XCTAssertEqual(s.mbps, 1.0, accuracy: 0.001)
    }

    func testDroppedCountersPerIntervalAndTotal() {
        let stats = StreamStats()
        let t0 = Date(timeIntervalSince1970: 1_000)
        stats.reset(now: t0)
        stats.addDroppedFrames(3)
        stats.addDroppedFrames(0)
        let first = stats.snapshot(now: t0.addingTimeInterval(1))
        XCTAssertEqual(first.droppedLastSecond, 3)
        XCTAssertEqual(first.droppedTotal, 3)
        let second = stats.snapshot(now: t0.addingTimeInterval(2))
        XCTAssertEqual(second.droppedLastSecond, 0)
        XCTAssertEqual(second.droppedTotal, 3)
        stats.reset(now: t0.addingTimeInterval(3))
        XCTAssertEqual(stats.snapshot(now: t0.addingTimeInterval(4)).droppedTotal, 0)
    }

    func testMedianVideoDelay() {
        let stats = StreamStats()
        let capture: UInt64 = 1_000_000_000
        stats.setClockOffset(micros: 500)
        for delayMs in [30.0, 10.0, 20.0] {
            // shown at capture + delay on our clock, which runs 0.5 ms behind the server's
            stats.frameShown(captureMicros: capture, at: Double(capture) + delayMs * 1000 - 500)
        }
        XCTAssertEqual(stats.snapshot().videoDelayMs ?? -1, 20, accuracy: 0.001)
    }

    func testNoFramesNoDelay() {
        XCTAssertNil(StreamStats().snapshot().videoDelayMs)
    }

    func testFramesShownTotalSurvivesSnapshotAndClearsOnReset() {
        let stats = StreamStats()
        let t0 = Date(timeIntervalSince1970: 1_000)
        stats.reset(now: t0)
        XCTAssertEqual(stats.framesShownTotal, 0)
        for _ in 0..<5 { stats.frameShown(captureMicros: 1) }
        _ = stats.snapshot(now: t0.addingTimeInterval(1))
        XCTAssertEqual(stats.framesShownTotal, 5)
        stats.frameShown(captureMicros: 1)
        XCTAssertEqual(stats.framesShownTotal, 6)
        stats.reset(now: t0.addingTimeInterval(2))
        XCTAssertEqual(stats.framesShownTotal, 0)
    }
}
