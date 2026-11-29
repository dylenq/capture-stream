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
    /// This many frames in a row, each newer than the one before but all behind the last shown ID,
    /// mean the last shown ID is wrong (a forged or corrupt frame far ahead), not that packets are late.
    /// At 60 fps this is half a second of picture.
    static let lateResyncFrames = 30
    /// The most skipped frames one completion reports, so a jump cannot inflate the dropped counter.
    static let maxReportedSkip = 4096
    /// A partial this far ahead of the last shown frame is first in line for eviction.
    static let farAhead: UInt32 = restartGap
    /// How many evicted frame IDs are remembered so their late slices are not counted again.
    private static let evictedMemory = 16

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
        /// Value of `clock` when a slice last arrived; the smallest is the longest idle.
        var touched: UInt64 = 0
    }

    private var partials: [UInt32: Partial] = [:]
    private var lastShown: UInt32 = 0
    private var incomplete = 0
    /// Counts accepted slices; orders partials by how recently they were touched.
    private var clock: UInt64 = 0
    /// Frames given up on lately, so a late slice of one does not take a partial slot.
    private var evicted: [UInt32] = []
    private var lateRun = 0
    private var lateLast: UInt32 = 0

    /// Adds one packet; returns the frame if this packet completed it.
    mutating func add(_ packet: Wire.VideoPacket) -> Completed? {
        guard (1...Self.maxSlices).contains(packet.count), packet.index < packet.count else { return nil }

        // Wrapping distance from the last shown frame: 1..<2^31 is newer, anything else is not.
        let ahead = packet.frameID &- lastShown
        if ahead == 0 || ahead >= 0x8000_0000 {
            let behind = lastShown &- packet.frameID
            // Far behind: the server's counter restarted. Slightly behind for many frames in a row: the last
            // shown ID jumped ahead of the real stream. Either way, forget the numbering and start here.
            guard behind > Self.restartGap || noteLate(packet.frameID) else { return nil }
            incomplete += partials.count
            partials.removeAll()
            evicted.removeAll()
            lateRun = 0
            lastShown = packet.frameID &- 1
        } else {
            lateRun = 0
        }

        // A slice of a frame that was given up on already: do not let it displace a live partial.
        if partials[packet.frameID] == nil, evicted.contains(packet.frameID) { return nil }

        var frame = partials[packet.frameID]
            ?? Partial(slices: Array(repeating: nil, count: packet.count), captureMicros: packet.captureMicros)
        // The stored count must equal this packet's: index was checked against the packet's count only, so a
        // packet that disagrees with the stored frame would index past the stored slices and trap (WR-01).
        guard frame.slices.count == packet.count, frame.slices[packet.index] == nil else { return nil }
        frame.slices[packet.index] = Data(packet.payload)
        frame.received += 1
        clock &+= 1
        frame.touched = clock
        guard frame.received == frame.slices.count else {
            partials[packet.frameID] = frame
            evictExcess(keeping: packet.frameID)
            return nil
        }

        // Complete. Every frame between the last one shown and this one is lost, including
        // any still partial, which will never be shown now.
        partials.removeValue(forKey: packet.frameID)
        let skipped = Int(min(packet.frameID &- lastShown &- 1, UInt32(Self.maxReportedSkip)))
        let superseded = partials.keys.filter { $0 &- lastShown < packet.frameID &- lastShown }
        superseded.forEach { partials.removeValue(forKey: $0) }
        let lost = incomplete + superseded.count
        incomplete = 0
        lastShown = packet.frameID

        var jpeg = Data(capacity: frame.slices.reduce(0) { $0 + ($1?.count ?? 0) })
        frame.slices.forEach { jpeg.append($0!) }
        return Completed(jpeg: jpeg, captureMicros: frame.captureMicros, skipped: skipped, incomplete: lost)
    }

    /// Counts a packet that looks late. True once `lateResyncFrames` distinct frames, each newer than the
    /// previous late one, have arrived with no on-time packet between them.
    private mutating func noteLate(_ id: UInt32) -> Bool {
        if lateRun > 0 {
            let step = id &- lateLast
            guard step != 0, step < 0x8000_0000 else { return false }   // same frame again, or an older one
        }
        lateRun += 1
        lateLast = id
        return lateRun >= Self.lateResyncFrames
    }

    /// Keeps at most `maxPartials`. Partials far ahead of the last shown frame go first (a real frame is
    /// never that far ahead), then the one idle the longest. The frame just touched is never the victim.
    private mutating func evictExcess(keeping keep: UInt32) {
        while partials.count > Self.maxPartials {
            var victim: UInt32?
            var victimFar = false
            var victimTouched = UInt64.max
            for (id, partial) in partials where id != keep {
                let far = id &- lastShown > Self.farAhead
                let better = victim == nil || (far != victimFar ? far : partial.touched < victimTouched)
                if better {
                    victim = id; victimFar = far; victimTouched = partial.touched
                }
            }
            guard let victim else { return }
            partials.removeValue(forKey: victim)
            incomplete += 1
            evicted.append(victim)
            if evicted.count > Self.evictedMemory { evicted.removeFirst() }
        }
    }

    /// Forgets all partial frames and the last-shown ID.
    mutating func reset() {
        partials.removeAll()
        lastShown = 0
        incomplete = 0
        evicted.removeAll()
        lateRun = 0
    }
}
