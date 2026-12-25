import CoreMedia
import CoreVideo
import ImageIO
import UniformTypeIdentifiers
import VideoToolbox
import XCTest
import os
@testable import CaptureStream

final class VideoPipelineTests: XCTestCase {
    /// Packets arrive on the video queue while resets arrive from other threads. The decode step
    /// is replaced by a hook, so no decoder or GPU is needed. Run under --sanitize=thread.
    func testAssemblerPathAndResetFromManyThreads() {
        let completed = OSAllocatedUnfairLock(initialState: 0)
        let pipeline = VideoPipeline(stats: StreamStats(), frameHook: { _ in completed.withLock { $0 += 1 } })
        let payload = [UInt8](repeating: 7, count: 8)
        DispatchQueue.concurrentPerform(iterations: 20_000) { i in
            if i % 50 == 0 {
                pipeline.reset(width: 0, height: 0)  // hops to the video queue itself
            } else {
                pipeline.queue.async {  // what UDPReceiver does
                    payload.withUnsafeBytes { raw in
                        // Two-slice frames with the slices adjacent: some complete, some are superseded.
                        pipeline.handle(Wire.VideoPacket(frameID: UInt32(i / 2 + 1), index: i % 2, count: 2,
                                                         captureMicros: 1, payload: raw))
                    }
                }
            }
        }
        pipeline.queue.sync {}  // drain; the test thread may block on the queue
        XCTAssertGreaterThan(completed.withLock { $0 }, 0)
    }

    /// A frame left incomplete reaches the stats and the log line, apart from the dropped count.
    func testIncompleteFrameReachesStatsAndLogLine() {
        let stats = StreamStats()
        let pipeline = VideoPipeline(stats: stats, frameHook: { _ in })
        let payload = [UInt8](repeating: 7, count: 8)
        pipeline.queue.sync {
            payload.withUnsafeBytes { raw in
                func send(_ id: UInt32, _ index: Int, _ count: Int) {
                    pipeline.handle(Wire.VideoPacket(frameID: id, index: index, count: count,
                                                     captureMicros: 1, payload: raw))
                }
                send(1, 0, 1)
                send(2, 0, 2)   // second slice never arrives
                send(3, 0, 1)
            }
        }
        let snap = stats.snapshot()
        XCTAssertEqual(snap.incompleteTotal, 1)
        XCTAssertEqual(snap.droppedTotal, 1)
        XCTAssertTrue(snap.logLine.contains("incomplete 1 (1 total)"), snap.logLine)
    }

    /// Real hardware decode, through the box the VideoToolbox handler fills. Needs a decoder, which a
    /// virtual machine may not have (assumption A3), so it skips when a session cannot be created.
    func testRealDecodeReachesDisplay() throws {
        let jpeg = try Self.makeJPEG(width: 64, height: 48)
        try Self.requireDecoder(width: 64, height: 48)
        let stats = StreamStats()
        let pipeline = VideoPipeline(stats: stats)
        pipeline.reset(width: 64, height: 48)
        pipeline.queue.async {
            jpeg.withUnsafeBytes { raw in
                pipeline.handle(Wire.VideoPacket(frameID: 1, index: 0, count: 1, captureMicros: 1, payload: raw))
            }
        }
        pipeline.queue.sync {}
        XCTAssertGreaterThan(stats.snapshot().fps, 0)
    }

    /// Holds on to every session it is given, so a new session can never reuse a freed one's address.
    private final class SessionLog: @unchecked Sendable {
        private let lock = NSLock()
        private var sessions: [VTDecompressionSession] = []
        func add(_ session: VTDecompressionSession) { lock.lock(); sessions.append(session); lock.unlock() }
        var count: Int { lock.lock(); defer { lock.unlock() }; return sessions.count }
        var distinct: Int { lock.lock(); defer { lock.unlock() }; return Set(sessions.map { ObjectIdentifier($0) }).count }
    }

    /// A decode call that fails outright (the session died, for example after sleep) must not leave the dead
    /// session in place: each frame is counted as dropped and rebuilds the session, and after three in a row
    /// the software decoder takes over.
    func testFailedDecodeCallDropsTheSessionAndFallsBackAfterThree() throws {
        let jpeg = try Self.makeJPEG(width: 64, height: 48)
        try Self.requireDecoder(width: 64, height: 48)
        let stats = StreamStats()
        let shown = ShownLog()
        let sessions = SessionLog()
        let pipeline = VideoPipeline(stats: stats, upscaler: nil, showHook: { shown.add($0) },
                                     decodeCall: { session, _, _ in
            sessions.add(session)
            return OSStatus(kVTInvalidSessionErr)
        })
        pipeline.reset(width: 64, height: 48)
        func send(_ id: UInt32) {
            pipeline.queue.sync {
                jpeg.withUnsafeBytes { raw in
                    pipeline.handle(Wire.VideoPacket(frameID: id, index: 0, count: 1, captureMicros: 1, payload: raw))
                }
            }
        }
        for id in UInt32(1)...3 { send(id) }
        XCTAssertEqual(stats.snapshot().droppedTotal, 3, "each failed frame is counted as dropped")
        XCTAssertEqual(shown.count, 0)
        XCTAssertEqual(sessions.count, 3)
        XCTAssertEqual(sessions.distinct, 3, "every failure must build a new session")

        send(4)                                                    // software decoder now: no decode call
        XCTAssertEqual(sessions.count, 3)
        XCTAssertEqual(shown.count, 1)
    }

    func testRepeatedResetFromTestThreadNeverTraps() {
        let pipeline = VideoPipeline(stats: StreamStats(), frameHook: { _ in })
        for i in 0..<200 {
            pipeline.reset(width: i % 2 == 0 ? 0 : 64, height: i % 2 == 0 ? 0 : 48)
            pipeline.queue.sync {}
        }
    }

    // MARK: - Busy GPU shows the raw frame (CLI-08), no GPU needed

    /// Stands in for the GPU: reports busy or not, and holds completions until the test fires them.
    private final class FakeUpscaler: FrameUpscaling {
        var busy = false
        var accepts = true
        private(set) var calls = 0
        var completions: [(CVPixelBuffer) -> Void] = []
        var isBusy: Bool { busy }
        func upscale(_ image: CVPixelBuffer, width: Int, height: Int, method: Upscaler.Method,
                     completion: @escaping (CVPixelBuffer) -> Void) -> Bool {
            calls += 1
            guard accepts, !busy else { return false }
            completions.append(completion)
            return true
        }
    }

    /// The frames the pipeline handed to its display step, in order.
    private final class ShownLog {
        private let lock = NSLock()
        private var frames: [CVImageBuffer] = []
        func add(_ frame: CVImageBuffer) { lock.lock(); frames.append(frame); lock.unlock() }
        var count: Int { lock.lock(); defer { lock.unlock() }; return frames.count }
        var first: CVImageBuffer? { lock.lock(); defer { lock.unlock() }; return frames.first }
    }

    private static func pixelBuffer() throws -> CVPixelBuffer {
        var buffer: CVPixelBuffer?
        CVPixelBufferCreate(nil, 64, 48, kCVPixelFormatType_32BGRA, nil, &buffer)
        return try XCTUnwrap(buffer)
    }

    /// A pipeline with upscaling turned on and a view big enough to upscale into. The setting is read
    /// from UserDefaults when the pipeline is created, so it is removed again when the test ends.
    private func upscalingPipeline(_ upscaler: FrameUpscaling?, shown: ShownLog)
        -> VideoPipeline {
        UserDefaults.standard.set(true, forKey: VideoSettings.Key.upscale)
        addTeardownBlock { UserDefaults.standard.removeObject(forKey: VideoSettings.Key.upscale) }
        let pipeline = VideoPipeline(stats: StreamStats(), upscaler: upscaler, showHook: { shown.add($0) })
        pipeline.setViewPixelSize(width: 256, height: 192)
        return pipeline
    }

    func testBusyUpscalerShowsRawFrameWithoutCallingIt() throws {
        let fake = FakeUpscaler()
        fake.busy = true
        let shown = ShownLog()
        let pipeline = upscalingPipeline(fake, shown: shown)
        let frame = try Self.pixelBuffer()
        pipeline.queue.sync { pipeline.present(frame, captureMicros: 1) }
        XCTAssertEqual(fake.calls, 0, "a busy GPU must not be asked to take another frame")
        XCTAssertEqual(shown.count, 1, "the frame must go out raw instead")
        XCTAssertTrue(shown.first === frame)
    }

    func testNoUpscalerStillDeliversTheFrame() throws {
        let shown = ShownLog()
        let pipeline = upscalingPipeline(nil, shown: shown)
        pipeline.queue.sync { pipeline.present(try! Self.pixelBuffer(), captureMicros: 1) }
        XCTAssertEqual(shown.count, 1)
    }

    func testIdleUpscalerTakesTheFrameAndShowsItWhenDone() throws {
        let fake = FakeUpscaler()
        let shown = ShownLog()
        let pipeline = upscalingPipeline(fake, shown: shown)
        pipeline.queue.sync { pipeline.present(try! Self.pixelBuffer(), captureMicros: 1) }
        XCTAssertEqual(fake.calls, 1)
        XCTAssertEqual(shown.count, 0, "the frame belongs to the GPU until it completes")
        let upscaled = try Self.pixelBuffer()
        fake.completions[0](upscaled)
        pipeline.queue.sync {}
        XCTAssertTrue(shown.first === upscaled)
    }

    func testOlderUpscaledFrameNeverReplacesNewerRawOne() throws {
        let fake = FakeUpscaler()
        let shown = ShownLog()
        let pipeline = upscalingPipeline(fake, shown: shown)
        pipeline.queue.sync { pipeline.present(try! Self.pixelBuffer(), captureMicros: 1) }  // frame 1 on the GPU
        fake.busy = true
        let raw = try Self.pixelBuffer()
        pipeline.queue.sync { pipeline.present(raw, captureMicros: 2) }                       // frame 2 shown raw
        fake.completions[0](try Self.pixelBuffer())                                           // frame 1 finishes late
        pipeline.queue.sync {}
        XCTAssertEqual(shown.count, 1)
        XCTAssertTrue(shown.first === raw)
    }

    func testUpscaledFrameFromBeforeAResetIsDropped() throws {
        let fake = FakeUpscaler()
        let shown = ShownLog()
        let pipeline = upscalingPipeline(fake, shown: shown)
        pipeline.queue.sync { pipeline.present(try! Self.pixelBuffer(), captureMicros: 1) }
        pipeline.reset(width: 0, height: 0)
        fake.completions[0](try Self.pixelBuffer())
        pipeline.queue.sync {}
        XCTAssertEqual(shown.count, 0)
    }

    static func makeJPEG(width: Int, height: Int) throws -> Data {
        guard let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue) else {
            throw XCTSkip("No bitmap context for the test JPEG")
        }
        ctx.setFillColor(CGColor(red: 0.2, green: 0.6, blue: 0.4, alpha: 1))
        ctx.fill(CGRect(x: 0, y: 0, width: width, height: height))
        let out = NSMutableData()
        guard let image = ctx.makeImage(),
              let dest = CGImageDestinationCreateWithData(out, UTType.jpeg.identifier as CFString, 1, nil) else {
            throw XCTSkip("ImageIO cannot write a JPEG here")
        }
        CGImageDestinationAddImage(dest, image, nil)
        guard CGImageDestinationFinalize(dest) else { throw XCTSkip("ImageIO cannot write a JPEG here") }
        return out as Data
    }

    /// Throws XCTSkip when VideoToolbox cannot make a JPEG decode session on this machine.
    private static func requireDecoder(width: Int, height: Int) throws {
        var format: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreate(allocator: nil, codecType: kCMVideoCodecType_JPEG,
                                       width: Int32(width), height: Int32(height),
                                       extensions: nil, formatDescriptionOut: &format)
        var session: VTDecompressionSession?
        if let format {
            VTDecompressionSessionCreate(allocator: nil, formatDescription: format, decoderSpecification: nil,
                                         imageBufferAttributes: nil, outputCallback: nil,
                                         decompressionSessionOut: &session)
        }
        guard let session else { throw XCTSkip("No VideoToolbox JPEG decoder on this machine (assumption A3)") }
        VTDecompressionSessionInvalidate(session)
    }
}
