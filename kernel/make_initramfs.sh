#!/bin/sh
# Build build/initramfs.cpio.gz: static busybox + fastfetch with its shared libs.
# Run inside the Fedora build VM:  limactl shell kbuild -- sh <this script>
set -e

here="$(cd "$(dirname "$0")" && pwd)"
root="$HOME/initramfs"

rm -rf "$root"
mkdir -p "$root/bin" "$root/etc" "$root/lib" "$root/lib64"

cp /usr/sbin/busybox "$root/bin/"
ln -s busybox "$root/bin/sh"
# /init boots the J714CLNX system: its file system UUID (make_rootfs.sh) and
# the first 512-byte sector of the write window (make_linux_window.sh)
# NOROOT=1: stay in the initramfs (no switch to the system on the partition)
root_start=0
if [ -f "$here/linux-window.conf" ] && [ -z "$NOROOT" ]; then
    root_start=$(( $(sed -n 's/^START_LBA=//p' "$here/linux-window.conf") * 8 ))
fi
sed -e "s/@ROOT_UUID@/6a714c00-5e0d-4f5a-9d1c-000000000001/" \
    -e "s/@ROOT_START@/$root_start/" "$here/init" > "$root/init"
chmod +x "$root/init" "$root/bin/busybox"

# fastfetch and the libraries it links against
ff="$(command -v fastfetch)"
cp "$ff" "$root/bin/fastfetch"
ldd "$ff" | awk '/=>/ {print $3} /^\t\/lib/ {print $1}' | while read -r lib; do
    [ -f "$lib" ] || continue
    case "$lib" in
        /lib/*) cp -L "$lib" "$root/lib/" ;;
        *) cp -L "$lib" "$root/lib64/" ;;
    esac
done

# config files: inittab, rc.report, passwd, group, profile
cp -R "$here/rootfs/." "$root/"
mkdir -p "$root/root" "$root/tmp"

cat > "$root/etc/os-release" <<'EOF'
NAME="j714c bring-up"
PRETTY_NAME="j714c bring-up Linux (MacBook Pro M5 Max)"
ID=linux
VERSION_ID=0
EOF
echo "j714c" > "$root/etc/hostname"

(cd "$root" && find . | cpio -o -H newc --owner root:root 2>/dev/null | gzip -9) \
    > "$here/build/initramfs.cpio.gz"
ls -l "$here/build/initramfs.cpio.gz"
