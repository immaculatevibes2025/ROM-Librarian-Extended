"""
Conversion backend for ROM Librarian.

Defines the external tools, the per-system conversion modes shown on the
Conversion tab, archive (.zip/.7z) input handling and the code that runs a
single conversion. Nothing in here touches the UI.
"""

import os
import sys
import shutil
import struct
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass, field
from typing import Callable, Optional, Tuple

from core.logging_setup import logger
from . import switch_containers
from . import ps3_pkg
from . import ps4_pkg
from . import iso_builder
from . import xdvdfs

ARCHIVE_EXTS = (".zip", ".7z")
TEMP_PREFIX = ".romlib_tmp_"
TOOL_TIMEOUT = 4 * 60 * 60  # seconds; large disc images can take a long time


class ConversionError(Exception):
    """A conversion failed."""


class SkipConversion(Exception):
    """A conversion was skipped (for example the output already exists)."""


# ------------------------------------------------------------------- tools

@dataclass(frozen=True)
class Tool:
    key: str
    label: str
    names: Tuple[str, ...]
    url: str
    hint: str = ""


TOOLS = {
    "chdman": Tool("chdman", "chdman", ("chdman",),
                   "https://www.mamedev.org/release.html",
                   "Part of MAME tools (bundled with ROM Librarian releases)."),
    "extract-xiso": Tool("extract-xiso", "extract-xiso", ("extract-xiso",),
                         "https://github.com/XboxDev/extract-xiso/releases"),
    "zarchive": Tool("zarchive", "zarchive", ("zarchive",),
                     "https://github.com/Exzap/ZArchive/releases"),
    "dolphintool": Tool("dolphintool", "DolphinTool", ("DolphinTool", "dolphin-tool"),
                        "https://dolphin-emu.org/download/",
                        "DolphinTool ships inside the Dolphin emulator download."),
    "maxcso": Tool("maxcso", "maxcso", ("maxcso",),
                   "https://github.com/unknownbrackets/maxcso/releases"),
    "psxpackager": Tool("psxpackager", "PSXPackager", ("psxpackager",),
                        "https://github.com/RupertAvery/PSXPackager/releases"),
    "3dsconv": Tool("3dsconv", "3dsconv", ("3dsconv",),
                    "https://github.com/ihaveamac/3dsconv/releases",
                    "Encrypted dumps need boot9.bin in ~/.3ds/ ; decrypted dumps do not."),
    "makerom": Tool("makerom", "makerom", ("makerom",),
                    "https://github.com/3DSGuy/Project_CTR/releases",
                    "Download the makerom release for your system. CIA files must be decrypted."),
    "nsz": Tool("nsz", "nsz", ("nsz",),
                "https://github.com/nicoboss/nsz/releases",
                "Also installable with: pip install nsz. Needs prod.keys in ~/.switch/"),
    "makeps3iso": Tool("makeps3iso", "makeps3iso", ("makeps3iso",),
                       "https://github.com/bucanero/ps3iso-utils/releases"),
    "extractps3iso": Tool("extractps3iso", "extractps3iso", ("extractps3iso",),
                          "https://github.com/bucanero/ps3iso-utils/releases",
                          "Part of ps3iso-utils (same download as makeps3iso)."),
    "pkgtool": Tool("pkgtool", "PkgTool", ("PkgTool",),
                    "https://github.com/maxton/LibOrbisPkg/releases",
                    "Download PkgTool-<version>.zip. Only fake PKGs (fPKG) are supported."),
    "nxconvert": Tool("nxconvert", "NXConvert", ("nxconvert",),
                      "https://github.com/fab918/nxformat/releases",
                      "NX only accepts already-decrypted dumps (DNSP/DXCI) or extracted folders."),
}


def _app_dirs():
    """Folders searched for bundled tools."""
    if getattr(sys, "frozen", False):
        bases = [getattr(sys, "_MEIPASS", None), os.path.dirname(sys.executable)]
    else:
        bases = [os.path.dirname(os.path.dirname(os.path.abspath(__file__)))]
    dirs = []
    for base in bases:
        if not base:
            continue
        dirs.append(base)
        tools_dir = os.path.join(base, "tools")
        if os.path.isdir(tools_dir):
            # tools/, plus sub-folders up to three levels deep (e.g. tools/nxformat/bin)
            for root, subdirs, _ in os.walk(tools_dir):
                subdirs.sort()
                dirs.append(root)
                if root[len(tools_dir):].count(os.sep) >= 3:
                    subdirs[:] = []
    return dirs


def find_tool(key, config=None):
    """Locate an external tool. Checks the user's saved location, the app
    folder, a `tools` folder next to the app, then PATH. Returns a path or None."""
    tool = TOOLS[key]
    override = ((config or {}).get("tool_paths") or {}).get(key)
    if override and os.path.isfile(override):
        return override

    suffix = ".exe" if sys.platform == "win32" else ""
    for directory in _app_dirs():
        for name in tool.names:
            candidate = os.path.join(directory, name + suffix)
            if os.path.isfile(candidate):
                return candidate
    for name in tool.names:
        found = shutil.which(name)
        if found:
            return found
    return None


def run_tool(cmd, cwd=None, timeout=TOOL_TIMEOUT, needs_console=False):
    """Run an external tool, raising ConversionError with its output on failure.

    `needs_console` is for tools that crash when their output is redirected
    (they drive the console cursor directly): on Windows they get their own
    hidden console window and their output is not captured.
    """
    kwargs = {"capture_output": True, "text": True, "errors": "replace"}
    if sys.platform == "win32":
        if needs_console:
            startup = subprocess.STARTUPINFO()
            startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
            startup.wShowWindow = subprocess.SW_HIDE
            kwargs = {"creationflags": subprocess.CREATE_NEW_CONSOLE, "startupinfo": startup}
        else:
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            kwargs["stdin"] = subprocess.DEVNULL
    else:
        kwargs["stdin"] = subprocess.DEVNULL
    logger.debug(f"Running: {cmd}")
    try:
        process = subprocess.run(cmd, cwd=cwd, timeout=timeout, **kwargs)
    except subprocess.TimeoutExpired:
        raise ConversionError("Conversion timed out")
    except OSError as e:
        raise ConversionError(f"Could not run {os.path.basename(cmd[0])}: {e}")
    if process.returncode != 0:
        output = ((process.stderr or "").strip() or (process.stdout or "").strip()
                  or f"{os.path.basename(cmd[0])} failed (exit code {process.returncode})")
        lines = [line for line in output.splitlines() if line.strip()]
        raise ConversionError(" | ".join(lines[-3:])[:400])
    return process


# ---------------------------------------------------------------- archives

_archive_cache = {}


def is_archive(path):
    return path.lower().endswith(ARCHIVE_EXTS)


def list_archive(path):
    """Return the file names stored in a .zip/.7z archive (cached)."""
    stat = os.stat(path)
    cache_key = (path, stat.st_mtime_ns, stat.st_size)
    if cache_key in _archive_cache:
        return _archive_cache[cache_key]
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            names = [info.filename for info in archive.infolist() if not info.is_dir()]
    else:
        import py7zr
        with py7zr.SevenZipFile(path, "r") as archive:
            names = [entry.filename for entry in archive.list() if not entry.is_directory]
    _archive_cache[cache_key] = names
    return names


def extract_archive(path, dest):
    """Extract a .zip/.7z archive into `dest`."""
    if path.lower().endswith(".zip"):
        with zipfile.ZipFile(path) as archive:
            archive.extractall(dest)
    else:
        import py7zr
        with py7zr.SevenZipFile(path, "r") as archive:
            archive.extractall(dest)


# ------------------------------------------------------------------- modes

@dataclass
class Job:
    """One conversion: `src` (file or folder) -> `out` (file or folder)."""
    src: str
    out: str
    out_dir: str
    tool: Optional[str]
    config: Optional[dict] = None
    _temp_dirs: list = field(default_factory=list)

    def temp_dir(self):
        """A scratch folder on the output drive, removed when the job ends."""
        path = tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=self.out_dir)
        self._temp_dirs.append(path)
        return path

    def cleanup(self):
        for path in self._temp_dirs:
            shutil.rmtree(path, ignore_errors=True)
        self._temp_dirs.clear()


@dataclass
class Mode:
    key: str
    label: str
    run: Callable[[Job], None]
    out_name: Callable[[str], str]          # source file/folder name -> output name
    exts: Tuple[str, ...] = ()              # input extensions (file modes)
    kind: str = "file"                      # "file" or "folder"
    tool: Optional[str] = None              # key into TOOLS
    tool_optional: bool = False             # tool only needed for some inputs
    folder_test: Optional[Callable[[str], bool]] = None
    check: Optional[Callable[[str], Tuple[bool, str]]] = None
    companions: Optional[Callable[[str], list]] = None  # extra files deleted with the source
    include: Optional[Callable[[str, list], bool]] = None  # (name, all names in folder)
    archives: bool = True
    group: str = "convert"                  # "convert" or "deconvert" (shown as a second row)

    def matches(self, name, siblings=()):
        """True if a file name is a valid input for this mode."""
        if not name.lower().endswith(self.exts):
            return False
        if self.include and not self.include(name, list(siblings)):
            return False
        return True


@dataclass
class System:
    key: str
    title: str
    guidance: str
    note: str
    modes: Tuple[Mode, ...]


def _stem(name):
    return os.path.splitext(name)[0]


def _swap_ext(new_ext):
    return lambda name: _stem(name) + new_ext


def _find_files(folder, exts):
    found = []
    for root, _, files in os.walk(folder):
        for name in files:
            if name.lower().endswith(exts):
                found.append(os.path.join(root, name))
    return sorted(found)


# --- CHD ---------------------------------------------------------------

def cue_bin_files(cue_path):
    """Parse a CUE sheet and return the BIN file names it references (or None)."""
    try:
        bin_files = []
        with open(cue_path, "r", encoding="utf-8", errors="ignore") as f:
            for line in f:
                line = line.strip()
                if line.upper().startswith("FILE"):
                    parts = line.split('"')
                    if len(parts) >= 2:
                        bin_file = os.path.basename(parts[1])
                        if bin_file not in bin_files:
                            bin_files.append(bin_file)
        return bin_files
    except Exception as e:
        logger.error(f"Error parsing CUE file {cue_path}: {e}")
        return None


def _check_cue(path):
    if not path.lower().endswith(".cue"):
        return True, "Ready"
    bin_files = cue_bin_files(path)
    if bin_files is None:
        return False, "Error: Cannot read CUE"
    if not bin_files:
        return False, "Error: No BIN files found"
    folder = os.path.dirname(path)
    missing = [b for b in bin_files if not os.path.exists(os.path.join(folder, b))]
    if missing:
        logger.debug(f"CUE {path}: missing {missing}")
        return False, f"Error: Missing {len(missing)} BIN file(s)"
    return True, f"{len(bin_files)} BIN file(s) found"


def _cue_companions(path):
    if not path.lower().endswith(".cue"):
        return []
    folder = os.path.dirname(path)
    return [os.path.join(folder, b) for b in (cue_bin_files(path) or [])]


def gdi_track_files(gdi_path):
    """Parse a Dreamcast GDI sheet and return the track file names it references (or None)."""
    try:
        with open(gdi_path, "r", encoding="utf-8", errors="ignore") as f:
            lines = [line.strip() for line in f if line.strip()]
        tracks = []
        for line in lines[1:]:
            # <track> <lba> <type> <sector size> <file name, optionally quoted> <offset>
            if '"' in line:
                name = line.split('"')[1]
            else:
                parts = line.split()
                if len(parts) < 5:
                    continue
                name = parts[4]
            name = os.path.basename(name)
            if name not in tracks:
                tracks.append(name)
        return tracks
    except Exception as e:
        logger.error(f"Error parsing GDI file {gdi_path}: {e}")
        return None


def _check_gdi(path):
    """CDI images are self-contained; GDI sheets need their track files beside them."""
    if not path.lower().endswith(".gdi"):
        # A DiscJuggler image ends with its format version and header offset.
        # chdman can spin for hours on a file that is not really a CDI, so check first.
        try:
            with open(path, "rb") as f:
                f.seek(-8, os.SEEK_END)
                version = struct.unpack("<I", f.read(4))[0]
        except (OSError, struct.error):
            return False, "Error: Cannot read CDI"
        if version not in (0x80000004, 0x80000005, 0x80000006):
            return False, "Error: Not a DiscJuggler CDI image"
        return True, "Ready"
    tracks = gdi_track_files(path)
    if tracks is None:
        return False, "Error: Cannot read GDI"
    if not tracks:
        return False, "Error: No track files found"
    folder = os.path.dirname(path)
    missing = [t for t in tracks if not os.path.exists(os.path.join(folder, t))]
    if missing:
        return False, f"Error: Missing {len(missing)} track file(s)"
    return True, f"{len(tracks)} track file(s) found"


def _gdi_companions(path):
    if not path.lower().endswith(".gdi"):
        return []
    folder = os.path.dirname(path)
    return [os.path.join(folder, t) for t in (gdi_track_files(path) or [])]


def _run_chd(job):
    run_tool([job.tool, "createcd", "-i", job.src, "-o", job.out], cwd=os.path.dirname(job.src))


def _cue_is_plain_iso(cue_path):
    """True when an extracted CUE describes a single 2048-byte data track,
    i.e. its BIN is byte-for-byte an ISO image."""
    with open(cue_path, "r", encoding="utf-8", errors="ignore") as f:
        tracks = [line.split() for line in f if line.strip().upper().startswith("TRACK")]
    return len(tracks) == 1 and len(tracks[0]) >= 3 and tracks[0][2].upper() == "MODE1/2048"


def _move_into(work_dir, out_dir):
    """Move everything chdman extracted into the output folder, refusing to overwrite."""
    names = sorted(os.listdir(work_dir))
    clashes = [n for n in names if os.path.exists(os.path.join(out_dir, n))]
    if clashes:
        raise ConversionError(f"{clashes[0]} already exists")
    for name in names:
        os.replace(os.path.join(work_dir, name), os.path.join(out_dir, name))


def _run_chd_extract(job):
    """CHD -> CUE/BIN or GDI. chdman picks the layout from the output extension.
    Extracted into a scratch folder first so a failed run leaves nothing behind."""
    work_dir = job.temp_dir()
    name = os.path.basename(job.out)
    cmd = [job.tool, "extractcd", "-i", job.src, "-o", os.path.join(work_dir, name)]
    if name.lower().endswith(".cue"):
        cmd += ["-ob", os.path.join(work_dir, _stem(name) + ".bin")]
    run_tool(cmd, cwd=work_dir)
    if not os.path.exists(os.path.join(work_dir, name)):
        raise ConversionError("chdman did not extract the disc")
    _move_into(work_dir, job.out_dir)


def _run_chd_to_iso(job):
    """CHD -> ISO. Only possible when the CHD holds a single 2048-byte data track
    (anything made from an ISO); DVD-type CHDs are extracted with extractdvd."""
    work_dir = job.temp_dir()
    cue = os.path.join(work_dir, "disc.cue")
    image = os.path.join(work_dir, "disc.bin")
    try:
        run_tool([job.tool, "extractcd", "-i", job.src, "-o", cue, "-ob", image], cwd=work_dir)
    except ConversionError as cd_error:
        # CHDs made with "createdvd" (newer chdman) are not CD images
        for path in (cue, image):
            if os.path.exists(path):
                os.remove(path)
        try:
            run_tool([job.tool, "extractdvd", "-i", job.src, "-o", image], cwd=work_dir)
        except ConversionError:
            raise cd_error
    else:
        if not _cue_is_plain_iso(cue):
            raise ConversionError("This CHD is not a plain ISO (it has audio or raw tracks) - "
                                  "use CHD → CUE/BIN instead")
    os.replace(image, job.out)


# --- Xbox --------------------------------------------------------------

def _run_xiso_rewrite(job):
    """ISO -> XISO. extract-xiso either writes the rewritten image into the -d
    folder, or rewrites in place and keeps the original as <name>.old. Both
    behaviours are handled so the user's original file always survives."""
    work_dir = job.temp_dir()
    backup = job.src + ".old"
    if os.path.exists(backup):
        raise ConversionError(f"{os.path.basename(backup)} already exists - remove it first")
    try:
        process = run_tool([job.tool, "-r", "-d", work_dir, job.src], cwd=os.path.dirname(job.src))
        produced = _find_files(work_dir, (".iso",))
        if produced:
            os.replace(produced[0], job.out)
        elif os.path.exists(backup) and os.path.exists(job.src):
            os.replace(job.src, job.out)
        elif "already optimized" in (process.stdout or "") + (process.stderr or ""):
            raise SkipConversion("already an XISO - nothing to convert")
        else:
            raise ConversionError("extract-xiso did not produce a rewritten image")
    finally:
        # Put the original back if the tool rewrote it in place
        if os.path.exists(backup):
            if os.path.exists(job.src):
                os.remove(job.src)
            os.replace(backup, job.src)


def _run_xiso_create(job):
    run_tool([job.tool, "-c", job.src, job.out], cwd=job.out_dir)


def _is_xbox_folder(path):
    try:
        return any(n.lower() == "default.xbe" for n in os.listdir(path))
    except OSError:
        return False


def _not_xiso(name, siblings):
    return not name.lower().endswith(".xiso.iso")


# --- Xbox 360 ----------------------------------------------------------

def _run_x360_iso_zar(job):
    """Xbox 360 ISO -> ZAR (Xenia Canary): unpack the disc with extract-xiso,
    then pack the files into a ZArchive."""
    xiso = find_tool("extract-xiso", job.config)
    if not xiso:
        raise ConversionError("extract-xiso is also needed to unpack the ISO")
    work_dir = job.temp_dir()
    files_dir = os.path.join(work_dir, "game")
    run_tool([xiso, "-x", "-d", files_dir, job.src], cwd=work_dir)
    if not os.path.isdir(files_dir) or not os.listdir(files_dir):
        raise ConversionError("extract-xiso found no files (is this an Xbox 360 game ISO?)")
    if not any(n.lower() == "default.xex" for n in os.listdir(files_dir)):
        raise ConversionError("No default.xex in the ISO - not an Xbox 360 game disc")
    run_tool([job.tool, files_dir, job.out], cwd=work_dir)


def _run_x360_zar_iso(job):
    """ZAR -> Xbox 360 ISO: unpack the ZArchive, then build an XDVDFS image.
    The image is built here because extract-xiso cannot handle files over 2 GB
    on Windows, and 360 games often have them."""
    work_dir = job.temp_dir()
    files_dir = os.path.join(work_dir, "game")
    run_tool([job.tool, job.src, files_dir], cwd=work_dir)
    if not os.path.isdir(files_dir) or not os.listdir(files_dir):
        raise ConversionError("zarchive extracted nothing (is this a valid .zar?)")
    try:
        xdvdfs.build_xdvdfs(files_dir, job.out)
    except (xdvdfs.XdvdfsError, OSError) as e:
        raise ConversionError(str(e))


# --- GameCube / Wii ----------------------------------------------------

def _run_rvz(job):
    run_tool([job.tool, "convert", "-i", job.src, "-o", job.out,
              "-f", "rvz", "-b", "131072", "-c", "zstd", "-l", "5"])


def _run_rvz_to_iso(job):
    run_tool([job.tool, "convert", "-i", job.src, "-o", job.out, "-f", "iso"])


# --- PSP / PSX ---------------------------------------------------------

def _run_cso(job):
    run_tool([job.tool, job.src, "-o", job.out])


def _run_cso_to_iso(job):
    run_tool([job.tool, "--decompress", job.src, "-o", job.out])


def _eboot_include(name, siblings):
    """List .cue/.iso/.img always; a bare .bin only when no .cue sits beside it
    (otherwise the CUE entry already covers that disc)."""
    lower = name.lower()
    if not lower.endswith(".bin"):
        return True
    lowered = {s.lower() for s in siblings}
    if _stem(lower) + ".cue" in lowered:
        return False
    # Multi-track dumps: "Game (Track 2).bin" belongs to "Game.cue"
    return not any(s.endswith(".cue") and lower.startswith(_stem(s)) for s in lowered)


def _run_eboot(job):
    """PSX disc image -> PSP EBOOT.PBP in a folder named after the game."""
    work_dir = job.temp_dir()
    # PSXPackager drives the console cursor and crashes if its output is redirected
    # so it runs in its own hidden console and reports errors through its log file (-g).
    try:
        run_tool([job.tool, "-i", job.src, "-o", work_dir, "-x", "-g"], cwd=work_dir,
                 needs_console=True)
    except ConversionError as e:
        errors = []
        for log in _find_files(work_dir, (".log",)):
            with open(log, "r", encoding="utf-8", errors="replace") as f:
                errors += [line.split("ERROR:", 1)[1].strip() for line in f if "ERROR:" in line]
        raise ConversionError("PSXPackager: " + "; ".join(errors) if errors else str(e))
    produced = _find_files(work_dir, (".pbp",))
    if not produced:
        raise ConversionError("PSXPackager did not produce an EBOOT.PBP "
                              "(is this a valid PSX disc image?)")
    os.makedirs(os.path.dirname(job.out), exist_ok=True)
    os.replace(produced[0], job.out)


# --- 3DS ---------------------------------------------------------------

def _run_3dsconv(job):
    """.3ds/.cci -> .cia. 3dsconv names the output itself, so it writes into a
    scratch folder and the result is moved into place."""
    work_dir = job.temp_dir()
    process = run_tool([job.tool, "--output=" + work_dir, "--overwrite", job.src], cwd=work_dir)
    produced = _find_files(work_dir, (".cia",))
    if not produced:
        # 3dsconv reports most problems as text and still exits successfully
        output = ((process.stdout or "") + "\n" + (process.stderr or "")).strip()
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        detail = " | ".join(lines[-2:])[:300] if lines else "no CIA was produced"
        raise ConversionError(f"3dsconv: {detail}")
    os.replace(produced[0], job.out)


def _run_cia_to_cci(job):
    """.cia -> .cci with makerom (the CIA must be decrypted)."""
    run_tool([job.tool, "-ciatocci", job.src, "-o", job.out], cwd=job.out_dir)


# --- Switch ------------------------------------------------------------

_NSZ_COMPRESS = {".nsp": ".nsz", ".xci": ".xcz"}
_NSZ_DECOMPRESS = {".nsz": ".nsp", ".xcz": ".xci"}


def _ext_map_name(mapping):
    def out_name(name):
        stem, ext = os.path.splitext(name)
        return stem + mapping.get(ext.lower(), ext)
    return out_name


def _nsz(job, flag, src, expected_ext):
    """Run nsz into a scratch folder and return the file it produced."""
    if not job.tool:
        raise ConversionError("nsz is required for compressed Switch files (NSZ/XCZ)")
    work_dir = job.temp_dir()
    run_tool([job.tool, flag, "-o", work_dir, src])
    produced = _find_files(work_dir, (expected_ext,))
    if not produced:
        raise ConversionError("nsz did not produce an output file (are prod.keys installed?)")
    return produced[0]


def _run_nsz_compress(job):
    ext = os.path.splitext(job.src)[1].lower()
    os.replace(_nsz(job, "-C", job.src, _NSZ_COMPRESS[ext]), job.out)


def _run_nsz_decompress(job):
    ext = os.path.splitext(job.src)[1].lower()
    os.replace(_nsz(job, "-D", job.src, _NSZ_DECOMPRESS[ext]), job.out)


def _run_pack_nsp(job):
    try:
        switch_containers.pack_nsp(job.src, job.out)
    except switch_containers.ContainerError as e:
        raise ConversionError(str(e))


def _run_switch_unpack(job):
    """NSP/XCI are unpacked directly; NSZ/XCZ are decompressed with nsz first."""
    src = job.src
    ext = os.path.splitext(src)[1].lower()
    if ext in _NSZ_DECOMPRESS:
        src = _nsz(job, "-D", src, _NSZ_DECOMPRESS[ext])
        ext = _NSZ_DECOMPRESS[ext]
    try:
        if ext == ".xci":
            switch_containers.extract_xci(src, job.out)
        else:
            switch_containers.extract_nsp(src, job.out)
    except switch_containers.ContainerError as e:
        raise ConversionError(str(e))


_NX_TREE_MARKERS = ("exefs", "romfs", "base", "updates", "program", "extracted.nximport",
                    ".nxrestore.zst")


def _is_nx_tree_folder(path):
    """True for an extracted Switch game tree that nxconvert pack-tree accepts."""
    try:
        names = [n.lower() for n in os.listdir(path)]
    except OSError:
        return False
    return any(n in _NX_TREE_MARKERS for n in names)


def _run_nx_pack(job):
    run_tool([job.tool, "pack", job.src, job.out])


def _run_nx_pack_tree(job):
    run_tool([job.tool, "pack-tree", job.src, job.out, "--no-trail"])


def _run_nx_extract(job):
    run_tool([job.tool, "extract", job.src, job.out])


# --- PS3 / PS4 ---------------------------------------------------------

def _is_ps3_folder(path):
    return os.path.isfile(os.path.join(path, "PS3_GAME", "PARAM.SFO"))


def _run_makeps3iso(job):
    run_tool([job.tool, job.src, job.out], cwd=job.out_dir)


def _check_ps3_pkg(path):
    kind = ps3_pkg.detect_pkg_kind(path)
    if kind == "ps3":
        return True, "PS3 package"
    if kind == "ps4":
        return False, "PS4 package - use PS4 PKG → Folder"
    return False, "Error: Not a PlayStation PKG"


def _check_ps4_pkg(path):
    kind = ps3_pkg.detect_pkg_kind(path)
    if kind == "ps4":
        return True, "PS4 package"
    if kind == "ps3":
        return False, "PS3 package - use PS3 PKG → Folder"
    return False, "Error: Not a PlayStation PKG"


def _run_ps3_pkg_folder(job):
    try:
        ps3_pkg.extract_ps3_pkg(job.src, job.out)
    except ps3_pkg.PkgError as e:
        raise ConversionError(str(e))


def _ps3_game_root(path):
    """The folder holding PARAM.SFO for a PS3 game: <path>/PS3_GAME for a disc
    layout, or <path> itself for a hard-disk layout (PARAM.SFO + USRDIR). None if neither."""
    for candidate in (os.path.join(path, "PS3_GAME"), path):
        if os.path.isfile(os.path.join(candidate, "PARAM.SFO")):
            return candidate
    return None


def _is_ps3_pkg_source(path):
    return _ps3_game_root(path) is not None


def _build_ps3_pkg(game_root, out):
    """Pack a PS3 game folder (the one holding PARAM.SFO) into a PKG."""
    try:
        sfo = ps4_pkg.read_sfo(os.path.join(game_root, "PARAM.SFO"))
    except (ps4_pkg.Ps4PkgError, OSError, ValueError, struct.error):
        raise ConversionError("PARAM.SFO could not be read (encrypted disc images must be "
                              "decrypted first)")
    title_id = "".join(c for c in str(sfo.get("TITLE_ID", "")).upper() if c.isalnum())
    if len(title_id) != 9:
        raise ConversionError("PARAM.SFO has no valid TITLE_ID")
    try:
        ps3_pkg.build_ps3_pkg(game_root, out, f"UP0001-{title_id}_00-0000000000000000")
    except (ps3_pkg.PkgError, OSError) as e:
        raise ConversionError(str(e))


def _run_ps3_folder_pkg(job):
    _build_ps3_pkg(_ps3_game_root(job.src), job.out)


def _run_ps3_iso_pkg(job):
    """PS3 ISO -> PKG: extract the disc with extractps3iso, then pack PS3_GAME."""
    work_dir = job.temp_dir()
    run_tool([job.tool, job.src, work_dir], cwd=work_dir)
    roots = [os.path.dirname(p) for p in _find_files(work_dir, ("param.sfo",))
             if os.path.basename(os.path.dirname(p)).upper() == "PS3_GAME"]
    if not roots:
        raise ConversionError("No PS3_GAME folder found in the ISO (is it a decrypted PS3 disc image?)")
    _build_ps3_pkg(sorted(roots, key=len)[0], job.out)


def _tool_output(process):
    """Last lines a tool printed (PkgTool reports errors as text and exits 0)."""
    output = ((process.stdout or "") + "\n" + (process.stderr or "")).strip()
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    return " | ".join(lines[-2:])[:300]


def _run_ps4_pkg_folder(job):
    """PS4 fake PKG -> folder with PkgTool. Retail PKGs cannot be decrypted.
    pkg_makegp4 extracts the game files plus sce_sys and writes a Project.gp4,
    so the folder can be packed again with PS4 Folder -> PKG."""
    os.makedirs(job.out)
    try:
        process = run_tool([job.tool, "pkg_makegp4", "--passcode", ps4_pkg.FAKE_PASSCODE,
                            job.src, job.out])
    except ConversionError:
        # PkgTool crashes with a .NET stack trace on packages it cannot decrypt
        raise ConversionError("PkgTool could not read this package (only fake PKGs can be "
                              "extracted; retail PKGs are encrypted)")
    if not ps4_pkg.is_ps4_folder(job.out):
        detail = _tool_output(process) or "nothing was extracted"
        raise ConversionError(f"PkgTool: {detail} (only fake PKGs can be extracted; "
                              "retail PKGs are encrypted)")


def _run_ps4_folder_pkg(job):
    """Extracted PS4 game folder -> fake PKG with PkgTool. Uses a .gp4 project
    found in the folder, otherwise writes one from the folder's contents."""
    work_dir = job.temp_dir()
    gp4 = ps4_pkg.find_gp4(job.src)
    try:
        if gp4:
            cwd = job.src
        else:
            gp4 = os.path.join(work_dir, "project.gp4")
            ps4_pkg.write_gp4(job.src, gp4)
            cwd = work_dir
    except (ps4_pkg.Ps4PkgError, OSError) as e:
        raise ConversionError(str(e))
    build_dir = os.path.join(work_dir, "out")
    os.makedirs(build_dir)
    process = run_tool([job.tool, "pkg_build", gp4, build_dir], cwd=cwd)
    produced = _find_files(build_dir, (".pkg",))
    if not produced:
        raise ConversionError(f"PkgTool: {_tool_output(process) or 'no PKG was produced'}")
    os.replace(produced[0], job.out)


def _run_pkg_iso(job):
    work_dir = job.temp_dir()
    try:
        content_id, _ = ps3_pkg.extract_ps3_pkg(job.src, work_dir)
        iso_builder.build_udf_iso(work_dir, job.out, label=content_id[7:16] or None)
    except (ps3_pkg.PkgError, iso_builder.IsoBuildError) as e:
        raise ConversionError(str(e))


# --- system table ------------------------------------------------------

SYSTEMS = (
    System(
        "chd", "CHD",
        "Convert disc images to CHD format for use with MAME/RetroArch emulators, or back again",
        "Requires chdman (bundled with releases, or install MAME tools). "
        "Large files may take several minutes to convert.",
        (
            Mode("cue_bin", "CUE/BIN → CHD", _run_chd, _swap_ext(".chd"), exts=(".cue",),
                 tool="chdman", check=_check_cue, companions=_cue_companions),
            Mode("iso", "ISO → CHD", _run_chd, _swap_ext(".chd"), exts=(".iso",), tool="chdman"),
            Mode("cdi_gdi", "CDI/GDI → CHD", _run_chd, _swap_ext(".chd"), exts=(".cdi", ".gdi"),
                 tool="chdman", check=_check_gdi, companions=_gdi_companions),
            Mode("chd_cue_bin", "CHD → CUE/BIN", _run_chd_extract, _swap_ext(".cue"),
                 exts=(".chd",), tool="chdman", group="deconvert"),
            Mode("chd_iso", "CHD → ISO", _run_chd_to_iso, _swap_ext(".iso"),
                 exts=(".chd",), tool="chdman", group="deconvert"),
            Mode("chd_gdi", "CHD → GDI", _run_chd_extract, _swap_ext(".gdi"),
                 exts=(".chd",), tool="chdman", group="deconvert"),
        ),
    ),
    System(
        "xbox", "Xbox",
        "Convert original Xbox disc images to XISO format for xemu and modded consoles",
        "Requires extract-xiso. The original ISO is kept; the XISO is written as <name>.xiso.iso.",
        (
            Mode("iso_xiso", "ISO → XISO", _run_xiso_rewrite, _swap_ext(".xiso.iso"),
                 exts=(".iso",), tool="extract-xiso", include=_not_xiso),
            Mode("folder_xiso", "Folder → XISO", _run_xiso_create, lambda n: n + ".xiso.iso",
                 kind="folder", tool="extract-xiso", folder_test=_is_xbox_folder),
        ),
    ),
    System(
        "x360", "Xbox 360",
        "Convert Xbox 360 disc images to ZAR, the compressed archive format Xenia Canary plays",
        "Both modes require zarchive; ISO → ZAR also uses extract-xiso. ZAR → ISO writes a plain game-data (XDVDFS) "
        "image, which Xenia plays but which is not a byte-for-byte copy of the original disc.",
        (
            Mode("x360_iso_zar", "ISO → ZAR", _run_x360_iso_zar, _swap_ext(".zar"),
                 exts=(".iso",), tool="zarchive"),
            Mode("x360_zar_iso", "ZAR → ISO", _run_x360_zar_iso, _swap_ext(".iso"),
                 exts=(".zar",), tool="zarchive"),
        ),
    ),
    System(
        "gcwii", "GameCube/Wii",
        "Convert GameCube and Wii disc images to RVZ, Dolphin's lossless compressed format",
        "Requires DolphinTool (included with the Dolphin emulator).",
        (
            Mode("iso_rvz", "ISO/GCM → RVZ", _run_rvz, _swap_ext(".rvz"),
                 exts=(".iso", ".gcm", ".wbfs", ".gcz", ".wia", ".ciso"), tool="dolphintool"),
            Mode("rvz_iso", "RVZ → ISO", _run_rvz_to_iso, _swap_ext(".iso"),
                 exts=(".rvz",), tool="dolphintool"),
        ),
    ),
    System(
        "psp", "PSP",
        "Compress PSP ISOs to CSO or CHD (both play in PPSSPP), or turn them back into ISOs",
        "ISO ↔ CSO requires maxcso. ISO ↔ CHD requires chdman (bundled with releases).",
        (
            Mode("iso_cso", "ISO → CSO", _run_cso, _swap_ext(".cso"),
                 exts=(".iso",), tool="maxcso"),
            Mode("cso_iso", "CSO → ISO", _run_cso_to_iso, _swap_ext(".iso"),
                 exts=(".cso",), tool="maxcso"),
            Mode("iso_chd", "ISO → CHD", _run_chd, _swap_ext(".chd"),
                 exts=(".iso",), tool="chdman"),
            Mode("chd_iso", "CHD → ISO", _run_chd_to_iso, _swap_ext(".iso"),
                 exts=(".chd",), tool="chdman"),
        ),
    ),
    System(
        "psx_psp", "PSX>PSP",
        "Package PlayStation (PSX) disc images as EBOOTs that play on a PSP",
        "Requires PSXPackager. Each game is written as <game name>/EBOOT.PBP.",
        (
            Mode("psx_eboot", "PSX ISO or BIN/CUE → PSP EBOOT", _run_eboot,
                 lambda n: os.path.join(_stem(n), "EBOOT.PBP"),
                 exts=(".cue", ".iso", ".img", ".bin"), tool="psxpackager",
                 check=_check_cue, companions=_cue_companions, include=_eboot_include),
        ),
    ),
    System(
        "3ds", "3DS",
        "Convert Nintendo 3DS cartridge dumps (.3ds / .cci) to installable CIA files, or CIA "
        "files back to cartridge images",
        "3DS/CCI → CIA requires 3dsconv: decrypted dumps convert as they are; encrypted dumps "
        "also need your console's boot9.bin in ~/.3ds/. CIA → 3DS/CCI requires makerom, only "
        "works with decrypted CIAs and writes a .cci file (the same format as .3ds).",
        (
            Mode("cci_cia", "3DS/CCI → CIA", _run_3dsconv, _swap_ext(".cia"),
                 exts=(".3ds", ".cci"), tool="3dsconv"),
            Mode("cia_cci", "CIA → 3DS/CCI", _run_cia_to_cci, _swap_ext(".cci"),
                 exts=(".cia",), tool="makerom"),
        ),
    ),
    System(
        "switch", "Switch",
        "Compress, decompress, pack and unpack Nintendo Switch NSP / NSZ / XCI / XCZ / NX files",
        "NSZ/XCZ modes require nsz with your prod.keys in ~/.switch/. NX modes require NXConvert "
        "and only accept already-decrypted dumps (DNSP/DXCI) or extracted game folders. "
        "Packing a folder to NSP and unpacking NSP/XCI are built in.",
        (
            Mode("nx_pack", "NSP/XCI → NX", _run_nx_pack, _swap_ext(".nx"),
                 exts=(".nsp", ".xci", ".dnsp", ".dxci"), tool="nxconvert"),
            Mode("nx_pack_tree", "Folder → NX", _run_nx_pack_tree, lambda n: n + ".nx",
                 kind="folder", tool="nxconvert", folder_test=_is_nx_tree_folder),
            Mode("nx_extract", "NX → Folder", _run_nx_extract, _stem,
                 exts=(".nx",), tool="nxconvert"),
            Mode("compress", "NSP/XCI → NSZ/XCZ", _run_nsz_compress, _ext_map_name(_NSZ_COMPRESS),
                 exts=(".nsp", ".xci"), tool="nsz"),
            Mode("decompress", "NSZ/XCZ → NSP/XCI", _run_nsz_decompress,
                 _ext_map_name(_NSZ_DECOMPRESS), exts=(".nsz", ".xcz"), tool="nsz"),
            Mode("folder_nsp", "Folder → NSP", _run_pack_nsp, lambda n: n + ".nsp",
                 kind="folder", folder_test=switch_containers.is_nsp_source_folder),
            Mode("unpack", "Unpack NSP/NSZ/XCI/XCZ → Folder", _run_switch_unpack, _stem,
                 exts=(".nsp", ".nsz", ".xci", ".xcz"), tool="nsz", tool_optional=True),
        ),
    ),
    System(
        "ps3", "PS3/PS4",
        "Build PS3 ISOs, unpack PS3 and PS4 PKG files, and pack PS4 game folders into PKGs",
        "PS3 Folder → ISO requires makeps3iso and PS3 ISO → PKG requires extractps3iso (both in "
        "ps3iso-utils); the other PS3 PKG modes are built in. PS3 PKGs made here are unsigned "
        "homebrew-style packages for CFW/HEN consoles. The PS4 modes require PkgTool "
        "(LibOrbisPkg) and only work with fake PKGs (fPKG).",
        (
            Mode("ps3_folder", "PS3 Folder → ISO", _run_makeps3iso, lambda n: n + ".iso",
                 kind="folder", tool="makeps3iso", folder_test=_is_ps3_folder),
            Mode("pkg_iso", "PS3 PKG → ISO", _run_pkg_iso, _swap_ext(".iso"),
                 exts=(".pkg",), check=_check_ps3_pkg),
            Mode("ps3_pkg_folder", "PS3 PKG → Folder", _run_ps3_pkg_folder, _stem,
                 exts=(".pkg",), check=_check_ps3_pkg),
            Mode("ps3_iso_pkg", "PS3 ISO → PKG", _run_ps3_iso_pkg, _swap_ext(".pkg"),
                 exts=(".iso",), tool="extractps3iso"),
            Mode("ps3_folder_pkg", "PS3 Folder → PKG", _run_ps3_folder_pkg, lambda n: n + ".pkg",
                 kind="folder", folder_test=_is_ps3_pkg_source),
            Mode("ps4_folder_pkg", "PS4 Folder → PKG", _run_ps4_folder_pkg, lambda n: n + ".pkg",
                 kind="folder", tool="pkgtool", folder_test=ps4_pkg.is_ps4_folder),
            Mode("ps4_pkg_folder", "PS4 PKG → Folder", _run_ps4_pkg_folder, _stem,
                 exts=(".pkg",), tool="pkgtool", check=_check_ps4_pkg),
        ),
    ),
)


# ----------------------------------------------------------------- running

def _remove_output(path, out_dir):
    """Remove a partial output and any now-empty folder created for it."""
    try:
        if os.path.isdir(path):
            shutil.rmtree(path, ignore_errors=True)
        elif os.path.exists(path):
            os.remove(path)
        parent = os.path.dirname(path)
        if os.path.abspath(parent) != os.path.abspath(out_dir) and os.path.isdir(parent):
            if not os.listdir(parent):
                os.rmdir(parent)
    except OSError:
        pass


def convert_one(mode, src, out_dir, tool_path, config=None):
    """Convert one file or folder. Returns the output path.

    Raises SkipConversion if the output already exists, ConversionError on failure.
    """
    name = os.path.basename(src.rstrip("\\/"))
    out = os.path.join(out_dir, mode.out_name(name))
    if os.path.exists(out):
        raise SkipConversion(f"{os.path.basename(out)} already exists")
    if mode.check:
        ok, status = mode.check(src)
        if not ok:
            raise ConversionError(status.replace("Error: ", ""))

    job = Job(src=src, out=out, out_dir=out_dir, tool=tool_path, config=config)
    try:
        mode.run(job)
        if not os.path.exists(out):
            raise ConversionError("Output file was not created")
    except BaseException as e:
        _remove_output(out, out_dir)
        if isinstance(e, (ConversionError, SkipConversion)):
            raise
        if isinstance(e, Exception):
            raise ConversionError(str(e) or type(e).__name__)
        raise
    finally:
        job.cleanup()
    return out


def archive_inputs(mode, archive_path):
    """Names inside an archive that this mode can convert."""
    names = list_archive(archive_path)
    base_names = [os.path.basename(n) for n in names]
    return [n for n in names if mode.matches(os.path.basename(n), base_names)]


def convert_archive(mode, archive_path, out_dir, tool_path, config=None):
    """Extract a .zip/.7z to a scratch folder and convert every matching file
    inside it. Outputs land in `out_dir`. Returns (outputs, skipped_messages)."""
    work_dir = tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=out_dir)
    try:
        try:
            extract_archive(archive_path, work_dir)
        except Exception as e:
            raise ConversionError(f"Could not extract archive: {e}")

        inputs = []
        for root, _, files in os.walk(work_dir):
            for name in files:
                if mode.matches(name, files):
                    inputs.append(os.path.join(root, name))
        if not inputs:
            raise ConversionError("Archive contains no convertible files")

        outputs, skipped = [], []
        for path in sorted(inputs):
            try:
                outputs.append(convert_one(mode, path, out_dir, tool_path, config))
            except SkipConversion as e:
                skipped.append(str(e))
        if not outputs and skipped:
            raise SkipConversion("; ".join(skipped))
        return outputs, skipped
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)


def delete_sources(mode, src):
    """Delete a converted source file (and its companions, e.g. a CUE's BINs).
    Folders are never deleted. Returns a list of error strings."""
    errors = []
    if os.path.isdir(src):
        return errors
    targets = [src]
    if mode.companions and not is_archive(src):
        targets = mode.companions(src) + targets
    for path in targets:
        if not os.path.exists(path):
            continue
        try:
            os.chmod(path, 0o777)
            os.remove(path)
        except Exception as e:
            errors.append(f"{os.path.basename(path)}: Failed to delete - {e}")
    return errors
