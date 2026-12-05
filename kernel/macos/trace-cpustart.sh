#!/bin/sh
# Trace what macOS writes to PMGR when it stops and restarts one CPU core.
# macOS starts secondary cores fine (through SPTM); in raw mode (m1n1) they power up but
# never execute. This records the register writes of the working path for comparison.
# Needs root, SIP disabled (DTrace fbt) and the boot-arg processor_exit=1 (otherwise
# cpuctl offline/online fails with "processor_exit(N) failed").
# Run on macOS: sudo sh trace-cpustart.sh [CPU]
# Output: work/info/cpustart-trace.txt next to this project (Apple-derived, keep local).
set -u
CPU="${1:-1}"
here="$(cd "$(dirname "$0")" && pwd)"
OUT="$here/../../work/info/cpustart-trace.txt"
mkdir -p "$(dirname "$OUT")"
[ "$(id -u)" = 0 ] || { echo "run with sudo"; exit 1; }
case " $(sysctl -n kern.bootargs) " in *" processor_exit=1 "*) ;; *)
    echo "boot-arg processor_exit=1 is not set; cpuctl offline will fail"; exit 1 ;; esac

D=$(mktemp -t cpustart).d
# The per-cluster performance-state writes (ACC +0xe20020 and their PMGR mirrors) happen
# thousands of times per second and are left out.
cat > "$D" <<'EOF'
#pragma D option quiet
#pragma D option bufsize=16m
#pragma D option switchrate=100hz
fbt:com.apple.driver.ApplePMGR:*writeReg32*:entry,
fbt:com.apple.driver.AppleT6050PMGR:*writeReg32*:entry
{
	printf("%d %s map=%x off=%x val=%x mask=%x\n", timestamp / 1000, probefunc, arg1, arg2, arg3, arg4);
}
fbt:com.apple.driver.ApplePMGR:*writeReg64*:entry
/ arg2 != 0x20 && !(arg2 >= 0x10f80 && arg2 <= 0x10fa0) && !(arg2 >= 0x113a8 && arg2 <= 0x113b8) /
{
	printf("%d %s map=%x off=%x val=%x mask=%x\n", timestamp / 1000, probefunc, arg1, arg2, arg3, arg4);
}
fbt:com.apple.driver.AppleT6050PMGR:*writeACCReg*:entry
/ arg2 != 0xe20020 /
{
	printf("%d %s cluster=%x off=%x val=%x\n", timestamp / 1000, probefunc, arg1, arg2, arg3);
}
fbt:com.apple.driver.ApplePMGR:*enableCPUCore*:entry,
fbt:com.apple.driver.ApplePMGR:*configMiscCores*:entry,
fbt:com.apple.driver.ApplePMGR:*enableCluster*:entry,
fbt:com.apple.driver.ApplePMGR:*configCPUComplexPowerState*:entry,
fbt:com.apple.driver.ApplePMGR:*restoreACC*:entry,
fbt:com.apple.driver.AppleT6050PMGR:*configCPUComplexPowerState*:entry,
fbt:com.apple.driver.AppleT6050PMGR:*restoreACC*:entry
{
	printf("%d >> %s a1=%x a2=%x a3=%x\n", timestamp / 1000, probefunc, arg1, arg2, arg3);
}
tick-10s { exit(0); }
EOF

echo "core $CPU before: $(cpuctl list | grep "^CPU$CPU:")"
dtrace -Z -s "$D" -o "$OUT.raw" &
DT=$!
sleep 3
echo "=== offline cpu $CPU"; cpuctl offline "$CPU"; sleep 1
echo "    now: $(cpuctl list | grep "^CPU$CPU:")"
echo "=== online cpu $CPU";  cpuctl online "$CPU"; sleep 1
echo "    now: $(cpuctl list | grep "^CPU$CPU:")"
wait "$DT"
{ echo "# cpuctl offline/online $CPU, $(date)"; sort -n "$OUT.raw"; } > "$OUT"; rm -f "$OUT.raw" "$D"
echo "=== $(grep -c . "$OUT") lines in $OUT"
