#!/bin/sh
# Build build/m1n1-j714c.bin: m1n1 (t6050 patches) with Linux appended as payload.
#   m1n1.bin + chosen.bootargs + DTB + Image.gz + m1n1_initramfs header + initramfs
# Install it on the stub volume with kmutil (see INSTALL_STANDALONE.md).
set -e

here="$(cd "$(dirname "$0")" && pwd)"
m1n1_bin="$here/../m1n1-t6050/build/m1n1.bin"
b="$here/build"
bootargs="${BOOTARGS:-console=tty0 fbcon=font:TER16x32 panic=0 rdinit=/init audit=0}"
# COMPRESS=xz uses build/Image.xz + build/initramfs.cpio.xz (smaller image)
comp="${COMPRESS:-gz}"
out="$b/m1n1-j714c${comp:+-$comp}.bin"
[ "$comp" = gz ] && out="$b/m1n1-j714c.bin"

cp "$m1n1_bin" "$out"
printf 'chosen.bootargs=%s\n' "$bootargs" >>"$out"
cat "$b/t6050-j714c.dtb" >>"$out"
cat "$b/Image.$comp" >>"$out"
python3 -c 'import os,sys; n=os.path.getsize(sys.argv[1]); sys.stdout.buffer.write(b"m1n1_initramfs"+n.to_bytes(4,"little"))' "$b/initramfs.cpio.$comp" >>"$out"
cat "$b/initramfs.cpio.$comp" >>"$out"
# iBoot on t6050 only starts raw boot objects whose size is a multiple of 16 KiB
python3 -c 'import os,sys; p=sys.argv[1]; n=os.path.getsize(p); open(p,"ab").write(bytes(-n % 0x4000))' "$out"

ls -l "$out"
shasum -a 256 "$out"
