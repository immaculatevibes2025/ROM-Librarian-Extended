"""
Per-tab ROM folder selector for ROM Librarian.

Each tab (and each Conversion sub-tab) owns one FolderBar: a folder dropdown
with Browse / Remove buttons and a "Scan all saved folders" checkbox. Every
folder picked with Browse (several can be picked at once) is saved to the
dropdown automatically. Every bar keeps its own current folder and saved-folder list in the
config file under config["tab_folders"][key], so a folder chosen in one tab
never affects another.
"""

import os
import tkinter as tk
from tkinter import ttk

from core import save_config
from ui.folder_dialog import pick_folders
from ui.helpers import ToolTip, show_info, show_error, ask_yesno


class FolderBar:
    def __init__(self, parent, manager, key, on_change=None):
        self.manager = manager
        self.root = manager.root
        self.key = key
        self.on_change = on_change
        self.current_folder = None

        state = self._state()
        self.frame = ttk.Frame(parent)
        self.frame.pack(fill=tk.X, pady=(0, 8))

        ttk.Label(self.frame, text="ROM Folder:").pack(side=tk.LEFT, padx=(0, 5))
        self.folder_var = tk.StringVar()

        # Right-hand controls are packed first so the dropdown takes the remaining width
        self.scan_all_var = tk.BooleanVar(value=bool(state.get("scan_all", False)))
        scan_all_check = ttk.Checkbutton(self.frame, text="Scan all saved folders",
                                         variable=self.scan_all_var, command=self._toggle_scan_all)
        scan_all_check.pack(side=tk.RIGHT, padx=(10, 0))
        ToolTip(scan_all_check, "List and work on files from every folder saved in this tab.\n"
                                "Results are always written next to their source file.", delay=800)
        remove_btn = ttk.Button(self.frame, text="Remove", command=self.remove_current_folder)
        remove_btn.pack(side=tk.RIGHT)
        ToolTip(remove_btn, "Remove the current folder from this tab's folder list "
                            "(nothing is deleted from disk)", delay=800)
        remove_btn.pack_configure(padx=(0, 0))
        browse_btn = ttk.Button(self.frame, text="Browse...", command=self.browse_folder)
        browse_btn.pack(side=tk.RIGHT, padx=(0, 5))
        ToolTip(browse_btn, "Pick one or more folders (Ctrl+click or Shift+click to pick several).\n"
                            "Every folder you pick is saved to this tab's dropdown.", delay=800)

        self.folder_combo = ttk.Combobox(self.frame, textvariable=self.folder_var, state="readonly",
                                         values=self.get_saved_folders())
        self.folder_combo.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 5))
        self.folder_combo.bind("<<ComboboxSelected>>", self._on_selected)

        # Reopen the folder this tab used last time
        last = state.get("current")
        if last and os.path.isdir(last):
            self.current_folder = last
            self.folder_var.set(last)

    # ------------------------------------------------------------ config

    def _state(self):
        config = self.manager.config
        tabs = config.get("tab_folders")
        if tabs is None:
            # First run with per-tab folders: the old shared list goes to the Rename tab
            tabs = config["tab_folders"] = {}
            if config.get("saved_folders"):
                tabs["rename"] = {"saved": list(config["saved_folders"]),
                                  "scan_all": bool(config.get("scan_all_saved_folders", False))}
        return tabs.setdefault(self.key, {})

    def _save(self):
        save_config(self.manager.config)

    def _changed(self):
        if self.on_change:
            self.on_change()

    # ----------------------------------------------------------- folders

    def get_saved_folders(self):
        return list(self._state().get("saved", []))

    def _set_saved_folders(self, folders):
        self._state()["saved"] = folders
        self._save()
        self.folder_combo.config(values=folders)
        if self.scan_all_var.get():
            self._changed()

    def get_scan_folders(self):
        """The current folder, plus every saved folder when 'Scan all saved folders' is on."""
        folders = [self.current_folder] if self.current_folder else []
        if self.scan_all_var.get():
            for folder in self.get_saved_folders():
                if folder not in folders and os.path.isdir(folder):
                    folders.append(folder)
        return folders

    def scan_root_for(self, path):
        """The scanned folder that contains `path` (deepest match), or its own folder."""
        norm = os.path.normcase(os.path.abspath(path))
        best = None
        for folder in self.get_scan_folders():
            root = os.path.normcase(os.path.abspath(folder))
            if norm.startswith(root.rstrip("\\/") + os.sep) and (best is None or len(folder) > len(best)):
                best = folder
        return best or os.path.dirname(path)

    def browse_folder(self):
        folders = pick_folders(self.root, "Select ROM Folder(s)", self.current_folder)
        if folders:
            self.add_folders(folders)

    def add_folders(self, folders):
        """Save the picked folders and open the first one. Picking several at
        once also turns on 'Scan all saved folders' so they are all listed."""
        folders = [f for f in folders if os.path.isdir(f)]
        if not folders:
            return
        saved = self.get_saved_folders()
        for folder in folders:
            if folder not in saved:
                saved.append(folder)
        state = self._state()
        state["saved"] = saved
        state["current"] = folders[0]
        if len(folders) > 1:
            state["scan_all"] = True
            self.scan_all_var.set(True)
        self.folder_combo.config(values=saved)
        self.current_folder = folders[0]
        self.folder_var.set(folders[0])
        self._save()
        if len(folders) > 1:
            self.manager.status_var.set(f"Added {len(folders)} folders - scanning all saved folders")
        self._changed()

    def set_folder(self, folder):
        """Switch this tab to a folder"""
        if not os.path.isdir(folder):
            self.folder_var.set(self.current_folder or "")
            saved = self.get_saved_folders()
            if folder in saved:
                if ask_yesno(self.root, "Folder Not Found",
                             f"This saved folder no longer exists:\n\n{folder}\n\n"
                             f"Remove it from the saved folders list?"):
                    self._set_saved_folders([f for f in saved if f != folder])
            else:
                show_error(self.root, "Folder Not Found", f"Folder does not exist:\n\n{folder}")
            return
        self.add_folders([folder])

    def _on_selected(self, event=None):
        self.folder_combo.selection_clear()
        folder = self.folder_var.get()
        if folder and folder != self.current_folder:
            self.set_folder(folder)

    def remove_current_folder(self):
        """Take the current folder off this tab's list and move to the next saved one"""
        if not self.current_folder:
            show_info(self.root, "Remove Folder", "No folder is selected.")
            return
        removed = self.current_folder
        folders = [f for f in self.get_saved_folders() if f != removed]
        state = self._state()
        state["saved"] = folders
        self.folder_combo.config(values=folders)
        self.current_folder = next((f for f in folders if os.path.isdir(f)), None)
        self.folder_var.set(self.current_folder or "")
        state["current"] = self.current_folder
        self._save()
        self.manager.status_var.set(f"Removed folder from this tab: {removed}")
        self._changed()

    def _toggle_scan_all(self):
        self._state()["scan_all"] = bool(self.scan_all_var.get())
        self._save()
        self._changed()
