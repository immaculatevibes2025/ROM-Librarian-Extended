# Changelog

All notable changes to ROM Librarian will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [2.0.0] - 2026-12-03 (ROM Librarian Extended)

First release of the ROM Librarian Extended fork. The update checker now follows this fork's releases.

### Added
- **Conversion sub-tabs** - Xbox (ISO/Folder → XISO), GameCube/Wii (ISO ↔ RVZ), PSP (ISO ↔ CSO, ISO → CHD), PSX>PSP (PSX ISO or BIN/CUE → PSP EBOOT), 3DS (.3ds/.cci → CIA via 3dsconv), Switch (NSP/XCI ↔ NSZ/XCZ, Folder → NSP, unpack to folder) and PS3/PS4 (PS3 Folder/PKG → ISO, PS3 PKG → Folder, PS3 ISO/Folder → PKG, PS4 Folder ↔ PKG via PkgTool) alongside the existing CHD conversions
- **CDI/GDI → CHD** in the CHD sub-tab (GDI track files are checked, and deleted with the sheet when source deletion is on)
- **Xbox 360 sub-tab** - ISO → ZAR and ZAR → ISO (zarchive + extract-xiso) for Xenia Canary
- **CHD deconversion** - a Deconversion Mode row in the CHD sub-tab: CHD → CUE/BIN, CHD → ISO and CHD → GDI
- **CHD → ISO** in the PSP sub-tab and **CIA → 3DS/CCI** (via makerom, written as .cci) in the 3DS sub-tab
- **Archive input for conversions** - `.zip` / `.7z` files containing a convertible file are listed and converted directly
- **Locate tool...** button and `tools` folder lookup for external converters
- **Per-tab ROM folders** - Rename, DAT Rename, Compression, M3U Creation, Duplicates and every Conversion sub-tab have their own folder row with a separate saved-folder list; each tab reopens its last folder. Browse can pick several folders at once and every picked folder is saved automatically
- **Scan all saved folders** - each of those tabs can work across every folder saved in it in one run
- **NX format** (Switch) - NSP/XCI → NX, Folder → NX and NX → Folder via NXConvert

### Changed
- The shared ROM Folder row at the top of the window is gone; folders are chosen per tab
- Compression tab: the file extension box and quick buttons are replaced by system tick boxes (GBA, GBC, GB, GG, NES, SNES, Genesis/MD incl. .gen/.32x, N64, NDS, Atari incl. .j64/.a26/.a52/.a78), all on by default; .vb files are always listed
- ttkbootstrap is pinned below 2.0; the 2.x series breaks the app's light/dark styling

### Fixed
- Changing the theme no longer overwrites other settings saved during the session

## [1.3.0] - 2026-03-28

### Added
- **CLI mode** for headless/NAS systems - run all core operations without a display or desktop environment
  - `rename` - regex-based batch renaming with collision handling
  - `compress` - ZIP or 7z compression by file extension
  - `extract` - extract ZIP/7z archives
  - `dat-rename` - hash-match and rename using No-Intro/MAME DAT files
  - `--yes` flag for non-interactive/scripted use
  - Invoke via `./ROM-Librarian --cli <command>` or `python cli.py <command>` directly

### Fixed
- **False update notification** - app no longer prompts for an update immediately after installation (version string now matches release tag)

## [1.2.1] - 2026-02-21

### Added
- **7z compression support** in Compression Tab - choose ZIP or 7z format via radio buttons
- **"Delete Extracted Only" button** in Compression Tab right pane - mirrors "Delete Archived Only" on the left; safely removes archives that have already been extracted
- **Status column on compressed archives pane** - archives are marked "Extracted" when their ROM counterpart exists in the folder
- **Archive limitation warnings** in Duplicates and Compare Collections tabs - notes that archives are compared as files, not by ROM content inside

### Changed
- **7z compression now uses py7zr** (pure Python library) instead of requiring 7z.exe - no external executable needed
- **Improved CHD conversion feedback** for large files - shows file size and estimated time warning for files over 500MB
- **Calmer Conversion Tab messaging** - chdman info note is now a subtle gray label rather than an orange warning

### Technical
- Replaced `subprocess`/`shutil` 7z.exe calls with `py7zr` library
- Added `py7zr>=1.1.0` to `requirements.txt`
- Extraction logic handles both `.zip` and `.7z` archives natively

## [1.2.0] - 2026-01-XX

### Added
- **Conversion Tab**: New tab for converting disc images to CHD format
  - CUE/BIN → CHD conversion support
  - ISO → CHD conversion support
  - Smart BIN file validation for CUE files
  - Bulk conversion with progress tracking
  - Optional source file deletion after successful conversion
  - Bundled chdman.exe utility (Windows)
- **CUE File Awareness**: Both Rename and DAT Rename tabs now automatically update CUE file contents when renaming BIN files
  - Prevents broken CUE/BIN pairs after renaming operations
  - Automatic FILE reference updates in CUE files
  - Logging of all CUE file updates

### Fixed
- CUE/BIN pairing issues when BIN filenames don't match CUE references
- Improved BIN file detection by extracting basename from paths in CUE files
- Added debug logging for CUE file parsing issues

### Changed
- Version bumped to 1.2.0 to reflect major feature additions
- Updated documentation with CHD conversion and CUE file awareness features

### Technical
- Added `conversion_tab.py` module with full CHD conversion support
- Integrated `chdman.exe` into build process via PyInstaller spec file
- Enhanced both `rename_tab.py` and `dat_rename_tab.py` with `_update_cue_files()` method
- Uses subprocess for safe external tool execution with timeout handling
- Automatic cleanup of partial CHD files on conversion failure

## [1.1.3] - 2024-XX-XX

### Changed
- **Major Refactoring**: Reduced main file from 5,803 lines to 788 lines (86.4% reduction)
- Extracted 6 tabs into modular components:
  - RenameTab
  - DATRenameTab
  - CompressionTab
  - M3UTab
  - DuplicatesTab
  - CompareTab
- Reorganized project structure with clean separation of concerns:
  - `core/` - Configuration, constants, logging
  - `operations/` - File operations, hash calculations, gamelist updates
  - `parsers/` - DAT file parsing
  - `ui/` - UI components, helpers, formatters, tree utilities
  - `ui/tabs/` - Modular tab controllers

### Technical
- Improved maintainability and code organization
- Better separation of UI and business logic
- Easier to add new features and fix bugs
- Consistent patterns across all tabs

## [1.1.2] - 2024-XX-XX

### Added
- Initial public release
- Rename Tab with regex-based batch renaming
- DAT Rename Tab with No-Intro DAT support
- Compression Tab for ZIP operations
- M3U Creation Tab for multi-disc games
- Duplicates Tab with content-based detection
- Compare Collections Tab
- Auto-updater functionality

[2.0.0]: https://github.com/immaculatevibes2025/ROM-Librarian-Extended/releases/tag/v2.0.0
[1.3.0]: https://github.com/Roboall93/ROM-Librarian/releases/tag/v1.3.0
[1.2.1]: https://github.com/Roboall93/ROM-Librarian/releases/tag/v1.2.1
[1.2.0]: https://github.com/Roboall93/ROM-Librarian/releases/tag/v1.2.0
[1.1.3]: https://github.com/Roboall93/ROM-Librarian/releases/tag/v1.1.3
[1.1.2]: https://github.com/Roboall93/ROM-Librarian/releases/tag/v1.1.2
