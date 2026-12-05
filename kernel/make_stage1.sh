#!/bin/sh
# Build build/m1n1-stage1-cfg.bin: the small stage-1 m1n1 (built with CHAINLOADING=1)
# plus the line that tells it to load m1n1/boot.bin from the FAT partition.
# Usage: ./make_stage1.sh [PARTITION-UUID]   (default: look up the J714CESP volume)
set -e

here="$(cd "$(dirname "$0")" && pwd)"
b="$here/build"
uuid="${1:-}"

if [ -z "$uuid" ]; then
    dev="$(diskutil info J714CESP 2>/dev/null | awk -F': *' '/Device Identifier/ {print $2}')"
    [ -n "$dev" ] || { echo "J714CESP partition not found; pass its UUID as an argument"; exit 1; }
    uuid="$(diskutil info "$dev" | awk -F': *' '/Disk \/ Partition UUID/ {print $2}')"
fi
uuid="$(echo "$uuid" | tr 'A-Z' 'a-z')"
echo "ESP partition UUID: $uuid"

cp "$b/m1n1-stage1.bin" "$b/m1n1-stage1-cfg.bin"
printf 'chainload=%s;m1n1/boot.bin\n' "$uuid" >>"$b/m1n1-stage1-cfg.bin"
# iBoot on t6050 only starts raw boot objects whose size is a multiple of 16 KiB
python3 -c 'import os,sys; p=sys.argv[1]; n=os.path.getsize(p); open(p,"ab").write(bytes(-n % 0x4000))' "$b/m1n1-stage1-cfg.bin"
ls -l "$b/m1n1-stage1-cfg.bin"
tail -c 80 "$b/m1n1-stage1-cfg.bin"; echo
