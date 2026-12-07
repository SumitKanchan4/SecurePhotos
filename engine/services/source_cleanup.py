"""Files already imported that are still in their old folders (T62, owner 2026-12-07).

An import copies each file into the library and remembers where it came from: the full path
(``photos.original_path``) and the ID of the disk it was on (``photos.volume_uuid``). The
Dashboard's "Already imported" card offers to remove those files, to free the space they take.

- Only disks connected now count, found by their ID. Files imported on another computer never
  show (that computer's C: has another ID), while a memory card imported elsewhere does, at
  whatever letter it has now. An ID two connected disks share (Google Drive gives every account's
  drive the same one) is left out, since the files couldn't be told apart.
- Files in OneDrive, Dropbox, iCloud or Google Drive are left alone: removing them here would
  remove them from the cloud and the person's other devices too.
- The card's number only looks whether each file is still there. Removing first checks that each
  file is exactly as it was imported (the SHA-256 the library recorded) and that the library still
  has its copy; anything else is never touched. Files found gone or changed are remembered in
  ``photos.source_state``, so the card stops counting them.
- Files go to the Windows Recycle Bin, or are deleted permanently when the person asks. A drive
  with no Recycle Bin (memory cards, USB sticks) deletes permanently, which the question says
  first. When a Recycle Bin hasn't room, Windows would quietly delete its oldest items for good,
  so nothing is moved: the person is asked whether to delete permanently instead.
"""

from __future__ import annotations

import asyncio
import logging
import ntpath
import os
import stat as stat_mod
import time
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Set, Tuple

from engine import volume_tracker
from engine.config import settings
from engine.database import db_connection
from engine.services import recycle_bin, work_queues
from engine.services.media_paths import resolve_stored_path
from engine.services.thumbnail_service import calculate_file_hash

logger = logging.getLogger("securephotos.source_cleanup")

GONE, CHANGED, RECYCLED, DELETED = "gone", "changed", "recycled", "deleted"
# Google Drive for desktop shows each account as a drive with this same ID.
GOOGLE_DRIVE_SERIAL = "1983-1116"
# Windows counts the Recycle Bin in whole clusters: keep a little room spare.
ROOM_MARGIN = 0.98
FOLDERS_SHOWN = 3
_COMMIT_EVERY = 50
# The card's count looks at every file; kept a while, so opening the Dashboard again doesn't look
# at tens of thousands of files each time. Any change to the rows it counts (an import, files
# found gone, removed) counts again at once.
SUMMARY_SECONDS = 300
_summary_cache: Dict[str, Any] = {"key": None, "at": 0.0, "value": None}

# The check and the removal, for the Dashboard card. ``phase``: idle, checking, checked (the
# result waits for the person's answer), removing, done.
state: Dict[str, Any] = {"phase": "idle", "done": 0, "total": 0, "result": None, "finished": None, "error": None}
_stop = {"requested": False}
_lock = asyncio.Lock()


@dataclass
class _Source:
    """One file on a connected disk and the library rows imported from it."""

    path: Path  # Where it is now (its drive's letter today).
    root: str  # That drive, e.g. "C:\\".
    stored: Set[str] = field(default_factory=set)  # ``original_path`` as saved (to mark the rows).
    hashes: Set[str] = field(default_factory=set)  # What the file was when imported.
    library: List[str] = field(default_factory=list)  # The library's copies (``filepath``).


@dataclass
class _Found:
    """A file checked to be exactly as imported, waiting for the person's answer."""

    path: Path
    root: str
    size: int
    mtime_ns: int
    stored: Tuple[str, ...]


_plan: List[_Found] = []


class NotChecked(Exception):
    """Nothing was checked, or the answer came after the check was dropped."""


class NoRoom(Exception):
    """A Recycle Bin hasn't room for the files on its drive."""

    def __init__(self, result: Dict[str, Any]):
        super().__init__("no_room")
        self.result = result


def connected_drives() -> Dict[str, str]:
    """Disk ID to drive root for each disk connected now that can be told apart."""
    seen: Dict[str, List[str]] = {}
    for vol in volume_tracker.list_connected_volumes():
        serial = vol.volume_serial.upper()
        if serial == GOOGLE_DRIVE_SERIAL or "google drive" in vol.volume_name.lower():
            continue
        seen.setdefault(serial, []).append(vol.drive_letter)
    return {serial: roots[0] for serial, roots in seen.items() if len(roots) == 1}


def where_now(stored: str, root: str) -> Optional[Path]:
    """Where a file saved as ``stored`` is now, on the drive that has its disk's ID at ``root``.

    Returns None for paths without a drive letter (network folders), which aren't offered.
    """
    drive, rest = ntpath.splitdrive(stored)
    if len(drive) != 2 or drive[1] != ":" or not rest:
        return None
    return Path(root[:2] + rest)


def _inside_library(path: Path) -> bool:
    library = os.path.normcase(os.path.abspath(settings.data_dir))
    return os.path.normcase(os.path.abspath(path)).startswith(library + os.sep)


def _counted(drives: Dict[str, str]) -> Tuple[str, Tuple[str, ...]]:
    """The rows the card counts: imported from a disk connected now, not yet found gone, changed
    or removed, and the photo still in the library (not in Trash, not in the vault: vault photos
    never show outside the vault, not even their folder)."""
    marks = ",".join("?" * len(drives))
    return (
        f"""FROM photos
            WHERE is_managed = 1 AND original_path IS NOT NULL AND original_path <> ''
              AND trashed_at IS NULL AND source_state IS NULL
              AND COALESCE(is_encrypted, 0) = 0
              AND upper(volume_uuid) IN ({marks})""",
        tuple(drives),
    )


async def _load_sources(drives: Optional[Dict[str, str]] = None) -> List[_Source]:
    """The files the card counts, one per path, with the library rows imported from each."""
    drives = connected_drives() if drives is None else drives
    if not drives:
        return []
    where, params = _counted(drives)
    async with db_connection() as conn:
        async with conn.execute(f"SELECT original_path, upper(volume_uuid), original_file_hash, filepath {where};", params) as cur:
            rows = await cur.fetchall()
    sources: Dict[str, _Source] = {}
    for stored, serial, digest, filepath in rows:
        root = drives[serial]
        path = where_now(stored, root)
        if path is None or _inside_library(path):
            continue  # Never anything inside the library itself.
        src = sources.setdefault(ntpath.normcase(str(path)), _Source(path=path, root=root))
        src.stored.add(stored)
        if digest:
            src.hashes.add(digest)
        if filepath:
            src.library.append(filepath)
    return list(sources.values())


def _look(sources: List[_Source]) -> Tuple[List[Tuple[_Source, os.stat_result]], List[_Source], int]:
    """Which files are still there (blocking; reads no file). Returns those with their details,
    those gone, and how many are in cloud folders."""
    present: List[Tuple[_Source, os.stat_result]] = []
    gone: List[_Source] = []
    cloud = 0
    synced: Dict[str, bool] = {}
    for src in sources:
        try:
            st = os.stat(src.path)
        except FileNotFoundError:
            if os.path.exists(src.root):  # The drive answers, so the file really is gone.
                gone.append(src)
            continue
        except OSError:
            continue  # Can't tell now (a drive waking up or going): asked again next time.
        if not stat_mod.S_ISREG(st.st_mode):
            continue
        folder = str(src.path.parent)
        if folder not in synced:
            synced[folder] = recycle_bin.in_synced_folder(src.path.parent)
        if recycle_bin.is_cloud_file(st) or synced[folder]:
            cloud += 1
            continue
        present.append((src, st))
    return present, gone, cloud


async def _mark(conn, stored, how: str) -> None:
    stored = list(stored)
    await conn.execute(
        f"UPDATE photos SET source_state = ? WHERE original_path IN ({','.join('?' * len(stored))});",
        (how, *stored),
    )


async def _remember(sources: List[_Source], how: str) -> None:
    if not sources:
        return
    async with db_connection() as conn:
        for src in sources:
            await _mark(conn, src.stored, how)
        await conn.commit()


def progress() -> Dict[str, Any]:
    """The check or removal as it goes (cheap: no disk)."""
    return dict(state)


async def _rows_key(drives: Dict[str, str]) -> Tuple[Any, ...]:
    """Changes whenever the rows the card counts change (cheap: no file is looked at)."""
    if not drives:
        return ()
    where, params = _counted(drives)
    async with db_connection() as conn:
        async with conn.execute(f"SELECT COUNT(*), MAX(id) {where};", params) as cur:
            row = await cur.fetchone()
    return tuple(sorted(drives.items())) + tuple(row)


def forget_summary() -> None:
    """The next card count looks at the files again."""
    _summary_cache.update(key=None, at=0.0, value=None)


async def summary() -> Dict[str, Any]:
    """The card: how many imported files are still in their old folders, and their size."""
    drives = connected_drives()
    key = await _rows_key(drives)
    fresh = _summary_cache["key"] == key and time.monotonic() - _summary_cache["at"] < SUMMARY_SECONDS
    if fresh:
        count, size, cloud = _summary_cache["value"]
    else:
        sources = await _load_sources(drives)
        present, gone, cloud = await asyncio.to_thread(_look, sources)
        await _remember(gone, GONE)
        count, size = len(present), sum(st.st_size for _, st in present)
        _summary_cache.update(key=await _rows_key(drives) if gone else key, at=time.monotonic(), value=(count, size, cloud))
    return {"count": count, "bytes": size, "cloud": cloud, **progress()}


def _verify(src: _Source, st: os.stat_result) -> str:
    """"ok" when the file is exactly as imported and the library has its copy (blocking)."""
    if not any(resolve_stored_path(fp) for fp in src.library):
        return "no_copy"
    try:
        digest = calculate_file_hash(src.path)
        after = os.stat(src.path)
    except FileNotFoundError:
        return GONE
    except OSError:
        return "unreadable"
    if (after.st_size, after.st_mtime_ns) != (st.st_size, st.st_mtime_ns):
        return "busy"  # Changing while it was read: left alone, looked at again next time.
    return "ok" if digest in src.hashes else CHANGED


def _drives(found: List[_Found]) -> List[Dict[str, Any]]:
    """Per drive: how much would be removed, whether it has a Recycle Bin, and if it fits."""
    per: Dict[str, Dict[str, Any]] = {}
    for item in found:
        d = per.setdefault(item.root, {"drive": item.root[:2], "root": item.root, "count": 0, "bytes": 0, "biggest": 0})
        d["count"] += 1
        d["bytes"] += item.size
        d["biggest"] = max(d["biggest"], item.size)
    out = []
    for root, d in sorted(per.items()):
        d["bin"] = recycle_bin.has_recycle_bin(root)
        d["room_bytes"] = None
        d["fits"] = False
        if d["bin"]:
            try:
                capacity, used = recycle_bin.room(root)
            except OSError as err:  # Unsure how much fits: treated as no Recycle Bin (it says so).
                logger.warning("Couldn't read the Recycle Bin of %s: %s", root, err)
                d["bin"] = False
            else:
                d["room_bytes"] = max(0, int(capacity * ROOM_MARGIN) - used)
                d["fits"] = d["bytes"] <= d["room_bytes"] and d["biggest"] <= capacity * ROOM_MARGIN
        del d["biggest"]
        out.append(d)
    return out


def _folders(found: List[_Found]) -> Tuple[List[Dict[str, Any]], int]:
    counts = Counter(str(item.path.parent) for item in found)
    top = [{"folder": folder, "count": n} for folder, n in counts.most_common(FOLDERS_SHOWN)]
    return top, max(0, len(counts) - FOLDERS_SHOWN)


async def run_check() -> None:
    """Checks every file the card counts, then waits for the person's answer (phase checked)."""
    if _lock.locked():
        return
    async with _lock:
        _plan.clear()
        _stop["requested"] = False
        forget_summary()
        state.update(phase="checking", done=0, total=0, result=None, finished=None, error=None)
        try:
            sources = await _load_sources()
            present, gone, cloud = await asyncio.to_thread(_look, sources)
            state["total"] = len(present)
            found: List[_Found] = []
            changed: List[_Source] = []
            skipped = 0
            for src, st in present:
                if _stop["requested"]:
                    break
                outcome = await asyncio.to_thread(_verify, src, st)
                if outcome == "ok":
                    found.append(_Found(src.path, src.root, st.st_size, st.st_mtime_ns, tuple(src.stored)))
                elif outcome == CHANGED:
                    changed.append(src)
                elif outcome == GONE:
                    gone.append(src)
                else:
                    skipped += 1
                state["done"] += 1
            await _remember(gone, GONE)
            await _remember(changed, CHANGED)
            if _stop["requested"]:
                state.update(phase="idle", done=0, total=0)
                return
            folders, more = _folders(found)
            _plan[:] = found
            state.update(
                phase="checked",
                result={
                    "count": len(found), "bytes": sum(f.size for f in found),
                    "changed": len(changed), "gone": len(gone), "cloud": cloud, "skipped": skipped,
                    "folders": folders, "more_folders": more, "drives": await asyncio.to_thread(_drives, found),
                },
            )
        except Exception as err:
            logger.error("Checking the imported files failed: %s", err, exc_info=True)
            state.update(phase="idle", error="check_failed")


def stop_check() -> None:
    """Stops a check, or drops a checked result the person said no to."""
    if state["phase"] == "checking":
        _stop["requested"] = True
    elif state["phase"] in ("checked", "done"):
        _plan.clear()
        state.update(phase="idle", done=0, total=0, result=None, finished=None, error=None)


async def start_remove(permanent: bool) -> asyncio.Task:
    """Starts removing the checked files.

    Args:
        permanent: Delete for good instead of moving to the Recycle Bin.

    Raises:
        NotChecked: There is no checked result to act on.
        NoRoom: A Recycle Bin hasn't room (looked at again now); nothing was touched.
    """
    if state["phase"] != "checked" or not _plan or _lock.locked():
        raise NotChecked()
    plan = list(_plan)
    # The Recycle Bin may have filled or been emptied since the check: looked at again now.
    drives = await asyncio.to_thread(_drives, plan)
    if state["phase"] != "checked" or _plan != plan:
        raise NotChecked()  # Dropped or started again while looking.
    state["result"] = {**state["result"], "drives": drives}
    if not permanent and any(d["bin"] and not d["fits"] for d in drives):
        raise NoRoom(state["result"])
    to_bin = set() if permanent else {d["root"] for d in drives if d["bin"]}
    state.update(phase="removing", done=0, total=len(plan), finished=None, error=None)
    return asyncio.get_running_loop().create_task(_remove(plan, to_bin))


def _remove_one(item: _Found, to_bin: bool) -> str:
    """Removes one checked file, if it is still the one that was checked (blocking)."""
    try:
        st = os.stat(item.path)
    except FileNotFoundError:
        return GONE
    if (st.st_size, st.st_mtime_ns) != (item.size, item.mtime_ns):
        return CHANGED
    if to_bin:
        recycle_bin.move_to_recycle_bin(item.path)
        return RECYCLED
    if not st.st_mode & stat_mod.S_IWRITE:
        os.chmod(item.path, stat_mod.S_IWRITE | stat_mod.S_IREAD)
    os.unlink(item.path)
    return DELETED


async def _remove(plan: List[_Found], to_bin: Set[str]) -> None:
    done = {RECYCLED: [0, 0], DELETED: [0, 0]}
    failed = 0
    async with _lock:
        try:
            # Not while an import reads the same folders.
            async with work_queues.imports():
                async with db_connection() as conn:
                    for i, item in enumerate(plan, start=1):
                        try:
                            how = await asyncio.to_thread(_remove_one, item, item.root in to_bin)
                        except OSError as err:
                            failed += 1
                            logger.warning("Couldn't remove %s: %s", item.path.name, err)
                        else:
                            if how in done:
                                done[how][0] += 1
                                done[how][1] += item.size
                            await _mark(conn, item.stored, how)
                        state["done"] = i
                        if i % _COMMIT_EVERY == 0:
                            await conn.commit()
                    await conn.commit()
        except Exception as err:  # The library drive went, say: what was done so far is reported.
            logger.error("Removing the imported files stopped: %s", err, exc_info=True)
            state["error"] = "remove_failed"
        finally:
            _plan.clear()
            forget_summary()
            state.update(
                phase="done",
                finished={
                    "recycled": done[RECYCLED][0], "recycled_bytes": done[RECYCLED][1],
                    "deleted": done[DELETED][0], "deleted_bytes": done[DELETED][1], "failed": failed,
                },
            )
    logger.info("Already imported: %s", state["finished"])
