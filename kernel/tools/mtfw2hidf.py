#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Convert the macOS trackpad firmware (<board>_Multitouch.im4p) into the
"HIDF" container that the Linux dockchannel-hid driver loads as
apple/tpmtfw-<board>.bin. Same output format as asahi-installer's
asahi_firmware/multitouch.py; independent implementation (macOS only, uses
libcompression for LZFSE).

The input is an Apple binary: keep it and the output local, never publish them.
Usage: mtfw2hidf.py <...>_Multitouch.im4p <out.bin>
"""
import ctypes, plistlib, struct, sys
import xml.etree.ElementTree as ET


def der(buf, off):
    tag = buf[off]; off += 1
    ln = buf[off]; off += 1
    if ln & 0x80:
        n = ln & 0x7f
        ln = int.from_bytes(buf[off:off + n], "big"); off += n
    return tag, buf[off:off + ln], off + ln


def im4p_payload(data):
    tag, seq, _ = der(data, 0)
    assert tag == 0x30
    off = 0
    items = []
    while off < len(seq):
        t, v, off = der(seq, off)
        items.append((t, v))
    assert items[0] == (0x16, b"IM4P"), "not an IM4P"
    kind = items[1][1].decode()
    payload = items[3][1]
    if len(items) > 4 and items[4][0] == 0x30:  # compression info
        c = items[4][1]
        t1, ctype, o = der(c, 0)
        t2, rsize, _ = der(c, o)
        assert int.from_bytes(ctype, "big") == 1, "unknown compression"
        rsize = int.from_bytes(rsize, "big")
        lib = ctypes.CDLL("libcompression.dylib")
        dst = ctypes.create_string_buffer(rsize)
        n = lib.compression_decode_buffer(dst, rsize, payload, len(payload), None, 0x801)
        assert n == rsize, "LZFSE decode failed"
        payload = dst.raw
    return kind, payload


def load_plist(xml):
    root = ET.fromstring(xml.decode("ascii"))
    ids = {}

    def copy(el):
        if "ID" in el.attrib:
            ids[el.attrib["ID"]] = el
        if "IDREF" in el.attrib:
            return copy(ids[el.attrib["IDREF"]])
        e = ET.Element(el.tag)
        e.text = el.text
        for c in el:
            e.append(copy(c))
        return e

    pl = ET.Element("plist")
    pl.append(copy(root))
    return plistlib.loads(ET.tostring(pl))


IFACE = object()   # marks where the driver patches in the interface number


def enc(o):
    if o is IFACE:
        yield IFACE
    elif o is True:
        yield b"\xf5"
    elif isinstance(o, dict):
        assert len(o) < 0x10
        yield bytes([0xa0 + len(o)])
        for k, v in o.items():
            yield from enc(k)
            yield from enc(v)
    elif isinstance(o, list):
        assert len(o) < 0x18
        yield bytes([0x80 + len(o)])
        for v in o:
            yield from enc(v)
    elif isinstance(o, str):
        s = o.encode() + b"\0"
        if len(s) < 0x18:
            yield bytes([0x60 + len(s)])
        else:
            assert len(s) <= 0xff
            yield bytes([0x78, len(s)])
        yield s
    elif isinstance(o, int):
        if o < 0x18:
            yield bytes([o])
        elif o <= 0xff:
            yield bytes([0x18, o])
        elif o <= 0xffff:
            yield b"\x19" + struct.pack(">H", o)
        else:
            yield b"\x1a" + struct.pack(">I", o)
    elif isinstance(o, bytes):
        assert len(o) <= 0xffff
        yield ("align", 4, 3)   # payload must start 4-aligned after the 3-byte header
        yield struct.pack(">BH", 0x59, len(o))
        yield o
    else:
        raise TypeError(type(o))


def trackpad_bin(cfg):
    for i in cfg:
        if i["Type"] == "Config":
            for j in i["Config"]["Interface Config"]:
                if "HIDRecorder Descriptor" not in j:
                    j["bInterfaceNumber"] = IFACE
    out = bytearray()
    iface_off = None
    for b in enc(cfg):
        if b is IFACE:
            assert iface_off is None
            iface_off = len(out)
            out += b"\0"
        elif isinstance(b, tuple):
            _, align, extra = b
            if (len(out) + extra) % align:
                out += b"\xd3" * (align - (len(out) + extra) % align)
        else:
            out += b
    assert iface_off is not None
    hdr = struct.pack("<4sIIII12x", b"HIDF", 1, 32, len(out), iface_off)
    return hdr + bytes(out)


def main():
    kind, payload = im4p_payload(open(sys.argv[1], "rb").read())
    print("im4p type:", kind)
    pl = load_plist(payload.rstrip(b"\0"))
    done = 0
    for key, val in pl.items():
        print("entry:", key)
        if key.startswith("C1FD"):          # trackpad
            data = trackpad_bin(val)
            open(sys.argv[2], "wb").write(data)
            print("written %s (%d bytes)" % (sys.argv[2], len(data)))
            done += 1
    assert done == 1, "expected exactly one trackpad entry"


if __name__ == "__main__":
    main()
