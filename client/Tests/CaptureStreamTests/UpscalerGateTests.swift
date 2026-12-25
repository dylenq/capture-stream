import XCTest
@testable import CaptureStream

final class UpscalerGateTests: XCTestCase {
    func testCapIsTwo() {
        XCTAssertEqual(Upscaler.maxInFlight, 2)
    }

    func testFullAfterTwoEntersAndFreedByOneLeave() {
        let counter = InFlightCounter()
        XCTAssertFalse(counter.isFull)
        counter.enter()
        XCTAssertFalse(counter.isFull)
        counter.enter()
        XCTAssertTrue(counter.isFull)
        counter.leave()
        XCTAssertFalse(counter.isFull)
    }

    func testLeaveBelowZeroDoesNotUnderflow() {
        let counter = InFlightCounter()
        counter.leave()
        counter.leave()
        counter.enter()
        counter.enter()
        XCTAssertTrue(counter.isFull)  // an underflow to -2 would leave room for two more
        counter.leave()
        XCTAssertFalse(counter.isFull)
    }

    func testConcurrentPairsEndAtZero() {
        let counter = InFlightCounter()
        DispatchQueue.concurrentPerform(iterations: 10_000) { _ in
            counter.enter()
            counter.leave()
        }
        counter.enter()
        XCTAssertFalse(counter.isFull)  // a leaked count would already have filled it
        counter.enter()
        XCTAssertTrue(counter.isFull)
    }
}
