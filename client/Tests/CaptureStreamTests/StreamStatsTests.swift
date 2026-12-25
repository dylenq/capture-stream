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

    func testIncompleteCountersSeparateFromDroppedAndClearedOnReset() {
        let stats = StreamStats()
        let t0 = Date(timeIntervalSince1970: 1_000)
        stats.reset(now: t0)
        stats.addIncompleteFrames(2)
        stats.addIncompleteFrames(0)
        stats.addIncompleteFrames(-4)
        let first = stats.snapshot(now: t0.addingTimeInterval(1))
        XCTAssertEqual(first.incompleteLastSecond, 2)
        XCTAssertEqual(first.incompleteTotal, 2)
        XCTAssertEqual(first.droppedTotal, 0)
        let second = stats.snapshot(now: t0.addingTimeInterval(2))
        XCTAssertEqual(second.incompleteLastSecond, 0)
        XCTAssertEqual(second.incompleteTotal, 2)
        stats.reset(now: t0.addingTimeInterval(3))
        XCTAssertEqual(stats.snapshot(now: t0.addingTimeInterval(4)).incompleteTotal, 0)
    }

    private static var sample: StreamStats.Snapshot {
        var s = StreamStats.Snapshot()
        s.fps = 59.9; s.mbps = 44.5
        s.droppedLastSecond = 3; s.droppedTotal = 120
        s.incompleteLastSecond = 2; s.incompleteTotal = 80
        s.videoDelayMs = 5; s.audioGaps = 1
        s.rttMs = 4.4
        return s
    }

    func testLossTextAndLogLineFormat() {
        XCTAssertEqual(Self.sample.lossText, "dropped 3/s, 120 total \u{00B7} incomplete 2/s, 80 total")
        XCTAssertEqual(Self.sample.logLine,
                       "fps 59.9  mbps 44.5  dropped 3 (120 total)  incomplete 2 (80 total)  video 5ms  audio -  gaps 1  skips 0  rtt 4ms")
    }

    /// `rtt` is the last field, also when the upscale status is added, and shows `-` before the first pong.
    func testRTTIsTheLastFieldAndDashWithoutAPong() {
        XCTAssertTrue(Self.sample.logLine(metalfx: "1920×1080 → 3840×2160").hasSuffix(
            "  metalfx 1920×1080 → 3840×2160  rtt 4ms"))
        var none = Self.sample
        none.rttMs = nil
        XCTAssertTrue(none.logLine.hasSuffix("skips 0  rtt -"), none.logLine)
    }

    /// The snapshot carries the newest round trip, not the smallest, and a reset forgets it.
    func testSnapshotCarriesTheNewestRTTUntilReset() {
        let stats = StreamStats()
        XCTAssertNil(stats.snapshot().rttMs)
        stats.setRTT(ms: 3)
        stats.setRTT(ms: 90)
        XCTAssertEqual(stats.snapshot().rttMs, 90)
        XCTAssertEqual(stats.snapshot().rttMs, 90, "a snapshot does not clear it")
        stats.reset()
        XCTAssertNil(stats.snapshot().rttMs)
    }

    /// delay-compare.sh takes ` video NNms`, e2e-reconnect.sh takes fields 1 and 2 (`fps`, a number above 0).
    func testLogLineKeepsTheFieldsTheScriptsParse() throws {
        let line = Self.sample.logLine
        let regex = try NSRegularExpression(pattern: ".* video (-?[0-9]+)ms.*")
        let m = try XCTUnwrap(regex.firstMatch(in: line, range: NSRange(line.startIndex..., in: line)))
        XCTAssertEqual((line as NSString).substring(with: m.range(at: 1)), "5")
        let fields = line.split(separator: " ", omittingEmptySubsequences: true)
        XCTAssertEqual(fields[0], "fps")
        XCTAssertGreaterThan(Double(fields[1]) ?? 0, 0)
        let d = try XCTUnwrap(line.range(of: "dropped")).lowerBound
        let i = try XCTUnwrap(line.range(of: "incomplete")).lowerBound
        let v = try XCTUnwrap(line.range(of: "video")).lowerBound
        XCTAssertLessThan(d, i)
        XCTAssertLessThan(i, v)
        XCTAssertLessThan(v, try XCTUnwrap(line.range(of: "rtt")).lowerBound, "rtt is appended at the end")
    }
}
