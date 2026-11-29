import XCTest
@testable import CaptureStream

final class FrameAssemblerTests: XCTestCase {
    private func add(_ a: inout FrameAssembler, _ id: UInt32, _ index: Int, _ count: Int,
                     _ bytes: [UInt8], micros: UInt64 = 1) -> FrameAssembler.Completed? {
        bytes.withUnsafeBytes {
            a.add(Wire.VideoPacket(frameID: id, index: index, count: count, captureMicros: micros, payload: $0))
        }
    }

    func testSinglePacketFrame() {
        var a = FrameAssembler()
        let done = add(&a, 1, 0, 1, [1, 2, 3], micros: 77)
        XCTAssertEqual(done?.jpeg, Data([1, 2, 3]))
        XCTAssertEqual(done?.skipped, 0)
        XCTAssertEqual(done?.captureMicros, 77)
    }

    func testTwoSlicesInOrder() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 2, [1, 2]))
        XCTAssertEqual(add(&a, 1, 1, 2, [3, 4])?.jpeg, Data([1, 2, 3, 4]))
    }

    func testTwoSlicesReversed() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 1, 2, [3, 4]))
        XCTAssertEqual(add(&a, 1, 0, 2, [1, 2])?.jpeg, Data([1, 2, 3, 4]))
    }

    func testDuplicateSliceIgnored() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 2, [1]))
        XCTAssertNil(add(&a, 1, 0, 2, [1]))
        XCTAssertEqual(add(&a, 1, 1, 2, [2])?.jpeg, Data([1, 2]))
    }

    func testOlderFrameDroppedAfterNewerCompletes() {
        var a = FrameAssembler()
        XCTAssertNotNil(add(&a, 3, 0, 1, [9]))
        XCTAssertNil(add(&a, 2, 0, 1, [9]))
    }

    func testInvalidIndexAndCountRejected() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 2, 2, [1]))
        XCTAssertNil(add(&a, 1, 3, 2, [1]))
        XCTAssertNil(add(&a, 1, 0, 0, [1]))
    }

    func testSkippedCount() {
        var a = FrameAssembler()
        XCTAssertEqual(add(&a, 1, 0, 1, [1])?.skipped, 0)
        XCTAssertEqual(add(&a, 4, 0, 1, [1])?.skipped, 2)
    }

    func testCompletionDiscardsLowerPartials() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 2, 0, 2, [1]))
        XCTAssertNotNil(add(&a, 3, 0, 1, [1]))
        // frame 2 is now older than lastShown, so its second slice can never complete it
        XCTAssertNil(add(&a, 2, 1, 2, [2]))
    }

    func testResetAcceptsFrameOneAgain() {
        var a = FrameAssembler()
        XCTAssertNotNil(add(&a, 5, 0, 1, [1]))
        XCTAssertNil(add(&a, 1, 0, 1, [1]))
        a.reset()
        XCTAssertNotNil(add(&a, 1, 0, 1, [1]))
    }

    func testCaptureMicrosFromFirstPacketSeen() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 1, 2, [2], micros: 100))
        XCTAssertEqual(add(&a, 1, 0, 2, [1], micros: 999)?.captureMicros, 100)
    }
}
