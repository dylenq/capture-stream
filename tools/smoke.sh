#!/usr/bin/env bash
# Start the demo server on loopback, receive with tools/probe.py for 5 s, and pass only if
# complete video frames and audio packets arrived. Needs ffmpeg. Always stops what it started.
# SMOKE_TOML_EXTRA appends one line to the demo server's config, for example SMOKE_TOML_EXTRA='pace = false'.
set -euo pipefail

root=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
py=${PYTHON:-python3}

if ! command -v ffmpeg >/dev/null 2>&1; then
    echo "smoke.sh: ffmpeg not found on PATH (needed by capture-streamd.py --demo)" >&2
    exit 1
fi

tmp=$(mktemp -d)
server_pid=""

cleanup() {
    status=$?
    if [ -n "$server_pid" ] && kill -0 "$server_pid" 2>/dev/null; then
        kill "$server_pid" 2>/dev/null || true
    fi
    if [ -n "$server_pid" ]; then
        wait "$server_pid" 2>/dev/null || true
    fi
    if [ "$status" -ne 0 ] && [ -f "$tmp/server.log" ]; then
        echo "--- server log ---" >&2
        cat "$tmp/server.log" >&2
    fi
    rm -rf "$tmp"
    exit "$status"
}
trap cleanup EXIT

# Three free ports, never the defaults 47100-47102 (a real server or the app may hold them).
read -r control_port video_port audio_port < <("$py" -c '
import socket
# control is TCP on loopback; video and audio are UDP, bound by probe.py on all interfaces
socks = [socket.socket(), socket.socket(type=socket.SOCK_DGRAM), socket.socket(type=socket.SOCK_DGRAM)]
socks[0].bind(("127.0.0.1", 0))
for s in socks[1:]:
    s.bind(("", 0))
print(*(s.getsockname()[1] for s in socks))
for s in socks:
    s.close()
')

cat >"$tmp/smoke.toml" <<TOML
listen = "127.0.0.1"
control_port = $control_port
${SMOKE_TOML_EXTRA:-}
TOML

"$py" "$root/server/capture-streamd.py" --demo --config "$tmp/smoke.toml" >"$tmp/server.log" 2>&1 &
server_pid=$!

ready=""
for _ in $(seq 1 100); do
    if grep -q "listening on" "$tmp/server.log" 2>/dev/null; then
        ready=1
        break
    fi
    if ! kill -0 "$server_pid" 2>/dev/null; then
        echo "smoke.sh: server exited before it was listening" >&2
        exit 1
    fi
    sleep 0.1
done
if [ -z "$ready" ]; then
    echo "smoke.sh: server did not start listening within 10 s" >&2
    exit 1
fi

"$py" "$root/tools/probe.py" 127.0.0.1 --port "$control_port" --video-port "$video_port" \
    --audio-port "$audio_port" --mode 720p60 --seconds 5
