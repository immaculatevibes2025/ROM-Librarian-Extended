"""
Tests for the conversion backend (operations/converters.py and helpers).

Run with:  python tests/test_converters.py
"""

import os
import struct
import sys
import shutil
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from operations import converters, switch_containers, ps3_pkg, iso_builder
from operations.converters import SYSTEMS, ConversionError, SkipConversion


def get_mode(system_key, mode_key):
    system = next(s for s in SYSTEMS if s.key == system_key)
    return next(m for m in system.modes if m.key == mode_key)


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(data)


def read(path):
    with open(path, "rb") as f:
        return f.read()


def make_iso(path, payload=b"disc data " * 500):
    src = tempfile.mkdtemp()
    try:
        write(os.path.join(src, "DATA", "FILE.BIN"), payload)
        iso_builder.build_udf_iso(src, path, label="TEST")
    finally:
        shutil.rmtree(src, ignore_errors=True)


def test_nsp_roundtrip(tmp):
    src = os.path.join(tmp, "nsp_src")
    files = {"aaaa.nca": os.urandom(5000), "bbbb.cnmt.nca": os.urandom(300),
             "cccc.tik": os.urandom(0x2C0), "cccc.cert": os.urandom(0x700)}
    for name, data in files.items():
        write(os.path.join(src, name), data)
    assert switch_containers.is_nsp_source_folder(src)

    mode = get_mode("switch", "folder_nsp")
    out = converters.convert_one(mode, src, tmp, None)
    assert out.endswith("nsp_src.nsp") and read(out)[:4] == b"PFS0"

    unpack = get_mode("switch", "unpack")
    os.rename(out, os.path.join(tmp, "game.nsp"))
    out_dir = converters.convert_one(unpack, os.path.join(tmp, "game.nsp"), tmp, None)
    assert os.path.isdir(out_dir)
    for name, data in files.items():
        assert read(os.path.join(out_dir, name)) == data, name

    # Output exists -> skipped
    try:
        converters.convert_one(unpack, os.path.join(tmp, "game.nsp"), tmp, None)
        assert False, "expected SkipConversion"
    except SkipConversion:
        pass


def _hfs0(entries):
    """Build an HFS0 blob from [(name, data)]."""
    table = b""
    raw = b""
    offset = 0
    for name, data in entries:
        raw += struct.pack("<QQIIQ32s", offset, len(data), len(table), 0, 0, b"")
        table += name.encode() + b"\0"
        offset += len(data)
    table += b"\0" * ((-len(table)) % 0x10)
    header = struct.pack("<4sIII", b"HFS0", len(entries), len(table), 0)
    return header + raw + table + b"".join(d for _, d in entries)


def test_xci_extract(tmp):
    secure_files = [("game.nca", os.urandom(4096)), ("meta.cnmt.nca", os.urandom(512))]
    root = _hfs0([("update", _hfs0([])), ("secure", _hfs0(secure_files))])
    header = bytearray(0xF000)
    header[0x100:0x104] = b"HEAD"
    struct.pack_into("<Q", header, 0x130, 0xF000)
    path = os.path.join(tmp, "cart.xci")
    write(path, bytes(header) + root)

    out_dir = converters.convert_one(get_mode("switch", "unpack"), path, tmp, None)
    for name, data in secure_files:
        assert read(os.path.join(out_dir, "secure", name)) == data
    assert os.path.isdir(os.path.join(out_dir, "update"))

    bad = os.path.join(tmp, "bad.xci")
    write(bad, b"\0" * 0x2000)
    try:
        converters.convert_one(get_mode("switch", "unpack"), bad, tmp, None)
        assert False, "expected ConversionError"
    except ConversionError:
        assert not os.path.exists(os.path.join(tmp, "bad")), "partial output left behind"


def _make_ps3_pkg(path, files):
    """Build a synthetic retail PS3 PKG using the same scheme the extractor reads."""
    from Cryptodome.Cipher import AES
    names = b""
    name_offsets = []
    table_size = len(files) * 0x20
    for name, _, _ in files:
        name_offsets.append(table_size + len(names))
        encoded = name.encode()
        names += encoded + b"\0" * ((-len(encoded)) % 0x10 or 0x10)
    data_blob = b""
    table = b""
    for (name, data, flags), name_offset in zip(files, name_offsets):
        file_offset = table_size + len(names) + len(data_blob)
        table += struct.pack(">IIQQII", name_offset, len(name.encode()), file_offset,
                             len(data), flags, 0)
        data_blob += data + b"\0" * ((-len(data)) % 0x10)
    plain = table + names + data_blob
    iv = os.urandom(16)
    cipher = AES.new(ps3_pkg.PS3_PKG_AES_KEY, AES.MODE_CTR, nonce=b"",
                     initial_value=int.from_bytes(iv, "big"))
    header = bytearray(0x100)
    header[0:4] = b"\x7fPKG"
    struct.pack_into(">HH", header, 0x04, 0x8000, 1)
    struct.pack_into(">I", header, 0x14, len(files))
    struct.pack_into(">QQ", header, 0x20, 0x100, len(plain))
    header[0x30:0x30 + 36] = b"UP0001-NPUB12345_00-0000000000000000"
    header[0x70:0x80] = iv
    write(path, bytes(header) + cipher.encrypt(plain))


def test_ps3_pkg_to_iso(tmp):
    import pycdlib
    files = [("USRDIR", b"", 0x80000004), ("PARAM.SFO", os.urandom(777), 0x80000003),
             ("USRDIR/EBOOT.BIN", os.urandom(70000), 0x80000001)]
    path = os.path.join(tmp, "game.pkg")
    _make_ps3_pkg(path, files)
    assert ps3_pkg.detect_pkg_kind(path) == "ps3"

    out = converters.convert_one(get_mode("ps3", "pkg_iso"), path, tmp, None)
    iso = pycdlib.PyCdlib()
    iso.open(out)
    try:
        import io
        buf = io.BytesIO()
        iso.get_file_from_iso_fp(buf, udf_path="/USRDIR/EBOOT.BIN")
        assert buf.getvalue() == files[2][1]
    finally:
        iso.close()

    ps4 = os.path.join(tmp, "ps4.pkg")
    write(ps4, b"\x7fCNT" + b"\0" * 0x200)
    try:
        converters.convert_one(get_mode("ps3", "pkg_iso"), ps4, tmp, None)
        assert False, "expected ConversionError"
    except ConversionError as e:
        assert "PS4" in str(e)

    # A PKG encrypted with a different key must fail validation, not write garbage
    garbage = os.path.join(tmp, "garbage.pkg")
    data = bytearray(read(path))
    data[0x70:0x80] = os.urandom(16)
    write(garbage, bytes(data))
    try:
        converters.convert_one(get_mode("ps3", "pkg_iso"), garbage, tmp, None)
        assert False, "expected ConversionError"
    except ConversionError:
        pass


def _make_sfo(entries):
    """Build a param.sfo from {key: str}"""
    import struct
    keys = b""
    data = b""
    index = b""
    for key, value in entries.items():
        raw = value.encode() + b"\0"
        index += struct.pack("<HHIII", len(keys), 0x0204, len(raw), len(raw), len(data))
        keys += key.encode() + b"\0"
        data += raw
    key_table = 20 + len(index)
    return b"\0PSF" + struct.pack("<IIII", 0x101, key_table, key_table + len(keys), len(entries)) \
        + index + keys + data


def test_ps_pkg_folder_modes(tmp):
    import xml.etree.ElementTree as ET
    from operations import ps4_pkg

    # PS3 PKG -> Folder
    files = [("USRDIR", b"", 0x80000004), ("PARAM.SFO", os.urandom(777), 0x80000003),
             ("USRDIR/EBOOT.BIN", os.urandom(70000), 0x80000001)]
    path = os.path.join(tmp, "game.pkg")
    _make_ps3_pkg(path, files)
    out = converters.convert_one(get_mode("ps3", "ps3_pkg_folder"), path, tmp, None)
    assert out == os.path.join(tmp, "game")
    assert read(os.path.join(out, "USRDIR", "EBOOT.BIN")) == files[2][1]

    # The PS4 modes refuse PS3 packages (and the other way round) before running a tool
    try:
        converters.convert_one(get_mode("ps3", "ps4_pkg_folder"), path, os.path.join(tmp), "missing-tool")
        assert False, "expected ConversionError"
    except (ConversionError, SkipConversion) as e:
        assert isinstance(e, SkipConversion) or "PS3" in str(e)

    # GP4 project written for a PS4 folder
    src = os.path.join(tmp, "CUSA00001 Some Game")
    content_id = "UP0000-CUSA00001_00-SOMEGAME00000001"
    write(os.path.join(src, "sce_sys", "param.sfo"),
          _make_sfo({"CATEGORY": "gd", "CONTENT_ID": content_id, "TITLE": "Some & Game"}))
    write(os.path.join(src, "sce_sys", "license.dat"), b"generated")
    write(os.path.join(src, "eboot.bin"), b"x")
    write(os.path.join(src, "data", "a & b", "file '1'.bin"), b"y")
    assert ps4_pkg.is_ps4_folder(src)
    gp4 = os.path.join(tmp, "project.gp4")
    assert ps4_pkg.write_gp4(src, gp4) == content_id
    project = ET.parse(gp4).getroot()
    assert project.find("volume/package").get("content_id") == content_id
    assert project.findtext("volume/volume_type") == "pkg_ps4_app"
    targets = sorted(f.get("targ_path") for f in project.iter("file"))
    assert targets == ["data/a & b/file '1'.bin", "eboot.bin", "sce_sys/param.sfo"], targets
    for f in project.iter("file"):
        assert os.path.isfile(f.get("orig_path"))
    assert [d.get("targ_name") for d in project.find("rootdir")] == ["data", "sce_sys"]


def test_archive_listing(tmp):
    import py7zr
    iso = os.path.join(tmp, "listing.iso")
    make_iso(iso)
    zip_path = os.path.join(tmp, "Listing Game.zip")
    with zipfile.ZipFile(zip_path, "w") as z:
        z.write(iso, "sub/Listing Game.iso")
        z.writestr("readme.txt", "hi")
    seven = os.path.join(tmp, "Listing Game 7.7z")
    with py7zr.SevenZipFile(seven, "w") as z:
        z.write(iso, "Listing Game 7.iso")
    os.remove(iso)

    iso_mode = get_mode("chd", "iso")
    assert converters.archive_inputs(iso_mode, zip_path) == ["sub/Listing Game.iso"]
    assert converters.archive_inputs(iso_mode, seven) == ["Listing Game 7.iso"]
    assert converters.archive_inputs(get_mode("chd", "cue_bin"), zip_path) == []
    # .xiso.iso outputs are never offered as ISO -> XISO inputs
    xiso = get_mode("xbox", "iso_xiso")
    assert xiso.matches("Game.iso") and not xiso.matches("Game.xiso.iso")
    # A bare .bin is hidden when a .cue covers it
    eboot = get_mode("psx_psp", "psx_eboot")
    siblings = ["Game.cue", "Game.bin", "Game (Track 2).bin", "Other.bin"]
    assert [n for n in siblings if eboot.matches(n, siblings)] == ["Game.cue", "Other.bin"]


def test_chdman_from_archives(tmp):
    """Real end-to-end run: an ISO inside .zip / .7z -> CHD using chdman."""
    chdman = converters.find_tool("chdman")
    if not chdman:
        print("  (skipped: chdman not available)")
        return
    import py7zr
    iso = os.path.join(tmp, "Zipped Game.iso")
    make_iso(iso)
    zip_path = os.path.join(tmp, "Zipped Game.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(iso, "Zipped Game.iso")
    seven = os.path.join(tmp, "Seven Game.7z")
    with py7zr.SevenZipFile(seven, "w") as z:
        z.write(iso, "folder/Seven Game.iso")
    os.remove(iso)

    mode = get_mode("chd", "iso")
    for archive, expected in ((zip_path, "Zipped Game.chd"), (seven, "Seven Game.chd")):
        outputs, skipped = converters.convert_archive(mode, archive, tmp, chdman)
        assert [os.path.basename(o) for o in outputs] == [expected] and not skipped
        assert read(os.path.join(tmp, expected))[:8] == b"MComprHD"

    # Second run: output exists -> skipped, and no scratch folders are left
    try:
        converters.convert_archive(mode, zip_path, tmp, chdman)
        assert False, "expected SkipConversion"
    except SkipConversion:
        pass
    assert not [n for n in os.listdir(tmp) if n.startswith(converters.TEMP_PREFIX)]

    # CUE/BIN inside a zip
    track = os.urandom(2352 * 20)  # chdman rejects an all-zero track
    cue = 'FILE "Cue Game.bin" BINARY\n  TRACK 01 MODE2/2352\n    INDEX 01 00:00:00\n'
    cue_zip = os.path.join(tmp, "Cue Game.zip")
    with zipfile.ZipFile(cue_zip, "w") as z:
        z.writestr("Cue Game.cue", cue)
        z.writestr("Cue Game.bin", track)
    outputs, _ = converters.convert_archive(get_mode("chd", "cue_bin"), cue_zip, tmp, chdman)
    assert os.path.basename(outputs[0]) == "Cue Game.chd"

    # Deleting an archive source removes just the archive
    assert converters.delete_sources(mode, zip_path) == [] and not os.path.exists(zip_path)


def run_all():
    tests = [test_nsp_roundtrip, test_xci_extract, test_ps3_pkg_to_iso, test_ps_pkg_folder_modes,
             test_archive_listing, test_chdman_from_archives]
    failed = 0
    for test in tests:
        tmp = tempfile.mkdtemp(prefix="romlib_test_")
        try:
            test(tmp)
            print(f"PASS {test.__name__}")
        except Exception:
            failed += 1
            import traceback
            print(f"FAIL {test.__name__}")
            traceback.print_exc()
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    return failed == 0


if __name__ == "__main__":
    sys.exit(0 if run_all() else 1)
