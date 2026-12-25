import XCTest
@testable import CaptureStream

final class WireTests: XCTestCase {
    private func fixture(_ name: String) throws -> Data {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/\(name)", withExtension: "bin"))
        return try Data(contentsOf: url)
    }

    func testVideoFixtureFields() throws {
        let data = try fixture("video_packet")
        data.withUnsafeBytes { raw in
            guard let p = Wire.parseVideo(raw) else { return XCTFail("fixture rejected") }
            XCTAssertEqual(p.frameID, 0x01020304)
            XCTAssertEqual(p.index, 0x0105)
            XCTAssertEqual(p.count, 0x0209)
            XCTAssertEqual(p.captureMicros, 0x1112131415161718)
            XCTAssertEqual(Array(p.payload), [0xff, 0xd8, 0xff, 0xd9])
        }
    }

    func testAudioFixtureFields() throws {
        let data = try fixture("audio_packet")
        data.withUnsafeBytes { raw in
            guard let p = Wire.parseAudio(raw) else { return XCTFail("fixture rejected") }
            XCTAssertEqual(p.sequence, 0x0A0B0C0D)
            XCTAssertEqual(p.captureMicros, 0x2122232425262728)
            XCTAssertEqual(Array(p.samples), [0xa0, 0xa1, 0xa2, 0xa3, 0xa4, 0xa5, 0xa6, 0xa7])
        }
    }

    func testVideoTooShortRejected() throws {
        let data = try fixture("video_packet").prefix(10)
        XCTAssertNil(data.withUnsafeBytes { Wire.parseVideo($0) })
    }

    func testAudioTooShortRejected() throws {
        let data = try fixture("audio_packet").prefix(10)
        XCTAssertNil(data.withUnsafeBytes { Wire.parseAudio($0) })
    }

    func testWrongMagicRejected() throws {
        var video = try fixture("video_packet")
        video[1] = 0x41
        XCTAssertNil(video.withUnsafeBytes { Wire.parseVideo($0) })
        var audio = try fixture("audio_packet")
        audio[1] = 0x56
        XCTAssertNil(audio.withUnsafeBytes { Wire.parseAudio($0) })
    }

    func testHeaderOnlyRejected() throws {
        let video = try fixture("video_packet").prefix(Wire.videoHeaderSize)
        XCTAssertNil(video.withUnsafeBytes { Wire.parseVideo($0) })
        let audio = try fixture("audio_packet").prefix(Wire.audioHeaderSize)
        XCTAssertNil(audio.withUnsafeBytes { Wire.parseAudio($0) })
    }

    func testOneBytePayloadAccepted() throws {
        let video = try fixture("video_packet").prefix(Wire.videoHeaderSize + 1)
        XCTAssertNotNil(video.withUnsafeBytes { Wire.parseVideo($0) })
    }

    /// The slice size FrameAssembler packs by: the server's 1400-byte datagram cap minus the header.
    func testVideoPayloadSizeIs1380() {
        XCTAssertEqual(Wire.videoPayloadSize, 1380)
        XCTAssertEqual(Wire.videoPayloadSize, 1400 - Wire.videoHeaderSize)
    }
}
