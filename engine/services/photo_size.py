"""Changing a photo's size after import (T40, owner 2026-11-29).

- **One photo:** its details panel offers Own size / 2K / 4K / 8K. The choice is remembered on
  the photo (``size_choice``), so Optimize leaves it alone.
- **Optimize photos** (Dashboard): photos an older version enlarged beyond their own size (Auto
  used to make small photos 4K and the rest 8K) go back to the size they were imported at.
  Enlarged pixels carry no real detail, so nothing real is lost. Their JPEGs were deleted after
  enlarging, but back at their own size the JPEG blocks line up again and are cleaned with
  standard tables (T45, ``natural_photo.clean_blocks_blind``).

- **Enlarged with AI** (T47, owner 2026-11-29): when 2K / 4K / 8K enlarges a small photo, the AI
  enlarger is always used. That takes a while on the processor, so the photo waits in a queue
  (``size_queued`` on its row, which survives closing the app) and one worker makes them one at a
  time; Activity shows it. Every other change is made at once.

Each change writes a new AVIF under a new name, points the photo's row at it, and only then
deletes the old file and its viewer preview (as the 8K pass does). The thumbnail stays: it is the
same picture. Vault photos and videos are not changed here.
"""

from __future__ import annotations

import asyncio
import logging
import math
import os
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from engine.database import db_connection
from engine.services import photo_turn

logger = logging.getLogger("securephotos.photo_size")

CHOICES = ("auto", "2k", "4k", "8k")
# A photo counts as bigger than its own size only beyond rounding.
SLACK_PX = 2

# Optimize photos: shown on the Dashboard while it runs.
state: Dict[str, Any] = {"running": False, "done": 0, "total": 0, "freed_bytes": 0, "photo_id": None}
_lock = asyncio.Lock()

# T47: the AI enlarging queue, for Activity. ``waiting`` counts the photo being made too; ``made``
# counts the photos made since the engine started, and ``finished`` lists the last ones, each with
# its count ``n`` (the app reloads those photos and says they are ready).
queue_state: Dict[str, Any] = {"running": False, "photo_id": None, "done": 0, "waiting": 0, "failed": 0, "made": 0, "finished": []}
_queue_task: Optional[asyncio.Task] = None
# One change at a time per photo: a size chosen while the queue is making that photo waits for it.
_photo_locks: Dict[int, asyncio.Lock] = {}

_CANDIDATES = f"""
    FROM photos
    WHERE trashed_at IS NULL AND COALESCE(is_encrypted, 0) = 0 AND is_optimized = 1
      AND (mime_type IS NULL OR mime_type NOT LIKE 'video/%')
      AND size_choice IS NULL AND size_queued IS NULL AND original_width > 0 AND original_height > 0
      AND MAX(COALESCE(width, 0), COALESCE(height, 0)) > MAX(original_width, original_height) + {SLACK_PX}
"""


class SizeError(Exception):
    """The photo can't be resized (missing, a video, in the vault, or its file is gone)."""


def estimated_size(file_size: int, width: int, height: int, own_width: int, own_height: int) -> int:
    """About how big the photo will be at its own size. AVIF needs more bytes per pixel at small
    sizes, so the file shrinks with the square root of the pixel count (on the owner's photos:
    378 KB at 4K, 57 KB at 720 x 540; 1.8 MB at 8K, 0.8 MB at 13 MP)."""
    if width <= 0 or height <= 0:
        return file_size
    ratio = (own_width * own_height) / (width * height)
    return int(file_size * math.sqrt(min(1.0, ratio)))


async def optimize_summary() -> Dict[str, Any]:
    """What Optimize photos would do: how many photos, their size now, and about what it frees."""
    async with db_connection() as conn:
        async with conn.execute(f"SELECT file_size, width, height, original_width, original_height {_CANDIDATES};") as cur:
            rows = await cur.fetchall()
    now = sum(int(r[0] or 0) for r in rows)
    after = sum(estimated_size(int(r[0] or 0), int(r[1] or 0), int(r[2] or 0), int(r[3]), int(r[4])) for r in rows)
    return {"count": len(rows), "bytes": now, "frees_bytes": max(0, now - after), **state}


async def choose_size(photo_id: int, choice: str) -> Dict[str, Any]:
    """One photo's size from its details panel (T47). When 2K / 4K / 8K enlarges a small photo, it
    is enlarged with AI and waits in the queue: returns ``queued`` and how many photos wait.
    Anything else is made at once (as :func:`resize_photo`), and drops a size still waiting.

    Raises:
        ValueError: Unknown choice.
        SizeError: The photo can't be resized.
    """
    from engine.services import enhancement_service

    if choice not in CHOICES:
        raise ValueError(f"Unknown size {choice!r}")
    row, _ = await _photo_row(photo_id)
    own = max(int(row[4] or 0), int(row[5] or 0)) or max(int(row[2] or 0), int(row[3] or 0))
    target = enhancement_service.PHOTO_SIZES.get(choice, 0)
    if target and enhancement_service.enlarges_with_ai(own, target):
        async with db_connection() as conn:
            await conn.execute("UPDATE photos SET size_queued = ? WHERE id = ?;", (choice, photo_id))
            await conn.commit()
        start_queue()
        waiting = await _waiting()
        return {"queued": True, "waiting": waiting, "width": row[2], "height": row[3], "file_size": row[1], "changed": False}
    async with db_connection() as conn:
        await conn.execute("UPDATE photos SET size_queued = NULL WHERE id = ?;", (photo_id,))
        await conn.commit()
    return await resize_photo(photo_id, choice)


async def _photo_row(photo_id: int) -> Tuple[Any, Path]:
    """The photo's row and file, or SizeError when it can't be resized."""
    from engine.services.media_paths import resolve_stored_path

    async with db_connection() as conn:
        async with conn.execute(
            """SELECT filepath, file_size, width, height, original_width, original_height, mime_type,
                      COALESCE(is_encrypted, 0), trashed_at, preview_path, size_choice, size_queued
               FROM photos WHERE id = ?;""",
            (photo_id,),
        ) as cur:
            row = await cur.fetchone()
    if row is None or row[8] is not None:
        raise SizeError("not_found")
    if (row[6] or "").startswith("video/"):
        raise SizeError("video")
    if row[7]:
        raise SizeError("vault")
    source = resolve_stored_path(row[0])
    if source is None or not source.exists():
        raise SizeError("file_missing")
    return row, source


async def resize_photo(photo_id: int, choice: str, remember: bool = True, ai: Optional[bool] = None) -> Dict[str, Any]:
    """Brings one photo to ``choice`` ('auto' = the size it was imported at). Returns its new
    width, height and file size. ``remember`` stores the choice on the photo (its details panel);
    Optimize doesn't, so a later Settings change still applies to it. ``ai``: enlarge a small photo
    with AI (the queue passes True); None follows the Settings switch.

    Raises:
        ValueError: Unknown choice.
        SizeError: The photo can't be resized.
    """
    if choice not in CHOICES:
        raise ValueError(f"Unknown size {choice!r}")
    async with _photo_locks.setdefault(photo_id, asyncio.Lock()):
        return await _resize(photo_id, choice, remember, ai)


async def _resize(photo_id: int, choice: str, remember: bool, ai: Optional[bool]) -> Dict[str, Any]:
    from engine.api.photos import _load_enhancement_settings, ensure_display_preview
    from engine.services import cpu_budget, enhancement_service
    from engine.services.media_paths import resolve_stored_path, to_db_path, unique_path
    from engine.services.thumbnail_service import calculate_file_hash

    row, source = await _photo_row(photo_id)
    if not remember and (row[10] or row[11]):
        # Optimize: a size was chosen for this photo since Optimize listed it (or waits in the queue).
        return {"width": row[2], "height": row[3], "file_size": row[1], "changed": False}

    settings_now = await _load_enhancement_settings()
    quality = enhancement_service.slider_to_avif_quality(settings_now.get("quality_crf", enhancement_service.DEFAULT_QUALITY_SLIDER))
    exact: Optional[Tuple[int, int]] = None
    long_edge = enhancement_service.PHOTO_SIZES.get(choice, enhancement_service.AUTO)
    own = (int(row[4] or 0), int(row[5] or 0))
    # T45: an enlarged copy goes through its own size first, where its JPEG blocks are cleaned.
    own_size: Optional[Tuple[int, int]] = own if own[0] > 0 and own[1] > 0 else None
    if choice == "auto":
        if own[0] > 0 and own[1] > 0 and abs(max(int(row[2] or 0), int(row[3] or 0)) - max(own)) > SLACK_PX:
            # Back to the size it was imported at (after a reduction too; the detail removed by
            # reducing doesn't come back, which the app says before reducing).
            exact = own
        else:  # Already its own size (or unknown): nothing to redo, only remember the choice.
            await _remember(photo_id, choice if remember else None)
            return {"width": row[2], "height": row[3], "file_size": row[1], "changed": False}

    report: Dict[str, Any] = {}
    async with cpu_budget.heavy(cpu_budget.USER if remember else cpu_budget.ENHANCE, f"size:{photo_id}"):
        data, width, height = await asyncio.to_thread(
            enhancement_service.render_enhanced_avif, source, quality, long_edge,
            bool(settings_now.get("photo_enlarge_ai", False)) if ai is None else ai, exact, own_size, report,
        )
        dest = unique_path(source.with_suffix(".avif"))
        await asyncio.to_thread(_write, dest, data)
    new_hash = await asyncio.to_thread(calculate_file_hash, dest)
    made_by_ai = bool(report.get("ai"))
    async with db_connection() as conn:
        await conn.execute(
            f"""UPDATE photos SET filepath = ?, filename = ?, mime_type = 'image/avif', file_hash = ?, file_size = ?,
                      {photo_turn.SHOWN_SIZE_SQL}, preview_path = NULL, size_choice = ?, size_ai = ? WHERE id = ?;""",
            # T58: the size as shown, if the owner turned the photo.
            (to_db_path(dest), dest.name, new_hash, len(data), *photo_turn.shown_size_params(width, height),
             choice if remember else None, int(made_by_ai), photo_id),
        )
        await conn.commit()
    # The row points at the new file: the old one and its preview are no longer needed.
    if dest.resolve() != source.resolve():
        source.unlink(missing_ok=True)
    old_preview = resolve_stored_path(row[9]) if row[9] else None
    if old_preview is not None:
        old_preview.unlink(missing_ok=True)
    await ensure_display_preview(photo_id, to_db_path(dest), new_hash)
    logger.info("Photo %s is now %dx%d (%s): %d -> %d bytes", photo_id, width, height, choice, row[1] or 0, len(data))
    return {"width": width, "height": height, "file_size": len(data), "changed": True, "ai": made_by_ai}


def _write(dest: Path, data: bytes) -> None:
    temp = dest.with_name(f".{dest.name}.size.tmp")
    try:
        with open(temp, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(temp, dest)
    except Exception:
        temp.unlink(missing_ok=True)
        raise


async def _remember(photo_id: int, choice: Optional[str]) -> None:
    async with db_connection() as conn:
        await conn.execute("UPDATE photos SET size_choice = ? WHERE id = ?;", (choice, photo_id))
        await conn.commit()


async def run_optimize() -> int:
    """Optimize photos: every photo enlarged beyond its own size goes back to it, one at a time.
    Returns how many were changed. A photo that fails is left as it was."""
    if _lock.locked():
        return 0
    async with _lock:
        # Running from the first moment (before any wait), so the reply to "Optimize" already says
        # so and the Dashboard and Activity follow it (owner, 2026-11-29: nothing showed).
        state.update(running=True, done=0, total=0, freed_bytes=0, photo_id=None)
        changed = 0
        try:
            async with db_connection() as conn:
                async with conn.execute(f"SELECT id, file_size {_CANDIDATES} ORDER BY id;") as cur:
                    todo = await cur.fetchall()
            state["total"] = len(todo)
            for photo_id, before in todo:
                state["photo_id"] = int(photo_id)
                try:
                    result = await resize_photo(int(photo_id), "auto", remember=False)
                except Exception as err:  # One photo must not stop the rest.
                    logger.warning("Couldn't optimize photo %s: %s", photo_id, err)
                else:
                    if result["changed"]:
                        changed += 1
                        state["freed_bytes"] += max(0, int(before or 0) - int(result["file_size"]))
                state["done"] += 1
        finally:
            state.update(running=False, photo_id=None)
        if changed:
            logger.info("Optimize photos: %d photo(s) back to their own size, %d bytes freed.", changed, state["freed_bytes"])
        return changed


# ── T47: the AI enlarging queue ─────────────────────────────────────────────


async def _waiting() -> int:
    async with db_connection() as conn:
        async with conn.execute("SELECT COUNT(*) FROM photos WHERE size_queued IS NOT NULL;") as cur:
            return int((await cur.fetchone())[0])


def start_queue() -> None:
    """Starts the worker unless it runs (also at start-up: photos left waiting when the app closed)."""
    global _queue_task
    if _queue_task is None or _queue_task.done():
        _queue_task = asyncio.get_running_loop().create_task(_work_queue())


async def stop_queue() -> None:
    """Stops the worker; the photo it was making waits again (its size is still queued)."""
    global _queue_task
    if _queue_task is not None and not _queue_task.done():
        _queue_task.cancel()
        try:
            await _queue_task
        except (asyncio.CancelledError, Exception):
            pass
    _queue_task = None


async def _work_queue() -> None:
    """Makes the waiting photos one at a time, in the order of the library, until none is left."""
    queue_state.update(running=True, done=0)  # ``failed`` and ``made`` count since the engine started.
    try:
        while True:
            async with db_connection() as conn:
                async with conn.execute(
                    "SELECT id, size_queued FROM photos WHERE size_queued IS NOT NULL ORDER BY id LIMIT 1;"
                ) as cur:
                    row = await cur.fetchone()
            if row is None:
                break
            photo_id, choice = int(row[0]), str(row[1])
            queue_state.update(photo_id=photo_id, waiting=await _waiting())
            try:
                result = await resize_photo(photo_id, choice, ai=True)
            except SizeError as err:  # Deleted or moved to the vault while it waited: nothing to say.
                logger.info("Photo %s left the AI queue: %s", photo_id, err)
            except Exception as err:  # One photo must not stop the rest.
                logger.warning("Couldn't enlarge photo %s with AI: %s", photo_id, err)
                queue_state["failed"] += 1
            else:
                queue_state["made"] += 1
                made = {
                    "n": queue_state["made"], "photo_id": photo_id, "size": choice,
                    "width": result["width"], "height": result["height"], "ai": bool(result.get("ai")),
                }
                queue_state["finished"] = (queue_state["finished"] + [made])[-20:]
            async with db_connection() as conn:
                # Unless another size was chosen for it meanwhile: then that one is made next.
                await conn.execute("UPDATE photos SET size_queued = NULL WHERE id = ? AND size_queued = ?;", (photo_id, choice))
                await conn.commit()
            queue_state["done"] += 1
    finally:
        queue_state.update(running=False, photo_id=None, waiting=0)
