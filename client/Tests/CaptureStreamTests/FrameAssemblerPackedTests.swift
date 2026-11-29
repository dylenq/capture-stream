import XCTest
@testable import CaptureStream

/// The single-buffer assembly and its per-slice fallback. The layout indicator (`isPacked`, `packedFrames`,
/// `fallbackFrames`) tells the two paths apart, which byte equality alone cannot.
final class FrameAssemblerPackedTests: XCTestCase {
    private let full = Wire.videoPayloadSize

    private func add(_ a: inout FrameAssembler, _ id: UInt32, _ index: Int, _ count: Int,
                     _ bytes: [UInt8], micros: UInt64 = 1) -> FrameAssembler.Completed? {
        bytes.withUnsafeBytes {
            a.add(Wire.VideoPacket(frameID: id, index: index, count: count, captureMicros: micros, payload: $0))
        }
    }

    private func slice(_ fill: UInt8, _ length: Int) -> [UInt8] { [UInt8](repeating: fill, count: length) }

    func testInOrderFrameIsPackedAndTrimmed() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 3, slice(1, full)))
        XCTAssertEqual(a.isPacked(1), true)
        XCTAssertNil(add(&a, 1, 1, 3, slice(2, full)))
        let done = add(&a, 1, 2, 3, slice(3, 100))
        XCTAssertEqual(done?.jpeg.count, 2 * full + 100)
        XCTAssertEqual(done?.jpeg, Data(slice(1, full) + slice(2, full) + slice(3, 100)))
        XCTAssertEqual(done?.jpeg.startIndex, 0)
        XCTAssertEqual(a.packedFrames, 1)
        XCTAssertEqual(a.fallbackFrames, 0)
        XCTAssertNil(a.isPacked(1), "a finished frame is no longer a partial")
    }

    func testLastSliceFirstKeepsTheFramePacked() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 2, 3, slice(3, 100)))
        XCTAssertEqual(a.isPacked(1), true)
        XCTAssertNil(add(&a, 1, 0, 3, slice(1, full)))
        XCTAssertEqual(a.isPacked(1), true)
        let done = add(&a, 1, 1, 3, slice(2, full))
        XCTAssertEqual(done?.jpeg, Data(slice(1, full) + slice(2, full) + slice(3, 100)))
        XCTAssertEqual(a.packedFrames, 1)
        XCTAssertEqual(a.fallbackFrames, 0)
    }

    func testLastSliceOfExactlyFullSize() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 1, 2, slice(2, full)))
        let done = add(&a, 1, 0, 2, slice(1, full))
        XCTAssertEqual(done?.jpeg.count, 2 * full)
        XCTAssertEqual(a.packedFrames, 1)
    }

    func testDuplicateIsIgnoredFirstCopyWinsAndStaysPacked() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 2, slice(1, full)))
        XCTAssertNil(add(&a, 1, 0, 2, slice(9, full)))
        XCTAssertEqual(a.isPacked(1), true)
        let done = add(&a, 1, 1, 2, slice(2, 10))
        XCTAssertEqual(done?.jpeg, Data(slice(1, full) + slice(2, 10)))
        XCTAssertEqual(a.packedFrames, 1)
    }

    func testShortFirstSliceThatIsNotLastFallsBack() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 2, slice(1, 1000)))
        XCTAssertEqual(a.isPacked(1), false)
        let done = add(&a, 1, 1, 2, slice(2, 50))
        XCTAssertEqual(done?.jpeg, Data(slice(1, 1000) + slice(2, 50)))
        XCTAssertEqual(a.fallbackFrames, 1)
        XCTAssertEqual(a.packedFrames, 0)
    }

    func testSliceLongerThanThePayloadSizeFallsBack() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 2, slice(1, full + 1)))
        XCTAssertEqual(a.isPacked(1), false)
        let done = add(&a, 1, 1, 2, slice(2, 5))
        XCTAssertEqual(done?.jpeg, Data(slice(1, full + 1) + slice(2, 5)))
        XCTAssertEqual(a.fallbackFrames, 1)
    }

    func testLastSliceOf1381BytesFallsBack() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 2, slice(1, full)))
        XCTAssertEqual(a.isPacked(1), true)
        let done = add(&a, 1, 1, 2, slice(2, full + 1))
        XCTAssertEqual(done?.jpeg, Data(slice(1, full) + slice(2, full + 1)))
        XCTAssertEqual(a.fallbackFrames, 1)
        XCTAssertEqual(a.packedFrames, 0)
    }

    func testBreakInTheMiddleKeepsSlicesAlreadyReceived() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 4, slice(1, full)))
        XCTAssertNil(add(&a, 1, 3, 4, slice(4, 70)))
        XCTAssertEqual(a.isPacked(1), true)
        XCTAssertNil(add(&a, 1, 2, 4, slice(3, 1000)))   // breaks the rule
        XCTAssertEqual(a.isPacked(1), false)
        let done = add(&a, 1, 1, 4, slice(2, full))
        XCTAssertEqual(done?.jpeg, Data(slice(1, full) + slice(2, full) + slice(3, 1000) + slice(4, 70)))
        XCTAssertEqual(a.fallbackFrames, 1)
        XCTAssertEqual(a.packedFrames, 0)
    }

    func testCountMismatchAndBadIndexAreIgnoredOnAPackedFrame() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 0, 3, slice(1, full)))
        XCTAssertNil(add(&a, 1, 1, 5, slice(7, full)))   // disagrees with the stored count
        XCTAssertNil(add(&a, 1, 3, 3, slice(7, full)))   // index out of range
        XCTAssertEqual(a.isPacked(1), true)
        XCTAssertNil(add(&a, 1, 1, 3, slice(2, full)))
        let done = add(&a, 1, 2, 3, slice(3, 4))
        XCTAssertEqual(done?.jpeg, Data(slice(1, full) + slice(2, full) + slice(3, 4)))
    }

    func testRejectedPacketCreatesNoPartial() {
        var a = FrameAssembler()
        XCTAssertNil(add(&a, 1, 5, 3, slice(1, full)))
        XCTAssertNil(a.isPacked(1))
    }

    func testEightPartialsBoundWithFullSizeSlices() {
        var a = FrameAssembler()
        // Frames 1...20 each get one of two slices; only eight may be kept.
        for id in UInt32(1)...20 { XCTAssertNil(add(&a, id, 0, 2, slice(UInt8(id), full))) }
        let kept = (UInt32(1)...20).filter { a.isPacked($0) != nil }
        XCTAssertEqual(kept.count, FrameAssembler.maxPartials)
        XCTAssertEqual(kept, Array(13...20), "the longest idle go first")
        let done = add(&a, 21, 0, 1, slice(1, 5))
        XCTAssertEqual(done?.incomplete, 20, "12 evicted and the 8 still partial when frame 21 completes")
        XCTAssertEqual(done?.skipped, 20)
    }

    /// The memory bound: eight forged first packets each claiming 4096 slices allocate 8 x 4096 x 1380 bytes
    /// (45,219,840), which a sparse flood can make fully resident, and no more partials than the limit.
    func testEightPartialsClaiming4096SlicesStayWithinTheBound() {
        var a = FrameAssembler()
        for id in UInt32(1)...12 {
            XCTAssertNil(add(&a, id, 0, FrameAssembler.maxSlices, slice(1, full)))
        }
        XCTAssertEqual((UInt32(1)...12).filter { a.isPacked($0) != nil }.count, FrameAssembler.maxPartials)
        XCTAssertEqual(FrameAssembler.maxPartials * FrameAssembler.maxSlices * Wire.videoPayloadSize, 45_219_840)
    }

    func testFrameOf4096SlicesInReverseOrderCompletes() {
        var a = FrameAssembler()
        let n = FrameAssembler.maxSlices
        var done: FrameAssembler.Completed?
        for i in stride(from: n - 1, through: 0, by: -1) {
            done = add(&a, 1, i, n, slice(UInt8(i % 251), i == n - 1 ? 17 : full))
        }
        XCTAssertEqual(done?.jpeg.count, (n - 1) * full + 17)
        XCTAssertEqual(done?.jpeg[done!.jpeg.startIndex + 5 * full], 5)
        XCTAssertEqual(a.packedFrames, 1)
    }

    func testRestartLateResyncEvictedMemoryAndSkipCapOnPackedFrames() {
        // restart: a far lower ID starts over, and the partial in progress counts as incomplete
        var a = FrameAssembler()
        XCTAssertNotNil(add(&a, 5000, 0, 1, slice(1, 5)))
        XCTAssertNil(add(&a, 5001, 0, 2, slice(1, full)))
        let restarted = add(&a, 10, 0, 1, slice(1, 5))
        XCTAssertEqual(restarted?.incomplete, 1)
        XCTAssertEqual(restarted?.skipped, 0)

        // resync after 30 late frames, each a packed first slice
        var b = FrameAssembler()
        XCTAssertNotNil(add(&b, 1000, 0, 1, slice(1, 5)))
        for id in UInt32(900)..<UInt32(929) { XCTAssertNil(add(&b, id, 0, 2, slice(1, full))) }
        XCTAssertNil(add(&b, 929, 0, 2, slice(1, full)))          // 30th late frame resyncs here
        XCTAssertEqual(b.isPacked(929), true)
        XCTAssertEqual(add(&b, 929, 1, 2, slice(2, 3))?.jpeg.count, full + 3)

        // evicted frame's late slice does not take a slot
        var c = FrameAssembler()
        for id in UInt32(1)...9 { XCTAssertNil(add(&c, id, 0, 2, slice(1, full))) }
        XCTAssertNil(c.isPacked(1), "frame 1 was the longest idle and was evicted")
        XCTAssertNil(add(&c, 1, 1, 2, slice(2, 3)))
        XCTAssertNil(c.isPacked(1))

        // the skip count stays capped, and the 2^32 wrap works
        var d = FrameAssembler()
        XCTAssertNotNil(add(&d, 0x8000_0001, 0, 1, slice(1, 5)))        // restart onto a high counter
        XCTAssertEqual(add(&d, 0xFFFF_FFFE, 0, 1, slice(1, 5))?.skipped, FrameAssembler.maxReportedSkip)
        XCTAssertNil(add(&d, 1, 0, 2, slice(1, full)))
        XCTAssertEqual(add(&d, 1, 1, 2, slice(2, 9))?.skipped, 2)
    }

    // MARK: - property test against the per-slice oracle

    private struct SplitMix64 {
        var state: UInt64
        mutating func next() -> UInt64 {
            state &+= 0x9E37_79B9_7F4A_7C15
            var z = state
            z = (z ^ (z >> 30)) &* 0xBF58_476D_1CE4_E5B9
            z = (z ^ (z >> 27)) &* 0x94D0_49BB_1331_11EB
            return z ^ (z >> 31)
        }
        mutating func below(_ n: Int) -> Int { Int(next() % UInt64(n)) }
    }

    func testFourHundredRandomFramesMatchThePerSliceOracle() {
        var rng = SplitMix64(state: 0xC0FFEE)
        var a = FrameAssembler()
        for frame in 1...400 {
            let count = 1 + rng.below(40)
            var slices: [[UInt8]] = (0..<count).map { i in
                let length = i == count - 1 ? 1 + rng.below(full) : full
                return (0..<length).map { _ in UInt8(truncatingIfNeeded: rng.next()) }
            }
            let broken = frame % 4 == 0
            if broken {
                let i = rng.below(count)
                if i == count - 1 || rng.below(2) == 0 {
                    slices[i] += [UInt8](repeating: 0xAA, count: full + 1 - slices[i].count)   // too long
                } else {
                    slices[i] = Array(slices[i].prefix(full - 1 - rng.below(30)))              // too short
                }
            }
            // arrival order: every index once, shuffled, plus duplicates carrying other bytes
            var order = Array(0..<count)
            for i in stride(from: count - 1, to: 0, by: -1) { order.swapAt(i, rng.below(i + 1)) }
            var arrivals = order.map { ($0, slices[$0]) }
            for _ in 0..<rng.below(6) {
                let dup = rng.below(count)
                arrivals.insert((dup, slices[dup].map { ~$0 }), at: rng.below(arrivals.count + 1))
            }
            // oracle: first copy per index
            var first = [Int: [UInt8]]()
            var expected: [UInt8]?
            var result: FrameAssembler.Completed?
            for (index, bytes) in arrivals {
                if first[index] == nil { first[index] = bytes }
                let r = add(&a, UInt32(frame), index, count, bytes)
                if r != nil { result = r; expected = (0..<count).flatMap { first[$0]! }; break }
            }
            XCTAssertNotNil(result, "frame \(frame) did not complete")
            XCTAssertEqual(result.map { [UInt8]($0.jpeg) }, expected, "frame \(frame) differs from the oracle")
        }
        XCTAssertEqual(a.packedFrames + a.fallbackFrames, 400)
        XCTAssertGreaterThan(a.packedFrames, 0)
        XCTAssertGreaterThan(a.fallbackFrames, 0)
    }
}

/// Opt-in timing, skipped unless FRAME_BENCH is set:
/// `FRAME_BENCH=1 swift test -c release -Xswiftc -enable-testing --filter FrameAssemblerBenchmark`
final class FrameAssemblerBenchmark: XCTestCase {
    func testAssemblyCostPackedVersusPerSlice() throws {
        guard ProcessInfo.processInfo.environment["FRAME_BENCH"] != nil else {
            throw XCTSkip("set FRAME_BENCH=1 to run the benchmark")
        }
        for slices in [40, 100, 220] {
            for (label, size) in [("packed", Wire.videoPayloadSize), ("per-slice", Wire.videoPayloadSize - 1)] {
                let bytes = [UInt8](repeating: 3, count: size)
                var a = FrameAssembler()
                var times: [Double] = []
                for frame in 1...3200 {
                    let start = DispatchTime.now().uptimeNanoseconds
                    bytes.withUnsafeBytes { raw in
                        for i in 0..<slices {
                            _ = a.add(Wire.VideoPacket(frameID: UInt32(frame), index: i, count: slices,
                                                       captureMicros: 1, payload: raw))
                        }
                    }
                    if frame > 200 { times.append(Double(DispatchTime.now().uptimeNanoseconds - start) / 1000) }
                }
                times.sort()
                print("bench \(slices) x \(size) B \(label): median \(times[times.count / 2]) us")
            }
        }
    }
}
