"""
Generic folder -> ISO builder for ROM Librarian.

Builds a UDF 2.60 disc image from a folder tree using pycdlib. UDF keeps long
file names, deep folder trees and files larger than 4 GB intact.
"""

import os
import re


class IsoBuildError(Exception):
    """Raised when a folder cannot be turned into an ISO image."""


def _volume_label(label):
    cleaned = re.sub(r"[^A-Z0-9_]", "_", (label or "DISC").upper())
    return cleaned[:32] or "DISC"


def build_udf_iso(folder, out_path, label=None):
    """Write the contents of `folder` to `out_path` as a UDF ISO image.

    Returns the number of files written.
    """
    try:
        import pycdlib
    except ImportError as e:
        raise IsoBuildError("pycdlib is not installed (pip install pycdlib)") from e

    if not os.path.isdir(folder):
        raise IsoBuildError(f"Not a folder: {folder}")

    iso = pycdlib.PyCdlib()
    iso.new(interchange_level=3, udf="2.60",
            vol_ident=_volume_label(label or os.path.basename(folder)))
    file_count = 0
    try:
        for root, dirs, files in os.walk(folder):
            dirs.sort(key=str.lower)
            rel = os.path.relpath(root, folder)
            udf_root = "/" if rel == "." else "/" + rel.replace(os.sep, "/")
            for name in dirs:
                iso.add_directory(udf_path=udf_root.rstrip("/") + "/" + name)
            for name in sorted(files, key=str.lower):
                iso.add_file(os.path.join(root, name),
                             udf_path=udf_root.rstrip("/") + "/" + name)
                file_count += 1
        if file_count == 0:
            raise IsoBuildError("Folder contains no files")
        iso.write(out_path)
    finally:
        try:
            iso.close()
        except Exception:
            pass
    return file_count
