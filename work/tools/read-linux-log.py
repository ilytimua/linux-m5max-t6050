#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Strictly read-only ext4 reader to extract Linux logs from J714CLNX (/dev/rdisk0s6) on macOS."""

import argparse
import os
import stat
import struct
import sys
import time

DEFAULT_DEV = "/dev/rdisk0s6"
DEFAULT_SRC = "/root/gpu-init-mmio.log"
DEFAULT_OUT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "..", "results", "gpu-init-mmio.log"))

SECTOR_SIZE = 4096
EXT4_SUPER_OFFSET = 1024
EXT4_SUPER_MAGIC = 0xEF53
EXT4_INCOMPAT_64BIT = 0x0080
EXT4_EXTENTS_FL = 0x00080000
EXT4_EXT_MAGIC = 0xF30A
EXT4_ROOT_INO = 2


class AlignedReader:
    """Read-only sector-aligned reader compatible with macOS raw disk devices (/dev/rdisk*)."""

    def __init__(self, path, sector_size=SECTOR_SIZE):
        self.path = path
        self.sector_size = sector_size
        self.fd = os.open(path, os.O_RDONLY)

    def close(self):
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def read(self, offset, size):
        if size <= 0:
            return b""
        sec = self.sector_size
        a_off = (offset // sec) * sec
        lead = offset - a_off
        total = ((lead + size + sec - 1) // sec) * sec
        chunks = []
        done = 0
        while done < total:
            chunk = os.pread(self.fd, total - done, a_off + done)
            if not chunk:
                break
            chunks.append(chunk)
            done += len(chunk)
        buf = b"".join(chunks)
        return buf[lead : lead + size]


class Ext4Reader:
    """Minimal read-only ext4 parser supporting 64-bit GDTs, extent trees, and classic block maps."""

    def __init__(self, reader):
        self.r = reader
        sb = self.r.read(EXT4_SUPER_OFFSET, 1024)
        if len(sb) < 264:
            raise ValueError("superblock truncated")
        magic = struct.unpack_from("<H", sb, 0x38)[0]
        if magic != EXT4_SUPER_MAGIC:
            raise ValueError(f"not an ext2/3/4 filesystem (magic={magic:#x})")

        self.inodes_count = struct.unpack_from("<I", sb, 0x00)[0]
        self.first_data_block = struct.unpack_from("<I", sb, 0x14)[0]
        log_bs = struct.unpack_from("<I", sb, 0x18)[0]
        self.block_size = 1024 << log_bs
        self.blocks_per_group = struct.unpack_from("<I", sb, 0x20)[0]
        self.inodes_per_group = struct.unpack_from("<I", sb, 0x28)[0]
        rev = struct.unpack_from("<I", sb, 0x4C)[0]
        inode_sz = struct.unpack_from("<H", sb, 0x58)[0] if rev >= 1 else 128
        self.inode_size = inode_sz or 128
        self.incompat = struct.unpack_from("<I", sb, 0x60)[0]
        raw_vol = sb[0x78:0x88].split(b"\x00", 1)[0]
        self.volume_name = raw_vol.decode("utf-8", "replace")
        raw_desc_sz = struct.unpack_from("<H", sb, 0xFE)[0]
        self.desc_size = raw_desc_sz if ((self.incompat & EXT4_INCOMPAT_64BIT) and raw_desc_sz >= 64) else 32
        self.gdt_offset = self.block_size if self.block_size > EXT4_SUPER_OFFSET else 2048

    def _group_inode_table_offset(self, group):
        desc = self.r.read(self.gdt_offset + group * self.desc_size, self.desc_size)
        if len(desc) < 32:
            raise ValueError(f"group descriptor {group} truncated")
        lo = struct.unpack_from("<I", desc, 0x08)[0]
        hi = struct.unpack_from("<I", desc, 0x28)[0] if self.desc_size >= 64 else 0
        return ((hi << 32) | lo) * self.block_size

    def read_inode(self, ino):
        if ino < 1 or ino > self.inodes_count:
            raise ValueError(f"inode {ino} out of range (1..{self.inodes_count})")
        group = (ino - 1) // self.inodes_per_group
        idx = (ino - 1) % self.inodes_per_group
        it_off = self._group_inode_table_offset(group)
        raw = self.r.read(it_off + idx * self.inode_size, min(self.inode_size, 160))
        if len(raw) < 128:
            raise ValueError(f"inode {ino} truncated")
        i_mode = struct.unpack_from("<H", raw, 0x00)[0]
        i_size_lo = struct.unpack_from("<I", raw, 0x04)[0]
        i_mtime = struct.unpack_from("<I", raw, 0x10)[0]
        i_flags = struct.unpack_from("<I", raw, 0x20)[0]
        i_block = raw[0x28:0x64]
        i_size_hi = struct.unpack_from("<I", raw, 0x6C)[0] if stat.S_ISREG(i_mode) else 0
        return {
            "ino": ino,
            "mode": i_mode,
            "size": (i_size_hi << 32) | i_size_lo,
            "mtime": i_mtime,
            "flags": i_flags,
            "i_block": i_block,
        }

    def _walk_extents(self, node, out, file_size):
        eh_magic, eh_entries, _, eh_depth, _ = struct.unpack_from("<HHHHI", node, 0)
        if eh_magic != EXT4_EXT_MAGIC:
            raise ValueError(f"bad extent header magic {eh_magic:#x}")
        bs = self.block_size
        if eh_depth == 0:
            for i in range(eh_entries):
                ee_block, ee_len, ee_start_hi, ee_start_lo = struct.unpack_from(
                    "<IHHI", node, 12 + i * 12
                )
                unwritten = ee_len > 32768
                blk_cnt = ee_len - 32768 if unwritten else ee_len
                if blk_cnt == 0 or unwritten:
                    continue
                byte_off = ee_block * bs
                if byte_off >= file_size:
                    continue
                phys_blk = (ee_start_hi << 32) | ee_start_lo
                to_read = min(blk_cnt * bs, file_size - byte_off)
                data = self.r.read(phys_blk * bs, to_read)
                out[byte_off : byte_off + len(data)] = data
        else:
            for i in range(eh_entries):
                _, ei_leaf_lo, ei_leaf_hi, _ = struct.unpack_from("<IIHH", node, 12 + i * 12)
                child_blk = (ei_leaf_hi << 32) | ei_leaf_lo
                if child_blk:
                    child = self.r.read(child_blk * bs, bs)
                    self._walk_extents(child, out, file_size)

    def _collect_indirect_blocks(self, blk_nr, depth, needed, blks):
        if len(blks) >= needed:
            return
        if blk_nr == 0:
            step = (self.block_size // 4) ** depth
            add = min(step, needed - len(blks))
            blks.extend([0] * add)
            return
        if depth == 0:
            blks.append(blk_nr)
            return
        ptrs = struct.unpack(
            f"<{self.block_size // 4}I", self.r.read(blk_nr * self.block_size, self.block_size)
        )
        for p in ptrs:
            if len(blks) >= needed:
                break
            self._collect_indirect_blocks(p, depth - 1, needed, blks)

    def read_inode_data(self, inode):
        size = inode["size"]
        if size == 0:
            return b""
        out = bytearray(size)
        if inode["flags"] & EXT4_EXTENTS_FL:
            self._walk_extents(inode["i_block"], out, size)
            return bytes(out)

        bs = self.block_size
        needed = (size + bs - 1) // bs
        ptrs15 = struct.unpack("<15I", inode["i_block"])
        blks = []
        for p in ptrs15[:12]:
            if len(blks) >= needed:
                break
            blks.append(p)
        if len(blks) < needed:
            self._collect_indirect_blocks(ptrs15[12], 1, needed, blks)
        if len(blks) < needed:
            self._collect_indirect_blocks(ptrs15[13], 2, needed, blks)
        if len(blks) < needed:
            self._collect_indirect_blocks(ptrs15[14], 3, needed, blks)

        for idx, p in enumerate(blks[:needed]):
            if p == 0:
                continue
            off = idx * bs
            chunk = self.r.read(p * bs, min(bs, size - off))
            out[off : off + len(chunk)] = chunk
        return bytes(out)

    def list_dir(self, dir_ino):
        inode = self.read_inode(dir_ino)
        if not stat.S_ISDIR(inode["mode"]):
            raise NotADirectoryError(f"inode {dir_ino} is not a directory")
        data = self.read_inode_data(inode)
        bs = self.block_size
        entries = []
        for b_off in range(0, len(data), bs):
            pos = 0
            while pos + 8 <= bs and b_off + pos + 8 <= len(data):
                d_ino, rec_len, name_len, ftype = struct.unpack_from("<IHBB", data, b_off + pos)
                if rec_len < 8 or pos + rec_len > bs:
                    break
                if d_ino != 0 and name_len > 0 and 8 + name_len <= rec_len:
                    name = data[b_off + pos + 8 : b_off + pos + 8 + name_len].decode("utf-8", "replace")
                    entries.append((name, d_ino, ftype))
                pos += rec_len
        return entries

    def resolve_path(self, path):
        parts = [p for p in path.split("/") if p and p != "."]
        cur_ino = EXT4_ROOT_INO
        for part in parts:
            if part == "..":
                nxt = next((d_ino for name, d_ino, _ in self.list_dir(cur_ino) if name == ".."), None)
            else:
                nxt = next((d_ino for name, d_ino, _ in self.list_dir(cur_ino) if name == part), None)
            if nxt is None:
                raise FileNotFoundError(f"path not found on ext4 image: {path} (at {part!r})")
            cur_ino = nxt
        return self.read_inode(cur_ino)


JBD2_MAGIC = 0xC03B3998
JBD2_DESCRIPTOR, JBD2_COMMIT, JBD2_SB_V1, JBD2_SB_V2, JBD2_REVOKE = 1, 2, 3, 4, 5
JBD2_INCOMPAT_64BIT, JBD2_INCOMPAT_CSUM_V2, JBD2_INCOMPAT_CSUM_V3 = 0x2, 0x8, 0x10
JBD2_FLAG_ESCAPE, JBD2_FLAG_SAME_UUID, JBD2_FLAG_LAST_TAG = 0x1, 0x2, 0x8


def _extent_map(fs, inode):
    """(logical block, physical block, count) runs of an extent-mapped inode (no data read)."""
    runs = []

    def walk(node):
        magic, entries, _, depth, _ = struct.unpack_from("<HHHHI", node, 0)
        if magic != EXT4_EXT_MAGIC:
            raise ValueError("bad extent header in journal inode")
        for i in range(entries):
            if depth == 0:
                lblk, ln, hi, lo = struct.unpack_from("<IHHI", node, 12 + i * 12)
                if ln > 32768:
                    ln -= 32768
                runs.append((lblk, (hi << 32) | lo, ln))
            else:
                _, lo, hi, _ = struct.unpack_from("<IIHH", node, 12 + i * 12)
                walk(fs.r.read(((hi << 32) | lo) * fs.block_size, fs.block_size))
    walk(inode["i_block"])
    return runs


def journal_overlay(fs, raw_sb, info=None):
    """Committed-but-not-checkpointed blocks from the ext4 journal (jbd2), as {fs block: bytes}.

    A file written and fsync'ed just before a freeze is only in the journal: its directory entry,
    inode and extent blocks are there, not yet in their home locations. Mirrors jbd2 recovery's
    replay pass (descriptor + data blocks, revoke, commit); read only, nothing is written back.
    """
    inum = struct.unpack_from("<I", raw_sb, 0xE0)[0]
    if not inum:
        return {}, "no internal journal"
    jinode = fs.read_inode(inum)
    if not jinode["flags"] & EXT4_EXTENTS_FL:
        return {}, "journal inode is not extent mapped (unsupported)"
    runs = _extent_map(fs, jinode)
    bs = fs.block_size

    def jblock(i):
        for lblk, pblk, n in runs:
            if lblk <= i < lblk + n:
                return fs.r.read((pblk + i - lblk) * bs, bs)
        raise ValueError(f"journal block {i} unmapped")

    jsb = jblock(0)
    magic, btype = struct.unpack_from(">II", jsb, 0)
    if magic != JBD2_MAGIC or btype not in (JBD2_SB_V1, JBD2_SB_V2):
        return {}, "no jbd2 superblock"
    jbs, maxlen, first, sequence, start = struct.unpack_from(">IIIII", jsb, 0x0C)
    incompat = struct.unpack_from(">I", jsb, 0x28)[0] if btype == JBD2_SB_V2 else 0
    if jbs != bs:
        return {}, f"journal block size {jbs} != fs {bs}"
    if info is not None:
        fc = struct.unpack_from(">I", jsb, 0x54)[0] if btype == JBD2_SB_V2 else 0
        info.append(f"jsb: v{btype - 2} maxlen {maxlen} first {first} sequence {sequence} start {start} "
                    f"incompat {incompat:#x} fc_blocks {fc} extents {len(runs)}")
        seen = {}
        for j in range(1, maxlen):
            h = jblock(j)
            mm, tt, ss = struct.unpack_from(">III", h, 0)
            if mm == JBD2_MAGIC and tt in (JBD2_DESCRIPTOR, JBD2_COMMIT, JBD2_REVOKE):
                seen.setdefault(ss, []).append((j, tt))
        for ss in sorted(seen):
            if ss >= sequence - 2:
                info.append(f"  seq {ss}: " + " ".join(f"{j}:{'DCxxR'[tt - 1]}" for j, tt in seen[ss][:40]))
        info.append(f"  headers seen for {len(seen)} sequence(s), min {min(seen) if seen else '-'} "
                    f"max {max(seen) if seen else '-'}")
    if start == 0:
        return {}, "journal clean (nothing to replay)"
    is64 = bool(incompat & JBD2_INCOMPAT_64BIT)
    csum3, csum2 = bool(incompat & JBD2_INCOMPAT_CSUM_V3), bool(incompat & JBD2_INCOMPAT_CSUM_V2)
    if csum3:
        tag_bytes = 16
    else:
        tag_bytes = 12 + (2 if csum2 else 0) - (0 if is64 else 4)
    tail = 4 if (csum2 or csum3) else 0

    def nxt(i):
        i += 1
        return first if i >= maxlen else i

    overlay, pending, revoked = {}, {}, set()
    i, seq, done, steps = start, sequence, 0, 0
    while steps < maxlen:
        steps += 1
        blk = jblock(i)
        m, t, s_ = struct.unpack_from(">III", blk, 0)
        if m != JBD2_MAGIC or s_ != seq:
            if info is not None:
                info.append(f"  stop at journal block {i}: magic {'ok' if m == JBD2_MAGIC else 'no'} "
                            f"type {t} seq {s_} (expected {seq})")
            break
        if t == JBD2_DESCRIPTOR:
            pos, tags = 12, []
            while pos + tag_bytes <= bs - tail:
                if csum3:
                    lo, flags, hi, _ = struct.unpack_from(">IIII", blk, pos)
                else:
                    lo, _, flags = struct.unpack_from(">IHH", blk, pos)
                    hi = struct.unpack_from(">I", blk, pos + 8)[0] if is64 else 0
                tags.append((((hi << 32) | lo) if is64 else lo, flags))
                pos += tag_bytes
                if not flags & JBD2_FLAG_SAME_UUID:
                    pos += 16
                if flags & JBD2_FLAG_LAST_TAG:
                    break
            if info is not None:
                info.append(f"  seq {seq} descriptor @{i}: fs blocks " + " ".join(str(b) for b, _ in tags))
            for fsblk, flags in tags:
                i = nxt(i)
                data = bytearray(jblock(i))
                if flags & JBD2_FLAG_ESCAPE:
                    struct.pack_into(">I", data, 0, JBD2_MAGIC)
                pending[fsblk] = bytes(data)
        elif t == JBD2_REVOKE:
            used = struct.unpack_from(">I", blk, 12)[0]
            rsz = 8 if is64 else 4
            for off in range(16, min(used, bs), rsz):
                revoked.add(struct.unpack_from(">Q" if is64 else ">I", blk, off)[0])
        elif t == JBD2_COMMIT:
            for b in revoked:  # jbd2: a revoke in T cancels B in every transaction <= T
                overlay.pop(b, None)
                pending.pop(b, None)
            overlay.update(pending)
            pending, revoked = {}, set()
            seq += 1
            done += 1
        else:
            if info is not None:
                info.append(f"  stop at journal block {i}: unknown type {t}")
            break
        i = nxt(i)
    return overlay, f"{done} committed transaction(s) replayed, {len(overlay)} block(s) overlaid"


class OverlayReader:
    """Raw reads with journal blocks substituted at block granularity."""

    def __init__(self, raw, overlay, block_size):
        self.raw, self.overlay, self.bs = raw, overlay, block_size

    def read(self, offset, size):
        data = bytearray(self.raw.read(offset, size))
        if not self.overlay or size <= 0:
            return bytes(data)
        bs = self.bs
        for blk in range(offset // bs, (offset + size - 1) // bs + 1):
            jb = self.overlay.get(blk)
            if jb is None:
                continue
            s0, s1 = max(offset, blk * bs), min(offset + size, (blk + 1) * bs)
            data[s0 - offset:s1 - offset] = jb[s0 - blk * bs:s1 - blk * bs]
        return bytes(data)


def _restore_sudo_owner(path):
    uid_s = os.environ.get("SUDO_UID")
    gid_s = os.environ.get("SUDO_GID")
    if uid_s and gid_s:
        try:
            os.chown(path, int(uid_s), int(gid_s))
        except OSError:
            pass


def main():
    parser = argparse.ArgumentParser(
        description="Read-only ext4 extractor for /root/gpu-init-mmio.log on J714CLNX"
    )
    parser.add_argument("--dev", default=DEFAULT_DEV, help=f"Raw device or image (default: {DEFAULT_DEV})")
    parser.add_argument("--src", default=DEFAULT_SRC, help=f"Path inside ext4 (default: {DEFAULT_SRC})")
    parser.add_argument("--out", default=DEFAULT_OUT, help=f"Output file on macOS (default: {DEFAULT_OUT})")
    parser.add_argument("--ls", metavar="DIR", help="List directory inside ext4 instead of copying")
    parser.add_argument("--journal-info", action="store_true",
                        help="Print the journal layout and the /root directory's blocks (no values), then exit")
    parser.add_argument("--no-journal", action="store_true",
                        help="Do not overlay committed ext4 journal blocks (files fsync'ed before a freeze need it)")
    args = parser.parse_args()

    try:
        with AlignedReader(args.dev) as r:
            fs = Ext4Reader(r)
            if not args.no_journal:
                info = [] if args.journal_info else None
                try:
                    overlay, note = journal_overlay(fs, r.read(EXT4_SUPER_OFFSET, 1024), info)
                    if overlay:
                        fs.r = OverlayReader(r, overlay, fs.block_size)
                    print(f"journal: {note}", file=sys.stderr)
                except Exception as e:  # never let journal parsing block the plain read
                    print(f"journal: not replayed ({e})", file=sys.stderr)
            if args.journal_info:
                print("\n".join(info or []))
                d = os.path.dirname(args.src) or "/"
                dino = fs.resolve_path(d)
                g, idx = (dino["ino"] - 1) // fs.inodes_per_group, (dino["ino"] - 1) % fs.inodes_per_group
                iblk = (fs._group_inode_table_offset(g) + idx * fs.inode_size) // fs.block_size
                ov = getattr(fs.r, "overlay", {})
                print(f"{d}: inode {dino['ino']} in fs block {iblk} (overlaid: {iblk in ov}), "
                      f"size {dino['size']}, extents {dino['flags'] & EXT4_EXTENTS_FL != 0}")
                if dino["flags"] & EXT4_EXTENTS_FL:
                    for lb, pb, n in _extent_map(fs, dino):
                        print(f"  dir blocks {lb}+{n} at fs {pb} (overlaid: {[b for b in range(pb, pb + n) if b in ov]})")
                names = [n for n, _, _ in fs.list_dir(dino["ino"]) if n not in (".", "..")]
                print(f"  {len(names)} entries; matching '{os.path.basename(args.src)}': "
                      f"{[n for n in names if n.startswith(os.path.basename(args.src).split('.')[0])]}")
                return 0
            vol = fs.volume_name or "(no label)"
            if args.ls:
                target = fs.resolve_path(args.ls)
                print(f"{args.dev} [{vol}] ls {args.ls}:")
                for name, ino, _ in fs.list_dir(target["ino"]):
                    if name in (".", ".."):
                        continue
                    child = fs.read_inode(ino)
                    kind = "d" if stat.S_ISDIR(child["mode"]) else "-"
                    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(child["mtime"]))
                    print(f"  {kind} {child['size']:10d} {ts} {name}")
                return 0

            inode = fs.resolve_path(args.src)
            if not stat.S_ISREG(inode["mode"]):
                print(f"ERROR: {args.src} is not a regular file", file=sys.stderr)
                return 1
            data = fs.read_inode_data(inode)
    except PermissionError as e:
        print(f"ERROR opening {args.dev}: {e} (try running with sudo)", file=sys.stderr)
        return 1
    except Exception as e:
        print(f"ERROR: {e}", file=sys.stderr)
        return 1

    out_dir = os.path.dirname(os.path.abspath(args.out))
    if out_dir and not os.path.exists(out_dir):
        os.makedirs(out_dir, exist_ok=True)
        _restore_sudo_owner(out_dir)

    tmp_out = f"{args.out}.tmp.{os.getpid()}"
    with open(tmp_out, "wb") as f:
        f.write(data)
    os.chmod(tmp_out, 0o644)
    _restore_sudo_owner(tmp_out)
    os.replace(tmp_out, args.out)
    _restore_sudo_owner(args.out)

    ts = time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(inode["mtime"]))
    print(f"Read {len(data)} bytes from {args.dev} [{vol}]:{args.src} (mtime {ts})")
    print(f"Saved to {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
