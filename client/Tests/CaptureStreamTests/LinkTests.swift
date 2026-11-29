import XCTest
@testable import CaptureStream

final class LinkTests: XCTestCase {
    func testHeaderSizeLinks() {
        XCTAssertEqual(Wire.videoHeaderSize, 20)
    }

    func testFixtureLoads() throws {
        let url = try XCTUnwrap(Bundle.module.url(forResource: "Fixtures/video_packet", withExtension: "bin"))
        let data = try Data(contentsOf: url)
        let p = try XCTUnwrap(data.withUnsafeBytes { Wire.parseVideo($0) })
        XCTAssertEqual(p.frameID, 0x01020304)
        XCTAssertEqual(p.captureMicros, 0x1112131415161718)
    }
}
