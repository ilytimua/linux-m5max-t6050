#!/usr/bin/env python3
"""Add a minimal __PRELINK_INFO segment to the hand-packed BootKC probe image.

kmutil configure-boot rejected the Codex pack_bootkc.py output with:
  Fileset Error: Invalid Mach-O boot properties. Failed to find __PRELINK_INFO segment
A real macOS kernelcache (MH_FILESET) carries a __PRELINK_INFO segment with one
__info section holding an XML plist (top-level keys KMBuildVersion, ManagerVersion,
OSPrelinkInfoContainsUUIDs, _PrelinkInfoDictionary, _PrelinkKCID). This appends such a
segment (empty _PrelinkInfoDictionary) so kmutil's boot-property derivation can find it.

The same change belongs in pack_bootkc.py for a source rebuild; done here as post-
processing because the packer's input (the m1n1 MH_FILESET) is not available locally.

Usage: add_prelink_info.py IN.macho OUT.macho
"""
import struct, sys

ALIGN = 0x4000
def up(x, a=ALIGN): return (x + a - 1) & ~(a - 1)

def main(src, dst):
    d = bytearray(open(src, "rb").read())
    magic, cpu, cpst, ft, ncmds, sizeofcmds, flags, res = struct.unpack_from("<IiiIIIII", d, 0)
    if magic != 0xfeedfacf or ft != 12:
        raise SystemExit("input is not an MH_FILESET (m1n1 BootKC)")
    if b"__PRELINK_INFO" in bytes(d[:32 + sizeofcmds]):
        raise SystemExit("already has __PRELINK_INFO")

    plist = (b'<?xml version="1.0" encoding="UTF-8"?>\n'
             b'<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
             b'"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
             b'<plist version="1.0"><dict>'
             b'<key>KMBuildVersion</key><string>m1n1-sptm-probe</string>'
             b'<key>ManagerVersion</key><integer>1</integer>'
             b'<key>OSPrelinkInfoContainsUUIDs</key><false/>'
             b'<key>_PrelinkInfoDictionary</key><array/>'
             b'</dict></plist>\n\x00')

    # highest vmaddr end across existing segments -> place the new one just above it
    off = 32; vmend = 0
    for _ in range(ncmds):
        c, cs = struct.unpack_from("<II", d, off)
        if c == 0x19:
            vm, vmsz = struct.unpack_from("<QQ", d, off + 24)
            vmend = max(vmend, vm + vmsz)
        off += cs

    fileoff = up(len(d)); vmaddr = up(vmend)
    d += bytes(fileoff - len(d)); d += plist; d += bytes(up(len(d)) - len(d))

    seg = struct.pack("<II16sQQQQiiII", 0x19, 72 + 80, b"__PRELINK_INFO",
                      vmaddr, up(len(plist)), fileoff, len(plist), 1, 1, 1, 0)
    sect = struct.pack("<16s16sQQIIIIIII4x", b"__info", b"__PRELINK_INFO",
                       vmaddr, len(plist), fileoff, 0, 0, 0, 0, 0, 0)
    newlc = seg + sect

    ins = 32 + sizeofcmds
    if ins + len(newlc) > 0x4000 or any(d[ins:ins + len(newlc)]):
        raise SystemExit("no free room in the 16 KiB header window")
    d[ins:ins + len(newlc)] = newlc
    struct.pack_into("<II", d, 16, ncmds + 1, sizeofcmds + len(newlc))

    open(dst, "wb").write(d)
    print("wrote %s (%d bytes); __PRELINK_INFO vm=%x foff=%x size=%d" %
          (dst, len(d), vmaddr, fileoff, len(plist)))

if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2])
