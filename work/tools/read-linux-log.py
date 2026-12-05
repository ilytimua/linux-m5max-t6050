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
    args = parser.parse_args()

    try:
        with AlignedReader(args.dev) as r:
            fs = Ext4Reader(r)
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
