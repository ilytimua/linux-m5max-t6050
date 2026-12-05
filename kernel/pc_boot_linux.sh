#!/usr/bin/env bash
# Boot j714c Linux directly from m1n1 (no hypervisor). Output goes to the MacBook screen.
# Run on the Linux PC while the MacBook shows "Running proxy...".
set -u

M1N1="${M1N1:-$HOME/macfix/m1n1-t6050}"
HERE="$(cd "$(dirname "$0")" && pwd)"
BOOTARGS="${BOOTARGS:-apple_rtkit.dyndbg=+p console=tty0 fbcon=font:TER16x32 ignore_loglevel panic=0 rdinit=/init}"
NAME="$(date +%Y%m%d-%H%M%S)-boot"
OUT="$HOME/macfix/results/$NAME"
mkdir -p "$OUT"
exec > >(tee "$OUT/log.txt") 2>&1

echo "== files"
for f in build/Image.gz build/t6050-j714c.dtb build/initramfs.cpio.gz t6050_linux.py; do
    [ -f "$HERE/$f" ] || { echo "Not found: $HERE/$f"; exit 1; }
done
[ -d "$M1N1/proxyclient/tools" ] || { echo "Not found: $M1N1/proxyclient/tools"; exit 1; }
cp "$HERE/t6050_linux.py" "$M1N1/proxyclient/tools/"
(cd "$HERE" && sha256sum build/Image.gz build/t6050-j714c.dtb build/initramfs.cpio.gz)

echo "== ports"
# With the standalone m1n1 the proxy is only offered for 5 s at boot,
# so this script may be started before the MacBook is powered on.
if [ ! -e /dev/m1n1 ]; then
    echo "Waiting up to 120 s for /dev/m1n1 (power on the MacBook into TEST MACOS now)..."
    for i in $(seq 1 1200); do
        [ -e /dev/m1n1 ] && break
        sleep 0.1
    done
fi
if [ ! -e /dev/m1n1 ]; then
    echo "No /dev/m1n1: m1n1 is not connected."
    exit 1
fi

echo "== boot"
timeout --foreground 120 toolbox run -c m1n1 env M1N1DEVICE=/dev/m1n1 \
    python3 "$M1N1/proxyclient/tools/t6050_linux.py" \
    -b "$BOOTARGS" \
    "$HERE/build/Image.gz" "$HERE/build/t6050-j714c.dtb" "$HERE/build/initramfs.cpio.gz" < /dev/null
echo "exit code: $? (after 'Booting Linux' a disconnect or timeout is expected)"
pkill -f "tools/t6050_linux.py" 2>/dev/null

journalctl -k -n 40 --no-pager > "$OUT/dmesg.txt" 2>&1
cd "$HOME/macfix/results"
tar -czf "$NAME.tar.gz" "$NAME"
echo
echo "Now look at the MacBook screen and take a photo (wait about 30 s for the report)."
echo "Log archive: $HOME/macfix/results/$NAME.tar.gz"
