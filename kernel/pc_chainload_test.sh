#!/usr/bin/env bash
# Test build/m1n1-j714c.bin without installing it: chainload it over USB from
# the m1n1 that is currently installed. The new m1n1 then behaves exactly as if
# iBoot had started it (5 s proxy window, then the embedded Linux).
# Its log and any crash dump appear on the MacBook screen.
set -u

M1N1="${M1N1:-$HOME/macfix/m1n1-t6050}"
HERE="$(cd "$(dirname "$0")" && pwd)"
IMAGE="${IMAGE:-$HERE/build/m1n1-j714c.bin}"
NAME="$(date +%Y%m%d-%H%M%S)-chainload"
OUT="$HOME/macfix/results/$NAME"
mkdir -p "$OUT"
exec > >(tee "$OUT/log.txt") 2>&1

[ -f "$IMAGE" ] || { echo "Not found: $IMAGE"; exit 1; }
[ -f "$M1N1/proxyclient/tools/chainload.py" ] || { echo "Not found: $M1N1/proxyclient/tools/chainload.py"; exit 1; }
sha256sum "$IMAGE"

if [ ! -e /dev/m1n1 ]; then
    echo "Waiting up to 120 s for /dev/m1n1 (power on the MacBook into TEST MACOS now)..."
    for i in $(seq 1 1200); do
        [ -e /dev/m1n1 ] && break
        sleep 0.1
    done
fi
[ -e /dev/m1n1 ] || { echo "No /dev/m1n1: m1n1 is not connected."; exit 1; }

timeout --foreground 120 toolbox run -c m1n1 env M1N1DEVICE=/dev/m1n1 \
    python3 "$M1N1/proxyclient/tools/chainload.py" -r "$IMAGE" < /dev/null
echo "exit code: $? (a disconnect after 'Jumping' is expected)"
pkill -f "tools/chainload.py" 2>/dev/null

cd "$HOME/macfix/results"
tar -czf "$NAME.tar.gz" "$NAME"
echo
echo "Now watch the MacBook screen: m1n1 log, 'Waiting 5 s ...', then Linux."
echo "Log: $OUT/log.txt"
