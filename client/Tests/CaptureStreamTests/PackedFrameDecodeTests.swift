import CoreGraphics
import CoreVideo
import ImageIO
import UniformTypeIdentifiers
import VideoToolbox
import XCTest
@testable import CaptureStream

final class PackedFrameDecodeTests: XCTestCase {
    /// A noisy JPEG is big enough for more than ten slices; it reaches the decoder from the packed buffer,
    /// last slice first, and one frame is shown.
    func testPackedFrameDecodes() throws {
        let width = 320, height = 240
        guard let ctx = CGContext(data: nil, width: width, height: height, bitsPerComponent: 8, bytesPerRow: 0,
                                  space: CGColorSpaceCreateDeviceRGB(),
                                  bitmapInfo: CGImageAlphaInfo.noneSkipFirst.rawValue),
              let pixels = ctx.data?.assumingMemoryBound(to: UInt8.self) else {
            throw XCTSkip("No bitmap context for the test JPEG")
        }
        var state: UInt64 = 12345
        for i in 0..<(ctx.bytesPerRow * height) {
            state = state &* 6364136223846793005 &+ 1442695040888963407
            pixels[i] = UInt8(truncatingIfNeeded: state >> 33)
        }
        let out = NSMutableData()
        guard let image = ctx.makeImage(),
              let dest = CGImageDestinationCreateWithData(out, UTType.jpeg.identifier as CFString, 1, nil) else {
            throw XCTSkip("ImageIO cannot write a JPEG here")
        }
        CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: 0.95] as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { throw XCTSkip("ImageIO cannot write a JPEG here") }
        let jpeg = out as Data
        let size = Wire.videoPayloadSize
        let count = (jpeg.count + size - 1) / size
        XCTAssertGreaterThan(count, 10)
        XCTAssertNotEqual(jpeg.count % size, 0, "the last slice should be short")

        var format: CMVideoFormatDescription?
        CMVideoFormatDescriptionCreate(allocator: nil, codecType: kCMVideoCodecType_JPEG, width: Int32(width),
                                       height: Int32(height), extensions: nil, formatDescriptionOut: &format)
        var session: VTDecompressionSession?
        if let format {
            VTDecompressionSessionCreate(allocator: nil, formatDescription: format, decoderSpecification: nil,
                                         imageBufferAttributes: nil, outputCallback: nil,
                                         decompressionSessionOut: &session)
        }
        guard let session else { throw XCTSkip("No VideoToolbox JPEG decoder on this machine") }
        VTDecompressionSessionInvalidate(session)

        let stats = StreamStats()
        let pipeline = VideoPipeline(stats: stats, upscaler: nil)
        pipeline.reset(width: width, height: height)
        pipeline.queue.sync {
            for index in stride(from: count - 1, through: 0, by: -1) {
                let slice = jpeg.subdata(in: (index * size)..<min((index + 1) * size, jpeg.count))
                slice.withUnsafeBytes { raw in
                    pipeline.handle(Wire.VideoPacket(frameID: 1, index: index, count: count,
                                                     captureMicros: 1, payload: raw))
                }
            }
        }
        pipeline.queue.sync {}
        XCTAssertEqual(stats.framesShownTotal, 1)
    }
}
