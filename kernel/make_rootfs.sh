#!/bin/sh
# Build build/j714c-rootfs.img.zst: a minimal Fedora aarch64 system as an ext4
# image for the J714CLNX partition. Run inside the Fedora build VM:
#   limactl shell kbuild -- sh <this script>
# The image is 8 GiB; the system grows the file system to the whole partition
# on its first boot (j714c-grow-root.service).
set -e

here="$(cd "$(dirname "$0")" && pwd)"
root="$HOME/j714c-root"
img="$HOME/j714c-rootfs.img"
release="${RELEASE:-44}"
# fixed file system UUID: the initramfs finds the root partition by it
fsuuid="6a714c00-5e0d-4f5a-9d1c-000000000001"

if [ -z "$SKIP_INSTALL" ]; then
sudo rm -rf "$root"
sudo mkdir -p "$root"
sudo dnf -y -q --installroot="$root" --releasever="$release" --use-host-config \
    --setopt=install_weak_deps=False install \
    systemd systemd-udev bash coreutils util-linux e2fsprogs dnf5 passwd \
    shadow-utils kbd vim-minimal less procps-ng iproute findutils grep sed \
    gawk tar which file sudo fastfetch nano diffutils hostname rpm ncurses \
    systemd-networkd systemd-resolved iputils usbutils dbus-broker dbus-common
fi

# first boot settings, so systemd-firstboot does not ask on the console
sudo systemd-firstboot --root="$root" --force --locale=C.UTF-8 \
    --keymap=us --timezone=Europe/Belgrade --hostname=j714c --setup-machine-id
# root without a password (passwd -R is refused by SELinux in the build VM)
sudo sed -i 's/^root:[^:]*:/root::/' "$root/etc/shadow"
sudo systemd-hwdb --root="$root" update 2>/dev/null || true

sudo tee "$root/etc/fstab" >/dev/null <<EOF
UUID=$fsuuid / ext4 defaults,noatime 0 1
EOF

# root login on the built-in screen without a password (personal machine)
sudo mkdir -p "$root/etc/systemd/system/getty@tty1.service.d"
sudo tee "$root/etc/systemd/system/getty@tty1.service.d/autologin.conf" >/dev/null <<'EOF'
[Service]
ExecStart=
ExecStart=-/sbin/agetty --autologin root --noclear %I $TERM
EOF

# Every NVMe partition except this root file system is read-only for the
# block layer (the driver itself refuses writes outside the Linux partition).
# 99-: after 60-persistent-storage, which imports ID_FS_UUID (with 60- the
# UUID was still empty and the root partition was marked read-only too).
sudo rm -f "$root/etc/udev/rules.d/60-j714c-readonly.rules"
sudo tee "$root/etc/udev/rules.d/99-j714c-readonly.rules" >/dev/null <<EOF
ACTION=="add|change", SUBSYSTEM=="block", KERNEL=="nvme0n1p*", ENV{ID_FS_UUID}!="$fsuuid", ENV{ID_PART_ENTRY_UUID}!="$(sed -n s/^PARTUUID=//p "$here/linux-window.conf")", RUN+="/usr/sbin/blockdev --setro /dev/%k"
ACTION=="add|change", SUBSYSTEM=="block", KERNEL=="nvme0n[2-9]", RUN+="/usr/sbin/blockdev --setro /dev/%k"
EOF

# network over USB (Android USB tethering: rndis_host/cdc_ncm, USB Ethernet:
# cdc_ether/...): DHCP on every USB network interface
sudo mkdir -p "$root/etc/systemd/network"
sudo tee "$root/etc/systemd/network/20-usb.network" >/dev/null <<'EOF'
[Match]
Driver=rndis_host cdc_ether cdc_ncm r8152 ax88179_178a asix

[Network]
DHCP=yes
EOF
for unit in systemd-networkd.service systemd-resolved.service; do
    sudo ln -sf "/usr/lib/systemd/system/$unit" \
        "$root/etc/systemd/system/multi-user.target.wants/$unit"
done
sudo ln -sf ../run/systemd/resolve/stub-resolv.conf "$root/etc/resolv.conf"

# grow the 8 GiB image to the whole partition once
sudo tee "$root/usr/local/sbin/j714c-grow-root" >/dev/null <<'EOF'
#!/bin/sh
dev="$(findmnt -n -o SOURCE /)"
resize2fs "$dev" && touch /var/lib/j714c-grown
EOF
sudo chmod +x "$root/usr/local/sbin/j714c-grow-root"
sudo tee "$root/etc/systemd/system/j714c-grow-root.service" >/dev/null <<'EOF'
[Unit]
Description=Grow the root file system to the whole J714CLNX partition
ConditionPathExists=!/var/lib/j714c-grown

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/j714c-grow-root

[Install]
WantedBy=multi-user.target
EOF
sudo ln -sf ../j714c-grow-root.service \
    "$root/etc/systemd/system/multi-user.target.wants/j714c-grow-root.service"

# no network or Bluetooth hardware yet: skip waiting for them
sudo ln -sf /dev/null "$root/etc/systemd/system/systemd-networkd-wait-online.service"
sudo ln -sf /dev/null "$root/etc/systemd/system/NetworkManager-wait-online.service"

sudo tee "$root/etc/profile.d/j714c.sh" >/dev/null <<'EOF'
[ "$(tty)" = /dev/tty1 ] && [ -z "$J714C_SHOWN" ] && export J714C_SHOWN=1 && fastfetch
EOF
sudo cp "$here/rootfs/bin/nvme-check" "$here/rootfs/bin/usb-check" "$here/rootfs/bin/smp-probe" "$here/rootfs/bin/smp-cpuregs" "$here/rootfs/bin/smp-try" "$here/rootfs/bin/smp-try2" "$here/rootfs/bin/smp-try3" "$here/rootfs/bin/smp-try4" "$here/rootfs/bin/smp-try5" "$here/rootfs/bin/smp-dbg" "$here/rootfs/bin/smp-impl" "$here/rootfs/bin/smp-try6" "$here/rootfs/bin/smp-try7" "$here/rootfs/bin/smp-scan" "$here/rootfs/bin/smp-try8" "$here/rootfs/bin/smp-try9" "$here/rootfs/bin/smp-try10" "$here/rootfs/bin/smp-try11" "$here/rootfs/bin/smp-pmp" "$here/rootfs/bin/smp-pmp2" "$here/rootfs/bin/smp-pmp3" "$here/rootfs/bin/smp-impl64" "$here/rootfs/bin/smp-try12" "$here/rootfs/bin/smp-try13" "$here/rootfs/bin/smp-try14" "$here/rootfs/bin/smp-try15" "$here/rootfs/bin/smp-try16" "$here/rootfs/bin/smp-scan64" "$here/rootfs/bin/smp-wakeall" "$here/rootfs/bin/smp-scanreg" "$here/rootfs/bin/setup-shell" "$here/rootfs/bin/smp-sysregs" "$here/rootfs/bin/smp-try17" "$here/rootfs/bin/smp-dump18" "$here/rootfs/bin/smp-try19" "$root/usr/local/bin/"

sudo rm -rf "$root/var/cache/dnf" "$root/var/cache/libdnf5"
rm -f "$img"
truncate -s 8G "$img"
sudo mkfs.ext4 -q -F -U "$fsuuid" -L j714c-root -d "$root" "$img"
sudo chown "$(id -u):$(id -g)" "$img"
zstd -q -f -T0 -10 "$img" -o "$here/build/j714c-rootfs.img.zst"
ls -l "$here/build/j714c-rootfs.img.zst"
echo "FS_UUID=$fsuuid"
