#!/usr/bin/env python3
"""
ROM Librarian - CLI mode
Headless interface for rename, compress, extract, and DAT-rename operations.
Intended for use on Linux systems without a desktop environment (NAS, servers, etc.)

Usage:
  rom_librarian --cli rename <folder> --pattern <regex> --replace <str> [--collision skip|suffix|keep_first]
  rom_librarian --cli compress <folder> --ext <ext> [--format zip|7z] [--delete-originals]
  rom_librarian --cli extract <folder> [--delete-archives]
  rom_librarian --cli dat-rename <folder> --dat <dat_file>

Or run directly:
  python cli.py rename <folder> --pattern <regex> --replace <str>
  python cli.py compress <folder> --ext .gba --format zip
  python cli.py extract <folder>
  python cli.py dat-rename <folder> --dat No-Intro.dat
"""

import os
import re
import sys
import gc
import time
import shutil
import zipfile
import fnmatch
import argparse

import py7zr

from core.constants import VERSION, ROM_EXTENSIONS_WHITELIST, EXCLUDED_FOLDER_NAMES
from core.logging_setup import logger
from parsers import parse_dat_file
from operations import calculate_file_hashes


class CliProgress:
    """Drop-in replacement for ProgressDialog that prints to stdout."""

    def __init__(self, total):
        self.total = total

    def update(self, idx, name):
        print(f"  [{idx}/{self.total}] {name}")

    def close(self):
        pass


# ---------------------------------------------------------------------------
# Folder scanning helpers
# ---------------------------------------------------------------------------

def scan_files(folder):
    """Return list of (filename, size, full_path) for all ROM files in folder."""
    results = []
    for root_dir, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_FOLDER_NAMES]
        for filename in sorted(files):
            full_path = os.path.join(root_dir, filename)
            _, ext = os.path.splitext(filename)
            if ext.lower() in ROM_EXTENSIONS_WHITELIST:
                results.append((filename, os.path.getsize(full_path), full_path))
    return results


def scan_by_extension(folder, ext_pattern):
    """Return list of full_paths matching an extension glob (e.g. '*.gba')."""
    results = []
    if not ext_pattern.startswith("*."):
        ext_pattern = f"*.{ext_pattern.lstrip('*.')}"
    for filename in sorted(os.listdir(folder)):
        full_path = os.path.join(folder, filename)
        if os.path.isfile(full_path) and fnmatch.fnmatch(filename.lower(), ext_pattern.lower()):
            results.append(full_path)
    return results


def scan_archives(folder):
    """Return list of full_paths for all ZIP/7z archives in folder."""
    return [
        os.path.join(folder, f)
        for f in sorted(os.listdir(folder))
        if os.path.isfile(os.path.join(folder, f)) and f.lower().endswith((".zip", ".7z"))
    ]


# ---------------------------------------------------------------------------
# rename command
# ---------------------------------------------------------------------------

def cmd_rename(args):
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        print(f"Error: folder not found: {folder}")
        return 1

    try:
        re.compile(args.pattern)
    except re.error as e:
        print(f"Error: invalid regex pattern: {e}")
        return 1

    files_data = scan_files(folder)
    if not files_data:
        print("No ROM files found.")
        return 0

    # Build rename plan
    rename_plan = []
    collision_groups = {}

    for filename, size, full_path in files_data:
        new_name = re.sub(args.pattern, args.replace, filename)
        new_name = re.sub(r'\s+', ' ', new_name)
        new_name = re.sub(r'\s+\.', '.', new_name)
        new_name = new_name.strip()

        if new_name != filename:
            new_name_lower = new_name.lower()
            if new_name_lower not in collision_groups:
                collision_groups[new_name_lower] = []
            collision_groups[new_name_lower].append(
                (full_path, os.path.join(os.path.dirname(full_path), new_name), filename, new_name)
            )

    # Apply collision strategy
    strategy = args.collision
    final_plan = []
    skipped = 0

    for new_name_lower, group in collision_groups.items():
        if len(group) == 1:
            final_plan.append(group[0])
        else:
            if strategy == "skip":
                skipped += len(group)
            elif strategy == "keep_first":
                final_plan.append(group[0])
                skipped += len(group) - 1
            elif strategy == "suffix":
                for idx, (old_path, new_path, old_name, new_name) in enumerate(group):
                    base, ext = os.path.splitext(new_name)
                    suffixed = f"{base}_{idx + 1}{ext}"
                    final_plan.append((old_path, os.path.join(os.path.dirname(old_path), suffixed), old_name, suffixed))

    if not final_plan:
        print("No files to rename (all unchanged or all skipped as collisions).")
        return 0

    print(f"\nRename preview ({len(final_plan)} files):")
    for old_path, new_path, old_name, new_name in final_plan[:20]:
        print(f"  {old_name}  ->  {new_name}")
    if len(final_plan) > 20:
        print(f"  ... and {len(final_plan) - 20} more")
    if skipped:
        print(f"\n  {skipped} file(s) skipped due to collisions (strategy: {strategy})")

    if not args.yes:
        answer = input("\nProceed? [y/N] ").strip().lower()
        if answer != 'y':
            print("Aborted.")
            return 0

    # Execute
    progress = CliProgress(len(final_plan))
    results = {'success': 0, 'errors': []}
    cue_updates = []

    for idx, (old_path, new_path, old_name, new_name) in enumerate(final_plan, 1):
        progress.update(idx, old_name)
        try:
            if os.path.exists(new_path):
                results['errors'].append(f"{old_name}: destination already exists")
                continue
            if old_name.lower().endswith('.bin'):
                cue_updates.append((old_name, new_name, os.path.dirname(old_path)))

            for attempt in range(5):
                try:
                    os.rename(old_path, new_path)
                    results['success'] += 1
                    break
                except PermissionError:
                    if attempt < 4:
                        time.sleep(0.2 * (2 ** attempt))
                    else:
                        results['errors'].append(f"{old_name}: permission denied")
                except OSError as e:
                    winerr = getattr(e, 'winerror', None)
                    if winerr in [32, 1006, 5] and attempt < 4:
                        gc.collect()
                        time.sleep(0.3 * (2 ** attempt))
                    else:
                        results['errors'].append(f"{old_name}: {e}")
                        break
        except Exception as e:
            results['errors'].append(f"{old_name}: {e}")

    # Update CUE files
    if cue_updates:
        _update_cue_files(cue_updates)

    print(f"\nDone: {results['success']} renamed, {skipped} skipped, {len(results['errors'])} errors.")
    for err in results['errors'][:10]:
        print(f"  ERROR: {err}")
    return 0


# ---------------------------------------------------------------------------
# compress command
# ---------------------------------------------------------------------------

def cmd_compress(args):
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        print(f"Error: folder not found: {folder}")
        return 1

    files = scan_by_extension(folder, args.ext)
    if not files:
        print(f"No files matching '{args.ext}' found.")
        return 0

    fmt = args.format
    archive_ext = ".7z" if fmt == "7z" else ".zip"

    print(f"\nCompress {len(files)} file(s) to {fmt.upper()} in: {folder}")
    if args.delete_originals:
        print("  WARNING: Original files will be deleted after compression.")

    if not args.yes:
        answer = input("\nProceed? [y/N] ").strip().lower()
        if answer != 'y':
            print("Aborted.")
            return 0

    progress = CliProgress(len(files))
    results = {'compressed': 0, 'skipped': 0, 'failed': 0, 'savings': 0, 'errors': []}

    for idx, file_path in enumerate(files, 1):
        filename = os.path.basename(file_path)
        progress.update(idx, filename)
        try:
            original_size = os.path.getsize(file_path)
            if original_size == 0:
                results['errors'].append(f"{filename}: empty file")
                results['skipped'] += 1
                continue

            archive_name = os.path.splitext(filename)[0] + archive_ext
            archive_path = os.path.join(folder, archive_name)

            if os.path.exists(archive_path):
                results['errors'].append(f"{filename}: {archive_ext.upper()} already exists, skipped")
                results['skipped'] += 1
                continue

            if fmt == "7z":
                with py7zr.SevenZipFile(archive_path, 'w') as archive:
                    archive.write(file_path, arcname=filename)
            else:
                with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
                    zf.write(file_path, filename)

            if not os.path.exists(archive_path):
                results['errors'].append(f"{filename}: archive not created")
                results['failed'] += 1
                continue

            results['savings'] += original_size - os.path.getsize(archive_path)
            results['compressed'] += 1

            if args.delete_originals:
                os.chmod(file_path, 0o777)
                os.remove(file_path)

        except Exception as e:
            results['errors'].append(f"{filename}: {e}")
            results['failed'] += 1

    savings_mb = results['savings'] / (1024 * 1024)
    print(f"\nDone: {results['compressed']} compressed, {results['skipped']} skipped, "
          f"{results['failed']} failed, {savings_mb:.1f} MB saved.")
    for err in results['errors'][:10]:
        print(f"  NOTE: {err}")
    return 0


# ---------------------------------------------------------------------------
# extract command
# ---------------------------------------------------------------------------

def cmd_extract(args):
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        print(f"Error: folder not found: {folder}")
        return 1

    archives = scan_archives(folder)
    if not archives:
        print("No ZIP/7z archives found.")
        return 0

    print(f"\nExtract {len(archives)} archive(s) in: {folder}")
    if args.delete_archives:
        print("  WARNING: Archives will be deleted after extraction.")

    if not args.yes:
        answer = input("\nProceed? [y/N] ").strip().lower()
        if answer != 'y':
            print("Aborted.")
            return 0

    progress = CliProgress(len(archives))
    results = {'extracted': 0, 'skipped': 0, 'failed': 0, 'errors': []}

    for idx, archive_path in enumerate(archives, 1):
        filename = os.path.basename(archive_path)
        progress.update(idx, filename)
        try:
            is_7z = archive_path.lower().endswith('.7z')

            if is_7z:
                with py7zr.SevenZipFile(archive_path, 'r') as archive:
                    file_list = archive.getnames()
            else:
                if not zipfile.is_zipfile(archive_path):
                    results['errors'].append(f"{filename}: not a valid ZIP")
                    results['skipped'] += 1
                    continue
                with zipfile.ZipFile(archive_path, 'r') as zf:
                    file_list = zf.namelist()

            # Check for overwrites
            existing = [f for f in file_list if os.path.exists(os.path.join(folder, f))]
            if existing:
                results['errors'].append(f"{filename}: would overwrite {len(existing)} file(s), skipped")
                results['skipped'] += 1
                continue

            if is_7z:
                with py7zr.SevenZipFile(archive_path, 'r') as archive:
                    archive.extractall(path=folder)
            else:
                with zipfile.ZipFile(archive_path, 'r') as zf:
                    zf.extractall(folder)

            results['extracted'] += 1

            if args.delete_archives:
                os.remove(archive_path)

        except Exception as e:
            results['errors'].append(f"{filename}: {e}")
            results['failed'] += 1

    print(f"\nDone: {results['extracted']} extracted, {results['skipped']} skipped, {results['failed']} failed.")
    for err in results['errors'][:10]:
        print(f"  NOTE: {err}")
    return 0


# ---------------------------------------------------------------------------
# dat-rename command
# ---------------------------------------------------------------------------

def cmd_dat_rename(args):
    folder = os.path.abspath(args.folder)
    if not os.path.isdir(folder):
        print(f"Error: folder not found: {folder}")
        return 1

    dat_path = os.path.abspath(args.dat)
    if not os.path.isfile(dat_path):
        print(f"Error: DAT file not found: {dat_path}")
        return 1

    print(f"Loading DAT file: {os.path.basename(dat_path)}")
    try:
        hash_map = parse_dat_file(dat_path)
    except Exception as e:
        print(f"Error: failed to parse DAT file: {e}")
        return 1
    print(f"  {len(hash_map)} hash entries loaded.")

    # Collect ROM files
    rom_files = []
    for root_dir, dirs, files in os.walk(folder):
        dirs[:] = [d for d in dirs if d.lower() not in EXCLUDED_FOLDER_NAMES]
        for filename in sorted(files):
            full_path = os.path.join(root_dir, filename)
            _, ext = os.path.splitext(filename)
            if ext.lower() in ROM_EXTENSIONS_WHITELIST:
                rom_files.append(full_path)

    if not rom_files:
        print("No ROM files found.")
        return 0

    print(f"Scanning {len(rom_files)} ROM file(s)...")
    progress = CliProgress(len(rom_files))
    matches = []
    unmatched = 0

    for idx, file_path in enumerate(rom_files, 1):
        filename = os.path.basename(file_path)
        progress.update(idx, filename)
        try:
            crc32, md5, sha1 = calculate_file_hashes(file_path)
            new_name = hash_map.get(crc32) or hash_map.get(md5) or hash_map.get(sha1)
            if new_name:
                _, ext = os.path.splitext(filename)
                new_name_with_ext = new_name + ext
                if filename != new_name_with_ext:
                    matches.append((file_path, new_name_with_ext))
                # else: already correctly named, skip silently
            else:
                unmatched += 1
        except Exception as e:
            print(f"  WARNING: could not hash {filename}: {e}")
            unmatched += 1

    if not matches:
        print(f"\nNo files need renaming ({unmatched} unmatched).")
        return 0

    print(f"\nMatched {len(matches)} file(s) to rename ({unmatched} unmatched):")
    for file_path, new_name in matches[:20]:
        print(f"  {os.path.basename(file_path)}  ->  {new_name}")
    if len(matches) > 20:
        print(f"  ... and {len(matches) - 20} more")

    if not args.yes:
        answer = input("\nProceed? [y/N] ").strip().lower()
        if answer != 'y':
            print("Aborted.")
            return 0

    # Build collision-free rename plan
    final_plan = []
    skipped = 0
    seen_targets = {}
    cue_updates = []

    for file_path, new_name in matches:
        folder_of_file = os.path.dirname(file_path)
        new_path = os.path.join(folder_of_file, new_name)
        if os.path.exists(new_path) and os.path.normpath(new_path) != os.path.normpath(file_path):
            skipped += 1
            continue
        if new_path in seen_targets:
            skipped += 1
            continue
        seen_targets[new_path] = file_path
        final_plan.append((file_path, new_path))

    results = {'success': 0, 'errors': []}
    progress2 = CliProgress(len(final_plan))

    for idx, (old_path, new_path) in enumerate(final_plan, 1):
        old_name = os.path.basename(old_path)
        progress2.update(idx, old_name)
        try:
            if old_name.lower().endswith('.bin'):
                cue_updates.append((old_name, os.path.basename(new_path), os.path.dirname(old_path)))
            os.rename(old_path, new_path)
            results['success'] += 1
        except Exception as e:
            results['errors'].append(f"{old_name}: {e}")

    if cue_updates:
        _update_cue_files(cue_updates)

    print(f"\nDone: {results['success']} renamed, {skipped} skipped (collisions), "
          f"{len(results['errors'])} errors.")
    for err in results['errors'][:10]:
        print(f"  ERROR: {err}")
    return 0


# ---------------------------------------------------------------------------
# CUE file update helper (shared by rename and dat-rename)
# ---------------------------------------------------------------------------

def _update_cue_files(cue_updates):
    """Update CUE files to reference renamed BIN files."""
    folders = set(folder for _, _, folder in cue_updates)
    updated = 0
    for folder in folders:
        try:
            cue_files = [f for f in os.listdir(folder) if f.lower().endswith('.cue')]
        except Exception:
            continue
        bin_renames = {old: new for old, new, fld in cue_updates if fld == folder}
        for cue_file in cue_files:
            cue_path = os.path.join(folder, cue_file)
            try:
                with open(cue_path, 'r', encoding='utf-8', errors='ignore') as f:
                    lines = f.readlines()
                new_lines = []
                modified = False
                for line in lines:
                    if line.strip().upper().startswith('FILE'):
                        parts = line.split('"')
                        if len(parts) >= 2:
                            old_ref = os.path.basename(parts[1])
                            if old_ref in bin_renames:
                                line = line.replace(f'"{parts[1]}"', f'"{bin_renames[old_ref]}"')
                                modified = True
                    new_lines.append(line)
                if modified:
                    with open(cue_path, 'w', encoding='utf-8', newline='') as f:
                        f.writelines(new_lines)
                    updated += 1
            except Exception:
                pass
    if updated:
        print(f"  Updated {updated} CUE file reference(s).")


# ---------------------------------------------------------------------------
# Argument parser and entry point
# ---------------------------------------------------------------------------

def build_parser():
    parser = argparse.ArgumentParser(
        prog="rom_librarian --cli",
        description=f"ROM Librarian Extended v{VERSION} - CLI mode",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  rom_librarian --cli rename /mnt/roms/gba --pattern " \\(USA\\)" --replace ""
  rom_librarian --cli compress /mnt/roms/gba --ext .gba --format zip --delete-originals
  rom_librarian --cli extract /mnt/roms/gba
  rom_librarian --cli dat-rename /mnt/roms/gba --dat "No-Intro - GBA.dat"

Or run directly (no --cli prefix needed):
  python cli.py rename /mnt/roms/gba --pattern " \\(USA\\)" --replace ""
"""
    )
    parser.add_argument('--version', action='version', version=f'ROM Librarian Extended {VERSION}')

    sub = parser.add_subparsers(dest='command', required=True)

    # rename
    p_rename = sub.add_parser('rename', help='Rename files using a regex pattern')
    p_rename.add_argument('folder', help='ROM folder path')
    p_rename.add_argument('--pattern', '-p', required=True, help='Regex pattern to match')
    p_rename.add_argument('--replace', '-r', required=True, help='Replacement string (use "" for deletion)')
    p_rename.add_argument('--collision', choices=['skip', 'suffix', 'keep_first'], default='skip',
                          help='Collision strategy (default: skip)')
    p_rename.add_argument('--yes', '-y', action='store_true', help='Skip confirmation prompt')

    # compress
    p_compress = sub.add_parser('compress', help='Compress ROM files to ZIP or 7z')
    p_compress.add_argument('folder', help='ROM folder path')
    p_compress.add_argument('--ext', required=True, help='File extension to compress (e.g. .gba or *.gba)')
    p_compress.add_argument('--format', choices=['zip', '7z'], default='zip', help='Archive format (default: zip)')
    p_compress.add_argument('--delete-originals', action='store_true', help='Delete original files after compression')
    p_compress.add_argument('--yes', '-y', action='store_true', help='Skip confirmation prompt')

    # extract
    p_extract = sub.add_parser('extract', help='Extract ZIP/7z archives')
    p_extract.add_argument('folder', help='ROM folder path')
    p_extract.add_argument('--delete-archives', action='store_true', help='Delete archives after extraction')
    p_extract.add_argument('--yes', '-y', action='store_true', help='Skip confirmation prompt')

    # dat-rename
    p_dat = sub.add_parser('dat-rename', help='Rename ROMs using a No-Intro/MAME DAT file')
    p_dat.add_argument('folder', help='ROM folder path')
    p_dat.add_argument('--dat', required=True, help='Path to DAT file')
    p_dat.add_argument('--yes', '-y', action='store_true', help='Skip confirmation prompt')

    return parser


def run_cli():
    """Entry point called from rom_manager.py when --cli is in sys.argv."""
    # Strip the --cli flag before parsing so argparse doesn't choke on it
    argv = [a for a in sys.argv[1:] if a != '--cli']
    parser = build_parser()
    args = parser.parse_args(argv)

    dispatch = {
        'rename': cmd_rename,
        'compress': cmd_compress,
        'extract': cmd_extract,
        'dat-rename': cmd_dat_rename,
    }
    sys.exit(dispatch[args.command](args))


def main():
    """Entry point when running cli.py directly."""
    parser = build_parser()
    parser.prog = "cli.py"
    args = parser.parse_args()

    dispatch = {
        'rename': cmd_rename,
        'compress': cmd_compress,
        'extract': cmd_extract,
        'dat-rename': cmd_dat_rename,
    }
    sys.exit(dispatch[args.command](args))


if __name__ == "__main__":
    main()
