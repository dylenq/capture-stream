#!/usr/bin/env python3
"""capture-streamd: stream a UVC HDMI capture card to a capture-stream client with minimal delay.

The card's MJPEG frames are forwarded unchanged (no re-encode); audio is sent as raw PCM.
A client connects over TCP, says which mode and UDP ports it wants, and keeps pinging;
streaming stops as soon as it disconnects or goes quiet.

Wire format (all integers big-endian):
  control  TCP, one JSON object per line, both directions
  video    UDP packets: "CV" ver flags frame_id:u32 index:u16 count:u16 capture_us:u64 + JPEG slice
  audio    UDP packets: "CA" ver flags seq:u32 capture_us:u64 + 5 ms of s16le 48 kHz stereo PCM
The video capture_us is taken when the frame is read from ffmpeg, before pacing, so every delay figure the
client and tools/probe.py report includes the time spent pacing (up to pace_fraction of a frame interval).
The wire format itself is unchanged by pacing.

Python 3.11+, standard library only. Needs ffmpeg with v4l2 and pulse input.
"""
import argparse
import asyncio
import collections
import json
import logging
import os
import signal
import socket
import struct
import sys
import subprocess
import threading
import time
import tomllib
import weakref
from pathlib import Path

PROTOCOL_VERSION = 1
VIDEO_HEADER = struct.Struct("!2sBBIHHQ")  # 20 bytes
AUDIO_HEADER = struct.Struct("!2sBBIQ")  # 16 bytes
MAX_DATAGRAM = 1400
VIDEO_PAYLOAD = MAX_DATAGRAM - VIDEO_HEADER.size
AUDIO_CHUNK = 960  # 5 ms of 48 kHz stereo s16le
AUDIO_CHUNK_SECONDS = 0.005
PING_TIMEOUT = 3.0
NO_FRAMES_TIMEOUT = 4.0
SOI = b"\xff\xd8\xff"
EOI = b"\xff\xd9"
FFMPEG = "ffmpeg"
MAX_FRAME_BUFFER = 16 * 1024 * 1024  # a frame that never ends must not grow the buffer without bound
HOOK_TIMEOUT = 15.0
KILL_WAIT = 5.0  # longest to wait for a child to disappear after SIGKILL before abandoning it
SEND_TIMEOUT = 2.0  # longest any control send may wait on a client before that client is dropped
RESTART_DELAYS = (1.0, 2.0, 4.0)  # wait before each ffmpeg restart inside RESTART_WINDOW
RESTART_WINDOW = 60.0
STDERR_LINES = 10  # trailing ffmpeg stderr lines kept for the log
MIN_SIZE, MAX_SIZE = 160, 4096  # custom and configured mode width/height limits
MIN_FPS, MAX_FPS = 1, 240
MIN_PACE_GAP = 0.001  # shortest wait between two datagram groups; a shorter one cannot be honoured
# How long before a group's deadline the pacer stops sleeping and yields instead. Kept short: with
# groups at least MIN_PACE_GAP apart, waking a little late does not matter, and yielding for 0.3 ms
# per group cost a tenth of a core at 1080p60.
PACE_SPIN = 0.00005

DEFAULT_CONFIG = {
    "listen": "0.0.0.0",
    "control_port": 47100,
    "source": "card",
    "video_device": "/dev/video0",
    "audio_source": "default",
    "default_mode": "720p60",
    "pace": False,
    "pace_fraction": 0.25,
    "pace_burst": 4,
    "pre_start": "",
    "post_stop": "",
    "modes": {
        "720p60": {"width": 1280, "height": 720, "fps": 60},
        "1080p30": {"width": 1920, "height": 1080, "fps": 30},
        "1080p60": {"width": 1920, "height": 1080, "fps": 60},
    },
}

log = logging.getLogger("capture-streamd")


class ConfigError(Exception):
    """The configuration cannot be used; the message is shown to the operator as one line."""


def is_int(v):
    """True for a real integer. bool is rejected on purpose."""
    return type(v) is int


def valid_port(v):
    return is_int(v) and 1 <= v <= 65535


def validate_config(config):
    """Raise ConfigError for anything that would break the server later. Never raises anything else."""
    if not valid_port(config.get("control_port")):
        raise ConfigError("control_port must be a whole number from 1 to 65535")
    for key in ("listen", "video_device", "audio_source", "pre_start", "post_stop"):
        if type(config.get(key)) is not str:
            raise ConfigError(f"{key} must be a string")
    if config.get("source") not in ("card", "demo"):
        raise ConfigError('source must be "card" or "demo"')
    modes = config.get("modes")
    if type(modes) is not dict:
        raise ConfigError("modes must be a table of [modes.<name>] tables")
    for name, mode in modes.items():
        if type(mode) is not dict:
            raise ConfigError(f"mode {name}: must be a table with width, height and fps")
        extra = sorted(set(mode) - {"width", "height", "fps"})
        if extra:
            # A top-level key written after a [modes.*] table belongs to that table in TOML and would
            # be ignored without a word, for example a "pace = false" added at the end of the file.
            raise ConfigError(f"mode {name}: unknown key {extra[0]}; server settings such as pace must "
                              f"come before the first [modes.*] table")
        if not all(is_int(mode.get(k)) for k in ("width", "height", "fps")):
            raise ConfigError(f"mode {name}: width, height and fps must be whole numbers")
        if not (MIN_SIZE <= mode["width"] <= MAX_SIZE and MIN_SIZE <= mode["height"] <= MAX_SIZE
                and MIN_FPS <= mode["fps"] <= MAX_FPS):
            raise ConfigError(f"mode {name}: width/height must be {MIN_SIZE}-{MAX_SIZE} "
                              f"and fps {MIN_FPS}-{MAX_FPS}")
    default = config.get("default_mode")
    if type(default) is not str or default not in modes:
        raise ConfigError(f"default_mode {default!r} is not a defined mode")
    if type(config.get("pace")) is not bool:
        raise ConfigError("pace must be true or false")
    fraction = config.get("pace_fraction")
    if type(fraction) not in (int, float) or not 0 < fraction <= 0.9:  # nan fails both comparisons
        raise ConfigError("pace_fraction must be a number above 0 and at most 0.9")
    burst = config.get("pace_burst")
    if not is_int(burst) or not 1 <= burst <= 64:
        raise ConfigError("pace_burst must be a whole number from 1 to 64")


def load_config(path):
    config = dict(DEFAULT_CONFIG)
    # dict() above is shallow; copy modes so a config load never mutates DEFAULT_CONFIG.
    config["modes"] = dict(DEFAULT_CONFIG["modes"])
    if path and Path(path).exists():
        with open(path, "rb") as f:
            loaded = tomllib.load(f)
        modes = loaded.pop("modes", None)
        config.update(loaded)
        if type(modes) is dict:
            config["modes"].update(modes)  # listed modes add to the built-ins; same name replaces
        elif modes is not None:
            config["modes"] = modes  # not a table: validate_config reports it
        log.info("loaded config %s", path)
    else:
        log.info("no config at %s, using defaults", path)
    return config


def split_frames(buf):
    """Remove and return every complete JPEG in buf; leave the unfinished remainder."""
    frames = []
    while True:
        start = buf.find(SOI)
        if start < 0:
            del buf[:max(0, len(buf) - 2)]
            break
        if start:
            del buf[:start]
        end = buf.find(EOI, 3)
        next_start = buf.find(SOI, 3)
        if end >= 0 and (next_start < 0 or end < next_start):
            frame_end = end + 2
        elif next_start >= 0:
            frame_end = next_start
        else:
            break
        frames.append(bytes(buf[:frame_end]))
        del buf[:frame_end]
    return frames


def now_us():
    return int(time.time() * 1_000_000)


def pace_plan(count, frame_interval, fraction, burst):
    """When to send each datagram of one frame: a list of (first_index, last_index_exclusive, offset_seconds).

    Datagrams go out in groups of `burst`; group k starts k * gap after the first and the last group
    starts exactly fraction * frame_interval after it. A frame of `burst` datagrams or fewer is one
    group at offset 0. Groups are never closer than MIN_PACE_GAP: when that would happen they get
    bigger (fewer, evenly spaced) instead of the gaps getting shorter."""
    if count <= 0:
        return []
    spread = fraction * frame_interval
    size = burst
    groups = -(-count // size)
    if groups > 1 and spread / (groups - 1) < MIN_PACE_GAP * (1 - 1e-9):
        most = int(spread / MIN_PACE_GAP * (1 + 1e-9)) + 1  # most groups whose gaps all reach the minimum
        size = -(-count // max(most, 1))
        groups = -(-count // size)
    if groups == 1:
        return [(0, count, 0.0)]
    gap = spread / (groups - 1)
    return [(k * size, min((k + 1) * size, count), k * gap) for k in range(groups)]


class FrameSlot:
    """Room for one frame waiting for the pacer. The newest wins: a frame still waiting when the next
    one arrives is dropped whole and counted, so nothing is ever queued behind a frame. `wake` is set by
    put and close; the pacer sleeps on it, so a new frame or a stop ends a wait between groups."""

    def __init__(self):
        self._cond = threading.Condition()
        self._item = None
        self._closed = False
        self.dropped = 0
        self.wake = threading.Event()

    @property
    def pending(self):
        """True while a frame waits. A plain read: the pacer polls it between groups, so it takes no lock."""
        return self._item is not None

    def put(self, item):
        with self._cond:
            if self._closed:
                return
            if self._item is not None:
                self.dropped += 1
            self._item = item
            self._cond.notify()
            self.wake.set()  # under the lock, so take's clear can never land between the store and this set

    def take(self):
        """Block for the waiting frame; None once closed."""
        with self._cond:
            while self._item is None and not self._closed:
                self._cond.wait()
            if self._closed:
                return None
            item, self._item = self._item, None
            self.wake.clear()
            return item

    def clear_stale_wake(self):
        """Clear `wake` if it is set with no frame waiting and the slot open: a wake nobody is owed. True if
        it was stale. A put or a close racing this call leaves the flag set, because both set it under the lock."""
        with self._cond:
            if self._item is None and not self._closed and self.wake.is_set():
                self.wake.clear()
                return True
            return False

    def close(self):
        with self._cond:
            self._closed = True
            self._item = None
            self._cond.notify_all()
            self.wake.set()


class Counters:
    """Packet numbering shared by successive Streamers of one session, so a restart keeps counting."""

    def __init__(self):
        self.frame_id = 0
        self.audio_seq = 0


def with_reason(prefix, reason):
    """prefix, or "prefix: reason" when there is a reason to give."""
    return f"{prefix}: {reason}" if reason else prefix


class Streamer:
    """One streaming session: an ffmpeg process plus a sender thread per stream."""

    def __init__(self, config, mode, client_ip, video_port, audio_port, counters=None):
        self.config = config
        self.mode = mode
        self.video_addr = (client_ip, video_port)
        self.audio_addr = (client_ip, audio_port)
        self.counters = counters if counters is not None else Counters()
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4 * 1024 * 1024)
        self.proc = None
        self.threads = []  # started threads only
        self.stopping = threading.Event()
        self.frames_sent = 0
        self.last_frame_time = 0.0
        self.started_at = time.monotonic()
        self.stderr_tail = collections.deque(maxlen=STDERR_LINES)
        self.buffer_peak = 0
        self._stderr_thread = None
        self._warned = set()  # one warning per stream and kind
        self.pace = config.get("pace", DEFAULT_CONFIG["pace"])
        self.slot = FrameSlot()
        # Test seams for the pacer: a clock, a wait that a new frame or a stop interrupts, and a yield.
        # The yield must release the GIL, or the reader thread starves behind the pacer's spin.
        self.clock = time.perf_counter
        self.pace_sleep = self.slot.wake.wait
        self.pace_yield = lambda: time.sleep(0)

    def _warn_once(self, kind, message, *args):
        if kind not in self._warned:
            self._warned.add(kind)
            log.warning(message, *args)

    def _inputs(self):
        """ffmpeg input and video-codec arguments for the configured source."""
        m = self.mode
        size = f"{m['width']}x{m['height']}"
        if self.config["source"] == "demo":
            # Generated test pattern and tone, encoded to MJPEG like a capture card would send.
            return [
                "-re", "-f", "lavfi", "-i", f"testsrc2=size={size}:rate={m['fps']}",
                "-re", "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000",
            ], ["-c:v", "mjpeg", "-q:v", "4", "-pix_fmt", "yuvj420p"]
        return [
            "-thread_queue_size", "32",
            "-f", "v4l2", "-input_format", "mjpeg", "-video_size", size, "-framerate", str(m["fps"]),
            "-i", self.config["video_device"],
            "-thread_queue_size", "64", "-f", "pulse", "-fragment_size", str(AUDIO_CHUNK),
            "-i", self.config["audio_source"],
        ], ["-c:v", "copy"]

    def _command(self, audio_w):
        inputs, video_codec = self._inputs()
        return [
            FFMPEG, "-hide_banner", "-loglevel", "error", "-nostdin", "-fflags", "nobuffer",
            *inputs,
            "-map", "0:v", *video_codec, "-flush_packets", "1", "-f", "mjpeg", "pipe:1",
            "-map", "1:a", "-c:a", "pcm_s16le", "-ar", "48000", "-ac", "2",
            "-flush_packets", "1", "-f", "s16le", f"pipe:{audio_w}",
        ]

    def start(self):
        audio_r = audio_w = audio_stream = None
        handed = []  # streams a started reader thread now owns and closes
        try:
            audio_r, audio_w = os.pipe()
            cmd = self._command(audio_w)
            log.info("starting ffmpeg: %s", " ".join(cmd))
            self.proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         pass_fds=(audio_w,), start_new_session=True)
            os.close(audio_w)
            audio_w = None
            audio_stream = os.fdopen(audio_r, "rb", buffering=0)
            audio_r = None
            for target, stream in ((self._video_loop, self.proc.stdout),
                                   (self._audio_loop, audio_stream),
                                   (self._stderr_loop, self.proc.stderr)):
                t = threading.Thread(target=target, args=(stream,), daemon=True)
                t.start()
                handed.append(stream)
                self.threads.append(t)
                if target == self._stderr_loop:
                    self._stderr_thread = t
            if self.pace:
                t = threading.Thread(target=self._pace_loop, daemon=True)
                t.start()
                self.threads.append(t)
        except BaseException:
            for fd in (audio_r, audio_w):
                if fd is not None:
                    os.close(fd)
            self._release()
            for stream in (self.proc.stdout, self.proc.stderr) if self.proc else ():
                if stream not in handed:
                    stream.close()
            if audio_stream is not None and audio_stream not in handed:
                audio_stream.close()
            raise

    def _terminate(self):
        """End the ffmpeg process group and reap it. Safe to call again."""
        p = self.proc
        if p is None:
            return
        if p.poll() is None:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
            try:
                p.wait(timeout=3)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(p.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                try:
                    p.wait(timeout=KILL_WAIT)  # a process stuck in the kernel can outlive SIGKILL
                except subprocess.TimeoutExpired:
                    log.error("ffmpeg pid %d did not exit after SIGKILL; abandoning it", p.pid)

    def _release(self):
        # Order matters: the readers close their own descriptors when ffmpeg dies; the socket
        # goes last so no sender thread is still in sendmsg when it closes.
        self.stopping.set()
        self.slot.close()  # wake the pacer now: it must not send while ffmpeg is being ended
        self._terminate()
        for t in self.threads:
            t.join(timeout=2)
        self.sock.close()

    def stop(self):
        self._release()
        if self.pace:
            log.info("stopped after %d frames, %d dropped by the pacer", self.frames_sent, self.slot.dropped)
        else:
            log.info("stopped after %d frames", self.frames_sent)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def wait_exit(self):
        """Block until ffmpeg exits and its stderr is fully read; return the exit code."""
        code = self.proc.wait()
        if self._stderr_thread is not None:
            self._stderr_thread.join(timeout=2)
        return code

    def last_stderr(self):
        return self.stderr_tail[-1] if self.stderr_tail else ""

    def _send_datagrams(self, frame_id, view, captured, count, first, last):
        """Send datagrams first..last-1 of one frame; False after a send error (the rest is abandoned)."""
        for index in range(first, last):
            header = VIDEO_HEADER.pack(b"CV", PROTOCOL_VERSION, 0, frame_id, index, count, captured)
            try:
                self.sock.sendmsg([header, view[index * VIDEO_PAYLOAD:(index + 1) * VIDEO_PAYLOAD]], (),
                                  0, self.video_addr)
            except Exception as e:
                self._warn_once("video send", "video send failed: %s", e)
                return False
        return True

    def _frame_sent(self):
        self.frames_sent += 1
        self.last_frame_time = time.monotonic()

    def _send_frame(self, frame_id, frame, captured=None):
        """Send one whole frame back to back (the unpaced path)."""
        if captured is None:
            captured = now_us()
        count = (len(frame) + VIDEO_PAYLOAD - 1) // VIDEO_PAYLOAD
        with memoryview(frame) as view:
            if self._send_datagrams(frame_id, view, captured, count, 0, count):
                self._frame_sent()

    def _wait_until(self, deadline):
        """Wait for a group's time: one sleep to it (less PACE_SPIN), then yield if it has not passed. Returns early
        when stop is set or a newer frame is waiting, so the rest of this frame then goes out at once. A wake with
        no newer frame and no stop is stale: it is cleared and the sleep resumes, once, so a stale flag cannot
        turn the wait into a spin."""
        for _ in range(2):  # a stale wake can occur once per wait; a sleep that cannot advance a clock cannot loop
            if self.slot.pending or self.stopping.is_set():
                return
            remaining = deadline - self.clock()
            if remaining <= PACE_SPIN:
                break
            self.pace_sleep(remaining - PACE_SPIN)
            if not self.slot.clear_stale_wake():
                break
        while self.clock() < deadline:
            if self.slot.pending or self.stopping.is_set():
                return
            self.pace_yield()

    def _pace_loop(self):
        """The only video sender when pacing is on. Never queues: it takes the one waiting frame, and a
        frame that is late is finished without gaps (a newer frame waiting) or was dropped whole by the slot."""
        interval = 1.0 / self.mode["fps"]
        fraction = self.config.get("pace_fraction", DEFAULT_CONFIG["pace_fraction"])
        burst = self.config.get("pace_burst", DEFAULT_CONFIG["pace_burst"])
        try:
            while not self.stopping.is_set():
                item = self.slot.take()
                if item is None:
                    break
                frame_id, captured, frame = item
                count = (len(frame) + VIDEO_PAYLOAD - 1) // VIDEO_PAYLOAD
                start = self.clock()
                sent = True
                with memoryview(frame) as view:  # held until the frame's last datagram is out
                    for first, last, offset in pace_plan(count, interval, fraction, burst):
                        if offset:
                            self._wait_until(start + offset)
                        if self.stopping.is_set() or not self._send_datagrams(
                                frame_id, view, captured, count, first, last):
                            sent = False
                            break
                if sent:
                    self._frame_sent()
        except Exception:
            log.exception("video pacer failed")
            self._end_after_pacer_failure()

    def _end_after_pacer_failure(self):
        """The pacer is gone, so no video can leave while ffmpeg runs on. Kill ffmpeg's process group so the
        supervisor sees an exit and restarts the stream. This thread must not join itself or wait on a lock
        _release holds, so it only signals; _release reaps. A stop already in progress is ending ffmpeg."""
        if self.stopping.is_set():
            return
        self.slot.close()  # the reader's puts are ignored from here, and nothing waits on the dead pacer
        p = self.proc
        if p is None or p.poll() is not None:  # already reaped: its pid may belong to someone else by now
            return
        try:
            os.killpg(p.pid, signal.SIGKILL)  # ffmpeg is its own group leader (start_new_session)
        except (ProcessLookupError, PermissionError):
            pass

    def _video_loop(self, stream):
        # ffmpeg writes the card's JPEGs back to back. A frame ends at its EOI marker, which
        # can't occur inside JPEG data; some cards omit it, so the next SOI also ends a frame.
        buf = bytearray()
        try:
            fd = stream.fileno()
            while not self.stopping.is_set():
                chunk = os.read(fd, 262144)
                if not chunk:
                    break
                buf += chunk
                self.buffer_peak = max(self.buffer_peak, len(buf))
                for frame in split_frames(buf):
                    self.counters.frame_id = (self.counters.frame_id + 1) & 0xFFFFFFFF
                    if self.pace:
                        self.slot.put((self.counters.frame_id, now_us(), frame))
                    else:
                        self._send_frame(self.counters.frame_id, frame)
                if len(buf) > MAX_FRAME_BUFFER:
                    buf.clear()
                    self._warn_once("overflow", "no JPEG frame boundary in %d bytes; discarding",
                                    MAX_FRAME_BUFFER)
        except Exception as e:
            log.warning("video reader failed: %s", e)
        finally:
            stream.close()
        log.info("video stream ended")

    def _audio_loop(self, stream):
        buf = bytearray()
        try:
            fd = stream.fileno()
            while not self.stopping.is_set():
                chunk = os.read(fd, 65536)
                if not chunk:
                    break
                buf += chunk
                read_at = now_us()
                chunks = len(buf) // AUDIO_CHUNK
                for i in range(chunks):
                    # the newest chunk was captured ~5 ms before it was read; older ones earlier still
                    captured = read_at - int((chunks - i) * AUDIO_CHUNK_SECONDS * 1_000_000)
                    self.counters.audio_seq = (self.counters.audio_seq + 1) & 0xFFFFFFFF
                    header = AUDIO_HEADER.pack(b"CA", PROTOCOL_VERSION, 0, self.counters.audio_seq, captured)
                    try:
                        self.sock.sendto(header + bytes(buf[i * AUDIO_CHUNK:(i + 1) * AUDIO_CHUNK]),
                                         self.audio_addr)
                    except Exception as e:
                        self._warn_once("audio send", "audio send failed: %s", e)
                del buf[:chunks * AUDIO_CHUNK]
        except Exception as e:
            log.warning("audio reader failed: %s", e)
        finally:
            stream.close()
        log.info("audio stream ended")

    def _stderr_loop(self, stream):
        try:
            for raw in iter(stream.readline, b""):
                line = raw.decode("utf-8", errors="replace").strip()
                if line:
                    self.stderr_tail.append(line)
                    log.warning("ffmpeg: %s", line)
        except Exception as e:
            log.warning("stderr reader failed: %s", e)
        finally:
            stream.close()


class Session:
    """Everything one client's stream needs; a restart reuses it, a takeover replaces it."""

    def __init__(self, gen, owner, mode, mode_name, ip, video_port, audio_port):
        self.gen = gen
        self.owner = owner  # the client's StreamWriter, compared by identity
        self.mode = mode
        self.mode_name = mode_name
        self.ip = ip
        self.video_port = video_port
        self.audio_port = audio_port
        self.counters = Counters()
        self.streamer = None
        self.supervisor = None
        self.restarts = []  # time.monotonic() of each ffmpeg restart


async def start_streamer(streamer):
    """Start a streamer on a worker thread. If this coroutine is cancelled while the thread is still
    starting it, whoever finishes second stops the streamer, so a start never outlives its owner."""
    state = {"lock": threading.Lock(), "done": False, "abandoned": False}

    def work():
        streamer.start()  # on failure it cleaned itself up and raises
        with state["lock"]:
            stop_now = state["abandoned"]
            state["done"] = True
        if stop_now:
            streamer.stop()

    try:
        await asyncio.to_thread(work)
    except asyncio.CancelledError:
        with state["lock"]:
            state["abandoned"] = True
            finished = state["done"]
        if finished:  # start won the race and nobody took the streamer
            threading.Thread(target=streamer.stop, daemon=True).start()
        raise


def queue_reply(writer, obj):
    """Put a control message in the writer's buffer without waiting for the client."""
    try:
        writer.write(json.dumps(obj).encode() + b"\n")
    except (OSError, RuntimeError):
        pass  # the client went away; its handler cleans up


async def send_quietly(writer, obj):
    """Send a control message that nobody may wait for: a stalled or gone client is skipped."""
    try:
        await send(writer, obj)
    except Exception:  # a stalled, gone or broken client is skipped; TimeoutError is an OSError
        pass


class Server:
    def __init__(self, config):
        self.config = config
        self.session = None  # the current Session; only Server transitions assign it
        self.lock = asyncio.Lock()  # held across every start and stop, never re-entered
        self.streamer_factory = Streamer
        self.sleep = asyncio.sleep  # test seam for the restart backoff
        self.next_gen = 0
        self.closing = False
        self.writers = set()
        self._tasks = set()

    def _spawn(self, coro):
        """Run coro as a task the loop cannot drop (it only holds tasks weakly)."""
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def run_hook(self, name):
        """Run a configured hook; return its exit status, or None if it timed out or there is none."""
        command = self.config.get(name) or ""
        if not command:
            return None
        log.info("running %s hook", name)
        # Own session: the shell is the group leader, so a timeout can kill everything it started.
        proc = await asyncio.create_subprocess_shell(command, start_new_session=True)
        try:
            await asyncio.wait_for(proc.wait(), timeout=HOOK_TIMEOUT)
        except asyncio.TimeoutError:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            try:
                await asyncio.wait_for(proc.wait(), timeout=KILL_WAIT)
            except asyncio.TimeoutError:
                log.error("%s hook pid %d did not exit after SIGKILL; abandoning it", name, proc.pid)
            log.warning("%s hook timed out", name)
            return None
        if proc.returncode != 0:
            log.warning("%s hook exited with status %s", name, proc.returncode)
        return proc.returncode

    async def _stop_locked(self):
        """Stop the current session and run post_stop. The caller holds self.lock. Returns the old session."""
        session, self.session = self.session, None
        if session is None:
            return None
        task = session.supervisor
        if task is not None and task is not asyncio.current_task():
            task.cancel()
        if session.streamer is not None:
            await asyncio.to_thread(session.streamer.stop)
        await self.run_hook("post_stop")
        return session

    async def stop_session(self, owner=None):
        """Stop the current session; with owner, only if that client owns it. Shielded so a dropped
        client cannot abandon a half-done stop."""
        return await asyncio.shield(self._spawn(self._stop_transition(owner)))

    async def _stop_transition(self, owner):
        async with self.lock:
            if self.session is None or (owner is not None and self.session.owner is not owner):
                return None
            return await self._stop_locked()

    async def start_session(self, writer, peer_ip, request):
        """Replace any session with a new one and queue the reply (ok, or a fatal error) while the
        lock is held, so no later notice can overtake it and a shutdown that closes the connection
        right after still delivers it. Returns None, or the error text."""
        return await asyncio.shield(self._spawn(self._start_transition(writer, peer_ip, request)))

    async def _start_transition(self, writer, peer_ip, request):
        old = None
        error = None
        async with self.lock:
            if self.closing:
                return self._queue_refusal(writer, "server is shutting down")
            old = await self._stop_locked()
            self.next_gen += 1
            session = Session(self.next_gen, writer, request["mode"], request["mode_name"], peer_ip,
                              request["video_port"], request["audio_port"])
            await self.run_hook("pre_start")
            if self.closing:  # a shutdown began while the hook ran
                error = "server is shutting down"
                await self.run_hook("post_stop")
            else:
                try:
                    streamer = self.streamer_factory(self.config, session.mode, peer_ip, session.video_port,
                                                     session.audio_port, session.counters)
                    await start_streamer(streamer)
                except Exception as e:
                    error = f"couldn't start ffmpeg: {e}"
                    log.error("%s (client %s)", error, peer_ip)
                    await self.run_hook("post_stop")  # pre_start ran, so pair it
                else:
                    session.streamer = streamer
                    self.session = session
                    session.supervisor = self._spawn(self._supervise(session))
                    # Queued before the lock is released, so a takeover's "stopped" can never overtake
                    # it. write() does not wait for the client; the caller drains afterwards.
                    queue_reply(writer, {"type": "ok", "mode": session.mode_name,
                                         "modes": list(self.config["modes"]), **session.mode})
                    log.info("streaming %s %dx%d@%d to %s", session.mode_name, session.mode["width"],
                             session.mode["height"], session.mode["fps"], peer_ip)
            if error is not None:
                self._queue_refusal(writer, error)
        # A stalled client must never hold up a transition, so the notice goes out after the lock.
        if old is not None and old.owner is not writer:
            await send_quietly(old.owner, {"type": "stopped", "reason": "another client connected"})
        return error

    def _queue_refusal(self, writer, error):
        """Queue the fatal reply for a start that did not happen; returns the error text."""
        queue_reply(writer, {"type": "error", "message": error, "fatal": True})
        return error

    def _current(self, session):
        return self.session is not None and self.session.gen == session.gen

    async def _supervise(self, session):
        """Run the supervisor loop; anything unexpected ends the session like a give-up, never strands it."""
        try:
            await self._supervise_loop(session)
        except asyncio.CancelledError:
            raise
        except Exception:
            log.exception("supervisor for the stream to %s failed", session.ip)
            async with self.lock:
                if self._current(session):
                    await self._give_up(session, "internal error; see the server log")

    async def _supervise_loop(self, session):
        """Keep one session's ffmpeg running: restart it, or give up and tell the client."""
        while True:
            streamer = session.streamer
            await asyncio.to_thread(streamer.wait_exit)  # outside the lock; stop() ends it by killing ffmpeg
            async with self.lock:
                if not self._current(session):
                    return
                reason = streamer.last_stderr()
                now = time.monotonic()
                delay = restart_delay(session.restarts, now)
                if delay is None:
                    return await self._give_up(session, with_reason("ffmpeg exited", reason))  # stops it
                await asyncio.to_thread(streamer.stop)  # frees the card, threads and socket during the backoff
                session.streamer = None  # stopped: nothing may stop it again
                session.restarts = [t for t in session.restarts if now - t < RESTART_WINDOW]
                session.restarts.append(now)
                log.warning("ffmpeg exited for %s (%s); restart %d", session.ip, reason or "no message",
                            len(session.restarts))
            await send_quietly(session.owner,
                               {"type": "error", "message": with_reason("capture restarted", reason)})
            await self.sleep(delay)  # the lock is free: a takeover or a disconnect may run now
            async with self.lock:
                if not self._current(session):
                    return
                try:
                    new = self.streamer_factory(self.config, session.mode, session.ip, session.video_port,
                                                session.audio_port, session.counters)
                    await start_streamer(new)
                except Exception as e:
                    log.error("restart failed for %s: %s", session.ip, e)
                    return await self._give_up(session, with_reason("ffmpeg exited", reason or str(e)))
                session.streamer = new

    async def _give_up(self, session, message):
        """Runs in the supervisor task with the lock held: end the session, then tell its owner."""
        log.error("giving up on the stream to %s: %s", session.ip, message)
        try:
            await self._stop_locked()
        except Exception:
            log.exception("stopping the session to %s failed", session.ip)
        self._spawn(send_quietly(session.owner, {"type": "error", "message": message, "fatal": True}))

    async def shutdown(self):
        """Refuse new hellos, stop the session (post_stop), then drop every control connection."""
        self.closing = True  # before the lock: a start in flight finishes, but no new one begins
        await self.stop_session()
        for w in list(self.writers):
            w.close()

    def kill_streamer(self):
        """Last resort before a forced exit: SIGKILL ffmpeg's process group so it is not orphaned."""
        session = self.session
        proc = session.streamer.proc if session is not None and session.streamer is not None else None
        if proc is not None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass

    async def handle(self, reader, writer):
        peer = writer.get_extra_info("peername")
        if not peer:  # already reset when accepted
            writer.close()
            return
        peer_ip = peer[0]
        log.info("client connected from %s", peer_ip)
        self.writers.add(writer)
        try:
            await self.serve_client(reader, writer, peer_ip)
        except (OSError, asyncio.IncompleteReadError):
            pass  # reset, timed out (including a send past SEND_TIMEOUT), unreachable: the client is dropped
        finally:
            await self.stop_session(owner=writer)
            self.writers.discard(writer)
            writer.close()
            log.info("client %s gone", peer_ip)

    async def serve_client(self, reader, writer, peer_ip):
        modes = self.config["modes"]
        while True:
            try:
                line = await asyncio.wait_for(reader.readline(), timeout=PING_TIMEOUT)
            except asyncio.TimeoutError:
                log.info("client %s stopped pinging", peer_ip)
                return
            except ValueError:
                # A line over the reader limit; the stream buffer is unusable, so only this client goes.
                log.warning("client %s sent a control line over the size limit; dropping it", peer_ip)
                return
            if not line:
                return
            try:
                msg = json.loads(line)
            except (ValueError, RecursionError):  # bad JSON, bad UTF-8, or nesting too deep
                msg = None
            if type(msg) is not dict or type(msg.get("type")) is not str:
                await send(writer, {"type": "error", "message": 'expected a JSON object with a "type"'})
                continue
            kind = msg["type"]
            if kind == "ping":
                await send(writer, {"type": "pong", "t": msg.get("t"), "server_t": time.time()})
                await self.check_frames(writer)
            elif kind == "hello":
                request, error = parse_hello(msg, self.config)
                if request is None:
                    await send(writer, {"type": "error", "message": error, "modes": list(modes)})
                    continue
                await self.start_session(writer, peer_ip, request)
                await send(writer)  # the transition queued the reply: ok, or a fatal error
            elif kind == "bye":
                return

    async def check_frames(self, writer):
        # A frozen card opens fine but delivers nothing; tell the client instead of hanging.
        session = self.session
        if session is None or session.owner is not writer or session.streamer is None:
            return
        streamer = session.streamer
        quiet = time.monotonic() - max(streamer.last_frame_time, streamer.started_at)
        if streamer.alive() and quiet > NO_FRAMES_TIMEOUT:
            await send(writer, {"type": "error", "message":
                                "no frames from the capture card; check the source or replug the card"})


def custom_mode(msg):
    """A mode the client asked for by size and rate. The card must support MJPEG at it."""
    if type(msg) is not dict:
        return None
    width, height, fps = msg.get("width"), msg.get("height"), msg.get("fps")
    if not (is_int(width) and is_int(height) and is_int(fps)):
        return None
    if not (MIN_SIZE <= width <= MAX_SIZE and MIN_SIZE <= height <= MAX_SIZE and MIN_FPS <= fps <= MAX_FPS):
        return None
    # MJPEG needs even dimensions for 4:2:0.
    return {"width": width & ~1, "height": height & ~1, "fps": fps}


def parse_hello(msg, config):
    """Turn a client hello into (request, None) or (None, error message). Never raises."""
    if type(msg) is not dict:
        return None, "hello must be a JSON object"
    name = msg.get("mode")
    if name is None or name == "":
        name = config["default_mode"]
    if type(name) is not str:
        return None, "mode must be a string"
    ports = {}
    for key, default in (("video_port", 47101), ("audio_port", 47102)):
        value = msg.get(key, default)
        if not valid_port(value):
            return None, f"{key} must be a whole number from 1 to 65535"
        ports[key] = value
    if name == "custom":
        mode = custom_mode(msg)
        if mode is None:
            return None, (f"custom mode needs width/height {MIN_SIZE}-{MAX_SIZE} "
                          f"and fps {MIN_FPS}-{MAX_FPS}")
    elif name in config["modes"]:
        mode = config["modes"][name]
    else:
        return None, f"unknown mode {name}"
    return {"mode": mode, "mode_name": name, **ports}, None


def restart_delay(history, now):
    """Seconds to wait before restarting ffmpeg, or None to give up. history holds restart times."""
    recent = sum(1 for t in history if now - t < RESTART_WINDOW)
    return RESTART_DELAYS[recent] if recent < len(RESTART_DELAYS) else None


_send_locks = weakref.WeakKeyDictionary()  # one lock per client connection, gone with its writer


async def send(writer, obj=None):
    """The one way control bytes leave the server: queue obj (if any), then wait for the client to take
    the data, for at most SEND_TIMEOUT. A client that does not is dead to us: its transport is aborted
    so buffered data cannot hold its close back, and TimeoutError reaches the caller. Sends to one
    writer take turns: two tasks inside drain() on one transport raise AssertionError on Python 3.11."""
    lock = _send_locks.get(writer)
    if lock is None:
        lock = _send_locks[writer] = asyncio.Lock()

    async def write_and_drain():
        async with lock:  # waiting for a turn counts against the same bound
            if obj is not None:
                writer.write(json.dumps(obj).encode() + b"\n")
            await writer.drain()

    try:
        await asyncio.wait_for(write_and_drain(), SEND_TIMEOUT)
    except TimeoutError:
        writer.transport.abort()
        raise


async def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=os.path.expanduser("~/.config/capture-stream/config.toml"))
    parser.add_argument("--demo", action="store_true",
                        help="stream a generated test pattern and tone instead of a capture card")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        config = load_config(args.config)
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as e:
        raise ConfigError(f"cannot parse {args.config}: {e}") from None
    except OSError as e:
        raise ConfigError(f"cannot read {args.config}: {e}") from None
    if args.demo:
        config["source"] = "demo"
    validate_config(config)
    server = Server(config)
    tcp = await asyncio.start_server(server.handle, config["listen"], config["control_port"])
    log.info("listening on %s:%d", config["listen"], config["control_port"])
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()

    def on_signal():
        if stop.is_set():  # a second signal means "now", whatever the shutdown is waiting for
            log.error("second signal while shutting down; exiting")
            server.kill_streamer()
            os._exit(1)
        stop.set()

    loop.add_signal_handler(signal.SIGTERM, on_signal)
    loop.add_signal_handler(signal.SIGINT, on_signal)
    await stop.wait()
    log.info("shutting down")
    tcp.close()  # no new connections first
    await server.shutdown()  # stops the session (post_stop) and closes every control connection
    try:
        await asyncio.wait_for(tcp.wait_closed(), 5)  # Python 3.12+ waits for open connections here
    except asyncio.TimeoutError:
        log.warning("control connections did not close in time")


def run():
    try:
        asyncio.run(main())
    except ConfigError as e:
        print(f"capture-streamd: {e}", file=sys.stderr)
        sys.exit(2)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    run()
