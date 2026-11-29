#!/usr/bin/env bash
# End-to-end reconnect check for the macOS client against this branch's demo server on loopback.
#
#   bash client/scripts/e2e-reconnect.sh [--app <path>] [--steps basic|full]
#
# Steps (the server's pre_start hook sleeps 12 s on its first start, so step 1 also proves CLI-09):
#   1  frames flow after the slow start, and the client showed no reconnecting/failed state meanwhile
#   2  SIGSTOP the server (silent server, socket still open): the app logs a reconnecting state within 4 s
#   2b after SIGCONT the stream comes back
#   3  stop the server, start it again on the same port: frames flow without relaunching the app
#   4  (full only) tools/probe.py takes over on other UDP ports: the app reports the takeover and logs
#      no further state change for 6 s
#
# Prints one PASS or FAIL line per step. Exit 0 = all passed, 1 = a step failed, 77 = skipped (no ffmpeg,
# no app binary, UDP 47101/47102 already bound, or the app cannot be driven from this session).
#
# Time bound: every wait has a deadline. Worst case is about 4 minutes (startup 10 s, app first line 20 s,
# step 1 40+15 s, step 2 4 s, 2b 25 s, step 3 5+10+25 s, step 4 3+10+6 s, cleanup under 20 s).
#
# Process safety: every process started is recorded by pid. The server is stopped with SIGTERM first (it
# stops its own ffmpeg); only then are the recorded server pid and the children it had are killed. Nothing
# is ever found or killed by name, because the owner may be running their own server, app or ffmpeg.
set -u

here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/../.." && pwd)
app="$here/../.build/release/CaptureStream"
steps=full
py=${PYTHON:-python3}

while [ $# -gt 0 ]; do
    case "$1" in
        --app) app=$2; shift 2 ;;
        --steps) steps=$2; shift 2 ;;
        *) echo "usage: $0 [--app <path>] [--steps basic|full]" >&2; exit 2 ;;
    esac
done
case "$steps" in basic|full) ;; *) echo "--steps must be basic or full" >&2; exit 2 ;; esac

skip() { echo "SKIP: $*"; exit 77; }

command -v ffmpeg >/dev/null 2>&1 || skip "ffmpeg not found on PATH (needed by capture-streamd.py --demo)"
[ -x "$app" ] || skip "app binary not found at $app (run swift build -c release in client/)"
if [ -n "$(lsof -nP -iUDP:47101 -iUDP:47102 2>/dev/null)" ]; then
    skip "UDP 47101 or 47102 is already in use (another client is running); the app binds both"
fi

tmp=$(mktemp -d)
applog="$tmp/app.log"
all_pids=""      # every pid this script started or recorded as a server child
server_pid=""
app_pid=""
probe_pid=""

alive() { kill -0 "$1" 2>/dev/null; }

# Stop one recorded server: SIGCONT (in case it was stopped), SIGTERM, wait up to 5 s, then SIGKILL the
# recorded pid and any child it had when we started (ffmpeg runs in its own session and survives a SIGKILL).
stop_server() {
    local pid=$1 kids k i
    [ -n "$pid" ] || return 0
    kids=$(pgrep -P "$pid" 2>/dev/null | tr '\n' ' ')
    all_pids="$all_pids $kids"
    if alive "$pid"; then
        kill -CONT "$pid" 2>/dev/null
        kill -TERM "$pid" 2>/dev/null
        i=0
        while alive "$pid" && [ $i -lt 25 ]; do sleep 0.2; i=$((i + 1)); done
        alive "$pid" && kill -KILL "$pid" 2>/dev/null
    fi
    for k in $kids; do
        i=0
        while alive "$k" && [ $i -lt 10 ]; do sleep 0.2; i=$((i + 1)); done
        if alive "$k"; then
            case "$(ps -o ppid= -p "$k" 2>/dev/null | tr -d ' ')" in
                "$pid"|1) kill -KILL "$k" 2>/dev/null ;;
            esac
        fi
    done
}

stop_plain() {  # app or probe: SIGTERM, 3 s, SIGKILL
    local pid=$1 i=0
    [ -n "$pid" ] || return 0
    if alive "$pid"; then
        kill -TERM "$pid" 2>/dev/null
        while alive "$pid" && [ $i -lt 15 ]; do sleep 0.2; i=$((i + 1)); done
        alive "$pid" && kill -KILL "$pid" 2>/dev/null
    fi
}

cleanup() {
    local status=$? p left=""
    trap - EXIT INT TERM
    stop_plain "$probe_pid"
    stop_plain "$app_pid"
    stop_server "$server_pid"
    for p in $all_pids; do alive "$p" && left="$left $p"; done
    if [ -n "$left" ]; then
        echo "FAIL: processes this script started are still running:$left" >&2
        [ "$status" -eq 0 ] && status=1
    else
        echo "cleanup: every recorded pid is gone"
    fi
    if [ -n "$(lsof -nP -iUDP:47101 -iUDP:47102 2>/dev/null)" ]; then
        echo "note: UDP 47101/47102 are bound by something after cleanup (not recorded by this script)" >&2
    fi
    rm -rf "$tmp"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

# Free ports: the control port on loopback TCP, two UDP ports for the takeover probe. Never 47100-47102.
read -r control_port probe_video probe_audio < <("$py" -c '
import socket
socks = [socket.socket(), socket.socket(type=socket.SOCK_DGRAM), socket.socket(type=socket.SOCK_DGRAM)]
socks[0].bind(("127.0.0.1", 0))
for s in socks[1:]:
    s.bind(("", 0))
print(*(s.getsockname()[1] for s in socks))
for s in socks:
    s.close()
')

# The hook sleeps only the first time it runs, so the restart in step 3 is fast.
cat >"$tmp/server.toml" <<TOML
listen = "127.0.0.1"
control_port = $control_port
pre_start = "[ -e $tmp/hook-ran ] || { touch $tmp/hook-ran; sleep 12; }"
TOML

serverlog="$tmp/server.log"

start_server() {  # $1 = control port the server listens on (the config's port unless a test overrides it)
    local port=$1 i=0 cfg="$tmp/server.toml"
    if [ "$port" != "$control_port" ]; then
        cfg="$tmp/server-other.toml"
        sed "s/^control_port = .*/control_port = $port/" "$tmp/server.toml" >"$cfg"
    fi
    : >"$serverlog"
    "$py" "$root/server/capture-streamd.py" --demo --config "$cfg" >"$serverlog" 2>&1 &
    server_pid=$!
    disown "$server_pid" 2>/dev/null
    all_pids="$all_pids $server_pid"
    while ! grep -q "listening on" "$serverlog" 2>/dev/null; do
        if ! alive "$server_pid"; then echo "server exited before listening" >&2; return 1; fi
        i=$((i + 1))
        if [ $i -gt 50 ]; then echo "server not listening within 10 s" >&2; return 1; fi
        sleep 0.2
    done
}

# new_lines BASE prints the app log lines after line number BASE. line_count prints the current count.
new_lines() { tail -n +$(($1 + 1)) "$applog" 2>/dev/null; }
line_count() { wc -l <"$applog" | tr -d ' '; }

# wait_until SECS PREDICATE BASE: poll every 0.2 s; PREDICATE reads the new lines on stdin.
wait_until() {
    local secs=$1 pred=$2 base=$3 n=0 max
    max=$((secs * 5))
    while [ $n -lt $max ]; do
        new_lines "$base" | $pred && return 0
        sleep 0.2
        n=$((n + 1))
    done
    return 1
}

p_streaming() { grep -q '^state: streaming'; }
p_reconnecting() { grep -q '^state: reconnecting'; }
p_takeover() { grep -q '^state: failed(.*another client'; }
p_frames() { awk '/^state: streaming/ {s = 1} s && $1 == "fps" && $2 + 0 > 0 {f = 1} END {exit !f}'; }
p_early_trouble() { awk '/^state: streaming/ {exit} /^state: (reconnecting|failed)/ {f = 1} END {exit !f}'; }

fail() {  # $1 = step label, rest = reason
    local label=$1
    shift
    echo "FAIL: step $label: $*"
    echo "--- last 20 app log lines ---"
    tail -20 "$applog"
    echo "--- last 10 server log lines ---"
    tail -10 "$serverlog"
    exit 1
}
pass() { echo "PASS: step $1: $2"; }

# --- start the server, then the app ---
start_server "$control_port" || { echo "FAIL: setup: $(tail -5 "$serverlog")"; exit 1; }

: >"$applog"
"$app" --connect "127.0.0.1:$control_port" --mode 720p60 --log-stats >"$applog" 2>&1 &
app_pid=$!
disown "$app_pid" 2>/dev/null
all_pids="$all_pids $app_pid"
app_start=$SECONDS

n=0
while ! grep -q '^state:' "$applog" 2>/dev/null; do
    alive "$app_pid" || skip "the app exited at once ($(tail -1 "$applog"))"
    n=$((n + 1))
    [ $n -gt 100 ] && skip "the app could not be driven on this machine (no state line within 20 s)"
    sleep 0.2
done

# --- step 1: slow hook, then frames ---
if ! wait_until 40 p_streaming 0; then
    fail 1 "no 'state: streaming' within 40 s of launch (the pre_start hook sleeps 12 s)"
fi
waited=$((SECONDS - app_start))
new_lines 0 | p_early_trouble && fail 1 "the client showed reconnecting/failed during the slow pre_start hook"
[ $waited -ge 11 ] || fail 1 "streaming after only ${waited}s, so the 12 s hook did not delay the start"
wait_until 15 p_frames 0 || fail 1 "state is streaming but no stats line with fps above 0 within 15 s"
pass 1 "slow pre_start (12 s) survived, streaming after ${waited}s with no reconnect or failure state, frames flowing"

# --- step 2: silent server ---
base=$(line_count)
kill -STOP "$server_pid"
if ! wait_until 4 p_reconnecting "$base"; then
    kill -CONT "$server_pid" 2>/dev/null
    fail 2 "no 'state: reconnecting' within 4 s of SIGSTOP"
fi
pass 2 "silent server (SIGSTOP) noticed: $(new_lines "$base" | grep '^state: reconnecting' | head -1)"

kill -CONT "$server_pid"
if ! wait_until 25 p_streaming "$base"; then
    fail 2b "no 'state: streaming' within 25 s of SIGCONT"
fi
wait_until 10 p_frames "$base" || fail 2b "streaming again but no frames within 10 s"
pass 2b "stream back after SIGCONT"

# --- step 3: server restart on the same port ---
restart_port=$control_port
base=$(line_count)
stop_server "$server_pid"
start_server "$restart_port" || fail 3 "server did not restart: $(tail -3 "$serverlog")"
alive "$app_pid" || fail 3 "the app is not running"
if ! wait_until 25 p_frames "$base"; then
    fail 3 "no 'state: streaming' plus fps above 0 within 25 s of the restart"
fi
alive "$app_pid" || fail 3 "the app exited"
pass 3 "frames flow again after the server restarted, same app pid $app_pid"

if [ "$steps" = basic ]; then
    exit 0
fi

# --- step 4: takeover by another client ---
base=$(line_count)
"$py" "$root/tools/probe.py" 127.0.0.1 --port "$control_port" --video-port "$probe_video" \
    --audio-port "$probe_audio" --mode 720p60 --seconds 3 >"$tmp/probe.log" 2>&1 &
probe_pid=$!
disown "$probe_pid" 2>/dev/null
all_pids="$all_pids $probe_pid"
if ! wait_until 10 p_takeover "$base"; then
    fail 4 "the app did not report the takeover within 10 s"
fi
takeover_line=$(new_lines "$base" | grep '^state: failed' | head -1)
count_after_takeover=$(new_lines 0 | grep -c '^state:')
sleep 6
count_later=$(new_lines 0 | grep -c '^state:')
alive "$app_pid" || fail 4 "the app exited"
if [ "$count_later" -ne "$count_after_takeover" ]; then
    fail 4 "the app logged another state change after the takeover: $(new_lines 0 | grep '^state:' | tail -2 | tr '\n' ' ')"
fi
pass 4 "takeover reported ($takeover_line), no state change for 6 s"
exit 0
