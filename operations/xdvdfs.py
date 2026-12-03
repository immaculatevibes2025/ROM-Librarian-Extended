"""
Minimal XDVDFS (Xbox / Xbox 360 game disc file system) image writer.

extract-xiso's Windows builds cannot read files over 2 GB when building an
image, and Xbox 360 games regularly contain such files, so ZAR -> ISO builds
the image here instead.

Layout: sector size 2048, volume descriptor at sector 32, directory tables
(binary search trees of entries) followed by file data.
"""

import os
import struct
import time

SECTOR = 2048
MAGIC = b"MICROSOFT*XBOX*MEDIA"
ATTR_DIR = 0x10
ATTR_FILE = 0x20
_COPY_CHUNK = 8 * 1024 * 1024


class XdvdfsError(Exception):
    pass


def _sectors(size):
    return (size + SECTOR - 1) // SECTOR


def _key(name):
    return name.encode("latin-1", "replace").upper()


class _Dir:
    def __init__(self, path):
        self.path = path
        self.entries = []      # (name, path, is_dir)
        self.table = b""
        self.sector = 0


def _entry_size(name):
    return (14 + len(name) + 3) & ~3


def _build_tree(entries):
    """Balanced BST over entries sorted case-insensitively. Returns nested
    tuples (index, left, right) or None."""
    def build(lo, hi):
        if lo >= hi:
            return None
        mid = (lo + hi) // 2
        return (mid, build(lo, mid), build(mid + 1, hi))
    return build(0, len(entries))


def _layout_table(names):
    """Assign byte offsets (4-byte aligned, never crossing a sector) to the
    entries in pre-order. Returns (tree, offsets, table_size)."""
    tree = _build_tree(names)
    offsets = {}
    pos = 0

    def visit(node):
        nonlocal pos
        if node is None:
            return
        index, left, right = node
        size = _entry_size(names[index])
        if pos // SECTOR != (pos + size - 1) // SECTOR:
            pos = (pos // SECTOR + 1) * SECTOR
        offsets[index] = pos
        pos += size
        visit(left)
        visit(right)

    visit(tree)
    return tree, offsets, max(SECTOR, _sectors(pos) * SECTOR)


def build_xdvdfs(folder, out_path, progress=None):
    """Write `folder` as an XDVDFS image at `out_path`."""
    if not os.path.isdir(folder):
        raise XdvdfsError(f"{folder} is not a folder")

    # Collect directories (breadth first) and validate names / sizes
    dirs = []
    queue = [folder]
    while queue:
        path = queue.pop(0)
        d = _Dir(path)
        for name in os.listdir(path):
            full = os.path.join(path, name)
            raw = name.encode("latin-1", "replace")
            if len(raw) > 255:
                raise XdvdfsError(f"File name too long: {name}")
            is_dir = os.path.isdir(full)
            if not is_dir and os.path.getsize(full) > 0xFFFFFFFF:
                raise XdvdfsError(f"{name} is larger than 4 GB, which XDVDFS cannot store")
            d.entries.append((name, full, is_dir))
            if is_dir:
                queue.append(full)
        d.entries.sort(key=lambda e: _key(e[0]))
        dirs.append(d)
    by_path = {d.path: d for d in dirs}

    # Directory tables start after the volume descriptor
    layouts = {}
    sector = 33
    for d in dirs:
        names = [e[0] for e in d.entries]
        layouts[d.path] = _layout_table(names) if names else (None, {}, SECTOR)
        d.sector = sector
        sector += layouts[d.path][2] // SECTOR

    # Then file data
    file_sectors = {}
    files = []
    for d in dirs:
        for name, full, is_dir in d.entries:
            if not is_dir:
                size = os.path.getsize(full)
                file_sectors[full] = sector if size else 0
                files.append((full, size, sector))
                sector += _sectors(size)

    # Encode the tables
    for d in dirs:
        tree, offsets, table_size = layouts[d.path]
        table = bytearray(b"\xff" * table_size)

        def write(node):
            if node is None:
                return 0
            index, left, right = node
            name, full, is_dir = d.entries[index]
            raw = name.encode("latin-1", "replace")
            if is_dir:
                start, size, attr = by_path[full].sector, layouts[full][2], ATTR_DIR
            else:
                start, size, attr = file_sectors[full], os.path.getsize(full), ATTR_FILE
            l_off = offsets[left[0]] // 4 if left else 0
            r_off = offsets[right[0]] // 4 if right else 0
            entry = struct.pack("<HHIIBB", l_off, r_off, start, size, attr, len(raw)) + raw
            pos = offsets[index]
            table[pos:pos + len(entry)] = entry
            write(left)
            write(right)

        write(tree)
        d.table = bytes(table)

    root = dirs[0]
    filetime = int((time.time() + 11644473600) * 10_000_000)
    volume = bytearray(SECTOR)
    volume[0:20] = MAGIC
    struct.pack_into("<IIQ", volume, 20, root.sector, len(root.table), filetime)
    volume[0x7EC:0x7EC + 20] = MAGIC

    total = sum(size for _, size, _ in files)
    done = 0
    with open(out_path, "wb") as out:
        out.write(b"\x00" * (32 * SECTOR))
        out.write(volume)
        for d in dirs:
            out.write(d.table)
        for full, size, start in files:
            if out.tell() != start * SECTOR:
                raise XdvdfsError("Internal layout error")
            with open(full, "rb") as f:
                while True:
                    chunk = f.read(_COPY_CHUNK)
                    if not chunk:
                        break
                    out.write(chunk)
                    done += len(chunk)
                    if progress:
                        progress(done, total)
            pad = _sectors(size) * SECTOR - size
            if pad:
                out.write(b"\x00" * pad)
