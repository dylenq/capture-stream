---
phase: 04-wi-fi-stream-quality
reviewed: 2026-11-29T21:20:00Z
depth: deep
files_reviewed: 17
files_reviewed_list:
  - server/capture-streamd.py
  - server/config.example.toml
  - server/tests/pace_evidence.py
  - server/tests/test_pacer.py
  - server/tests/test_pacer_child.py
  - client/Sources/CaptureStream/FrameAssembler.swift
  - client/Sources/CaptureStream/Protocol.swift
  - client/Sources/CaptureStream/StreamClient.swift
  - client/Sources/CaptureStream/StreamStats.swift
  - client/Sources/CaptureStream/VideoPipeline.swift
  - client/Sources/CaptureStream/Views.swift
  - client/scripts/delay-compare.sh
  - tools/probe.py
  - tools/smoke.sh
  - README.md
  - CLAUDE.md
  - client/Tests/CaptureStreamTests/FrameAssemblerPackedTests.swift
findings:
  critical: 0
  warning: 5
  info: 6
  total: 11
status: issues_found
---

# Phase 4: Code Review Report

**Reviewed:** 2026-11-29
**Depth:** deep
**Files Reviewed:** 17
**Status:** issues_found

## Summary

No critical findings. I found nothing that queues video, loses a descriptor or thread, or lets the client read or write out of bounds.

What I checked and found sound:
- **Reader and slot.** The reader only calls `FrameSlot.put`, which takes the condition lock for a few bytecodes. The pacer holds that lock only inside `take`. `sendmsg` runs outside every lock, so a blocked send cannot stall the reader. The slot holds at most one frame.
- **Shutdown order.** `_release` sets `stopping`, closes the slot (which also sets `wake`), ends ffmpeg, joins every thread, then closes the socket. The pacer checks `stopping` before every group. A failed start joins only threads that started.
- **`memoryview` lifetime.** The view is a `with` block around the frame `bytes`. Slices are never exported, so `release()` cannot raise `BufferError`.
- **Frame IDs and counters.** IDs are assigned by the reader before `put`, so a pacer-dropped frame is an ID gap. The client counts it as `dropped`. Counters stay on the session across an ffmpeg restart.
- **`pace_plan`.** I traced the tolerance arithmetic for burst 1 and 64, fraction 0.9, and 1 to 240 fps. Gaps are at least `MIN_PACE_GAP` (within 1e-9), and the final group is at `spread`.
- **`pace = false`.** There is no pacer thread. The bytes sent are identical. `sendmsg([header, view])` replaces `sendto(header + payload)`, and the timestamp is taken at the same point as before. The only difference is that an unused `FrameSlot` is constructed.
- **Client assembly.**
  - Offsets and sizes: `index < count <= 4096` is checked first, so `count * 1380` cannot overflow. In packed mode every non-last slice must be exactly 1380 bytes and the last 1 to 1380, so `index * 1380 + length` stays inside the buffer.
  - Fallback: `unpack()` preserves every slice already copied, including a last slice that arrived first (it uses `lastLength`). `have[]` is the single source of truth, so `received` cannot double-count.
  - Duplicates and mismatches: duplicates are ignored (first copy wins), and a count mismatch is rejected before any indexing.
  - Output: the trimmed frame contains no zero gaps.
  - Phase 3 rules: eviction, evicted memory, resync, the skip cap and the 2^32 wrap logic are untouched.
- **Test suites.** Python: 191 tests pass under `-X dev -W error`. Swift: `swift test` passes, 116 tests with 1 skipped. I did not re-run `--sanitize=thread`.

## Warnings

### WR-01: A pacer exception kills video silently, with no restart (reasoned)

**File:** `server/capture-streamd.py:455-471`
**Issue:** `_pace_loop` catches `Exception`, logs one warning and returns. The thread is gone. The reader keeps calling `slot.put`, which counts every frame as dropped. ffmpeg stays alive, so the supervisor never restarts, and the only signal is `check_frames` sending "no frames from the capture card" after 4 s. The unpaced path behaves differently: an exception in the reader closes the stream, ffmpeg exits and the supervisor restarts it.

Today the only unguarded statements are `VIDEO_HEADER.pack` and `pace_plan`. `pack` is outside the `try` in `_send_datagrams`. Nothing I could construct triggers them, because 16 MiB is about 12.2k datagrams, under the 65535 limit. The failure is latent. Any future bug in that loop turns into a frozen picture with a misleading message.
**Fix:** Move `VIDEO_HEADER.pack` inside the `try` in `_send_datagrams`. In `_pace_loop`'s `except`, call `self.slot.close()` and kill the ffmpeg group (as the reader's failure path does indirectly) so the supervisor restarts the stream instead of leaving it up with no video. For example:
```python
except Exception as e:
    log.warning("video pacer failed: %s", e)
    self.slot.close()
    self._terminate()   # same recovery as a dead reader: supervisor restarts
```

### WR-02: A stale `wake` flag turns the whole frame into a CPU spin (reasoned; not reproduced)

**File:** `server/capture-streamd.py:229-243` (`put`), `:244-253` (`take`), `:445-452` (`_wait_until`)
**Issue:** `put` sets `wake` after releasing the condition lock. `take` clears `wake` inside the lock. Interleaving: reader `put(B)` stores the item and notifies, then releases the lock. The idle pacer wakes, takes B and clears `wake`. The reader then runs `wake.set()`. Now `wake` is set, nothing is pending, and it stays set until the next `take`. For that whole frame `pace_sleep` (`wake.wait`) returns immediately.

`_wait_until` then falls into the `sleep(0)` loop for the full inter-group gap. That is a 100% CPU spin for up to `pace_fraction * interval` (4 ms by default, 15 ms at 0.9), repeatedly releasing and re-taking the GIL. The reader's `os.read` return and `put` can be delayed by up to the 5 ms GIL switch interval. Timing stays correct, so this is a CPU and GIL-latency problem and not a delay or ordering problem.

The window is narrow, because the reader normally reaches `set()` before the woken pacer gets the GIL. I ran 20,000 put/take pairs with the pacer idle in `take` and saw no stale wake. I could not reproduce it, but the interleaving is legal.
**Fix:** Make the wake and the pending test one atomic operation. Either set `wake` inside the lock in `put`, or have `_wait_until` clear `wake` and re-check `pending` itself:
```python
# in put(): inside the `with self._cond:` block
self._item = item
self._cond.notify()
self.wake.set()
```
Then `take`'s clear can never precede the matching set.

### WR-03: Hostile-sender resident memory is 12x what the doc says (reproduced)

**File:** `client/Sources/CaptureStream/FrameAssembler.swift:11-13`
**Issue:** The comment says the buffer "is address space rather than memory, and no more than the old bound if every slice were sent". The 45 MB upper bound is true. The "not resident" claim does not hold against an attacker. On Apple Silicon a page is 16 KB, and one 1380-byte slice makes its whole page resident.

I measured it (scratch `rss.swift`):
- Allocating 8 x `Data(count: 4096 * 1380)` raised RSS by 0.16 MB, so the allocation is lazy.
- Writing one byte every 12th slice (341 slices per partial, 2,728 packets in total, about 3.8 MB of payload) raised RSS by 44.96 MB.

So a LAN host can pin the full 45 MB with about 2,700 small packets. The old code held about 3.8 MB for the same traffic.

Each forged first packet also costs a 5.6 MB `calloc`/`free` plus a 4 KB `have` array, against a 32 KB array before. At a flood of distinct frame IDs with `count = 4096`, that is far more video-queue time per packet than before.

The bound is real and small enough to accept. The wording is wrong, and the per-packet cost of a flood is higher.
**Fix:** Correct the comment to "up to 45 MB resident, reachable with about 2,700 packets". Optionally allocate the packed buffer on the second slice of a frame, or cap it at the size of a plausible frame. Alternatively use a smaller `maxSlices` in packed mode and fall back to per-slice storage above it.

### WR-04: `probe.py` "incomplete" counts frames that were never sent, and the owner procedure judges pacing by it (reasoned, with evidence in 04-UAT)

**File:** `tools/probe.py:114,120`, `README.md` (Wi-Fi procedure, step 3 and 4)
**Issue:** `seen - len(complete)` is the ID span minus complete frames. It includes frames the pacer dropped whole in the slot, which no packet of ever reached the network. 04-UAT shows 15 to 21 "incomplete" frames on loopback, matching the "16 and 21 dropped by the pacer" figures exactly. The client's counter is different: it counts only frames with some but not all packets. README step 4 ("if pacing adds more than 3 ms and the incomplete count is not lower, set `pace = false`") compares probe's number.

On a real card with bursty USB delivery, frames that arrive less than a send-duration apart are dropped by the slot. With pacing on, the owner's "incomplete" then mixes Wi-Fi loss with pacer drops. The pacer-drop count is visible only in the server's stop line, which the procedure never asks the owner to read.
**Fix:** Have probe print `missing` (never seen) and `partial` (seen but incomplete) separately, as the client does. Add "also record the server's `stopped after N frames, M dropped by the pacer` line" to each run in README and 04-UAT.

### WR-05: README claims 1 to 2 percent CPU cost; the recorded figures do not support it (documentation)

**File:** `README.md` (Wi-Fi section, "it cost about 1 to 2 percent of one core")
**Issue:** 04-UAT records "+1.4 percent at 720p60 and -1.6 percent at 1080p60, inside the noise". A negative cost shows these are noise, not a measured 1 to 2 percent. The README presents them as a measured cost. The spin-length caveats in WR-02 and `PACE_SPIN` tuning are also not mentioned.
**Fix:** Say "not measurable above noise on loopback (under 2 percent of one core)".

## Info

### IN-01: Groups are not re-spaced after a late wake, which contradicts "never closer than 1 ms"

**File:** `server/capture-streamd.py:449-452,466-468`; docs in `README.md`, `server/config.example.toml`
**Issue:** Deadlines are `start + offset`, absolute. If a wake overshoots by more than the gap (a loaded Linux box, a timer-coarse VM, a long GIL wait), the next `_wait_until` sees `remaining <= 0` and returns immediately. The late group and the following ones go out back to back until the schedule is caught up. The `MIN_PACE_GAP` guarantee holds for the plan, not for what is sent. Tests inject the clock and cover this ("woke 2 ms late") but assert the catch-up as intended.
**Fix:** Either document it ("the plan never schedules closer than 1 ms; a late wake catches up") or make deadlines relative to the previous send.

### IN-02: With jittery sources the "rest of the old frame goes out at once" rule defeats pacing

**File:** `server/capture-streamd.py:445-448`
**Issue:** When a new frame arrives mid-send, every remaining group of the old frame is sent back to back. At `pace_fraction = 0.9` the pacer is busy for 90% of the interval, so a frame arriving more than 10% early (USB MJPEG cards are bursty) triggers this on every frame. That is up to 75% of a frame sent as one burst, which is the situation pacing exists to avoid, and the owner is never told how often it happens. A second arrival during the burst drops a frame.
**Fix:** Keep the behaviour, which is correct for "nothing queues". Count these early finishes (e.g. `slot.cut_short`) and include them in the stop line, so the owner can tell a good pace setting from one that is mostly bypassed. Mention in the docs that large `pace_fraction` values make this more likely.

### IN-03: README says `incomplete` is a subset of `dropped`; it is not always

**File:** `README.md` (Wi-Fi section); `FrameAssembler.swift:148,165`
**Issue:** On a counter restart or late resync, `incomplete += partials.count` runs but `lastShown` is reset, so those frames are never in `skipped`. Far-ahead forged partials that get evicted also add to `incomplete` and not `dropped`. Under honest traffic these are rare and the figure is close to a subset. The doc states it as a rule.
**Fix:** Soften to "normally part of".

### IN-04: `pace_evidence.py` can orphan ffmpeg on its fallback kill path

**File:** `server/tests/pace_evidence.py:61-64,126-129`
**Issue:** If the server ignores SIGTERM for 10 or 15 s, `p.kill()` / `server.kill()` takes out only the Python process. ffmpeg runs in its own session (`start_new_session=True`) and survives. Pids of the children are not recorded. The script's claim that it leaves nothing running is then false. `free_ports` also closes the sockets before use, a small time-of-check window on the bound ports. Its pass bands (planned spread minus 0.8 ms to plus 1.5 ms) were tuned on one machine, so the script can fail on a loaded one. It is not part of the unittest suite, so this affects only owner reruns.
**Fix:** Record `pgrep -P` children before killing, as the shell scripts do. Keep the throttled-timer skip.

### IN-05: Benchmark comment and claimed saving

**File:** `client/Tests/CaptureStreamTests/FrameAssemblerPackedTests.swift:245-246`
**Issue:** I ran the benchmark (`FRAME_BENCH=1`, debug build): packed 117 us against per-slice 186 us per 220-slice frame. That is about 0.3 us per packet saved, 0.7 percent of a 60 fps frame interval. The saving is real but small. The only per-packet additions are two extra dictionary lookups and a `have[]` write. The comment says to run with `-c release -Xswiftc -enable-testing`, but the tests above passed with a plain debug run, so the numbers shown to the owner may not be the release figures.
**Fix:** None needed. State the figure honestly in the summary.

### IN-06: Minor Python/Linux notes

**File:** `server/capture-streamd.py:288-290,449-452`
**Issue:**
- `Event.wait(timeout)` uses `sem_clockwait` (monotonic) on glibc 2.30 or later. On an older glibc it uses `CLOCK_REALTIME`, so a wall-clock step during a pace wait can stretch one group's wait. This is limited to one frame because a new frame wakes the pacer, and it is not a concern on supported systems.
- `time.sleep(0)` releases the GIL but does not call `sched_yield`, so the loop is a GIL-releasing spin. That is fine for 50 us windows but is why WR-02 matters.
- `FrameSlot()` is created when `pace = false` and never used.

**Fix:** None required; optionally create the slot only when pacing.

---

_Reviewed: 2026-11-29_
_Reviewer: Claude (gsd-code-reviewer)_
_Depth: deep_
