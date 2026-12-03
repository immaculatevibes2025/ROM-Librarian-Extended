"""
Nintendo Switch container helpers for ROM Librarian.

NSP files are plain PFS0 archives and XCI files hold HFS0 partitions. Neither
container is encrypted (only the NCA files stored inside are), so packing a
folder into an NSP and unpacking an NSP/XCI needs no keys and no external tool.
"""

import os
import struct

CHUNK = 8 * 1024 * 1024

PFS0_MAGIC = b"PFS0"
HFS0_MAGIC = b"HFS0"
XCI_MAGIC = b"HEAD"


class ContainerError(Exception):
    """Raised when a Switch container cannot be read or written."""


def _copy_range(src, dst, size):
    remaining = size
    while remaining > 0:
        block = src.read(min(CHUNK, remaining))
        if not block:
            raise ContainerError("Unexpected end of file while copying data")
        dst.write(block)
        remaining -= len(block)


def _safe_name(name):
    """Reject entry names that would escape the output folder."""
    cleaned = name.replace("\\", "/").split("/")[-1]
    if not cleaned or cleaned in (".", ".."):
        raise ContainerError(f"Invalid entry name in container: {name!r}")
    return cleaned


def _read_string(table, offset):
    end = table.find(b"\0", offset)
    if end < 0:
        end = len(table)
    return table[offset:end].decode("utf-8", errors="replace")


# ---------------------------------------------------------------- PFS0 / NSP

def _nsp_sort_key(name):
    """Content NCAs first, the meta (cnmt) NCA after them, tickets/certs last."""
    lower = name.lower()
    if lower.endswith(".cnmt.nca"):
        return (1, lower)
    if lower.endswith((".nca", ".ncz")):
        return (0, lower)
    return (2, lower)


def is_nsp_source_folder(folder):
    """True if the folder directly contains NCA files (an unpacked NSP)."""
    try:
        return any(n.lower().endswith(".nca") and os.path.isfile(os.path.join(folder, n))
                   for n in os.listdir(folder))
    except OSError:
        return False


def pack_nsp(folder, out_path):
    """Pack every file in `folder` (not recursive) into a PFS0 / NSP file."""
    names = [n for n in os.listdir(folder)
             if os.path.isfile(os.path.join(folder, n)) and not n.startswith(".")]
    if not any(n.lower().endswith(".nca") for n in names):
        raise ContainerError("Folder has no .nca files - not an unpacked NSP")
    names.sort(key=_nsp_sort_key)

    sizes = [os.path.getsize(os.path.join(folder, n)) for n in names]
    string_table = b""
    name_offsets = []
    for name in names:
        name_offsets.append(len(string_table))
        string_table += name.encode("utf-8") + b"\0"

    # Pad the string table so the whole header ends on a 0x20 boundary
    header_size = 0x10 + 0x18 * len(names) + len(string_table)
    padding = (-header_size) % 0x20
    string_table += b"\0" * padding

    with open(out_path, "wb") as out:
        out.write(struct.pack("<4sIII", PFS0_MAGIC, len(names), len(string_table), 0))
        data_offset = 0
        for size, name_offset in zip(sizes, name_offsets):
            out.write(struct.pack("<QQII", data_offset, size, name_offset, 0))
            data_offset += size
        out.write(string_table)
        for name, size in zip(names, sizes):
            with open(os.path.join(folder, name), "rb") as src:
                _copy_range(src, out, size)
    return names


def read_pfs0(f, base=0):
    """Return [(name, absolute_offset, size)] for a PFS0 starting at `base`."""
    f.seek(base)
    header = f.read(0x10)
    if len(header) < 0x10 or header[:4] != PFS0_MAGIC:
        raise ContainerError("Not an NSP file (PFS0 header missing)")
    _, count, table_size, _ = struct.unpack("<4sIII", header)
    if count > 0x10000 or table_size > 0x1000000:
        raise ContainerError("NSP header looks corrupt")
    raw_entries = f.read(0x18 * count)
    table = f.read(table_size)
    data_start = base + 0x10 + 0x18 * count + table_size
    entries = []
    for i in range(count):
        offset, size, name_offset, _ = struct.unpack_from("<QQII", raw_entries, i * 0x18)
        entries.append((_read_string(table, name_offset), data_start + offset, size))
    return entries


def extract_nsp(path, out_dir):
    """Extract every file from an NSP into `out_dir`. Returns the file names."""
    os.makedirs(out_dir, exist_ok=True)
    extracted = []
    with open(path, "rb") as f:
        for name, offset, size in read_pfs0(f):
            target = os.path.join(out_dir, _safe_name(name))
            f.seek(offset)
            with open(target, "wb") as out:
                _copy_range(f, out, size)
            extracted.append(name)
    return extracted


# ---------------------------------------------------------------- HFS0 / XCI

def read_hfs0(f, base):
    """Return [(name, absolute_offset, size)] for an HFS0 starting at `base`."""
    f.seek(base)
    header = f.read(0x10)
    if len(header) < 0x10 or header[:4] != HFS0_MAGIC:
        raise ContainerError("HFS0 partition header missing")
    _, count, table_size, _ = struct.unpack("<4sIII", header)
    if count > 0x10000 or table_size > 0x1000000:
        raise ContainerError("HFS0 header looks corrupt")
    raw_entries = f.read(0x40 * count)
    table = f.read(table_size)
    data_start = base + 0x10 + 0x40 * count + table_size
    entries = []
    for i in range(count):
        offset, size, name_offset = struct.unpack_from("<QQI", raw_entries, i * 0x40)
        entries.append((_read_string(table, name_offset), data_start + offset, size))
    return entries


def _xci_root_offset(f):
    """Locate the root HFS0 of an XCI (with or without the 0x1000 key area)."""
    for header_base in (0, 0x1000):
        f.seek(header_base + 0x100)
        if f.read(4) == XCI_MAGIC:
            f.seek(header_base + 0x130)
            root = struct.unpack("<Q", f.read(8))[0]
            return header_base + root
    raise ContainerError("Not an XCI file (HEAD header missing)")


def extract_xci(path, out_dir):
    """Extract every partition of an XCI into `out_dir/<partition>/`."""
    os.makedirs(out_dir, exist_ok=True)
    extracted = []
    with open(path, "rb") as f:
        root = _xci_root_offset(f)
        for part_name, part_offset, _ in read_hfs0(f, root):
            part_dir = os.path.join(out_dir, _safe_name(part_name))
            os.makedirs(part_dir, exist_ok=True)
            for name, offset, size in read_hfs0(f, part_offset):
                target = os.path.join(part_dir, _safe_name(name))
                f.seek(offset)
                with open(target, "wb") as out:
                    _copy_range(f, out, size)
                extracted.append(f"{part_name}/{name}")
    return extracted
