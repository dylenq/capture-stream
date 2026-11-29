import CoreMedia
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
        let pipeline = VideoPipeline(stats: StreamStats()) { _ in completed.withLock { $0 += 1 } }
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

    func testRepeatedResetFromTestThreadNeverTraps() {
        let pipeline = VideoPipeline(stats: StreamStats()) { _ in }
        for i in 0..<200 {
            pipeline.reset(width: i % 2 == 0 ? 0 : 64, height: i % 2 == 0 ? 0 : 48)
            pipeline.queue.sync {}
        }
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
