import Foundation
import os

/// Thread-safe counters fed by the receive queues; `snapshot()` is read once a second.
final class StreamStats {
    struct Snapshot {
        var fps = 0.0
        var mbps = 0.0
        var droppedLastSecond = 0
        var droppedTotal = 0
        /// Frames of which some packets arrived but never all, given up on in the last second.
        var incompleteLastSecond = 0
        var incompleteTotal = 0
        var videoDelayMs: Double?
        var audioDelayMs: Double?
        var audioGaps = 0
        var audioSkips = 0
        /// Round trip of the newest ping/pong on the control channel, which tells a bad link from a slow client.
        var rttMs: Double?
    }

    private let lock = OSAllocatedUnfairLock()
    private var clockOffsetMicros = 0.0 // server clock minus ours
    private var videoBytes = 0
    private var framesShown = 0
    private var shownTotal = 0
    private var dropped = 0
    private var droppedTotal = 0
    private var incomplete = 0
    private var incompleteTotal = 0
    private var videoDelays: [Double] = []
    private var audioDelays: [Double] = []
    private var audioGaps = 0
    private var audioSkips = 0
    private var rttMs: Double?
    private var lastSnapshot = Date()

    /// Frames shown since the session began; unlike the per-second counters, `snapshot` does not clear it.
    var framesShownTotal: Int { locked { shownTotal } }
    func setClockOffset(micros: Double) { locked { clockOffsetMicros = micros } }
    /// The newest pong's round trip, not the best one, so it rises when the link degrades.
    func setRTT(ms: Double) { locked { rttMs = ms } }
    func addVideoBytes(_ n: Int) { locked { videoBytes += n } }
    func addDroppedFrames(_ n: Int) { guard n > 0 else { return }; locked { dropped += n; droppedTotal += n } }
    func addIncompleteFrames(_ n: Int) { guard n > 0 else { return }; locked { incomplete += n; incompleteTotal += n } }
    func addAudioGap() { locked { audioGaps += 1 } }
    func addAudioSkip() { locked { audioSkips += 1 } }

    func frameShown(captureMicros: UInt64, at now: Double = nowMicros()) {
        locked {
            framesShown += 1
            shownTotal += 1
            videoDelays.append(delayMs(captureMicros, now: now))
        }
    }

    func audioReceived(captureMicros: UInt64) {
        locked { audioDelays.append(delayMs(captureMicros)) }
    }

    func reset(now: Date = Date()) {
        locked {
            videoBytes = 0; framesShown = 0; shownTotal = 0; dropped = 0; droppedTotal = 0; rttMs = nil
            incomplete = 0; incompleteTotal = 0
            videoDelays.removeAll(); audioDelays.removeAll(); audioGaps = 0; audioSkips = 0
            lastSnapshot = now
        }
    }

    func snapshot(now: Date = Date()) -> Snapshot {
        locked {
            let seconds = max(now.timeIntervalSince(lastSnapshot), 0.001)
            let s = Snapshot(fps: Double(framesShown) / seconds,
                             mbps: Double(videoBytes) * 8 / seconds / 1_000_000,
                             droppedLastSecond: dropped, droppedTotal: droppedTotal,
                             incompleteLastSecond: incomplete, incompleteTotal: incompleteTotal,
                             videoDelayMs: median(videoDelays), audioDelayMs: median(audioDelays),
                             audioGaps: audioGaps, audioSkips: audioSkips, rttMs: rttMs)
            lastSnapshot = now
            videoBytes = 0; framesShown = 0; dropped = 0; incomplete = 0
            videoDelays.removeAll(keepingCapacity: true); audioDelays.removeAll(keepingCapacity: true)
            return s
        }
    }

    /// Caller holds the lock.
    private func delayMs(_ captureMicros: UInt64, now: Double = nowMicros()) -> Double {
        (now + clockOffsetMicros - Double(captureMicros)) / 1000
    }

    private func median(_ values: [Double]) -> Double? {
        guard !values.isEmpty else { return nil }
        return values.sorted()[values.count / 2]
    }

    private func locked<T>(_ body: () -> T) -> T {
        lock.withLockUnchecked { body() }
    }
}

extension StreamStats.Snapshot {
    /// The loss line of the overlay: frames never shown, then frames lost to missing packets.
    var lossText: String {
        "dropped \(droppedLastSecond)/s, \(droppedTotal) total \u{00B7} "
            + "incomplete \(incompleteLastSecond)/s, \(incompleteTotal) total"
    }

    /// The `--log-stats` line. client/scripts/delay-compare.sh reads ` video NNms` and e2e-reconnect.sh reads the
    /// first two fields (`fps`, a number), so `fps` stays first and new fields go at the end, after `metalfx`.
    var logLine: String { logLine(metalfx: nil) }

    /// The same line with the upscale status (`metalfx 1920x1080 -> 3840x2160`) before the final `rtt` field.
    func logLine(metalfx: String?) -> String {
        String(format: "fps %.1f  mbps %.1f  dropped %d (%d total)  incomplete %d (%d total)  video %@  audio %@  gaps %d  skips %d",
               fps, mbps, droppedLastSecond, droppedTotal, incompleteLastSecond, incompleteTotal,
               videoDelayMs.map { String(format: "%.0fms", $0) } ?? "-",
               audioDelayMs.map { String(format: "%.0fms", $0) } ?? "-",
               audioGaps, audioSkips)
            + (metalfx.map { "  metalfx \($0)" } ?? "")
            + "  rtt " + (rttMs.map { String(format: "%.0fms", $0) } ?? "-")
    }
}
