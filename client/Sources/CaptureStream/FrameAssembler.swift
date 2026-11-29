import Foundation

/// Rebuilds JPEG frames from video packets. Nothing is queued: a frame is returned the moment
/// its last slice arrives, and any older frame still partial is dropped.
///
/// A frame is assembled in one buffer: the slices of a conforming sender (all but the last exactly
/// `Wire.videoPayloadSize` bytes) are copied to `index * videoPayloadSize` in a buffer allocated on the first
/// packet, and the frame is returned trimmed, without a copy. A slice that breaks that rule moves the frame to
/// one `Data` per slice, for good, without losing any slice already received.
///
/// Memory worst case: a forged first packet reserves `count * 1380` bytes, so 8 partials x 4096 slices x 1380
/// bytes = 45,219,840 bytes (about 45 MB). The pages are zero-filled and lazy, but one 1380-byte slice makes its
/// whole page resident (16 KB on Apple Silicon), so a sender that writes one slice in every 12 can make the
/// full 45 MB resident with about 2,700 small packets (measured: 44.96 MB). The 8-partial and 4096-packet limits
/// are what enforce that bound. Filtering packets by sender (requirement SEC-02, deferred) is what removes the
/// exposure.
///
/// Everything here runs on the video queue only; nothing takes a lock.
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

    /// A frame being received. While every slice so far has the length a conforming sender uses (all but the
    /// last exactly `Wire.videoPayloadSize` bytes, the last 1...`Wire.videoPayloadSize`), the slices are copied
    /// straight into `packed`, slice i at i * `Wire.videoPayloadSize`. The first slice that breaks that rule
    /// moves the frame, for good, to one `Data` per slice in `slices`.
    private struct Partial {
        let count: Int
        let captureMicros: UInt64
        /// `count * Wire.videoPayloadSize` bytes, or nil once the frame has fallen back to `slices`.
        var packed: Data?
        /// Empty while `packed` is in use.
        var slices: [Data?] = []
        /// Which slice indexes have arrived; the one record of that in both layouts.
        var have: [Bool]
        var received = 0
        /// Length of slice `count - 1` once it has arrived (packed layout only).
        var lastLength = 0
        /// Value of `clock` when a slice last arrived; the smallest is the longest idle.
        var touched: UInt64 = 0

        init(count: Int, captureMicros: UInt64, firstIndex: Int, firstLength: Int) {
            self.count = count
            self.captureMicros = captureMicros
            have = Array(repeating: false, count: count)
            if Self.fits(index: firstIndex, count: count, length: firstLength) {
                packed = Data(count: count * Wire.videoPayloadSize)
            } else {
                slices = Array(repeating: nil, count: count)
            }
        }

        var isPacked: Bool { packed != nil }

        static func fits(index: Int, count: Int, length: Int) -> Bool {
            index == count - 1 ? (1...Wire.videoPayloadSize).contains(length) : length == Wire.videoPayloadSize
        }

        /// Stores one slice; false for a duplicate (nothing changes, the first copy wins).
        mutating func store(index: Int, payload: UnsafeRawBufferPointer) -> Bool {
            guard !have[index] else { return false }
            if packed != nil, Self.fits(index: index, count: count, length: payload.count) {
                let offset = index * Wire.videoPayloadSize
                packed!.withUnsafeMutableBytes {
                    $0.baseAddress!.advanced(by: offset).copyMemory(from: payload.baseAddress!, byteCount: payload.count)
                }
                if index == count - 1 { lastLength = payload.count }
            } else {
                unpack()
                slices[index] = Data(payload)
            }
            have[index] = true
            received += 1
            return true
        }

        /// Leaves the packed layout, keeping every slice already copied.
        private mutating func unpack() {
            guard let flat = packed else { return }
            slices = Array(repeating: nil, count: count)
            for i in 0..<count where have[i] {
                let start = i * Wire.videoPayloadSize
                slices[i] = flat.subdata(in: start..<(start + (i == count - 1 ? lastLength : Wire.videoPayloadSize)))
            }
            packed = nil
        }

        /// The finished JPEG. Call only when every slice has arrived.
        func joined() -> Data {
            if let flat = packed { return flat.prefix((count - 1) * Wire.videoPayloadSize + lastLength) }
            var jpeg = Data(capacity: slices.reduce(0) { $0 + ($1?.count ?? 0) })
            slices.forEach { jpeg.append($0!) }
            return jpeg
        }
    }

    /// Completed frames by the layout they were assembled in. Read by tests; plain integers, video queue only.
    private(set) var packedFrames = 0
    private(set) var fallbackFrames = 0

    /// Whether the partial frame `frameID` is in the single-buffer layout; nil when there is no such partial.
    func isPacked(_ frameID: UInt32) -> Bool? { partials[frameID]?.isPacked }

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

        // The stored count must equal this packet's: index was checked against the packet's count only, so a
        // packet that disagrees with the stored frame would index past the stored slices and trap (WR-01).
        if let stored = partials[packet.frameID]?.count, stored != packet.count { return nil }
        // Mutate the partial where it lives. Copying it out first would leave two references to its buffer and
        // make the next write copy the whole frame, once per packet.
        let accepted = partials[packet.frameID, default: Partial(
            count: packet.count, captureMicros: packet.captureMicros,
            firstIndex: packet.index, firstLength: packet.payload.count)]
            .store(index: packet.index, payload: packet.payload)
        guard accepted else { return nil }
        clock &+= 1
        partials[packet.frameID]!.touched = clock
        guard partials[packet.frameID]!.received == packet.count else {
            evictExcess(keeping: packet.frameID)
            return nil
        }

        // Complete. Every frame between the last one shown and this one is lost, including
        // any still partial, which will never be shown now.
        let frame = partials.removeValue(forKey: packet.frameID)!   // moves it out: the only reference
        if frame.isPacked { packedFrames += 1 } else { fallbackFrames += 1 }
        let skipped = Int(min(packet.frameID &- lastShown &- 1, UInt32(Self.maxReportedSkip)))
        let superseded = partials.keys.filter { $0 &- lastShown < packet.frameID &- lastShown }
        superseded.forEach { partials.removeValue(forKey: $0) }
        let lost = incomplete + superseded.count
        incomplete = 0
        lastShown = packet.frameID

        return Completed(jpeg: frame.joined(), captureMicros: frame.captureMicros, skipped: skipped, incomplete: lost)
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
