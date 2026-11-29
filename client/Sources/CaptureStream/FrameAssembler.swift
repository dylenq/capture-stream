import Foundation

/// Rebuilds JPEG frames from video packets. Nothing is queued: a frame is returned the moment
/// its last slice arrives, and any older frame still partial is dropped.
struct FrameAssembler {
    /// A finished frame and how many frame IDs were skipped since the last one returned.
    struct Completed {
        let jpeg: Data
        let captureMicros: UInt64
        let skipped: Int
    }

    private struct Partial {
        var slices: [Data?]
        var received = 0
        let captureMicros: UInt64
    }

    private var partials: [UInt32: Partial] = [:]
    private var lastShown: UInt32 = 0

    /// Adds one packet; returns the frame if this packet completed it.
    mutating func add(_ packet: Wire.VideoPacket) -> Completed? {
        guard packet.frameID > lastShown, packet.index < packet.count else { return nil }
        var frame = partials[packet.frameID]
            ?? Partial(slices: Array(repeating: nil, count: packet.count), captureMicros: packet.captureMicros)
        guard frame.slices[packet.index] == nil else { return nil }
        frame.slices[packet.index] = Data(packet.payload)
        frame.received += 1
        guard frame.received == frame.slices.count else {
            partials[packet.frameID] = frame
            return nil
        }

        // Complete. Every frame between the last one shown and this one is lost, including
        // any still partial, which will never be shown now.
        partials.removeValue(forKey: packet.frameID)
        let skipped = Int(packet.frameID &- lastShown &- 1)
        partials.keys.filter { $0 < packet.frameID }.forEach { partials.removeValue(forKey: $0) }
        lastShown = packet.frameID

        var jpeg = Data(capacity: frame.slices.reduce(0) { $0 + ($1?.count ?? 0) })
        frame.slices.forEach { jpeg.append($0!) }
        return Completed(jpeg: jpeg, captureMicros: frame.captureMicros, skipped: skipped)
    }

    /// Forgets all partial frames and the last-shown ID.
    mutating func reset() {
        partials.removeAll()
        lastShown = 0
    }
}
