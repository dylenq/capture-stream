#!/usr/bin/env bash
# Compare the video delay of two client builds against the demo server on loopback.
#
#   bash client/scripts/delay-compare.sh <baseline-binary> <new-binary>
#   ROUNDS=3 RUN_SECONDS=20 DISCARD_SECONDS=5 (environment overrides)
#
# Optional environment variables (with none of them set the script behaves as it always did):
#   BASE_TOML_EXTRA, NEW_TOML_EXTRA  one line appended to the demo server's config for the baseline runs and
#                                    for the new runs, so one binary can be compared against itself with a
#                                    different server setting on each side.
#   REPORT_ONLY                      any non-empty value: a difference above the margin is reported in the row
#                                    but does not set exit status 1 (the added delay is recorded, not gated).
#   SETTINGS                         space-separated list drawn from "off" and "on" (default "off on"): which
#                                    upscaling rows run. Any other word exits 2.
#
# Pacing on versus off (the same binary twice; the paced side should read higher):
#   REPORT_ONLY=1 SETTINGS=off BASE_TOML_EXTRA='pace = false' NEW_TOML_EXTRA='pace = true' \
#       bash client/scripts/delay-compare.sh client/.build/release/CaptureStream client/.build/release/CaptureStream
# Pacing spreads the last packet of a frame over up to a quarter of a frame interval and the capture time is
# stamped when the frame is read, so the paced run is expected to read about 3 to 4 ms higher at 720p60 on
# loopback (planned spread 4.17 ms minus what an unpaced send already spends). The script's own 3 ms margin
# may therefore print "slower"; that is the pacing cost, not a failure.
#
# For each upscaling setting (off, on) the builds run interleaved B, N, B, N, B, N, one at a time (the app
# binds fixed UDP ports 47101/47102, so runs cannot overlap). Each run collects the "video NNms" values from
# the --log-stats lines for RUN_SECONDS, drops the first DISCARD_SECONDS, and keeps the median. A build's
# figure is the median of its per-run medians. Margin = max(3 ms, spread of the baseline's per-run medians).
# A new build slower than the baseline by more than the margin triggers one full repeat of that setting;
# the script exits 1 only if the repeat is slower too. Production code is never changed by this script.
#
# "Upscaling on" runs pass -upscale YES -upscaleTarget 2x as defaults-argument-domain overrides (nothing is
# written to the app's preferences). That row counts only if the stats lines of both builds show a MetalFX
# line with an arrow ("metalfx 1280x720 -> 2560x1440"); otherwise it is reported as "not measured".
#
# What this can and cannot show: on loopback the delay is the decode and present time plus a clock offset
# of about -2 to 2 ms (it can read slightly negative from the clock offset), and the stats print whole milliseconds. A difference below the 3 ms margin is not
# distinguishable from noise, and nothing here says anything about Wi-Fi, a capture card, or a GPU under
# load. It catches a build that adds queueing (tens of ms), not a few-percent change.
#
# Exit codes: 0 measured, no slowdown beyond the margin (or not measured); 1 slower in a full repeat;
# 77 skipped (no ffmpeg, a binary missing, UDP 47101/47102 in use, or the app cannot be driven here).
# Time bound: each run takes RUN_SECONDS + about 10 s of start and stop. Default is 12 runs (about 6 min);
# a repeat adds 6 runs per slow setting, so the worst case is 24 runs (about 12 min). Every wait has a deadline.
#
# Process safety: same as e2e-reconnect.sh. Every process is recorded by pid; the server gets SIGTERM first;
# nothing is found or killed by name.
set -u

base_bin=${1:-}
new_bin=${2:-}
settings=${SETTINGS:-off on}
base_extra=${BASE_TOML_EXTRA:-}
new_extra=${NEW_TOML_EXTRA:-}
report_only=${REPORT_ONLY:-}
rounds=${ROUNDS:-3}
run_seconds=${RUN_SECONDS:-20}
discard=${DISCARD_SECONDS:-5}
py=${PYTHON:-python3}
here=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
root=$(cd "$here/../.." && pwd)

skip() { echo "SKIP: $*"; exit 77; }

[ -n "$base_bin" ] && [ -n "$new_bin" ] || { echo "usage: $0 <baseline-binary> <new-binary>" >&2; exit 2; }
for word in $settings; do
    case "$word" in
        off|on) ;;
        *) echo "usage: SETTINGS must be words from: off on (got '$word')" >&2; exit 2 ;;
    esac
done
[ -n "$settings" ] || { echo "usage: SETTINGS must name at least one of: off on" >&2; exit 2; }
command -v ffmpeg >/dev/null 2>&1 || skip "ffmpeg not found on PATH"
[ -x "$base_bin" ] || skip "baseline binary not executable: $base_bin"
[ -x "$new_bin" ] || skip "new binary not executable: $new_bin"
if [ -n "$(lsof -nP -iUDP:47101 -iUDP:47102 2>/dev/null)" ]; then
    skip "UDP 47101 or 47102 is already in use (another client is running); the app binds both"
fi

tmp=$(mktemp -d)
all_pids=""
server_pid=""
app_pid=""

alive() { kill -0 "$1" 2>/dev/null; }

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

stop_plain() {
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
    stop_plain "$app_pid"
    stop_server "$server_pid"
    for p in $all_pids; do alive "$p" && left="$left $p"; done
    if [ -n "$left" ]; then
        echo "FAIL: processes this script started are still running:$left" >&2
        [ "$status" -eq 0 ] && status=1
    else
        echo "cleanup: every recorded pid is gone"
    fi
    rm -rf "$tmp"
    exit "$status"
}
trap cleanup EXIT
trap 'exit 130' INT TERM

median() {  # numbers on stdin, one per line; prints the median or "-" if none
    sort -n | awk '{a[NR] = $1} END {if (NR == 0) {print "-"} else if (NR % 2) {print a[(NR + 1) / 2]} else {print (a[NR / 2] + a[NR / 2 + 1]) / 2}}'
}

# run_one BINARY SETTING(off|on) [TOML_LINE]: TOML_LINE, when not empty, is appended to the server config. Sets RUN_MEDIAN and RUN_METAL (1 if a MetalFX upscale line was seen).
run_one() {
    local bin=$1 setting=$2 extra=${3:-} port i=0 log="$tmp/app.log" slog="$tmp/server.log" mark
    local -a upargs
    if [ "$setting" = on ]; then upargs=(-upscale YES -upscaleTarget 2x); else upargs=(-upscale NO); fi
    port=$("$py" -c '
import socket
s = socket.socket()
s.bind(("127.0.0.1", 0))
print(s.getsockname()[1])')
    printf 'listen = "127.0.0.1"\ncontrol_port = %s\n' "$port" >"$tmp/server.toml"
    [ -n "$extra" ] && printf '%s\n' "$extra" >>"$tmp/server.toml"
    "$py" "$root/server/capture-streamd.py" --demo --config "$tmp/server.toml" >"$slog" 2>&1 &
    server_pid=$!
    disown "$server_pid" 2>/dev/null
    all_pids="$all_pids $server_pid"
    while ! grep -q "listening on" "$slog" 2>/dev/null; do
        alive "$server_pid" || { echo "server exited before listening" >&2; return 1; }
        i=$((i + 1))
        [ $i -gt 50 ] && { echo "server not listening within 10 s" >&2; return 1; }
        sleep 0.2
    done
    : >"$log"
    "$bin" --connect "127.0.0.1:$port" --mode 720p60 --log-stats "${upargs[@]}" >"$log" 2>&1 &
    app_pid=$!
    disown "$app_pid" 2>/dev/null
    all_pids="$all_pids $app_pid"
    sleep "$discard"
    alive "$app_pid" || { echo "app exited early: $(tail -2 "$log")" >&2; return 1; }
    mark=$(wc -l <"$log" | tr -d ' ')
    sleep $((run_seconds - discard))
    alive "$app_pid" || { echo "app exited during the run: $(tail -2 "$log")" >&2; return 1; }
    tail -n +$((mark + 1)) "$log" >"$tmp/run.log"
    RUN_MEDIAN=$(sed -n 's/.* video \(-\{0,1\}[0-9][0-9]*\)ms.*/\1/p' "$tmp/run.log" | median)
    if grep -q 'metalfx [0-9]*×[0-9]* → [0-9]*×[0-9]*' "$tmp/run.log"; then RUN_METAL=1; else RUN_METAL=0; fi
    stop_plain "$app_pid"
    app_pid=""
    stop_server "$server_pid"
    server_pid=""
    return 0
}

# Interleaved rounds for one setting. Results go to files named <label>_<setting>_<pass>: one median per run.
measure() {  # SETTING PASS
    local setting=$1 pass=$2 r
    : >"$tmp/B_${setting}_$pass"
    : >"$tmp/N_${setting}_$pass"
    for r in $(seq 1 "$rounds"); do
        run_one "$base_bin" "$setting" "$base_extra" || exit 1
        echo "$RUN_MEDIAN" >>"$tmp/B_${setting}_$pass"
        [ "$RUN_METAL" = 1 ] && touch "$tmp/B_${setting}_metal"
        echo "  [$setting pass $pass round $r] baseline median ${RUN_MEDIAN} ms (metalfx upscale seen: $RUN_METAL)"
        run_one "$new_bin" "$setting" "$new_extra" || exit 1
        echo "$RUN_MEDIAN" >>"$tmp/N_${setting}_$pass"
        [ "$RUN_METAL" = 1 ] && touch "$tmp/N_${setting}_metal"
        echo "  [$setting pass $pass round $r] new      median ${RUN_MEDIAN} ms (metalfx upscale seen: $RUN_METAL)"
    done
}

# summarize SETTING PASS: sets SUM_B, SUM_N, SUM_SPREAD, SUM_MARGIN, SUM_HIGHER, SUM_DIFF, SUM_SLOW (1 if slower than margin)
summarize() {
    local s=$1 p=$2
    SUM_B=$(grep -v '^-$' "$tmp/B_${s}_$p" | median)
    SUM_N=$(grep -v '^-$' "$tmp/N_${s}_$p" | median)
    SUM_SPREAD=$(grep -v '^-$' "$tmp/B_${s}_$p" | sort -n | awk '{a[NR] = $1} END {if (NR) print a[NR] - a[1]; else print 0}')
    SUM_MARGIN=$(awk -v s="$SUM_SPREAD" 'BEGIN {print (s > 3) ? s : 3}')
    # In how many paired rounds the new build read higher than the baseline: a steady small rise hides inside the margin.
    SUM_HIGHER=$(paste -d' ' "$tmp/B_${s}_$p" "$tmp/N_${s}_$p" |
        awk '$1 != "-" && $2 != "-" {n++; if ($2 + 0 > $1 + 0) h++} END {printf "%d of %d rounds", h + 0, n + 0}')
    if [ "$SUM_B" = "-" ] || [ "$SUM_N" = "-" ]; then
        SUM_DIFF="-"
        SUM_SLOW=0
    else
        SUM_DIFF=$(awk -v n="$SUM_N" -v b="$SUM_B" 'BEGIN {print n - b}')
        SUM_SLOW=$(awk -v d="$SUM_DIFF" -v m="$SUM_MARGIN" 'BEGIN {print (d > m) ? 1 : 0}')
    fi
}

echo "baseline: $base_bin"
echo "new:      $new_bin"
echo "rounds=$rounds run=${run_seconds}s discard=${discard}s"

exit_code=0
rows=""
notes=""
for setting in $settings; do
    measure "$setting" 1
    summarize "$setting" 1
    verdict="within margin"
    pass_used=1
    if [ "$setting" = on ] && { [ ! -e "$tmp/B_on_metal" ] || [ ! -e "$tmp/N_on_metal" ]; }; then
        rows="$rows
$(printf '%-14s %-9s %-9s %-8s %-8s %s' "upscaling on" "-" "-" "-" "-" "not measured (no MetalFX upscale line in the stats)")"
        notes="$notes
upscaling on: not measured, the stats lines never showed a MetalFX upscale; the owner must check it with a window larger than the frame."
        continue
    fi
    if [ "$SUM_SLOW" = 1 ]; then
        echo "  new build slower than the margin for upscaling $setting; repeating the full setting once"
        first_diff=$SUM_DIFF
        measure "$setting" 2
        summarize "$setting" 2
        pass_used=2
        if [ "$SUM_SLOW" = 1 ]; then
            if [ -n "$report_only" ]; then
                verdict="SLOWER in two full passes (first pass diff $first_diff ms), report-only so exit status unchanged"
            else
                verdict="SLOWER in two full passes (first pass diff $first_diff ms)"
                exit_code=1
            fi
        else
            verdict="first pass slower (diff $first_diff ms), repeat within margin"
        fi
    fi
    label="upscaling $setting"
    rows="$rows
$(printf '%-14s %-9s %-9s %-8s %-8s %s' "$label" "$SUM_B ms" "$SUM_N ms" "$SUM_SPREAD ms" "$SUM_MARGIN ms" "diff $SUM_DIFF ms: $verdict (pass $pass_used); new higher in $SUM_HIGHER")"
done

echo
printf '%-14s %-9s %-9s %-8s %-8s %s\n' "row" "baseline" "new" "spread" "margin" "result"
echo "$rows" | sed '/^$/d'
[ -n "$notes" ] && echo "$notes" | sed '/^$/d'
echo
echo "Limits: loopback delay reads about -2 to 2 ms (it can read slightly negative from the clock offset) and stats are whole milliseconds, so differences under the margin"
echo "are noise. This catches added queueing, not small regressions, and says nothing about Wi-Fi, a capture card or GPU load."
exit "$exit_code"
