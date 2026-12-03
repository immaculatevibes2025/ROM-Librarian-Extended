"""
Conversion tab for ROM Librarian

Hosts one sub-tab per system (CHD, Xbox, Xbox 360, GameCube/Wii, PSP, PSX>PSP, 3DS, Switch,
PS3/PS4). Each sub-tab has its own ROM folder selector and lists the files/folders
in that folder that its selected
conversion mode can handle - including matching files inside .zip/.7z archives -
and converts them with the tool defined in operations.converters.
"""

import os
import webbrowser
import tkinter as tk
from tkinter import ttk, filedialog

from .base_tab import BaseTab
from ui.helpers import show_info
from ui.folder_bar import FolderBar
from ui.tree_utils import create_scrolled_treeview, sort_treeview
from ui.formatters import format_size, parse_size
from core import logger, save_config
from operations.converters import (
    SYSTEMS, TOOLS, TEMP_PREFIX, ConversionError, SkipConversion,
    find_tool, is_archive, archive_inputs, convert_one, convert_archive, delete_sources
)


class ConversionPane:
    """One system sub-tab: mode selector, source list and convert buttons."""

    def __init__(self, owner, notebook, system):
        self.owner = owner
        self.root = owner.root
        self.manager = owner.manager
        self.system = system
        self.modes = {mode.key: mode for mode in system.modes}

        self.frame = ttk.Frame(notebook, padding="5")
        self.mode_var = tk.StringVar(value=system.modes[0].key)
        self.include_archives_var = tk.IntVar(value=1)
        self.delete_source_var = tk.IntVar(value=0)
        self.tool_status_var = tk.StringVar(value="")
        self.status_var = tk.StringVar(value="")
        self.results = None

        self._build()
        notebook.add(self.frame, text=system.title)

    # ------------------------------------------------------------------ UI

    def _build(self):
        italic = ("TkDefaultFont", 9, "italic")
        # ROM folder selector (each sub-tab keeps its own folder and saved folders)
        self.folder_bar = FolderBar(self.frame, self.manager, f"conversion_{self.system.key}",
                                    self.refresh)
        ttk.Label(self.frame, text=self.system.guidance, font=italic,
                  foreground="#666666").pack(anchor=tk.W, pady=(0, 5))
        ttk.Label(self.frame, text="ℹ " + self.system.note, font=italic,
                  foreground="#666666", wraplength=1000).pack(anchor=tk.W, pady=(0, 10))

        # Conversion mode selector, with a Deconversion row under it for systems
        # that have reverse modes. Both rows share one selection.
        modes_frame = ttk.Frame(self.frame)
        modes_frame.pack(fill=tk.X, pady=(0, 8))
        grid_row = 0
        for group, title in (("convert", "Conversion Mode:"), ("deconvert", "Deconversion Mode:")):
            group_modes = [m for m in self.system.modes if m.group == group]
            if not group_modes:
                continue
            ttk.Label(modes_frame, text=title).grid(row=grid_row, column=0, sticky=tk.NW,
                                                    padx=(0, 10), pady=1)
            rows_frame = ttk.Frame(modes_frame)
            rows_frame.grid(row=grid_row, column=1, sticky=tk.W, pady=1)
            grid_row += 1
            row = None
            for i, mode in enumerate(group_modes):
                # Wrap onto a new row every four modes so long lists stay on screen
                if i % 4 == 0:
                    row = ttk.Frame(rows_frame)
                    row.pack(anchor=tk.W, pady=1)
                ttk.Radiobutton(row, text=mode.label, variable=self.mode_var,
                                value=mode.key, command=self.refresh).pack(side=tk.LEFT, padx=(0, 15))

        # Tool status row
        tool_frame = ttk.Frame(self.frame)
        tool_frame.pack(fill=tk.X, pady=(0, 8))
        ttk.Label(tool_frame, textvariable=self.tool_status_var).pack(side=tk.LEFT, padx=(0, 10))
        self.locate_btn = ttk.Button(tool_frame, text="Locate tool...", command=self.locate_tool)
        self.download_btn = ttk.Button(tool_frame, text="Download page", command=self.open_tool_page)

        # Source list
        pane_frame = ttk.LabelFrame(self.frame, text="Source Files", padding="10")
        pane_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        list_frame = ttk.Frame(pane_frame)
        list_frame.pack(fill=tk.BOTH, expand=True, pady=(0, 10))

        self.tree = create_scrolled_treeview(list_frame, ("filename", "size", "status", "folder"))
        for col, title in (("filename", "Filename"), ("size", "Size"), ("status", "Status"),
                           ("folder", "Folder")):
            self.tree.heading(col, text=title,
                              command=lambda c=col: sort_treeview(self.tree, c, False, parse_size))
        self.tree.column("filename", width=380)
        self.tree.column("size", width=90)
        self.tree.column("status", width=260)
        self.tree.column("folder", width=320)
        self.manager.setup_custom_selection(self.tree)

        # Options and buttons
        btn_frame = ttk.Frame(pane_frame)
        btn_frame.pack(fill=tk.X)

        tk.Checkbutton(btn_frame, text="Include .zip / .7z archives that contain convertible files",
                       variable=self.include_archives_var, onvalue=1, offvalue=0,
                       command=self.refresh).pack(anchor=tk.W)
        tk.Checkbutton(btn_frame, text="Delete source files after successful conversion "
                                       "(source folders are never deleted)",
                       variable=self.delete_source_var, onvalue=1, offvalue=0).pack(anchor=tk.W, pady=(0, 5))

        btns = ttk.Frame(btn_frame)
        btns.pack(fill=tk.X)
        ttk.Button(btns, text="Refresh", command=self.refresh).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(btns, text="Convert Selected",
                   command=lambda: self.convert(selected_only=True)).pack(side=tk.LEFT, padx=(0, 5))
        ttk.Button(btns, text="Convert All",
                   command=lambda: self.convert(selected_only=False)).pack(side=tk.LEFT, padx=(0, 5))

        ttk.Label(self.frame, textvariable=self.status_var).pack(fill=tk.X)
        self._update_tool_status()

    @property
    def mode(self):
        return self.modes[self.mode_var.get()]

    # --------------------------------------------------------------- tools

    def _update_tool_status(self):
        mode = self.mode
        self.locate_btn.pack_forget()
        self.download_btn.pack_forget()
        if not mode.tool:
            self.tool_status_var.set("✔ Built in - no external tool needed")
            return
        tool = TOOLS[mode.tool]
        path = find_tool(mode.tool, self.manager.config)
        if path:
            self.tool_status_var.set(f"✔ {tool.label}: {path}")
        elif mode.tool_optional:
            self.tool_status_var.set(f"⚠ {tool.label} not found (only needed for compressed files)")
        else:
            self.tool_status_var.set(f"✖ {tool.label} not found")
        self.locate_btn.pack(side=tk.LEFT, padx=(0, 5))
        if not path:
            self.download_btn.pack(side=tk.LEFT)

    def locate_tool(self):
        """Let the user point at a tool's executable and remember the location."""
        mode = self.mode
        if not mode.tool:
            return
        tool = TOOLS[mode.tool]
        path = filedialog.askopenfilename(title=f"Locate {tool.label}")
        if not path:
            return
        self.manager.config.setdefault("tool_paths", {})[mode.tool] = path
        save_config(self.manager.config)
        self.owner.update_tool_statuses()

    def open_tool_page(self):
        mode = self.mode
        if mode.tool:
            webbrowser.open(TOOLS[mode.tool].url)

    # ------------------------------------------------------------- listing

    def refresh(self):
        """Refresh the source list for the current mode"""
        self._update_tool_status()
        for item in self.tree.get_children():
            self.tree.delete(item)

        folders = self.folder_bar.get_scan_folders()
        if not folders:
            self.status_var.set("Select a ROM folder to begin")
            return

        mode = self.mode
        count = archive_count = 0
        unreadable = []
        for folder in folders:
            try:
                found, in_archives = self._list_folder(folder, mode)
                count += found
                archive_count += in_archives
            except Exception as e:
                logger.warning(f"Could not scan {folder}: {e}")
                unreadable.append(folder)

        label = "folders" if mode.kind == "folder" else "files"
        message = f"{mode.label}: {count} {label}"
        if archive_count:
            message += f" ({archive_count} inside archives)"
        if len(folders) > 1:
            message += f" across {len(folders)} saved folders"
        if unreadable:
            message += f" - could not read: {', '.join(unreadable)}"
        self.status_var.set(message)

    def _list_folder(self, folder, mode):
        """Add one folder's convertible items to the list. Returns (count, archive_count)."""
        names = sorted(os.listdir(folder), key=str.lower)
        files = [n for n in names if os.path.isfile(os.path.join(folder, n))]
        count = archive_count = 0

        if mode.kind == "folder":
            for name in names:
                path = os.path.join(folder, name)
                if (not os.path.isdir(path) or name.startswith(TEMP_PREFIX)
                        or not mode.folder_test(path)):
                    continue
                status = self._output_status(folder, mode, name, "Ready")
                self.tree.insert("", "end", values=(name, "Folder", status, folder))
                count += 1
            return count, 0

        use_archives = mode.archives and bool(self.include_archives_var.get())
        for name in files:
            path = os.path.join(folder, name)
            if mode.matches(name, files):
                status = "Ready"
                if mode.check:
                    _, status = mode.check(path)
                status = self._output_status(folder, mode, name, status)
            elif use_archives and is_archive(name):
                try:
                    inner = archive_inputs(mode, path)
                except Exception as e:
                    logger.debug(f"Could not read archive {name}: {e}")
                    continue
                if not inner:
                    continue
                first = os.path.basename(inner[0])
                extra = f" (+{len(inner) - 1} more)" if len(inner) > 1 else ""
                status = self._output_status(folder, mode, first, f"Archive: {first}{extra}")
                archive_count += 1
            else:
                continue
            size = format_size(os.path.getsize(path))
            self.tree.insert("", "end", values=(name, size, status, folder))
            count += 1
        return count, archive_count

    @staticmethod
    def _output_status(folder, mode, source_name, status):
        if os.path.exists(os.path.join(folder, mode.out_name(source_name))):
            return "Output exists"
        return status

    # ---------------------------------------------------------- conversion

    def convert(self, selected_only=True):
        """Convert the selected (or all) listed items"""
        # Each row carries its own folder, so items from several saved folders
        # can be converted in one run (outputs are written beside each source)
        items = self.tree.selection() if selected_only else self.tree.get_children()
        convert_list = []
        for item in items:
            name, _, _, folder = self.tree.item(item, "values")[:4]
            path = os.path.join(folder, name)
            if os.path.exists(path):
                convert_list.append((path, folder))
        if not convert_list:
            msg = "Please select files to convert" if selected_only else "No files to convert"
            show_info(self.root, "Convert", msg)
            return

        mode = self.mode
        tool_path = None
        if mode.tool:
            tool = TOOLS[mode.tool]
            tool_path = find_tool(mode.tool, self.manager.config)
            if not tool_path and not mode.tool_optional:
                hint = f"\n{tool.hint}\n" if tool.hint else ""
                show_info(self.root, "Error",
                          f"{tool.label} not found!\n{hint}\n"
                          f"Put it in the ROM Librarian folder (or a 'tools' folder next to it), "
                          f"add it to PATH, or use the 'Locate tool...' button.\n\n"
                          f"Download: {tool.url}")
                return

        delete_source = bool(self.delete_source_var.get())
        label = "selected" if selected_only else "ALL"
        warning = "WARNING: Source files will be DELETED after successful conversion!" if delete_source else None
        progress, _ = self.manager.confirm_and_start_operation(
            f"Convert {len(convert_list)} {label} item(s) ({mode.label})", 1,
            warning_msg=warning, title="Confirm Conversion"
        )
        if not progress:
            return

        # Reset progress for actual file count
        progress.total_items = len(convert_list)
        progress.progress_bar.config(maximum=len(convert_list))

        self.results = {'converted': 0, 'skipped': 0, 'failed': 0, 'errors': []}
        self.manager.run_worker_thread(
            self._perform_conversion,
            args=(mode, convert_list, progress, delete_source, tool_path, self.results),
            progress=progress,
            on_complete=self._show_results
        )

    def _perform_conversion(self, mode, convert_list, progress, delete_source, tool_path, results):
        """Perform the conversions (runs in worker thread)"""
        for idx, (path, folder) in enumerate(convert_list, 1):
            name = os.path.basename(path)
            try:
                size_mb = os.path.getsize(path) / (1024 * 1024) if os.path.isfile(path) else 0
                if size_mb > 500:
                    progress.update(idx, f"{name} (converting {size_mb:.0f} MB - this may take several minutes...)")
                else:
                    progress.update(idx, f"{name} (converting...)")

                if os.path.isfile(path) and is_archive(path):
                    outputs, skipped = convert_archive(mode, path, folder, tool_path, self.manager.config)
                    results['converted'] += len(outputs)
                    results['skipped'] += len(skipped)
                    results['errors'].extend(f"{name}: {msg}" for msg in skipped)
                    fully_converted = not skipped
                else:
                    convert_one(mode, path, folder, tool_path, self.manager.config)
                    results['converted'] += 1
                    fully_converted = True

                if delete_source and fully_converted:
                    results['errors'].extend(delete_sources(mode, path))

            except SkipConversion as e:
                results['errors'].append(f"{name}: {e}")
                results['skipped'] += 1
            except ConversionError as e:
                results['errors'].append(f"{name}: {e}")
                results['failed'] += 1
            except Exception as e:
                logger.exception(f"Unexpected error converting {name}")
                results['errors'].append(f"{name}: {str(e)}")
                results['failed'] += 1

    def _show_results(self):
        """Show conversion results and update UI (runs in main thread)"""
        results = self.results

        result_msg = f"Files converted: {results['converted']}\n"
        result_msg += f"Files skipped: {results['skipped']}\n"
        result_msg += f"Files failed: {results['failed']}"

        if results['errors']:
            result_msg += f"\n\nIssues ({len(results['errors'])}):\n" + "\n".join(results['errors'][:10])
            if len(results['errors']) > 10:
                result_msg += f"\n... and {len(results['errors']) - 10} more"

        show_info(self.root, "Conversion Complete", result_msg)

        self.refresh()


class ConversionTab(BaseTab):
    """Tab for converting disc images and game files between formats"""

    def __init__(self, parent_notebook, root, manager):
        super().__init__(parent_notebook, root, manager)
        self.panes = []
        self.setup()
        self.add_to_notebook("Conversion")

    def setup(self):
        """Setup the conversion tab: one sub-tab per system"""
        self.sub_notebook = ttk.Notebook(self.tab)
        self.sub_notebook.pack(fill=tk.BOTH, expand=True)

        for system in SYSTEMS:
            self.panes.append(ConversionPane(self, self.sub_notebook, system))

        # Refresh whenever a sub-tab (or the Conversion tab itself) is shown
        self.sub_notebook.bind("<<NotebookTabChanged>>", lambda e: self.refresh_conversion_lists())
        self.notebook.bind("<<NotebookTabChanged>>", lambda e: self.refresh_conversion_lists(), add="+")

    def current_pane(self):
        try:
            return self.panes[self.sub_notebook.index(self.sub_notebook.select())]
        except Exception:
            return self.panes[0]

    def is_visible(self):
        try:
            return self.notebook.select() == str(self.tab)
        except Exception:
            return False

    def refresh_conversion_lists(self):
        """Refresh the visible sub-tab (hidden ones refresh when shown)"""
        if self.is_visible():
            self.current_pane().refresh()

    def update_tool_statuses(self):
        for pane in self.panes:
            pane._update_tool_status()
