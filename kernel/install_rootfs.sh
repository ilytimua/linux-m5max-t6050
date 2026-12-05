#!/bin/sh
# Write build/j714c-rootfs.img.zst onto the J714CLNX partition (run on macOS).
# Checks first that the target is the J714CLNX partition of the internal disk
# described in linux-window.conf, then asks for confirmation. Needs sudo.
set -e

here="$(cd "$(dirname "$0")" && pwd)"
conf="$here/linux-window.conf"
img="$here/build/j714c-rootfs.img.zst"
[ -f "$conf" ] && [ -f "$img" ] || { echo "missing $conf or $img"; exit 1; }

want_uuid="$(sed -n 's/^PARTUUID=//p' "$conf")"
want_offset="$(sed -n 's/^BYTE_OFFSET=//p' "$conf")"
want_size="$(sed -n 's/^BYTE_SIZE=//p' "$conf")"

# by partition UUID: the J714CLNX volume name is gone once ext4 is on it
info="$(diskutil info "$want_uuid")" || { echo "partition $want_uuid not found"; exit 1; }
field() { echo "$info" | awk -F': *' -v k="$1" '$1 ~ "^ *"k"$" {print $2; exit}'; }
dev="$(field 'Device Identifier')"
uuid="$(field 'Disk / Partition UUID' | tr 'A-Z' 'a-z')"
offset="$(field 'Partition Offset' | awk '{print $1}')"
size="$(field 'Disk Size' | sed -E 's/.*\(([0-9]+) Bytes\).*/\1/')"

echo "target: /dev/$dev uuid $uuid offset $offset size $size"
[ "$(field 'Part of Whole')" = disk0 ] || { echo "not on disk0"; exit 1; }
[ "$uuid" = "$want_uuid" ] && [ "$offset" = "$want_offset" ] && [ "$size" = "$want_size" ] || {
    echo "does not match linux-window.conf ($want_uuid $want_offset $want_size), stopping"; exit 1; }
case "$dev" in disk0s[0-9]*) ;; *) echo "unexpected device $dev"; exit 1 ;; esac
[ "$size" -ge 8589934592 ] || { echo "partition smaller than the 8 GiB image"; exit 1; }

printf "Overwrite /dev/%s (J714CLNX, %s bytes) with the Linux system? Type yes: " "$dev" "$size"
read answer
[ "$answer" = yes ] || { echo "cancelled"; exit 1; }

diskutil unmount "/dev/$dev" 2>/dev/null || true
zstd -dc "$img" | sudo dd of="/dev/r$dev" bs=4m
sync
echo "done: /dev/$dev now holds the Linux system (ext4, grows on first boot)"
