#!/usr/bin/env bash
# Run on the Linux PC while the MacBook shows "Running proxy..." in m1n1.
# Collects everything into ~/macfix/results/<timestamp>-probe.tar.gz
set -u

M1N1="${M1N1:-$HOME/macfix/m1n1-t6050}"
DEV="${M1N1DEVICE:-/dev/m1n1}"
NAME="$(date +%Y%m%d-%H%M%S)-probe"
OUT="$HOME/macfix/results/$NAME"
mkdir -p "$OUT"
exec > >(tee "$OUT/log.txt") 2>&1

echo "== m1n1 tree"
if [ ! -f "$M1N1/proxyclient/tools/t6050_probe.py" ]; then
    echo "Not found: $M1N1/proxyclient/tools/t6050_probe.py"
    echo "Unpack m1n1-t6050.tar.gz into ~/macfix first."
    exit 1
fi
git -C "$M1N1" log --oneline -1 2>/dev/null

echo "== ports"
for t in /dev/ttyACM*; do
    [ -e "$t" ] || continue
    echo "$t: $(udevadm info -q property -n "$t" | grep -E '^ID_(VENDOR_ID|MODEL_ID|SERIAL)=' | tr '\n' ' ')"
done
if [ ! -e "$DEV" ]; then
    echo "No $DEV: m1n1 (USB 1209:316d) is not connected."
    echo "Check: MacBook shows 'Running proxy...', udev rule installed, try another USB-C port or cable."
    journalctl -k -n 40 --no-pager 2>/dev/null || sudo dmesg | tail -40
    exit 1
fi
ls -l "$DEV" "$(readlink -f "$DEV")"

echo "== probe ($DEV)"
cd "$OUT"
toolbox run -c m1n1 env M1N1DEVICE="$DEV" python3 "$M1N1/proxyclient/tools/t6050_probe.py"
echo "probe exit code: $?"

echo "== usb"
lsusb 2>/dev/null | grep -i apple
journalctl -k -n 80 --no-pager > "$OUT/dmesg.txt" 2>&1

cd "$HOME/macfix/results"
tar -czf "$NAME.tar.gz" "$NAME"
echo
echo "Done. Copy this file to the Mac: $HOME/macfix/results/$NAME.tar.gz"
