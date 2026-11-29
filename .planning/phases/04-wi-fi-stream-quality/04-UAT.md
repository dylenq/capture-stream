# Phase 4 UAT: Wi-Fi stream quality

Everything below that needs the real capture card, the real Wi-Fi link or a real window is the owner's. Items 1 to 5 are written for someone at the Linux box with the card and a Mac on the same Wi-Fi.

## Verified on this Mac (demo source, loopback, UDP 47101 and 47102 free at the time of every run)

Three scripted runs, one status line each:

- pace_evidence: exit 0. 720p60 paced: 723 complete, 15 incomplete, spread 4.30 ms (planned 4.17 ms), delay 4.6 ms, 16 frames dropped by the pacer. 720p60 unpaced: 742 complete, 0 incomplete, spread 0.70 ms, delay 0.9 ms. 1080p60 paced: 720 complete, 21 incomplete, spread 4.40 ms, delay 4.5 ms, 21 dropped by the pacer. 1080p60 unpaced: 738 complete, 0 incomplete, spread 0.60 ms, delay 0.7 ms. Pacer CPU, on minus off: +1.4 percent of one core at 720p60 and -1.6 percent at 1080p60, which is inside the noise and well under 10 percent.
- e2e-reconnect: exit 0. PASS step 1 (slow `pre_start` survived, frames flowing after 13 s), PASS step 2 (silent server noticed, `reconnecting(1)`), PASS step 2b (stream back after SIGCONT), PASS step 3 (frames flow after the server restarted, same app pid), PASS step 4 (takeover reported, no state change for 6 s). Every recorded pid was gone afterwards.
- pacing delay comparison: exit 0 (`REPORT_ONLY=1 SETTINGS=off BASE_TOML_EXTRA='pace = false' NEW_TOML_EXTRA='pace = true' ROUNDS=3 RUN_SECONDS=20 DISCARD_SECONDS=5`, same release binary on both sides, 720p60). Table: baseline (pace = false) 2 ms, new (pace = true) 6 ms, spread 0 ms, margin 3 ms, difference 4 ms, new higher in 3 of 3 rounds, in both passes. The script prints "SLOWER" because the difference is over its 3 ms margin; report-only kept the exit status at 0. This is the expected pacing cost on loopback, recorded and not gated.

Other checks: Python suite under `-X dev -W error` 191 tests, OK; `tools/smoke.sh` exit 0 with the default config (303 complete, 17 incomplete, spread 4.3 ms, delay 4.6 ms) and with `SMOKE_TOML_EXTRA='pace = false'` (321 complete, 0 incomplete, spread 0.7 ms, delay 1.1 ms); `swift build -c release`, `swift test` and `swift test --sanitize=thread`: 116 tests each, 1 skipped (the opt-in benchmark), no ThreadSanitizer warning.

The "incomplete" figures above (15 to 21 with pacing on) were recorded before the probe split its loss count: they are incomplete plus missing in today's terms. Since the split, `pace_evidence.py` shows incomplete 0 and missing 19 to 21 with pacing on, matching the server's "dropped by the pacer" count. Those are the demo ffmpeg's burst of frames in its first 100 ms, which the pacer drops whole; they are not network loss. Loopback cannot show whether pacing reduces loss on Wi-Fi; that is item 1.

What the figures mean: `incomplete` is frames of which some packets arrived but not all (packets lost on the network); `missing` is frame IDs of which no packet arrived (lost whole on the network, or dropped whole by the server's pacer); `M` in the server's stop line is the frames the pacer dropped.

## Owner items

### 1. Wi-Fi measurement on the real link

Run from the Mac, from the same spot, with no other heavy traffic, against the Linux box with the card. Quit the Capture Stream app on the Mac first: the probe binds the same UDP ports (47101 and 47102). Use two pairs: on, off, on, off.

Before you start, on the Linux box: install this branch's server (`cd server && ./install.sh`) and check `systemctl --user status capture-streamd` shows it running. `install.sh` does not overwrite an existing `~/.config/capture-stream/config.toml`, so that file will have no `pace` line. Any line you add must go above the first `[modes.…]` line; written below one it would belong to that mode, and the server now refuses to start in that case and says why in `journalctl --user -u capture-streamd -n 20`.

1. On the Linux box make sure `~/.config/capture-stream/config.toml` has no `pace` line or has `pace = true` above the first `[modes.…]` line, and run `systemctl --user restart capture-streamd`.
2. On the Mac run `python3 tools/probe.py <server> --mode 1080p60 --seconds 60` and save the whole output.
3. On the Linux box put `pace = false` above the first `[modes.…]` line, run `systemctl --user restart capture-streamd`, check `systemctl --user status capture-streamd` shows it running, and run the same probe command again from the same place. Save the output. The `video packet spread` line tells you whether the setting took effect: under 1 ms means pacing is off.
4. Repeat steps 1 to 3 once more so you have two paced and two unpaced runs.
5. Write down, for each run:
   - the `video:` line: complete, incomplete and missing frame counts, fps and Mbps;
   - the `video capture->receive delay` median;
   - the `video packet spread` line (4.2 to 4.5 ms with pacing on at 60 fps on loopback, under 1 ms with it off). A paced spread above 6 ms means the pacer thread is waking late on that machine; note it, and try `PACE_SPIN = 0.0003` in `server/capture-streamd.py` (it then yields for longer before each group, at the cost of CPU);
   - on the Linux box, the stop line for every paced run: `journalctl --user -u capture-streamd -n 20` right after the probe finishes, looking for `stopped after N frames, M dropped by the pacer`. M is frames the server dropped itself. With a real card it should be zero or a handful; a large M means the card delivers frames in clumps;
   - the server's CPU while a paced run and an unpaced run are going: `top -p $(pgrep -f capture-streamd.py)` and note the %CPU of the python process each time.

Decision rule: for each run work out the network loss. With pacing off it is incomplete plus missing. With pacing on it is incomplete plus missing minus M, because M is frames the server dropped before sending anything. (The probe counts between its first and last complete frame, so M can be one or two more than the probe's share; treat a result of minus one or two as zero.)

Pacing adds about 4 ms of video delay by design (3.7 to 4.0 ms measured on loopback), so the delay column will be higher with pacing on; that is its price, not a fault. The question is whether it buys anything:

- Network loss clearly lower with pacing on in both pairs: pacing is working. Leave it on, unless 4 ms matters more to you than those frames, in which case set `pace = false`.
- Network loss about the same, or higher: pacing costs 4 ms for nothing on your link. Set `pace = false`, and say so, because the default should then change to off.
- Network loss is zero either way: your link does not need pacing. Set `pace = false` for the lower delay.
- Added delay well above 5 ms: note the spread line and M; something is delaying the pacer.

- [ ] Item 1 done, figures written down

### 2. The card's real frame size

From the `video:` line of the probe: Mbps divided by fps gives bytes per frame (Mbps times 1,000,000, divided by 8, divided by fps); divide that by 1380 for datagrams per frame. Loopback with the demo source gives about 39 datagrams per frame at 720p60 and 65 at 1080p60; report what the card gives at 1080p60 and 720p60.

- [ ] Item 2 done, frame sizes written down

### 3. Stats overlay text fits

Open the app with a real window, connect, turn on the stats overlay and check that the loss line (`dropped 3/s, 120 total · incomplete 2/s, 80 total`) is fully visible and not cut off, at the default window size and at the smallest size you use.

- [ ] Item 3 done

### 4. Scripts to rerun when UDP 47101 and 47102 are free

None skipped in this run: all three scripts ran and exited 0 because the ports were free (checked with `lsof -nP -iUDP:47101 -iUDP:47102` before each). If a later run prints SKIP and exits 77, the owner's app is holding the ports; quit it and run these from the repository root after `cd client && swift build -c release`:

```bash
python3 server/tests/pace_evidence.py
bash client/scripts/e2e-reconnect.sh
REPORT_ONLY=1 SETTINGS=off BASE_TOML_EXTRA='pace = false' NEW_TOML_EXTRA='pace = true' \
  bash client/scripts/delay-compare.sh client/.build/release/CaptureStream client/.build/release/CaptureStream
```

A 77 is a skip, not a pass.

- [ ] Item 4 not needed, or rerun and recorded

### 5. First CI run

Done. Pull request #1, run 46281210343 on commit `8bd1e38`: `server (3.11)`, `server (3.13)` and `client` (`macos-15`, default Xcode, ThreadSanitizer step blocking) all passed.

- [x] Item 5 done

### Earlier owner follow-ups still open

The client items recorded in `.planning/phases/03-client-reliability/03-VERIFICATION.md` are unchanged by this phase and are not repeated here.
