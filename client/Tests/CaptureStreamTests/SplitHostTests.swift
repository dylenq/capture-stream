import XCTest
import Network
@testable import CaptureStream

@MainActor
final class SplitHostTests: XCTestCase {
    private func check(_ input: String, _ host: String, _ port: UInt16,
                       file: StaticString = #filePath, line: UInt = #line) {
        let (h, p) = StreamClient.split(input)
        XCTAssertEqual(h, host, file: file, line: line)
        XCTAssertEqual(p.rawValue, port, file: file, line: line)
    }

    func testPlainHost() { check("host", "host", 47100) }
    func testHostAndPort() { check("host:1234", "host", 1234) }
    func testBracketedIPv6WithDefaultPort() { check("[::1]", "[::1]", 47100) }
    func testBracketedIPv6WithPort() {
        check("[::1]:47100", "[::1]", 47100)
        check("[::1]:5", "[::1]", 5)
    }
    func testPortOutOfRangeFallsBack() { check("host:99999", "host:99999", 47100) }
}
