"""
PS4 package helpers for ROM Librarian.

Building and extracting PS4 packages is done by PkgTool (LibOrbisPkg). This
module only prepares its input: it reads param.sfo and writes the GP4 project
file that PkgTool's pkg_build needs for an extracted game folder.

Only fake packages (fPKG, all-zero passcode) can be built or extracted -
retail packages are encrypted with keys that are not public.
"""

import os
import struct
from datetime import datetime
from xml.sax.saxutils import quoteattr

FAKE_PASSCODE = "0" * 32

# Entries PkgTool generates itself; copying them from an extracted package breaks the build
_GENERATED = {
    ".digests", ".entry_keys", ".image_key", ".unknown_0x21", ".general_digests",
    ".unknown_0xc0", ".metas", ".entry_names", "license.dat", "license.info",
    "selfinfo.dat", "imageinfo.dat", "target-deployment-descriptor.xml",
    "origin-deltainfo.dat", "psreserved.dat", "playgo-chunk.dat", "playgo-chunk.sha",
    "playgo-manifest.xml", "pubtoolinfo.dat",
}
_GENERATED_PATHS = {"sce_sys/app/playgo-chunk.dat", "sce_discmap.plt", "sce_discmap_patch.plt"}


class Ps4PkgError(Exception):
    """Raised when a PS4 folder cannot be prepared for packaging."""


def read_sfo(path):
    """Parse a param.sfo into a dict of {key: str or int}."""
    with open(path, "rb") as f:
        data = f.read()
    if data[:4] != b"\0PSF" or len(data) < 20:
        raise Ps4PkgError("param.sfo is not a valid SFO file")
    key_table, data_table, count = struct.unpack_from("<III", data, 8)
    values = {}
    for i in range(count):
        key_off, fmt, length, _max_len, data_off = struct.unpack_from("<HHIII", data, 20 + i * 16)
        key_start = key_table + key_off
        key = data[key_start:data.index(b"\0", key_start)].decode("utf-8", "replace")
        raw = data[data_table + data_off:data_table + data_off + length]
        if fmt == 0x0404 and len(raw) >= 4:
            values[key] = struct.unpack_from("<I", raw)[0]
        else:
            values[key] = raw.split(b"\0")[0].decode("utf-8", "replace")
    return values


def is_ps4_folder(path):
    """True for an extracted PS4 package folder (has sce_sys/param.sfo)."""
    return os.path.isfile(os.path.join(path, "sce_sys", "param.sfo"))


def find_gp4(folder):
    """A .gp4 project already sitting in the folder (e.g. from pkg_makegp4), or None."""
    try:
        names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".gp4"))
    except OSError:
        return None
    return os.path.join(folder, names[0]) if names else None


def write_gp4(folder, gp4_path):
    """Write a GP4 project describing `folder`. Returns the package's content ID."""
    sfo = read_sfo(os.path.join(folder, "sce_sys", "param.sfo"))
    content_id = str(sfo.get("CONTENT_ID", ""))
    if len(content_id) != 36:
        raise Ps4PkgError("param.sfo has no valid CONTENT_ID")
    category = str(sfo.get("CATEGORY", "gd")).lower()
    if category.startswith("gp"):
        raise Ps4PkgError("Patch (update) folders are not supported - only games and DLC")
    if category == "ac":
        volume_type = "pkg_ps4_ac_data"
        package_attrs = f'entitlement_key="{FAKE_PASSCODE}"'
    else:
        volume_type = "pkg_ps4_app"
        package_attrs = 'storage_type="digital50" app_type="full"'

    files, tree = [], {}
    for root, dirs, names in os.walk(folder):
        dirs.sort()
        rel_dir = os.path.relpath(root, folder).replace(os.sep, "/")
        rel_dir = "" if rel_dir == "." else rel_dir
        node = tree
        for part in [p for p in rel_dir.split("/") if p]:
            node = node.setdefault(part, {})
        for name in sorted(names):
            target = f"{rel_dir}/{name}" if rel_dir else name
            lower = target.lower()
            if not rel_dir and lower.endswith(".gp4"):
                continue
            if lower in _GENERATED_PATHS or (rel_dir.lower() == "sce_sys" and name.lower() in _GENERATED):
                continue
            files.append((target, os.path.join(root, name)))

    def dirs_xml(node, indent):
        lines = []
        for name in sorted(node):
            if node[name]:
                lines.append(f"{indent}<dir targ_name={quoteattr(name)}>")
                lines.extend(dirs_xml(node[name], indent + "  "))
                lines.append(f"{indent}</dir>")
            else:
                lines.append(f"{indent}<dir targ_name={quoteattr(name)}/>")
        return lines

    timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    lines = [
        '<?xml version="1.0" encoding="utf-8" standalone="yes"?>',
        '<psproject fmt="gp4" version="1000">',
        '  <volume>',
        f'    <volume_type>{volume_type}</volume_type>',
        '    <volume_id>PS4VOLUME</volume_id>',
        f'    <volume_ts>{timestamp}</volume_ts>',
        f'    <package content_id={quoteattr(content_id)} passcode="{FAKE_PASSCODE}" {package_attrs}/>',
        '    <chunk_info chunk_count="1" scenario_count="1">',
        '      <chunks>',
        '        <chunk id="0" layer_no="0" label="Chunk #0"/>',
        '      </chunks>',
        '      <scenarios default_id="0">',
        '        <scenario id="0" type="sp" initial_chunk_count="1" label="Scenario #0">0</scenario>',
        '      </scenarios>',
        '    </chunk_info>',
        '  </volume>',
        '  <files img_no="0">',
    ]
    lines += [f"    <file targ_path={quoteattr(t)} orig_path={quoteattr(o)}/>" for t, o in files]
    lines += ['  </files>', '  <rootdir>'] + dirs_xml(tree, "    ") + ['  </rootdir>', '</psproject>', '']
    with open(gp4_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return content_id
