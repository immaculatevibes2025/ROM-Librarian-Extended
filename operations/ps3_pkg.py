"""
PS3 PKG extraction for ROM Librarian.

Extracts finalized (retail) PS3 packages, whose file table and data are
AES-128-CTR encrypted with the well-known PS3 package key, and non-finalized
(debug / homebrew) packages, which use a SHA-1 keystream. Also builds
non-finalized packages from a game folder, following the layout used by the
PSL1GHT pkg.py packer. PS4 packages are rejected with a clear error.
"""

import os
import struct
import hashlib

CHUNK = 4 * 1024 * 1024
DEBUG_CHUNK = 1024 * 1024  # debug PKG keystream is generated per chunk

PS3_PKG_MAGIC = b"\x7fPKG"
PS4_PKG_MAGIC = b"\x7fCNT"
PS3_PKG_AES_KEY = bytes.fromhex("2E7B71D7C9C9A14EA3221F188828B8F8")
PSP_PKG_AES_KEY = bytes.fromhex("07F2C68290B50D2C33818D709B60E62B")

PKG_TYPE_PS3 = 1
ENTRY_TYPE_RAW = 0x03
ENTRY_TYPE_DIRECTORY = 0x04
FLAG_OVERWRITE = 0x80000000


class PkgError(Exception):
    """Raised when a PKG cannot be extracted."""


def detect_pkg_kind(path):
    """Return 'ps3', 'ps4' or None from the file's magic bytes."""
    try:
        with open(path, "rb") as f:
            magic = f.read(4)
    except OSError:
        return None
    if magic == PS3_PKG_MAGIC:
        return "ps3"
    if magic == PS4_PKG_MAGIC:
        return "ps4"
    return None


class _PkgReader:
    """Random-access decrypting reader over a PKG's encrypted data area."""

    def __init__(self, f, data_offset, key, iv):
        try:
            from Cryptodome.Cipher import AES
        except ImportError:
            try:
                from Crypto.Cipher import AES
            except ImportError as e:
                raise PkgError("pycryptodomex is not installed (pip install pycryptodomex)") from e
        self._aes = AES
        self._f = f
        self._data_offset = data_offset
        self._key = key
        self._iv = int.from_bytes(iv, "big")

    def read(self, offset, size):
        return b"".join(self.iter_read(offset, size))

    def iter_read(self, offset, size):
        counter = (self._iv + offset // 16) % (1 << 128)
        cipher = self._aes.new(self._key, self._aes.MODE_CTR, nonce=b"", initial_value=counter)
        skip = offset % 16
        if skip:
            cipher.decrypt(b"\0" * skip)
        self._f.seek(self._data_offset + offset)
        remaining = size
        while remaining > 0:
            block = self._f.read(min(CHUNK, remaining))
            if not block:
                raise PkgError("PKG is truncated")
            yield cipher.decrypt(block)
            remaining -= len(block)


def _debug_keystream(digest, first_block, block_count):
    """Keystream of a non-finalized ("debug") PKG: block n is the first 16 bytes
    of SHA-1(digest-derived 56 byte prefix + n as a 64-bit big-endian number)."""
    prefix = digest[0:8] * 2 + digest[8:16] * 2 + b"\0" * 24
    sha1 = hashlib.sha1
    counters = struct.pack(">%dQ" % block_count, *range(first_block, first_block + block_count))
    return b"".join([sha1(prefix + counters[i:i + 8]).digest()[:16]
                     for i in range(0, block_count * 8, 8)])


def _debug_crypt(digest, offset, data):
    """Encrypt/decrypt `data` located at `offset` (a multiple of 16) in the data area."""
    if not data:
        return data
    blocks = (len(data) + 15) // 16
    stream = _debug_keystream(digest, (offset // 16) & 0xFFFFFFFFFFFFFFFF, blocks)[:len(data)]
    return (int.from_bytes(data, "big") ^ int.from_bytes(stream, "big")).to_bytes(len(data), "big")


class _DebugPkgReader:
    """Random-access decrypting reader for non-finalized (debug) PKGs."""

    def __init__(self, f, data_offset, digest):
        self._f = f
        self._data_offset = data_offset
        self._digest = digest

    def read(self, offset, size):
        return b"".join(self.iter_read(offset, size))

    def iter_read(self, offset, size):
        skip = offset % 16
        position = offset - skip
        self._f.seek(self._data_offset + position)
        remaining = size + skip
        first = True
        while remaining > 0:
            block = self._f.read(min(DEBUG_CHUNK, remaining))
            if not block:
                raise PkgError("PKG is truncated")
            plain = _debug_crypt(self._digest, position, block)
            yield plain[skip:] if first else plain
            first = False
            position += len(block)
            remaining -= len(block)


def _walk_for_pkg(folder):
    """List a folder the way PS3 packages store it: [(name, path or None, size)],
    files before sub-folders, directories as entries with path None."""
    entries = []

    def walk(directory, prefix):
        names = sorted(os.listdir(directory))
        files = [n for n in names if os.path.isfile(os.path.join(directory, n))]
        dirs = [n for n in names if os.path.isdir(os.path.join(directory, n))]
        for name in files:
            path = os.path.join(directory, name)
            entries.append((prefix + name, path, os.path.getsize(path)))
        for name in dirs:
            entries.append((prefix + name, None, 0))
            walk(os.path.join(directory, name), prefix + name + "/")

    walk(folder, "")
    return entries


def build_ps3_pkg(folder, out_path, content_id, progress=None):
    """Pack `folder` into a non-finalized PS3 PKG (the kind homebrew packers
    produce; installs on CFW/HEN consoles). The folder's contents become the
    contents of /dev_hdd0/game/<title id>/. Files are stored as raw data."""
    if len(content_id) != 36:
        raise PkgError("Content ID must be 36 characters")
    entries = _walk_for_pkg(folder)
    if not entries:
        raise PkgError("Folder is empty")

    # Layout of the (encrypted) data area: file table, names, then file data
    names = [name.encode("utf-8") for name, _, _ in entries]
    offset = 0x20 * len(entries)
    name_offsets = []
    for raw in names:
        name_offsets.append(offset)
        offset += (len(raw) + 15) & ~15
    table = b""
    file_offsets = []
    for (name, path, size), raw, name_offset in zip(entries, names, name_offsets):
        file_offsets.append(offset)
        flags = FLAG_OVERWRITE | (ENTRY_TYPE_DIRECTORY if path is None else ENTRY_TYPE_RAW)
        table += struct.pack(">IIQQII", name_offset, len(raw), offset, size, flags, 0)
        offset += (size + 15) & ~15
    for raw in names:
        table += raw + b"\0" * (((len(raw) + 15) & ~15) - len(raw))
    data_size = offset

    def header(digest=b"\0" * 16, licensee=b"\0" * 16, cid=b""):
        return struct.pack(">IIIIIIQQQ48s16s16s", 0x7F504B47, 0x01, 0xC0, 0x05, 0x80,
                           len(entries), data_size + 0x1A0, 0x140, data_size,
                           cid, digest, licensee)

    # The key seed ("QA digest") is a SHA-1 over the file data, header and file table
    qa = hashlib.sha1()
    for _, path, _ in entries:
        if path is None:
            continue
        with open(path, "rb") as f:
            for block in iter(lambda: f.read(CHUNK), b""):
                qa.update(block)
    qa.update(header())
    qa.update(table)
    digest = qa.digest()[:16]

    licensee = _debug_keystream(digest, 0xFFFFFFFFFFFFFFFF, 1)
    head = header(digest, licensee, content_id.encode("ascii"))
    head_sha = hashlib.sha1(head).digest()[3:19]
    # Metadata: DRM type 3 (free), content type 5 (game exec), package type 0xE, total size
    meta = struct.pack(">IIIIIIIIIIIQIIHH", 1, 4, 3, 2, 4, 5, 3, 4, 0xE, 4, 8, data_size,
                       5, 4, 0x1061, 0)
    meta_sha = hashlib.sha1(meta).digest()[3:19]
    pad = _debug_crypt(meta_sha, 0, b"\0" * 0x30)
    pad2 = _debug_crypt(head_sha, 0, pad)

    done = 0
    with open(out_path, "wb") as out:
        out.write(head + head_sha + pad2 + meta + meta_sha + pad)
        out.write(_debug_crypt(digest, 0, table))
        for (name, path, size), file_offset in zip(entries, file_offsets):
            if path is None:
                continue
            position = file_offset
            written = 0
            with open(path, "rb") as f:
                while True:
                    block = f.read(DEBUG_CHUNK)
                    if not block:
                        break
                    written += len(block)
                    if len(block) % 16:
                        block += b"\0" * (16 - len(block) % 16)
                    out.write(_debug_crypt(digest, position, block))
                    position += len(block)
                    done += len(block)
                    if progress:
                        progress(done, data_size)
            if written != size:
                raise PkgError(f"{name} changed size while it was being packed")
        out.write(b"\0" * 0x60)
    return len(entries)


def extract_ps3_pkg(path, out_dir):
    """Extract a PS3 PKG (retail or debug) into `out_dir`. Returns (content_id, file_count)."""
    kind = detect_pkg_kind(path)
    if kind == "ps4":
        raise PkgError("This is a PS4 PKG - use the PS4 PKG -> Folder mode instead.")
    if kind != "ps3":
        raise PkgError("Not a PlayStation PKG file")

    with open(path, "rb") as f:
        header = f.read(0x80)
        if len(header) < 0x80:
            raise PkgError("PKG header is truncated")
        revision, pkg_type = struct.unpack_from(">HH", header, 0x04)
        item_count = struct.unpack_from(">I", header, 0x14)[0]
        data_offset, data_size = struct.unpack_from(">QQ", header, 0x20)
        content_id = header[0x30:0x60].split(b"\0")[0].decode("ascii", errors="replace")
        iv = header[0x70:0x80]

        if item_count == 0 or item_count > 0x100000:
            raise PkgError("PKG header looks corrupt (bad item count)")

        if revision & 0x8000:
            key = PS3_PKG_AES_KEY if pkg_type == PKG_TYPE_PS3 else PSP_PKG_AES_KEY
            reader = _PkgReader(f, data_offset, key, iv)
        else:
            # Non-finalized (debug / homebrew) package: SHA-1 keystream from the QA digest
            reader = _DebugPkgReader(f, data_offset, header[0x60:0x70])
        table = reader.read(0, item_count * 0x20)

        entries = []
        for i in range(item_count):
            name_offset, name_size, file_offset, file_size, flags = struct.unpack_from(
                ">IIQQI", table, i * 0x20)
            if (name_offset + name_size > data_size or file_offset + file_size > data_size
                    or name_size == 0 or name_size > 0x400):
                raise PkgError("PKG file table failed validation - the package is "
                               "probably not a standard retail PS3 PKG")
            try:
                name = reader.read(name_offset, name_size).rstrip(b"\0").decode("utf-8")
            except UnicodeDecodeError as e:
                raise PkgError("PKG file names failed validation - the package is "
                               "probably not a standard retail PS3 PKG") from e
            parts = [p for p in name.replace("\\", "/").split("/") if p]
            if not parts or any(p in (".", "..") or ":" in p for p in parts):
                raise PkgError(f"PKG contains an unsafe path: {name!r}")
            entries.append((os.path.join(*parts), file_offset, file_size, flags))

        os.makedirs(out_dir, exist_ok=True)
        file_count = 0
        for rel_path, file_offset, file_size, flags in entries:
            target = os.path.join(out_dir, rel_path)
            if flags & 0xFF == ENTRY_TYPE_DIRECTORY:
                os.makedirs(target, exist_ok=True)
                continue
            os.makedirs(os.path.dirname(target) or out_dir, exist_ok=True)
            with open(target, "wb") as out:
                for block in reader.iter_read(file_offset, file_size):
                    out.write(block)
            file_count += 1

    return content_id, file_count
