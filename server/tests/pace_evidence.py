#!/usr/bin/env python3
"""Scripted loopback evidence for the video pacer (not collected by unittest: run it directly).

  python3 server/tests/pace_evidence.py [--report-only] [--seconds 12]

For 720p60 and 1080p60, with pacing on and off, starts the demo server on free loopback ports,
runs tools/probe.py against it, and compares what probe sees: the spread between a frame's first
and last datagram, the number of complete frames, and the frames the pacer dropped.

probe counts frame loss in two figures. `incomplete` is frames of which some datagrams arrived but not all;
`missing` is frame IDs of which no datagram arrived. The server's "dropped by the pacer" count is whole
frames that were never sent, so it is compared with `missing`. On loopback nothing is lost, so `incomplete`
is expected to be about zero (at most INCOMPLETE_MAX) with pacing on and off.

Exit status: 0 when every check passes, 1 when a check fails, 77 when it cannot run (no ffmpeg, or
timers on this machine are throttled so every timing figure would be wrong).

The demo ffmpeg writes 20 to 27 frames in its first 100 ms and the newest-wins slot keeps only the
last of them, so a paced run completes a handful of frames fewer than an unpaced one. That start-up
burst is the only place the pacer is expected to drop frames; the checks allow for it by a stated
margin (START_UP_FRAMES) instead of asserting equal counts.

It prints the pid of every process it starts and stops only those, by pid; a SIGTERM, SIGINT or
SIGALRM (a bounding alarm) also stops them before the script exits. The server's ffmpeg child runs in its
own session, so killing the server does not end it: the children are recorded by parent pid before the
server is signalled and any still alive afterwards are stopped by pid.
"""
import argparse
import os
import re
import resource
import shutil
import signal
import socket
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SERVER = ROOT / "server" / "capture-streamd.py"
PROBE = ROOT / "tools" / "probe.py"
MODES = ("720p60", "1080p60")
FRACTION = 0.25
FPS = 60

# Pass bands, fixed after reading the numbers of a report-only run (see the plan summary).
SPREAD_BELOW_PLAN = 0.8  # paced median spread at least this much under the planned spread
SPREAD_ABOVE_PLAN = 1.5  # and at most this many ms over it
UNPACED_SPREAD_MAX = 1.5  # ms
START_UP_FRAMES = 35  # complete frames the paced run may be short of the unpaced run (16 to 24 measured)
INCOMPLETE_MAX = 3  # frames partly received that loopback may show with pacing on or off
DROP_SLACK = 3  # frames by which the server's pacer-drop count and probe's missing count may differ

started = []  # Popen objects of everything this script launched


def log(text):
    print(text, flush=True)


def children_of(pid):
    """Pids whose parent is `pid`, read before the parent is signalled (they are reparented once it dies)."""
    out = subprocess.run(["pgrep", "-P", str(pid)], capture_output=True, text=True).stdout
    return [int(x) for x in out.split()]


def is_ffmpeg(pid):
    out = subprocess.run(["ps", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True).stdout
    return "ffmpeg" in out


def stop_pids(pids):
    """Stop recorded child pids that are still running: SIGTERM, then SIGKILL after 3 s. Only pids that still
    name an ffmpeg are signalled, so a pid reused by something else is left alone."""
    live = [pid for pid in pids if is_ffmpeg(pid)]
    for sig in (signal.SIGTERM, signal.SIGKILL):
        for pid in live:
            try:
                os.kill(pid, sig)
                log(f"stopped leftover ffmpeg pid {pid} ({signal.Signals(sig).name})")
            except ProcessLookupError:
                pass
        deadline = time.monotonic() + 3
        while live and time.monotonic() < deadline:
            live = [pid for pid in live if is_ffmpeg(pid)]
            time.sleep(0.05)
        if not live:
            return


def stop_all():
    kids = []
    for p in started:
        if p.poll() is None:
            kids += children_of(p.pid)
            p.terminate()
    for p in started:
        try:
            p.wait(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()
    stop_pids(kids)


def on_signal(signum, frame):
    stop_all()
    os._exit(128 + signum)


def spawn(args, **kw):
    p = subprocess.Popen(args, **kw)
    started.append(p)
    log(f"started pid {p.pid}: {Path(args[1]).name}")
    return p


def timers_throttled():
    samples = []
    for _ in range(50):
        t = time.perf_counter()
        time.sleep(0.0002)
        samples.append(time.perf_counter() - t)
    return statistics.median(samples) > 0.002


def free_ports():
    socks = [socket.socket(), socket.socket(type=socket.SOCK_DGRAM), socket.socket(type=socket.SOCK_DGRAM)]
    socks[0].bind(("127.0.0.1", 0))
    for s in socks[1:]:
        s.bind(("", 0))
    ports = [s.getsockname()[1] for s in socks]
    for s in socks:
        s.close()
    return ports


def cpu_seconds():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def run(mode, pace, seconds):
    control, video, audio = free_ports()
    with tempfile.TemporaryDirectory() as tmp:
        config = Path(tmp) / "config.toml"
        config.write_text(f'listen = "127.0.0.1"\ncontrol_port = {control}\npace = {"true" if pace else "false"}\n')
        server_log = Path(tmp) / "server.log"
        with open(server_log, "wb") as out:
            server = spawn([sys.executable, str(SERVER), "--demo", "--config", str(config)],
                           stdout=out, stderr=subprocess.STDOUT)
        t0 = time.monotonic()
        deadline = t0 + 10
        while "listening on" not in server_log.read_text(errors="replace"):
            if server.poll() is not None or time.monotonic() > deadline:
                raise RuntimeError("server did not start:\n" + server_log.read_text(errors="replace"))
            time.sleep(0.05)
        before = cpu_seconds()
        probe = spawn([sys.executable, str(PROBE), "127.0.0.1", "--port", str(control), "--video-port", str(video),
                       "--audio-port", str(audio), "--mode", mode, "--seconds", str(seconds)],
                      stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        probe_out, _ = probe.communicate(timeout=seconds + 30)
        after_probe = cpu_seconds()
        kids = children_of(server.pid)  # ffmpeg; recorded before the signal, while it is still the server's child
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
        stop_pids(kids)
        server_cpu = cpu_seconds() - after_probe  # the server and the ffmpeg it reaped
        wall = time.monotonic() - t0
        text = server_log.read_text(errors="replace")
    if probe.returncode != 0:
        raise RuntimeError(f"probe exited {probe.returncode}:\n{probe_out}")
    video_line = re.search(r"video: (\d+) complete frames, (\d+) incomplete, (\d+) missing, ([\d.]+) fps, "
                           r"([\d.]+) Mbps", probe_out)
    spread = re.search(r"video packet spread .*?: median ([\d.]+) ms, p90 ([\d.]+) ms", probe_out)
    delay = re.search(r"video capture->receive delay: median ([\d.]+) ms", probe_out)
    stop_line = re.search(r"stopped after (\d+) frames(?:, (\d+) dropped by the pacer)?", text)
    if not (video_line and spread and stop_line):
        raise RuntimeError(f"could not read the results:\n{probe_out}\n{text}")
    complete, incomplete, missing = int(video_line[1]), int(video_line[2]), int(video_line[3])
    fps, mbps = float(video_line[4]), float(video_line[5])
    return {
        "mode": mode, "pace": pace, "complete": complete, "incomplete": incomplete, "missing": missing,
        "fps": fps, "mbps": mbps,
        "datagrams": mbps * 1e6 / 8 / fps / 1400 if fps else 0.0,
        "spread": float(spread[1]), "spread_p90": float(spread[2]),
        "delay": float(delay[1]) if delay else float("nan"),
        "sent": int(stop_line[1]), "dropped": int(stop_line[2]) if stop_line[2] is not None else None,
        "cpu": server_cpu / wall * 100, "clause": stop_line[2] is not None,
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--report-only", action="store_true", help="print the table, check nothing")
    parser.add_argument("--seconds", type=float, default=12)
    args = parser.parse_args()
    for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGALRM):
        signal.signal(sig, on_signal)
    if not shutil.which("ffmpeg"):
        log("pace_evidence: skipped, ffmpeg is not on PATH")
        return 77
    if timers_throttled():
        log("pace_evidence: skipped, timers are throttled on this machine (sleep(0.2 ms) takes over 2 ms)")
        return 77

    results = {}
    try:
        for mode in MODES:
            for pace in (True, False):
                results[mode, pace] = run(mode, pace, args.seconds)
    finally:
        stop_all()

    planned = FRACTION / FPS * 1000
    log(f"\nplanned spread at {FPS} fps, fraction {FRACTION}: {planned:.2f} ms; start-up allowance {START_UP_FRAMES} frames")
    log(f"{'mode':8} {'pacing':6} {'complete':>8} {'incompl':>7} {'missing':>7} {'fps':>5} {'Mbps':>6} {'dg/frame':>8} "
        f"{'spread':>7} {'p90':>6} {'delay':>6} {'sent':>5} {'pacer-dropped':>13} {'server CPU %':>12}")
    for mode in MODES:
        for pace in (True, False):
            r = results[mode, pace]
            dropped = "-" if r["dropped"] is None else r["dropped"]
            log(f"{mode:8} {'on' if pace else 'off':6} {r['complete']:8d} {r['incomplete']:7d} {r['missing']:7d} {r['fps']:5.1f} "
                f"{r['mbps']:6.1f} {r['datagrams']:8.1f} {r['spread']:6.2f}m {r['spread_p90']:5.2f}m "
                f"{r['delay']:5.1f}m {r['sent']:5d} {dropped!s:>13} {r['cpu']:12.1f}")
    for mode in MODES:
        on, off = results[mode, True], results[mode, False]
        log(f"pacer CPU estimate at {mode}: {on['cpu'] - off['cpu']:+.1f} percent of one core "
            f"(server and ffmpeg, on minus off; includes noise of a few percent)")
        if mode == "1080p60" and on["cpu"] - off["cpu"] > 10:
            log("pacer CPU above 10 percent of one core at 1080p60")

    if args.report_only:
        return 0
    failures = []
    for mode in MODES:
        on, off = results[mode, True], results[mode, False]
        if not planned * SPREAD_BELOW_PLAN <= on["spread"] <= planned + SPREAD_ABOVE_PLAN:
            failures.append(f"{mode}: paced median spread {on['spread']:.2f} ms is outside "
                            f"{planned * SPREAD_BELOW_PLAN:.2f} to {planned + SPREAD_ABOVE_PLAN:.2f} ms")
        if not (off["spread"] < UNPACED_SPREAD_MAX and off["spread"] < on["spread"] / 2):
            failures.append(f"{mode}: unpaced median spread {off['spread']:.2f} ms is not under "
                            f"{UNPACED_SPREAD_MAX} ms and half the paced {on['spread']:.2f} ms")
        if on["complete"] < off["complete"] - START_UP_FRAMES:
            failures.append(f"{mode}: paced run completed {on['complete']} frames, unpaced {off['complete']}; "
                            f"more than {START_UP_FRAMES} apart")
        if on["dropped"] is None or on["dropped"] > START_UP_FRAMES or on["dropped"] < on["missing"] - DROP_SLACK:
            failures.append(f"{mode}: pacer dropped {on['dropped']} but probe saw {on['missing']} missing "
                            f"(allowed: at most {START_UP_FRAMES}, at least the missing count minus {DROP_SLACK})")
        for label, r in (("paced", on), ("unpaced", off)):
            if r["incomplete"] > INCOMPLETE_MAX:
                failures.append(f"{mode}: {label} run had {r['incomplete']} incomplete frames; loopback should "
                                f"show about none (at most {INCOMPLETE_MAX})")
        if off["clause"]:
            failures.append(f"{mode}: the unpaced stop line has a pacer clause")
    for f in failures:
        log("FAIL: " + f)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
