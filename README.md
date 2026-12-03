# ROM Librarian Extended

A cross-platform desktop application for managing, organizing, and maintaining retro gaming ROM collections.

![Python](https://img.shields.io/badge/python-3.8+-blue.svg)
![Platform](https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey.svg)
![License](https://img.shields.io/badge/license-MIT-green.svg)

> **This is a fork** of [Roboall93/ROM-Librarian](https://github.com/Roboall93/ROM-Librarian) (based on v1.3.0) with extra conversion and folder features. It is **not an exact replacement** for the original: it grows ROM Librarian into an all-in-one tool that also covers newer consoles such as Xbox 360, 3DS, Switch, PS3 and PS4, and some of the original's behaviour has changed (for example, folders are now chosen per tab instead of in one shared row). The original's features are still here; the additions are listed below and marked **(fork)** in the feature list.

## What's New in This Fork

- **Per-tab ROM folders** - the shared folder row at the top is gone. Rename, DAT Rename, Compression, M3U Creation, Duplicates and every Conversion sub-tab have their own folder row and saved-folder list
- **Multi-folder Browse** - pick several folders at once with Ctrl/Shift+click; every picked folder is saved automatically (no more Save Folder button)
- **Scan all saved folders** - any of those tabs can work across all of its saved folders in one run
- **Compression system tick boxes** - replace the extension box: GBA, GBC, GB, GG, NES, SNES, Genesis/MD, N64, NDS and Atari, all on by default. 
- **Conversion sub-tabs** - CHD, Xbox, Xbox 360, GameCube/Wii, PSP, PSX>PSP, 3DS, Switch and PS3/PS4, each with its own conversion modes
- **CHD deconversion** - CHD → CUE/BIN, CHD → ISO and CHD → GDI, plus CDI/GDI → CHD for Dreamcast
- **Convert straight from .zip / .7z** - archives containing a convertible file are listed and converted directly
- **Tool lookup** - external converters are found next to the app, in a `tools` folder, on PATH, or via **Locate tool...**

## Features

### Rename Tab
- **Regex-based batch renaming** with live preview
- **Preset patterns** for common cleanup tasks:
  - Remove region tags (USA, Europe, Japan)
  - Clean translation tags
  - Remove GoodTools dump tags
  - Convert underscores to spaces
- **Collision detection** with multiple handling strategies
- **Select All/Deselect All** buttons for batch operations
- **Auto-update gamelist.xml** - Automatically updates EmulationStation/RetroPie metadata when renaming files
- **CUE file awareness** - Automatically updates CUE file contents when renaming BIN files (keeps disc images intact)
- **Undo support** for the last rename operation (includes gamelist.xml restoration)

### DAT Rename Tab
- **No-Intro DAT file support** for accurate ROM naming
- **Multi-hash matching** - Uses CRC32, MD5, and SHA1 for precise identification
- **ZIP file support** - Hashes ROM files inside zip archives for matching
- **Live preview** - See matched files before renaming
- **Smart filtering** - Skip files already correctly named
- **Sortable columns** - Click column headers to sort results
- **Selection tools** - Select All/Deselect All with click-and-drag support
- **Unmatched file tracking** - Shows files that couldn't be matched (for manual review)
- **Export functionality** - Export list of unmatched files
- **Auto-update gamelist.xml** - Maintains EmulationStation/RetroPie metadata
- **CUE file awareness** - Automatically updates CUE file contents when renaming BIN files
- **Refresh button** - Rescan after operations in other tabs
- **Full undo support** with tree updates and gamelist.xml restoration

### Compression Tab
- **Dual-pane interface** showing uncompressed ROMs and compressed archives
- **ZIP and 7z compression** - choose your archive format via radio buttons
- **Batch compress** ROMs to ZIP or 7z format (no external tools required)
- **Batch extract** ZIP and 7z archives
- **System tick boxes (fork)** - GBA, GBC, GB, GG, NES, SNES (.smc/.sfc), Genesis/MD (.md/.gen/.32x), N64 (.n64/.z64), NDS and Atari (.j64/.a26/.a52/.a78), all on by default; untick a system to hide its ROMs. 
- **Status tracking** - archives marked "Extracted" when their ROM counterpart exists
- **Safe cleanup** - "Delete Archived Only" and "Delete Extracted Only" buttons for safe one-click cleanup after operations

### Conversion Tab
- **CHD format conversion** for disc images used with MAME/RetroArch
- **CUE/BIN → CHD** - Convert PlayStation and other disc images to compressed CHD format
- **ISO → CHD** - Convert ISO disc images to CHD format
- **Smart validation** - Automatically validates BIN file references in CUE files
- **Bulk conversion** - Convert selected files or all files at once
- **Source cleanup** - Optional deletion of source files after successful conversion
- **Progress tracking** - Real-time progress with detailed error reporting
- **Bundled chdman** - No separate installation required (Windows; Linux users need chdman in PATH)
- **System sub-tabs (fork)** - one tab per platform, each with its own conversion modes:

  | Sub-tab | Conversions | Tool needed |
  |---|---|---|
  | CHD | CUE/BIN → CHD, ISO → CHD, CDI/GDI → CHD (Dreamcast); Deconversion: CHD → CUE/BIN, CHD → ISO, CHD → GDI | chdman (bundled) |
  | Xbox | ISO → XISO, Folder → XISO | [extract-xiso](https://github.com/XboxDev/extract-xiso/releases) |
  | Xbox 360 | ISO → ZAR, ZAR → ISO (for Xenia Canary) | [zarchive](https://github.com/Exzap/ZArchive/releases) (ISO → ZAR also uses extract-xiso; the ISO image for ZAR → ISO is built in) |
  | GameCube/Wii | ISO/GCM/WBFS/GCZ/WIA → RVZ, RVZ → ISO | DolphinTool (ships with [Dolphin](https://dolphin-emu.org/download/)) |
  | PSP | ISO → CSO, CSO → ISO, ISO → CHD, CHD → ISO | [maxcso](https://github.com/unknownbrackets/maxcso/releases), chdman (bundled) |
  | PSX>PSP | PSX ISO or BIN/CUE → PSP EBOOT | [PSXPackager](https://github.com/RupertAvery/PSXPackager/releases) |
  | 3DS | .3ds / .cci → CIA, CIA → .cci | [3dsconv](https://github.com/ihaveamac/3dsconv/releases) (encrypted dumps also need your `boot9.bin` in `~/.3ds/`); [makerom](https://github.com/3DSGuy/Project_CTR/releases) for CIA → .cci (decrypted CIAs only) |
  | Switch | NSP/XCI → NX, Folder → NX, NX → Folder, NSP/XCI → NSZ/XCZ, NSZ/XCZ → NSP/XCI, Folder → NSP, Unpack NSP/NSZ/XCI/XCZ → Folder | [NXConvert](https://github.com/fab918/nxformat/releases) for NX (decrypted DNSP/DXCI dumps or extracted folders only); [nsz](https://github.com/nicoboss/nsz/releases) (`pip install nsz`) + your `prod.keys` for NSZ/XCZ; folder packing and NSP/XCI unpacking are built in |
  | PS3/PS4 | PS3 Folder → ISO, PS3 PKG → ISO, PS3 PKG → Folder, PS3 ISO → PKG, PS3 Folder → PKG, PS4 Folder → PKG, PS4 PKG → Folder | makeps3iso and extractps3iso from [ps3iso-utils](https://github.com/bucanero/ps3iso-utils/releases) for Folder → ISO and ISO → PKG (the other PS3 PKG modes are built in); [PkgTool](https://github.com/maxton/LibOrbisPkg/releases) for the PS4 modes |

- **Tool lookup** - external tools are found in the ROM Librarian folder, a `tools` folder next to it, on PATH, or wherever you point the **Locate tool...** button
- **Convert straight from archives** - `.zip` / `.7z` files containing a convertible file (e.g. an ISO inside a ZIP) are listed and converted directly; the archive is extracted to a temporary folder that is removed afterwards
- **Notes** - CHD → ISO only works for CHDs holding a single plain data track (anything made from an ISO); discs with audio or raw tracks go through CHD → CUE/BIN. A CHD cannot be turned back into a CDI. The PS4 modes only work with fake PKGs (fPKG): retail PS4 PKGs are encrypted and cannot be unpacked. PS4 Folder → PKG needs an extracted game or DLC folder with `sce_sys/param.sfo` (a `.gp4` project in the folder is used if present). PS3 ISO/Folder → PKG packs the game's `PS3_GAME` contents into an unsigned homebrew-style PKG named `UP0001-<TITLE_ID>_00-0000000000000000` for CFW/HEN consoles; ISOs must be decrypted, files are packed as they are, and large games take a while (roughly 25 MB/s). The PS3 PKG reading modes support retail and homebrew PKGs; PKG → ISO produces a plain UDF image of the package contents.

### Saved Folders (fork)
- Every tab has its own **ROM Folder** row - Rename, DAT Rename, Compression, M3U Creation, Duplicates and each Conversion sub-tab keep a separate current folder and saved-folder list, so the PSP sub-tab can point at your PSP ISOs while Rename points somewhere else. Each tab reopens its last folder on start.
- **Browse...** lets you pick one folder or several at once (Ctrl+click / Shift+click on Windows). Every folder you pick is saved to that tab's dropdown automatically; picking several also turns on **Scan all saved folders**
- Pick any saved folder from the dropdown to load it again; **Remove** takes the current folder off the list (nothing is deleted from disk)
- **Scan all saved folders** makes that tab work on every folder saved in it at once. A Folder column shows where each file lives, and results (renames, archives, converted files, M3Us) are always written next to their source. Compare Collections keeps its own two folder pickers.

### M3U Creation Tab
- **Multi-disc game detection** (Disc 1, Disc 2, CD1, etc.)
- **Automatic M3U playlist generation** for emulators
- **Organized storage** - Moves disc files to `.hidden` folder
- Keeps your game list clean with one entry per multi-disc game

### Duplicates Tab
- **Content-based duplicate detection** using SHA1/MD5 hashing
- **Persistent hash caching** - Re-scans are lightning fast when files haven't changed
- **Multiple scan modes**: single folder, with subfolders, or entire ROM library
- **Smart auto-selection** strategies:
  - Keep by region preference (USA > Europe > Japan)
  - Keep largest/smallest file
  - Keep oldest/newest file
- **Export duplicate reports** to text file
- **Archive awareness** - Note: Archives are compared as files, not by ROM content inside (extract first for accurate detection)

### Compare Collections Tab
- **Compare two ROM collections** to find differences
- **Quick compare** (by filename) or **Deep compare** (by content hash)
- **Integrity verification** for matching files
- **Copy missing files** between collections
- **Export missing file lists**

### Updates Menu
- **Auto-updater** - Automatically check for new releases from GitHub
- **Check on Startup** toggle (enabled by default)
- **Manual update check** - "Check for Updates" option
- **Release notes preview** - See what's new before updating

### CLI Mode (Linux / Headless)
- **No display required** - runs on NAS devices, servers, and systems without a desktop environment
- **rename** - regex-based batch renaming with collision handling
- **compress** - ZIP or 7z compression by file extension
- **extract** - extract ZIP/7z archives
- **dat-rename** - hash-match and rename using No-Intro/MAME DAT files
- **Scriptable** - `--yes` flag skips all confirmation prompts for use in scripts

## Installation

### Windows

#### For End Users (Recommended)

1. **Download** the latest `ROM-Librarian-Extended-vX.X.X-Windows.zip` from the [Releases](https://github.com/immaculatevibes2025/ROM-Librarian-Extended/releases) page
2. **Extract** the ZIP file to any location on your computer
3. **Run** `ROM Librarian.exe` from the extracted folder
4. **Optional - converter tools:** download `ROM-Librarian-Extended-vX.X.X-Tools.zip` from the same release and extract it into the same folder, so a `tools` folder sits next to `ROM Librarian.exe`. Without it, every Conversion sub-tab except CHD asks you to download or locate its tool

**All-in-one option:** `ROM-Librarian-Extended-vX.X.X-Complete-with-Vibe-Patcher.zip` has the app, the converter tools and [Vibe Patcher](https://github.com/immaculatevibes2025/vibe-patcher) (a ROM hack and translation patcher) together in one download. Vibe Patcher is in its own `Vibe Patcher` folder inside.

No Python installation required! The application is fully portable.

### Linux

#### For End Users (Recommended)

This fork does not publish Linux builds yet - run it from source (see [For Developers](#for-developers)), or use the original project's Linux build:

1. **Download** the latest `ROM-Librarian-vX.X.X-Linux.tar.gz` from the original [Releases](https://github.com/Roboall93/ROM-Librarian/releases) page
2. **Extract** the archive:
   ```bash
   tar -xzf ROM-Librarian-vX.X.X-Linux.tar.gz
   ```
3. **Make executable** (if needed):
   ```bash
   chmod +x ROM-Librarian
   ```
4. **Run** the application:
   ```bash
   ./ROM-Librarian
   ```

**Note:** The Linux version runs without themes for maximum compatibility across distributions.

#### Headless / NAS Usage (No Desktop Environment)

If your system has no display (NAS, server, headless Linux), use CLI mode:

```bash
./ROM-Librarian --cli --help
```

See the [CLI Mode](#cli-mode) section below for full documentation.

### For Developers

#### Prerequisites
- Python 3.8 or higher
- tkinter (usually included with Python)

#### Install Dependencies

**Windows:**
```bash
pip install -r requirements.txt
```

**Linux:**
```bash
pip install py7zr
pip install ttkbootstrap  # Optional - not recommended on Linux
```

> **Note:** On Linux, the app works best without ttkbootstrap due to compatibility issues with some distributions.

#### Run from Source

```bash
python rom_manager.py
```

#### Building Releases

**Windows:**
```bash
build_release.bat
```

**Linux:**
```bash
pyinstaller rom_manager.py --onefile --noconsole --name "ROM-Librarian" \
  --hidden-import=PIL --hidden-import=PIL._tkinter_finder \
  --hidden-import=PIL.Image --hidden-import=PIL.ImageTk \
  --clean --noconfirm
```

## Usage

1. **Select a ROM folder** using the Browse button at the top of the tab you want to use
2. **Navigate between tabs** to access different features
3. **Preview changes** before applying (rename operations show previews)
4. **Use tooltips** - Hover over buttons for 1-2 seconds to see descriptions

## CLI Mode

ROM Librarian includes a headless CLI for systems without a desktop environment — NAS devices, servers, or any Linux box without a display.

### Invoking CLI mode

**Using the compiled binary:**
```bash
./ROM-Librarian --cli <command> [options]
```

**Running from source:**
```bash
python cli.py <command> [options]
# or
python rom_manager.py --cli <command> [options]
```

### Commands

#### `rename` — Regex-based batch rename

```bash
./ROM-Librarian --cli rename <folder> --pattern <regex> --replace <str> [options]
```

| Option | Description |
|---|---|
| `--pattern`, `-p` | Regex pattern to match (required) |
| `--replace`, `-r` | Replacement string, use `""` to delete matches (required) |
| `--collision` | How to handle name collisions: `skip` (default), `suffix`, `keep_first` |
| `--yes`, `-y` | Skip confirmation prompt (for scripts) |

**Examples:**
```bash
# Remove region tags like (USA), (Europe), (Japan)
./ROM-Librarian --cli rename /mnt/roms/gba --pattern " \((?!Disc [0-9])[^)]*\)" --replace ""

# Remove all parentheses content
./ROM-Librarian --cli rename /mnt/roms/nes --pattern " \([^)]*\)" --replace ""

# Replace underscores with spaces
./ROM-Librarian --cli rename /mnt/roms/snes --pattern "_" --replace " "

# Non-interactive (for use in scripts)
./ROM-Librarian --cli rename /mnt/roms/gba --pattern " \(USA\)" --replace "" --yes
```

---

#### `compress` — Compress ROMs to ZIP or 7z

```bash
./ROM-Librarian --cli compress <folder> --ext <ext> [options]
```

| Option | Description |
|---|---|
| `--ext` | File extension to compress, e.g. `.gba` or `*.smc` (required) |
| `--format` | Archive format: `zip` (default) or `7z` |
| `--delete-originals` | Delete original files after successful compression |
| `--yes`, `-y` | Skip confirmation prompt |

**Examples:**
```bash
# Compress all GBA ROMs to ZIP
./ROM-Librarian --cli compress /mnt/roms/gba --ext .gba

# Compress to 7z and delete originals
./ROM-Librarian --cli compress /mnt/roms/snes --ext .smc --format 7z --delete-originals --yes
```

---

#### `extract` — Extract ZIP/7z archives

```bash
./ROM-Librarian --cli extract <folder> [options]
```

| Option | Description |
|---|---|
| `--delete-archives` | Delete archives after successful extraction |
| `--yes`, `-y` | Skip confirmation prompt |

**Examples:**
```bash
# Extract all archives in folder
./ROM-Librarian --cli extract /mnt/roms/gba

# Extract and remove archives
./ROM-Librarian --cli extract /mnt/roms/gba --delete-archives --yes
```

---

#### `dat-rename` — Rename using a No-Intro/MAME DAT file

Hashes each ROM (CRC32/MD5/SHA1) and renames it to the canonical name from the DAT.

```bash
./ROM-Librarian --cli dat-rename <folder> --dat <dat_file> [options]
```

| Option | Description |
|---|---|
| `--dat` | Path to the DAT file (required) |
| `--yes`, `-y` | Skip confirmation prompt |

**Examples:**
```bash
# Match and rename GBA ROMs using a No-Intro DAT
./ROM-Librarian --cli dat-rename /mnt/roms/gba --dat "No-Intro - GBA.dat"

# Non-interactive
./ROM-Librarian --cli dat-rename /mnt/roms/gba --dat /dats/gba.dat --yes
```

---

### Common options

All commands support `--yes` / `-y` to skip confirmation prompts, which is useful when calling from shell scripts or cron jobs.

```bash
# Example: nightly script to compress new ROMs
#!/bin/bash
/opt/rom-librarian/ROM-Librarian --cli compress /mnt/roms/gba --ext .gba --delete-originals --yes
```

## Supported ROM Formats

### Cartridge-based Systems
`.nds`, `.gba`, `.gbc`, `.gb`, `.sfc`, `.smc`, `.nes`, `.n64`, `.z64`, `.v64`, `.md`, `.smd`, `.gen`, `.gg`, `.sms`, `.pce`, `.ngp`, `.ngc`, `.ws`, `.wsc`

### Disc-based Systems
`.bin`, `.iso`, `.cue`, `.chd`, `.cso`, `.gcm`, `.rvz`, `.wbfs`, `.wad`

### Modern Systems
`.dol`, `.elf`, `.nsp`, `.xci`, `.nca`

### Archives
`.zip`, `.7z`, `.rar`, `.gz`

## Platform Notes

### Windows
- Full theme support (light/dark modes)
- All features fully functional
- Sleep prevention during long operations

### Linux
- Runs on most distributions including Steam Deck
- No theme support (plain Tk interface)
- Some features may have limited functionality on certain distributions
- Tested on Ubuntu, Arch Linux, and SteamOS
- **Headless / NAS support** via CLI mode — no display or desktop environment required (see [CLI Mode](#cli-mode))

## Credits

- **Developed by:** RobotWizard
- **Fork additions:** conversion sub-tabs, per-tab folders and the other changes listed in [What's New in This Fork](#whats-new-in-this-fork)
- **Converter tools** (not stored in this repository; get them all from the release's Tools zip, or download each one from the links in the Conversion table into a `tools` folder next to the app): extract-xiso, zarchive, DolphinTool, maxcso, PSXPackager, 3dsconv, makerom, nsz, NXConvert, ps3iso-utils, PkgTool
- **Built with:** [Claude Code](https://claude.ai/claude-code) by Anthropic
- **App Icon:** [Game cartridge icons by Creatype - Flaticon](https://www.flaticon.com/free-icons/game-cartridge)

## License

MIT License - See [LICENSE](LICENSE) file for details.
