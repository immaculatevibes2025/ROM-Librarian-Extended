"""
Folder picker that allows selecting several folders at once.

On Windows this drives the standard "Select Folder" dialog (IFileOpenDialog)
with multi-select switched on, so Ctrl/Shift-click work as they do in
Explorer. Elsewhere - or if the native dialog cannot be created - it falls
back to tkinter's single-folder picker.
"""

import os
import sys
import ctypes
from tkinter import filedialog

FOS_PICKFOLDERS = 0x20
FOS_FORCEFILESYSTEM = 0x40
FOS_ALLOWMULTISELECT = 0x200
SIGDN_FILESYSPATH = 0x80058000
CLSCTX_INPROC_SERVER = 0x1
HRESULT_CANCELLED = 0x800704C7


def pick_folders(parent=None, title="Select ROM Folder(s)", initial_dir=None):
    """Ask the user for one or more folders. Returns a list of paths (empty if cancelled)."""
    if sys.platform == "win32":
        try:
            return _pick_folders_windows(parent, title, initial_dir)
        except Exception:
            pass  # fall through to the basic picker
    folder = filedialog.askdirectory(title=title, initialdir=initial_dir or None)
    return [folder] if folder else []


class _GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_uint32), ("Data2", ctypes.c_uint16),
                ("Data3", ctypes.c_uint16), ("Data4", ctypes.c_ubyte * 8)]

    def __init__(self, text):
        super().__init__()
        ctypes.oledll.ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(self))


def _method(pointer, index, restype, *argtypes):
    """Bind method `index` of a COM interface pointer's vtable."""
    vtable = ctypes.cast(pointer, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    prototype = ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)
    function = prototype(vtable[index])
    return lambda *args: function(pointer, *args)


def _release(pointer):
    if pointer:
        _method(pointer, 2, ctypes.c_ulong)()


def _check(hresult):
    if hresult & 0x80000000:
        raise OSError(f"COM call failed: 0x{hresult & 0xFFFFFFFF:08X}")


def _pick_folders_windows(parent, title, initial_dir):
    HR = ctypes.c_long
    ole32 = ctypes.windll.ole32
    shell32 = ctypes.windll.shell32
    ole32.CoInitialize(None)
    ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]

    clsid = _GUID("{DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7}")       # FileOpenDialog
    iid_dialog = _GUID("{D57C7288-D4AD-4768-BE02-9D969532D960}")  # IFileOpenDialog
    iid_item = _GUID("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")    # IShellItem

    dialog = ctypes.c_void_p()
    ole32.CoCreateInstance.restype = HR
    _check(ole32.CoCreateInstance(ctypes.byref(clsid), None, CLSCTX_INPROC_SERVER,
                                  ctypes.byref(iid_dialog), ctypes.byref(dialog)))
    results = ctypes.c_void_p()
    try:
        options = ctypes.c_uint32()
        _check(_method(dialog, 10, HR, ctypes.POINTER(ctypes.c_uint32))(ctypes.byref(options)))
        _check(_method(dialog, 9, HR, ctypes.c_uint32)(
            options.value | FOS_PICKFOLDERS | FOS_FORCEFILESYSTEM | FOS_ALLOWMULTISELECT))
        _method(dialog, 17, HR, ctypes.c_wchar_p)(title)

        if initial_dir and os.path.isdir(initial_dir):
            start = ctypes.c_void_p()
            shell32.SHCreateItemFromParsingName.restype = HR
            if shell32.SHCreateItemFromParsingName(ctypes.c_wchar_p(os.path.normpath(initial_dir)),
                                                   None, ctypes.byref(iid_item),
                                                   ctypes.byref(start)) >= 0 and start:
                _method(dialog, 12, HR, ctypes.c_void_p)(start)  # SetFolder
                _release(start)

        owner = 0
        if parent is not None:
            try:
                owner = ctypes.windll.user32.GetParent(parent.winfo_id()) or parent.winfo_id()
            except Exception:
                owner = 0
        hresult = _method(dialog, 3, HR, ctypes.c_void_p)(owner)  # Show
        if hresult & 0xFFFFFFFF == HRESULT_CANCELLED:
            return []
        _check(hresult)

        _check(_method(dialog, 27, HR, ctypes.POINTER(ctypes.c_void_p))(ctypes.byref(results)))
        count = ctypes.c_uint32()
        _check(_method(results, 7, HR, ctypes.POINTER(ctypes.c_uint32))(ctypes.byref(count)))
        folders = []
        for index in range(count.value):
            item = ctypes.c_void_p()
            _check(_method(results, 8, HR, ctypes.c_uint32,
                           ctypes.POINTER(ctypes.c_void_p))(index, ctypes.byref(item)))
            try:
                name = ctypes.c_void_p()
                _check(_method(item, 5, HR, ctypes.c_uint32,
                               ctypes.POINTER(ctypes.c_void_p))(SIGDN_FILESYSPATH, ctypes.byref(name)))
                path = ctypes.wstring_at(name.value)
                ole32.CoTaskMemFree(name)
                if os.path.isdir(path):
                    folders.append(path.replace("\\", "/"))
            finally:
                _release(item)
        return folders
    finally:
        _release(results)
        _release(dialog)
