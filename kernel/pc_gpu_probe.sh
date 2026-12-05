#!/usr/bin/env bash
# Read-only GPU / ASC / PMGR probe on t6050 (no Linux involved).
# Run on the Linux PC while the MacBook shows "Running proxy...".
set -u

M1N1="${M1N1:-$HOME/macfix/m1n1-t6050}"
HERE="$(cd "$(dirname "$0")" && pwd)"
NAME="$(date +%Y%m%d-%H%M%S)-gpu-probe"
OUT="$HOME/macfix/results/$NAME"
mkdir -p "$OUT"
exec > >(tee "$OUT/log.txt") 2>&1

[ -f "$HERE/t6050_gpu_probe.py" ] || { echo "Not found: $HERE/t6050_gpu_probe.py"; exit 1; }
[ -d "$M1N1/proxyclient/tools" ] || { echo "Not found: $M1N1/proxyclient/tools"; exit 1; }
cp "$HERE/t6050_gpu_probe.py" "$M1N1/proxyclient/tools/"

if [ ! -e /dev/m1n1 ]; then
    echo "No /dev/m1n1: m1n1 is not connected."
    exit 1
fi

timeout --foreground 120 toolbox run -c m1n1 env M1N1DEVICE=/dev/m1n1 \
    python3 "$M1N1/proxyclient/tools/t6050_gpu_probe.py" < /dev/null
echo "exit code: $?"
pkill -f "tools/t6050_gpu_probe.py" 2>/dev/null

cd "$HOME/macfix/results"
tar -czf "$NAME.tar.gz" "$NAME"
echo
echo "Done. Log: $OUT/log.txt"
echo "Archive: $HOME/macfix/results/$NAME.tar.gz"
