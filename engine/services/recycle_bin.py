"""The Windows Recycle Bin and cloud folders, for removing files already imported (T62).

Small wrappers around Windows calls, kept apart so the clean-up logic can be tested without
touching the real Recycle Bin:

- whether a drive has a Recycle Bin (fixed drives do; memory cards and USB sticks don't, and a
  person can turn it off per drive with "Don't move files to the Recycle Bin"),
- how much room it has left: Windows caps it per drive (``MaxCapacity`` in the registry, about 5%
  of the drive unless changed) and, when more goes in, quietly deletes its oldest items for good,
- moving one file into it,
- whether a file belongs to a cloud folder (OneDrive, Dropbox, iCloud: Windows' Cloud Files
  sync roots), where removing it would also remove it from the cloud.

Everything here only reads settings; nothing is written to the registry.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional, Tuple

logger = logging.getLogger("securephotos.recycle_bin")

DRIVE_FIXED = 3
# Used when Windows hasn't recorded a drive's limit yet (it does on first use): its default is
# about 5% of the drive (measured 2026-12-07: 25.8 GB on a 476 GB drive, 46.6 GB on 892 GB).
DEFAULT_SHARE = 0.05

# File attributes of cloud files (online-only, kept on this device, or not yet downloaded).
_CLOUD_ATTRIBUTES = (
    0x00001000  # FILE_ATTRIBUTE_OFFLINE
    | 0x00040000  # FILE_ATTRIBUTE_RECALL_ON_OPEN
    | 0x00080000  # FILE_ATTRIBUTE_PINNED
    | 0x00100000  # FILE_ATTRIBUTE_UNPINNED
    | 0x00400000  # FILE_ATTRIBUTE_RECALL_ON_DATA_ACCESS
)

_BITBUCKET = r"Software\Microsoft\Windows\CurrentVersion\Explorer\BitBucket\Volume"
_POLICIES = r"Software\Microsoft\Windows\CurrentVersion\Policies\Explorer"


def _windows() -> bool:
    return sys.platform == "win32"


def _policy(name: str) -> Optional[int]:
    """A Recycle Bin policy set by the person or their organisation (per user wins)."""
    import winreg

    for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        try:
            with winreg.OpenKey(hive, _POLICIES) as key:
                return int(winreg.QueryValueEx(key, name)[0])
        except OSError:
            continue
    return None


def _volume_settings(root: str) -> Tuple[Optional[int], bool]:
    """The drive's Recycle Bin limit in MB (None if Windows hasn't recorded one) and whether
    "Don't move files to the Recycle Bin" is on."""
    import ctypes
    import winreg

    buf = ctypes.create_unicode_buffer(64)
    if not ctypes.windll.kernel32.GetVolumeNameForVolumeMountPointW(ctypes.c_wchar_p(root), buf, 64):
        return None, False
    name = buf.value
    guid = name[name.find("{"): name.find("}") + 1]
    if not guid:
        return None, False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"{_BITBUCKET}\{guid}") as key:
            try:
                capacity = int(winreg.QueryValueEx(key, "MaxCapacity")[0])
            except OSError:
                capacity = None
            try:
                nuke = bool(winreg.QueryValueEx(key, "NukeOnDelete")[0])
            except OSError:
                nuke = False
            return capacity, nuke
    except OSError:
        return None, False


def has_recycle_bin(root: str) -> bool:
    """True when files deleted on this drive go to the Recycle Bin.

    Args:
        root: The drive's root, e.g. ``"C:\\\\"``.
    """
    if not _windows():
        return False
    import ctypes

    if ctypes.windll.kernel32.GetDriveTypeW(ctypes.c_wchar_p(root)) != DRIVE_FIXED:
        return False  # Memory cards, USB sticks and network drives delete straight away.
    try:
        if _policy("NoRecycleFiles") == 1:
            return False
        return not _volume_settings(root)[1]
    except Exception as err:  # Unsure: say there's no bin, so the person is told it's permanent.
        logger.warning("Couldn't read the Recycle Bin settings of %s: %s", root, err)
        return False


def room(root: str) -> Tuple[int, int]:
    """The drive's Recycle Bin limit and how much it holds now, in bytes.

    Args:
        root: The drive's root, e.g. ``"C:\\\\"``.

    Returns:
        ``(capacity, used)``. Moving more than ``capacity - used`` makes Windows delete the
        oldest items in it for good.
    """
    import ctypes
    from ctypes import wintypes

    class SHQUERYRBINFO(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("i64Size", ctypes.c_longlong), ("i64NumItems", ctypes.c_longlong)]

    info = SHQUERYRBINFO()
    info.cbSize = ctypes.sizeof(info)
    if ctypes.windll.shell32.SHQueryRecycleBinW(ctypes.c_wchar_p(root), ctypes.byref(info)) != 0:
        raise OSError(f"Couldn't read the Recycle Bin of {root}")
    total = shutil.disk_usage(root).total
    percent = _policy("RecycleBinSize")
    capacity_mb = _volume_settings(root)[0]
    if percent:
        capacity = total * percent // 100
    elif capacity_mb is not None:
        capacity = capacity_mb * 1024 * 1024
    else:
        capacity = int(total * DEFAULT_SHARE)
    return capacity, int(info.i64Size)


def move_to_recycle_bin(path: Path) -> None:
    """Moves one file to the Recycle Bin, without any Windows window.

    Call only after :func:`room` showed it fits: if it doesn't, Windows deletes it (or the bin's
    oldest items) for good instead.

    Raises:
        OSError: The file couldn't be moved; it is where it was.
    """
    if not _windows():
        raise OSError("The Recycle Bin is only on Windows")
    import ctypes
    from ctypes import wintypes

    class SHFILEOPSTRUCTW(ctypes.Structure):
        _fields_ = [
            ("hwnd", wintypes.HWND),
            ("wFunc", wintypes.UINT),
            ("pFrom", wintypes.LPCWSTR),
            ("pTo", wintypes.LPCWSTR),
            ("fFlags", ctypes.c_ushort),
            ("fAnyOperationsAborted", wintypes.BOOL),
            ("hNameMappings", ctypes.c_void_p),
            ("lpszProgressTitle", wintypes.LPCWSTR),
        ]

    fo_delete = 0x0003
    # FOF_ALLOWUNDO (to the Recycle Bin), FOF_NOCONFIRMATION, FOF_SILENT, FOF_NOERRORUI,
    # FOF_NOCONFIRMMKDIR: no window ever opens from the engine.
    flags = 0x0040 | 0x0010 | 0x0004 | 0x0400 | 0x0200
    op = SHFILEOPSTRUCTW()
    op.wFunc = fo_delete
    op.pFrom = str(path) + "\0"  # The list ends with two zeros; ctypes adds the second.
    op.fFlags = flags
    result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
    if result != 0 or op.fAnyOperationsAborted or path.exists():
        raise OSError(f"Couldn't move {path.name} to the Recycle Bin (code {result})")


def in_synced_folder(folder: Path) -> bool:
    """True when the folder is inside OneDrive, Dropbox, iCloud or another Cloud Files folder."""
    if not _windows():
        return False
    import ctypes
    from ctypes import wintypes

    try:
        fn = ctypes.WinDLL("cldapi").CfGetSyncRootInfoByPath
    except (OSError, AttributeError):
        return False
    fn.restype = ctypes.c_long
    out = ctypes.create_string_buffer(1024)
    returned = wintypes.DWORD()
    # S_OK means a sync root holds the folder; anything else (not under one, not supported) doesn't.
    return fn(ctypes.c_wchar_p(str(folder)), 0, out, len(out), ctypes.byref(returned)) == 0


def is_cloud_file(stat: os.stat_result) -> bool:
    """True when the file's attributes say a cloud service manages it."""
    return bool(getattr(stat, "st_file_attributes", 0) & _CLOUD_ATTRIBUTES)


def open_recycle_bin() -> None:
    """Opens the Recycle Bin in File Explorer, so the person can empty it."""
    if not _windows():
        raise OSError("The Recycle Bin is only on Windows")
    subprocess.Popen(["explorer.exe", "shell:RecycleBinFolder"])  # noqa: S603, S607
