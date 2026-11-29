# capture-stream — low-latency HDMI capture card streaming to your Mac

**Stream a PS4, PS5, Nintendo Switch, Xbox or any HDMI source from a USB capture card on a Linux box to
a native macOS app, with about 12 ms of video delay.** Play from the couch or bed while the console stays
by the TV. Your controller stays connected to the console as usual, or, on a jailbroken PS4, connects to
the Mac and is sent to the console over the network ([controller from the Mac](#use-your-controller-from-the-mac-ps4)).

[**⬇ Download the Mac app**](https://github.com/dylenq/capture-stream/releases/latest) ·
[Website](https://dylenq.github.io/capture-stream/) ·
[Server setup](#server-setup) ·
[Try it without a capture card](#try-it-without-a-capture-card) ·
[FAQ](#faq)

![The Capture Stream Mac app streaming a 1080p60 test pattern with the stats overlay showing 60 fps and no dropped frames](docs/images/app-streaming.png)

![Diagram: console → HDMI → USB capture card → Linux server running capture-streamd → Wi-Fi/LAN → Capture Stream app on a Mac](docs/images/diagram.svg)

## Why capture-stream?

Game-streaming tools like Sunshine + Moonlight or Steam Link expect a PC running the game. With a capture
card in the middle, they end up decoding the card's video, drawing it on a screen, grabbing that screen
and encoding it again. Every step adds delay and timing jitter.

Most USB capture cards already send compressed **MJPEG** frames. capture-stream forwards those frames
**unchanged** and decodes them only once, on the Mac, with Apple's hardware JPEG decoder.

## Features

- **MJPEG passthrough**: no re-encoding on the server, about 30% of one CPU core even on an old i5.
- **Shown the moment it's decoded**: no playback clock and no frame queue, so delay can't build up.
- **Whole frames only**: a frame with a lost packet is dropped, never shown half-broken.
- **Audio in sync**: raw PCM with a ~20 ms jitter buffer that skips ahead if it ever holds more than
  60 ms, so sound never drifts behind the picture.
- **720p60, 1080p30 and 1080p60** modes, plus your own in the config.
- **MetalFX upscaling** (optional, `U`): frames are upscaled on the GPU to the window's pixel size,
  1.5×, 2×, 1440p or 4K, with optional contrast-adaptive sharpening. Sharper than the plain stretch on
  a Retina or 4K screen, for about 3–5 ms of extra video delay.
- **Settings** (`⌘,`): upscale target and sharpening, a frame-rate cap, smooth or sharp-pixel scaling,
  and a custom capture mode (any width, height and fps the card supports).
- **Live stats** overlay (press `S`): fps, Mbps, dropped frames, video and audio delay.
- **Native Mac app** (SwiftUI, Apple Silicon): full screen, remembers your server, no extra software.
- **Always-on Linux service**: starts at boot as a systemd user service, streams only while the app is
  connected, no root needed.
- **Controller from the Mac** (optional, jailbroken PS4): plug your controller into the Mac and play;
  rumble and light bar included.
- **Demo mode** to try everything without a capture card.
- Open source, MIT licensed, Python standard library on the server and no dependencies on the Mac.

## How fast is it?

Measured on a 2017 Intel i5 server with a MacroSilicon MS2109 USB capture card, streaming to an Apple
Silicon MacBook over 5 GHz Wi-Fi:

| | 720p60 | 1080p60 |
|---|---|---|
| video delay, server reads frame → decoded on the Mac | ~12 ms | 9–15 ms |
| audio delay, server reads samples → out of the speakers | ~35–50 ms | 45–62 ms |
| dropped frames | 0 | 0 |
| bandwidth | 35–55 Mbps | 70–145 Mbps |

These figures don't include the capture card's own delay (typically 1–3 frames) or your display.

The trade-off is bandwidth. MJPEG is compressed frame by frame, so the rate depends on what's on screen:

| mode | bandwidth | notes |
|---|---|---|
| 720p60 | 35–55 Mbps | the smoothest choice on most USB 2.0 cards |
| 1080p30 | 45–60 Mbps | sharper, half the motion smoothness |
| 1080p60 | 70–145 Mbps (~100 average) | sharpest; USB 2.0 cards may deliver a bit under 60 fps |

A wired server and a good 5 GHz connection on the Mac are recommended, especially for 1080p60.

## Download and install the Mac app

1. Download `Capture-Stream-<version>-macOS-arm64.zip` from the
   [latest release](https://github.com/dylenq/capture-stream/releases/latest) and unzip it.
2. Move **Capture Stream.app** to your Applications folder.
3. The app isn't notarised by Apple, so macOS blocks it the first time. Open it once, then go to
   **System Settings → Privacy & Security** and click **Open Anyway**. Or run:
   ```bash
   xattr -dr com.apple.quarantine "/Applications/Capture Stream.app"
   ```
4. Enter your server's hostname or IP, pick a mode and press **Connect**. Allow local-network access, and
   incoming connections if the firewall asks.

![The Capture Stream connect window with a server field, a mode picker (720p60, 1080p30, 1080p60) and a Connect button](docs/images/app-connect.png)

| key | action |
|---|---|
| `⌘F` / double-click | full screen |
| `Esc` | leave full screen |
| `S` | stats overlay |
| `U` | MetalFX upscaling on/off |
| `⌘,` | settings |
| `⌘D` | disconnect |
| `⌘K` | controller from the Mac on/off |

Command-line options: `--connect <host> [--mode 720p60]` connects on launch (`--mode custom` uses the
custom mode from Settings), `--controller <PS4 IP>`
turns the controller link on, `--upscale` / `--no-upscale` turns MetalFX upscaling on or off, `--show-stats` turns the overlay on, and `--log-stats` prints the stats line
every second.

The app listens on UDP ports 47101 (video) and 47102 (audio).

### Build it yourself

Requires macOS 14+ on Apple Silicon and the Xcode command-line tools.

```bash
cd client && ./make-app.sh
open "build/Capture Stream.app"
```

## Server setup

**Requirements:** Linux with systemd, Python 3.11+, ffmpeg (with v4l2 and PulseAudio input), PipeWire or
PulseAudio, and a UVC capture card that outputs MJPEG.

1. Install ffmpeg (`sudo apt install ffmpeg` on Debian/Ubuntu) and check the card:
   ```bash
   v4l2-ctl --list-devices                    # find the card, e.g. /dev/video0
   v4l2-ctl -d /dev/video0 --list-formats-ext # MJPEG sizes and frame rates
   pactl list short sources                   # the card's audio input
   ```
2. Install the service (no root needed):
   ```bash
   cd server && ./install.sh
   ```
3. Edit `~/.config/capture-stream/config.toml`: set `video_device`, `audio_source` and the modes your
   card supports, then `systemctl --user restart capture-streamd`.
4. To keep it running while you're logged out: `sudo loginctl enable-linger $USER`.

Logs: `journalctl --user -u capture-streamd -f`

### Config

| key | default | meaning |
|---|---|---|
| `listen`, `control_port` | `0.0.0.0`, `47100` | where the app connects (TCP) |
| `source` | `card` | `card`, or `demo` for a generated test pattern and tone |
| `video_device` | `/dev/video0` | V4L2 capture device |
| `audio_source` | `default` | PulseAudio/PipeWire source name |
| `default_mode` | `720p60` | mode used if the app doesn't pick one |
| `pre_start`, `post_stop` | empty | shell commands run before streaming starts / after it stops, e.g. to free the card from another program |
| `pace` | `false` | `true` spreads each frame's UDP packets over part of the frame interval instead of sending them back to back (see Wi-Fi below) |
| `pace_fraction` | `0.25` | part of the frame interval a frame is spread over: above 0, at most 0.9. It is also the most delay pacing adds |
| `pace_burst` | `4` | smallest group size, 1 to 64 packets |
| `[modes.NAME]` | `720p60`, `1080p30`, `1080p60` | `width`, `height`, `fps` offered to the app |

## Use your controller from the Mac (PS4)

Normally the controller stays paired to the console. If your PS4 runs GoldHEN, the app can instead send
the controller connected to your Mac to the console, so you only need the Mac where you play.

It works with [Control4Free](https://github.com/MoHadiShibli/Control4Free), a separate GoldHEN payload
(GPL-3.0) that adds virtual DualShock 4 controllers through the PS4's own virtual-device system, the one
Remote Play uses. They work on the home screen, at sign-in and in every game. capture-stream talks to it
over its documented network protocol and includes none of its code.

1. Install Control4Free on the PS4 by following [its installation guide](https://github.com/MoHadiShibli/Control4Free#quick-start),
   and connect the PS4 to the same network as the Mac.
2. Connect your controller to the Mac by USB or Bluetooth. DualShock 4 works best; other controllers
   macOS supports (DualSense, Xbox, …) also work, and the PS4 sees them as a DualShock 4.
3. In the app, tick **Use controller on PS4** and enter the PS4's IP address.
4. Choose your user on the PS4's *"Who's using this controller?"* screen.

The controller keeps working while the app isn't the front window, and game rumble and the light-bar
colour reach your controller. The status line and the stats overlay show its state and round-trip time;
on a home network it's typically about 5–7 ms. The app connects straight to the PS4 over WebRTC (TCP and
UDP port 4264), using macOS's built-in WebKit, and doesn't go through the capture-stream server.

### Wi-Fi

A frame is dozens of UDP packets. Sent back to back they reach the access point as one burst, and Wi-Fi
tends to drop packets from bursts; one missing packet loses the whole frame. With `pace = true` the server
sends each frame's packets in small groups spread over a quarter of the frame interval instead. It is off
by default: on the link it was measured on (1080p60, a few metres from the access point) no frames were
lost either way and pacing only added delay, so turn it on if your overlay shows incomplete frames. The price is delay: the last packet of a frame leaves up to `pace_fraction` of a frame interval
later, about 4 ms at 60 fps. The capture time is stamped when the frame is read, so the delay figure in the
app and in `tools/probe.py` now includes it. Pacing does not use a queue: if a newer frame arrives while an
older one is still being sent, the rest of the old frame goes out at once and a frame that was never started
is dropped.

Groups are at least 1 ms apart. Raising `pace_fraction` gives more, smaller groups at the cost of more
delay; `pace_burst` is only the smallest group size. Pacing runs on its own thread. On this project's
loopback test (720p60 and 1080p60) on the development Mac, the difference between pacing on and off was
within measurement noise, a few percent of one core either way (`python3 server/tests/pace_evidence.py`
prints it). To check on the Linux box, compare the server's CPU in `top` while streaming with pacing on and
with it off.

To turn pacing on, add the line `pace = true` to `~/.config/capture-stream/config.toml` above the first
`[modes.…]` line and run `systemctl --user restart capture-streamd`. In TOML a setting written after a
`[modes.…]` heading belongs to that mode, so the server refuses to start if it finds one there and says so
in `journalctl --user -u capture-streamd -n 20`.

The demo source writes 20 to 27 frames in its first 100 ms. With pacing on the server drops most of them,
so on loopback about 15 to 25 frames are missing in the first second; this is expected. The server's stop line
(`stopped after N frames, M dropped by the pacer`) shows how many.

In the stats overlay and in `--log-stats`, `dropped` counts frame numbers that were never shown, including
frames the server's pacer dropped. `incomplete` is normally part of that: frames where some packets arrived but not all.
It is only reported when the next frame completes, so it does not move during a total outage.

`tools/probe.py` counts loss over the frame IDs between its first and last complete frame, in two figures.
`incomplete` is frames of which at least one packet arrived but not all of them, which means packets lost
on the network. `missing` is frame IDs of which no packet arrived, which means a frame lost whole on the
network or one the server's pacer dropped before sending anything (the `M` in the stop line). The `video:`
line reads `video: 480 complete frames, 3 incomplete, 17 missing, 60.0 fps, 44.4 Mbps`.

To find out whether pacing helps on your link, quit the Capture Stream app on the Mac first (the probe
uses the same UDP ports), then run these from the Mac, from the same spot each time:

1. With `pace = true` set and the service restarted, run
   `python3 tools/probe.py <server> --mode 1080p60 --seconds 60` and keep the whole output.
2. Set `pace = false`, restart the service, and run the same command again. Do the pair twice (on, off,
   on, off), because Wi-Fi varies from minute to minute.
3. Compare each pair: the `video:` line's incomplete and missing counts, the `capture->receive delay`
   median, and the `video packet spread` line (4.2 to 4.5 ms with pacing on at 60 fps, under 1 ms off).
   Also read the server's stop line on the Linux box (`journalctl --user -u capture-streamd -n 20`,
   `stopped after N frames, M dropped by the pacer`) for each paced run.
4. Add incomplete and missing for each run. For a paced run take M away from that sum as well, because M is
   frames the server dropped itself, not frames the network lost; the first second of a paced run accounts for
   most of M, and M can be one or two more than the probe saw. Pacing will add about 4 ms of delay: that is
   its price. If the loss figure is clearly lower with pacing on in both pairs, pacing is earning it and you
   can leave it on. If the loss figure is not lower, leave pacing off.
5. Report the card's frame size: the `video:` Mbps divided by fps gives bytes per frame, and that divided
   by 1380 gives packets per frame.

## Try it without a capture card

The server has a demo source that streams a test pattern and a tone. It runs anywhere ffmpeg does,
including on the Mac itself:

```bash
python3 server/capture-streamd.py --demo
```

Then connect the app to `localhost` (or the machine's IP). To check a server from the command line without
the app:

```bash
python3 tools/probe.py <server> --mode 720p60
```

It connects, receives for 10 s and reports complete, incomplete and missing frames, frame rate, bandwidth,
audio gaps and delay.

## FAQ

### Can I stream my PS4 or PS5 to a MacBook with a capture card?
Yes. Connect the console's HDMI output to a USB capture card on a Linux machine (a home server or mini
PC), run `capture-streamd`, and connect with the Mac app. Turn HDCP off on the console first (PS4: *Settings → System → Enable HDCP*; PS5:
*Settings → System → HDMI → Enable HDCP*), or the card captures nothing.

### Is this a Moonlight or Sunshine alternative?
For capture cards, yes. Sunshine/Moonlight stream a computer's own screen; they can show a capture card
only by displaying it and re-encoding it, which adds delay. capture-stream sends the card's frames
straight to the Mac. If you're streaming games running *on* a PC, use Sunshine/Moonlight.

### How is this different from PS Remote Play?
Remote Play streams from the console itself and sends your controller input over the network.
capture-stream works with any HDMI device and doesn't need an account or the console's cooperation. Your
controller stays connected to the console directly, unless you use the optional
[controller from the Mac](#use-your-controller-from-the-mac-ps4) on a jailbroken PS4.

### Which capture cards work?
Any UVC (driver-free) USB capture card that outputs MJPEG, which covers most cheap HDMI-to-USB cards.
Cards with the MacroSilicon MS2109 chip are USB 2.0: they do a true 60 fps at 720p and about 57 fps at
1080p. Run `lsusb -t`: `480M` means USB 2.0, `5000M` means USB 3.0.

### Does it work on Windows or iOS?
Not yet. The server runs on Linux; the client is macOS-only (Apple Silicon). The protocol is simple and
documented below, so other clients are possible.

### Can I stream over the internet?
It's designed for a home network. MJPEG needs 35–145 Mbps, more than most internet uploads, and the
server has no authentication, so don't expose its ports to the internet.

## Troubleshooting

- **Black screen / "no frames from the capture card"**: is the source on, and is HDCP off? Cheap cards also
  sometimes freeze after a mode change; unplug and replug the card's USB cable.
- **1080p60 runs below 60 fps or drops frames**: many USB 2.0 cards deliver ~57 fps at 1080p60, and it
  needs about twice the bandwidth of 1080p30. 720p60 is usually the smoothest true-60 mode.
- **Dropped frames on Wi-Fi**: the stats overlay shows them. Move closer to the access point, use 5 GHz,
  or pick a lower mode. See Wi-Fi under Server setup for `pace` and how to measure it.
- **The picture never appears but stats show data arriving**: some cards' JPEGs aren't accepted by the
  hardware decoder; the app switches to software decoding automatically after a few frames.
- **The display sleeps mid-game, or the cursor never goes away**: while streaming, the app keeps the
  Mac display awake (like a video player) and hides the cursor after ~2.5 s without mouse movement.
  Move the mouse to bring the cursor back.

## How it works

- **Control:** TCP, one JSON object per line. The app sends `hello` (mode, UDP ports) and `ping` every
  second; the server answers `ok`, `pong` (used for the clock offset behind the delay figures) and
  `error`. Streaming stops when the connection closes or pings stop for 3 s.
  `hello` numbers (ports, width, height, fps) must be JSON integers, so a client that sends "1280" gets an
  error, and an `error` with `"fatal": true` means no stream is running.
- **Video:** ffmpeg reads the card's JPEGs with `-c:v copy`. The server splits them into ≤1400-byte UDP
  packets with a 20-byte header (frame id, packet index/count, capture time). With `pace = true` the
  packets of a frame leave in groups spread over up to a quarter of a frame interval.
- **Audio:** the same ffmpeg sends 48 kHz stereo 16-bit PCM in 5 ms UDP packets with a 16-byte header
  (sequence number, capture time).

See the header of [`server/capture-streamd.py`](server/capture-streamd.py) for the exact byte layout.

## License

[MIT](LICENSE). Not affiliated with Sony, Nintendo, Microsoft or Apple; product names are used only to
describe compatibility.
