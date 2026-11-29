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

    // MARK: - Bounds and restart (CLI-02, CLI-03)

    func testCountZeroAndOverLimitRejected() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 0, [1]))
        XCTAssertNil(add(&a, 1, 0, 4097, [1]))
        XCTAssertNil(add(&a, 1, 0, 65535, [1]))
        XCTAssertNil(add(&a, 1, 4095, 4096, [1]))                  // 4096 is legal: accepted, still partial
        XCTAssertNil(add(&a, 1, 4095, 4096, [1]))                  // duplicate
    }

    func testCountMismatchRejectedWithoutTrapping() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 2, [1]))
        XCTAssertNil(add(&a, 1, 5, 9, [9]))        // index 5 would trap against the stored 2 slices
        XCTAssertNil(add(&a, 1, 1, 3, [9]))        // different count, valid index
        XCTAssertEqual(add(&a, 1, 1, 2, [2])?.jpeg, Data([1, 2]))
    }

    func testAtMostEightPartialsAndEvictionOrder() {
        var a = FrameAssembler()
        for id in 1...20 { XCTAssertNil(add(&a, UInt32(id), 0, 2, [UInt8(id)])) }
        // Only the newest eight (13...20) can still complete.
        for id in 1...12 { XCTAssertNil(add(&a, UInt32(id), 1, 2, [0]), "frame \(id) should be evicted") }
        let done = add(&a, 13, 1, 2, [0])
        XCTAssertEqual(done?.jpeg, Data([13, 0]))
        XCTAssertEqual(done?.skipped, 12)
        // Only the 12 evictions count; the late slices of evicted frames were dropped, not re-counted.
        XCTAssertEqual(done?.incomplete, 12)
    }

    func testIncompleteCountsEvictedAndSuperseded() {
        var a = FrameAssembler()
        for id in 1...10 { _ = add(&a, UInt32(id), 0, 2, [1]) }   // 10 partials: 1 and 2 evicted
        let done = add(&a, 11, 0, 1, [1])                          // supersedes 3...10 (8 partials)
        XCTAssertEqual(done?.incomplete, 10)
        XCTAssertEqual(add(&a, 12, 0, 1, [1])?.incomplete, 0)      // counter was cleared on return
    }

    func testRestartAfterBackwardJumpOver600() {
        var a = FrameAssembler()
        XCTAssertNotNil(add(&a, 5000, 0, 1, [1]))
        XCTAssertNil(add(&a, 5000 - 600, 0, 1, [1]))               // exactly 600 behind: late, not a restart
        let done = add(&a, 5000 - 601, 0, 1, [1])                  // 601 behind: restart
        XCTAssertNotNil(done)
        XCTAssertEqual(done?.skipped, 0)
        XCTAssertNotNil(add(&a, 5000 - 600, 0, 1, [2]))            // numbering continues from the new base
    }

    func testRestartToLowIDsAndPartialsCleared() {
        var a = FrameAssembler()
        XCTAssertNotNil(add(&a, 10_000, 0, 1, [1]))
        XCTAssertNil(add(&a, 10_001, 0, 2, [1]))
        let done = add(&a, 1, 0, 1, [1])
        XCTAssertNotNil(done)
        XCTAssertEqual(done?.incomplete, 1)                        // the old numbering's partial
        XCTAssertNil(add(&a, 10_001, 1, 2, [2]))                   // the old partial is gone: this starts a new one
    }

    func testWrapAt2To32TakesNormalPath() {
        var a = FrameAssembler()
        XCTAssertNotNil(add(&a, 0x7FFF_FFFF, 0, 1, [1]))           // stepping stones: a fresh assembler
        XCTAssertNotNil(add(&a, UInt32.max - 1, 0, 1, [1]))        // starts at lastShown 0
        let across = add(&a, 1, 0, 1, [1])                         // max-1 -> 1 is +3 across the wrap
        XCTAssertEqual(across?.skipped, 2)
        XCTAssertNil(add(&a, UInt32.max, 0, 1, [1]))               // older than 1 across the wrap: late
    }

    func testRestartAcrossWrapBoundary() {
        var a = FrameAssembler()
        XCTAssertNotNil(add(&a, 3_000_000_000, 0, 1, [1]))
        XCTAssertNotNil(add(&a, 100, 0, 1, [1]))                   // far behind in the wrapping order: restart
    }

    func testBoundaryAtSixHundredHoldsAcrossTheWrap() {
        var a = FrameAssembler()
        XCTAssertNotNil(add(&a, 0x7FFF_FFFF, 0, 1, [1]))
        XCTAssertNotNil(add(&a, UInt32.max - 1, 0, 1, [1]))
        XCTAssertNotNil(add(&a, 10, 0, 1, [1]))                    // across the wrap, lastShown = 10
        XCTAssertNil(add(&a, UInt32.max - 589, 0, 1, [1]))         // exactly 600 behind in wrapping order: late
        XCTAssertNotNil(add(&a, UInt32.max - 590, 0, 1, [1]))      // 601 behind: restart
    }
}
