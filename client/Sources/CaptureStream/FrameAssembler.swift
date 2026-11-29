import Foundation

/// Rebuilds JPEG frames from video packets. Nothing is queued: a frame is returned the moment
/// its last slice arrives, and any older frame still partial is dropped.
struct FrameAssembler {
    /// Most slices one frame may claim. The server's largest frame is a few hundred slices.
    static let maxSlices = 4096
    /// Most partial frames kept at once; with `maxSlices` this bounds memory.
    static let maxPartials = 8
    /// A frame ID this far below the last shown one (10 s at 60 fps) means the server's counter
    /// restarted or wrapped, not that a packet was late.
    static let restartGap: UInt32 = 600

    /// A finished frame, how many frame IDs were skipped since the last one returned, and how
    /// many partly received frames were given up on (evicted or superseded) since then.
    struct Completed {
        let jpeg: Data
        let captureMicros: UInt64
        let skipped: Int
        let incomplete: Int
    }

    private struct Partial {
        var slices: [Data?]
        var received = 0
        let captureMicros: UInt64
    }

    private var partials: [UInt32: Partial] = [:]
    private var lastShown: UInt32 = 0
    private var incomplete = 0

    /// Adds one packet; returns the frame if this packet completed it.
    mutating func add(_ packet: Wire.VideoPacket) -> Completed? {
        guard (1...Self.maxSlices).contains(packet.count), packet.index < packet.count else { return nil }

        // Wrapping distance from the last shown frame: 1..<2^31 is newer, anything else is not.
        let ahead = packet.frameID &- lastShown
        if ahead == 0 || ahead >= 0x8000_0000 {
            let behind = lastShown &- packet.frameID
            guard behind > Self.restartGap else { return nil }
            // The server's counter restarted: forget the old numbering and start from this packet.
            incomplete += partials.count
            partials.removeAll()
            lastShown = packet.frameID &- 1
        }

        // A slice of a frame that is older than every kept partial and not kept itself: it was evicted
        // (and counted) already, or it is a straggler. Do not re-create it.
        if partials[packet.frameID] == nil, partials.count >= Self.maxPartials,
           let oldest = partials.keys.map({ $0 &- lastShown }).min(), packet.frameID &- lastShown < oldest {
            return nil
        }

        var frame = partials[packet.frameID]
            ?? Partial(slices: Array(repeating: nil, count: packet.count), captureMicros: packet.captureMicros)
        // The stored count must equal this packet's: index was checked against the packet's count only, so a
        // packet that disagrees with the stored frame would index past the stored slices and trap (WR-01).
        guard frame.slices.count == packet.count, frame.slices[packet.index] == nil else { return nil }
        frame.slices[packet.index] = Data(packet.payload)
        frame.received += 1
        guard frame.received == frame.slices.count else {
            partials[packet.frameID] = frame
            evictOldest()
            return nil
        }

        // Complete. Every frame between the last one shown and this one is lost, including
        // any still partial, which will never be shown now.
        partials.removeValue(forKey: packet.frameID)
        let skipped = Int(packet.frameID &- lastShown &- 1)
        let superseded = partials.keys.filter { $0 &- lastShown < packet.frameID &- lastShown }
        superseded.forEach { partials.removeValue(forKey: $0) }
        let lost = incomplete + superseded.count
        incomplete = 0
        lastShown = packet.frameID

        var jpeg = Data(capacity: frame.slices.reduce(0) { $0 + ($1?.count ?? 0) })
        frame.slices.forEach { jpeg.append($0!) }
        return Completed(jpeg: jpeg, captureMicros: frame.captureMicros, skipped: skipped, incomplete: lost)
    }

    /// Keeps at most `maxPartials`, giving up on the lowest frame IDs first.
    private mutating func evictOldest() {
        while partials.count > Self.maxPartials {
            guard let oldest = partials.keys.min(by: { $0 &- lastShown < $1 &- lastShown }) else { return }
            partials.removeValue(forKey: oldest)
            incomplete += 1
        }
    }

    /// Forgets all partial frames and the last-shown ID.
    mutating func reset() {
        partials.removeAll()
        lastShown = 0
        incomplete = 0
    }
}
