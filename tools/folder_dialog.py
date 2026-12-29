# SPDX-FileCopyrightText: 2026 Rajinder Singh
# SPDX-License-Identifier: GPL-2.0-or-later
# See LICENSE in the project root for the full license text.

"""Windows' own dialog for choosing a folder, through its COM interface.

The Python that the installed app brings has no Tk, so this uses nothing but ctypes.
"""
import ctypes
from ctypes import POINTER, byref, c_int, c_long, c_uint32, c_void_p, c_wchar_p
import uuid

CLASS = uuid.UUID("DC1C5A9C-E88A-4DDE-A5A1-60F82A20AEF7")   # FileOpenDialog
DIALOG = uuid.UUID("D57C7288-D4AD-4768-BE02-9D969532D960")  # IFileOpenDialog
# Places in the interfaces' method tables, from Windows' shobjidl_core.h.
RELEASE, SHOW, SET_OPTIONS, GET_OPTIONS, SET_TITLE, GET_RESULT, GET_DISPLAY_NAME = 2, 3, 9, 10, 17, 20, 5
PICK_FOLDERS, FILE_SYSTEM_ONLY = 0x20, 0x40
FILE_SYSTEM_PATH = 0x80058000
CANCELLED = 0x800704C7
TOPMOST, TOOL_WINDOW, POPUP = 0x8, 0x80, 0x80000000


def call(pointer, index, types=(), *values):
    """Call one method of a COM object and return its HRESULT as an unsigned number."""
    table = ctypes.cast(pointer, POINTER(POINTER(c_void_p)))[0]
    return ctypes.WINFUNCTYPE(c_long, c_void_p, *types)(table[index])(pointer, *values) & 0xFFFFFFFF


def check(result):
    if result & 0x80000000:
        raise OSError(f"Windows could not open the folder window ({result:#010x}).")


def choose(title):
    """The chosen folder, or None after Cancel."""
    ole, user = ctypes.WinDLL("ole32"), ctypes.WinDLL("user32")
    check(ole.CoInitializeEx(None, 2) & 0xFFFFFFFF)
    dialog, item, name = c_void_p(), c_void_p(), c_wchar_p()
    create = ole.CoCreateInstance
    create.argtypes = [c_void_p, c_void_p, c_uint32, c_void_p, POINTER(c_void_p)]
    check(create(CLASS.bytes_le, None, 1, DIALOG.bytes_le, byref(dialog)) & 0xFFFFFFFF)
    window = user.CreateWindowExW
    window.restype = c_void_p
    window.argtypes = [c_uint32, c_wchar_p, c_wchar_p, c_uint32, c_int, c_int, c_int, c_int, *[c_void_p] * 4]
    # An invisible owner that stays on top keeps the dialog above the app's window.
    owner = window(TOPMOST | TOOL_WINDOW, "STATIC", title, POPUP, 0, 0, 0, 0, None, None, None, None)
    options = c_uint32()
    check(call(dialog, GET_OPTIONS, (POINTER(c_uint32),), byref(options)))
    check(call(dialog, SET_OPTIONS, (c_uint32,), options.value | PICK_FOLDERS | FILE_SYSTEM_ONLY))
    check(call(dialog, SET_TITLE, (c_wchar_p,), title))
    result = call(dialog, SHOW, (c_void_p,), owner)
    if result == CANCELLED:
        return None
    check(result)
    check(call(dialog, GET_RESULT, (POINTER(c_void_p),), byref(item)))
    check(call(item, GET_DISPLAY_NAME, (c_uint32, POINTER(c_wchar_p)), FILE_SYSTEM_PATH, byref(name)))
    path = name.value
    ole.CoTaskMemFree(name)
    call(item, RELEASE)
    call(dialog, RELEASE)
    return path
