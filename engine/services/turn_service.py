"""Turning library photos by hand (T58, owner 2026-12-05). See ``photo_turn`` for how a turn is
stored and shown.

A turn:

1. makes the turned thumbnail first, so if the picture can't be read nothing changes;
2. in one write transaction (``BEGIN IMMEDIATE``): stores the new turn, swaps width and height for
   a quarter turn, points at the new thumbnail, drops the old preview (the next view makes a
   turned one), and turns the boxes of the photo's faces and hidden faces with the picture;
3. removes the old turn's preview files;
4. finds the faces again on the turned picture, in the background: a sideways photo whose faces
   weren't found before gets them, and names stay with the matching (turned) boxes.

The library's file is never changed. Only library photos are turned: not videos, not vault items.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Optional, Sequence

from engine.config import settings
from engine.database import get_db_connection
from engine.services import display_preview, photo_turn
from engine.services.media_paths import resolve_stored_path, to_db_path

logger = logging.getLogger("securephotos.turn")

# Turns of photos still waiting for their faces to be found again (photo id -> task).
_face_rescans: Dict[int, asyncio.Task] = {}


class TurnRefused(Exception):
    """The photo can't be turned; ``reason`` is "video", "vault", "trash", "missing" or "busy"."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


async def turn_photo(photo_id: int, direction: str, rescan_faces: bool = True) -> Optional[Dict[str, Any]]:
    """Turns one library photo a quarter ``"right"`` (clockwise) or ``"left"``.

    Returns:
        ``{"id", "rotation", "width", "height", "thumbnail_path"}`` after the turn; None if there is
        no such photo.

    Raises:
        TurnRefused: A video, a vault item, a photo in Trash, a file that isn't on this computer,
            or a photo turned by another request at the same moment ("busy").
    """
    if direction not in ("left", "right"):
        raise ValueError(f"Unknown direction: {direction}")
    conn = await get_db_connection()
    try:
        async with conn.execute(
            """SELECT id, filepath, file_hash, mime_type, is_encrypted, trashed_at, rotation, preview_path
               FROM photos WHERE id = ?;""",
            (photo_id,),
        ) as cur:
            row = await cur.fetchone()
    finally:
        await conn.close()
    if row is None:
        return None
    if row["is_encrypted"]:
        raise TurnRefused("vault")
    if (row["mime_type"] or "").startswith("video/"):
        raise TurnRefused("video")
    if row["trashed_at"]:
        raise TurnRefused("trash")
    source = resolve_stored_path(row["filepath"]) if row["filepath"] else None
    if source is None or not source.exists():
        raise TurnRefused("missing")

    old = photo_turn.normalize(row["rotation"])
    new = photo_turn.turned(old, direction)
    delta = (new - old) % 360

    # 1. The turned thumbnail first (off the event loop): nothing changes if the picture can't be read.
    from engine.services.thumbnail_service import generate_micro_thumbnail

    thumb_path, _, _ = await asyncio.to_thread(
        generate_micro_thumbnail, source, file_hash=row["file_hash"], size=1024, turn=new
    )

    # 2. Everything about the turn in one write transaction.
    conn = await get_db_connection()
    try:
        if not conn.in_transaction:
            await conn.execute("BEGIN IMMEDIATE;")
        quarter = 1 if delta % 180 == 90 else 0
        cur = await conn.execute(
            """UPDATE photos
               SET rotation = ?,
                   width = CASE WHEN ? THEN height ELSE width END,
                   height = CASE WHEN ? THEN width ELSE height END,
                   thumbnail_path = ?, preview_path = NULL
               WHERE id = ? AND COALESCE(rotation, 0) = ?;""",
            (new, quarter, quarter, to_db_path(thumb_path), photo_id, old),
        )
        if cur.rowcount == 0:
            # Turned by another request meanwhile: that one wins, this one is refused.
            await conn.rollback()
            raise TurnRefused("busy")
        for table in ("faces", "face_dismissals"):
            async with conn.execute(f"SELECT id, box_x, box_y, box_w, box_h FROM {table} WHERE photo_id = ?;", (photo_id,)) as c:
                boxes = await c.fetchall()
            for b in boxes:
                x, y, w, h = photo_turn.turn_face_box(_box(b), delta)
                await conn.execute(f"UPDATE {table} SET box_x = ?, box_y = ?, box_w = ?, box_h = ? WHERE id = ?;", (x, y, w, h, b["id"]))
        await conn.commit()
        async with conn.execute("SELECT width, height FROM photos WHERE id = ?;", (photo_id,)) as c:
            size = await c.fetchone()
    except TurnRefused:
        raise
    except Exception:
        await conn.rollback()
        raise
    finally:
        await conn.close()

    # 3. The old turn's preview and full-size copy are no longer used.
    old_preview = resolve_stored_path(row["preview_path"]) if row["preview_path"] else None
    stale = [display_preview.preview_path_for(settings.previews_dir, photo_id, row["file_hash"], old)]
    if old_preview is not None:
        stale.append(old_preview)
    for preview in stale:
        for path in (preview, display_preview.full_path_for(preview)):
            if path.resolve().is_relative_to(settings.previews_dir.resolve()):
                path.unlink(missing_ok=True)

    # 4. Faces found again on the turned picture (names stay with the matching boxes).
    if rescan_faces:
        _schedule_face_rescan(photo_id)

    logger.info("Photo %s turned %s (now %d degrees).", photo_id, direction, new)
    return {"id": photo_id, "rotation": new, "width": size["width"], "height": size["height"], "thumbnail_path": to_db_path(thumb_path)}


async def turn_photos(photo_ids: Sequence[int], direction: str) -> Dict[str, Any]:
    """Turns several photos; those that can't be turned are counted, not raised."""
    turned_photos, skipped = [], 0
    for photo_id in dict.fromkeys(photo_ids):
        try:
            result = await turn_photo(photo_id, direction)
        except TurnRefused:
            result = None
        if result is None:
            skipped += 1
        else:
            turned_photos.append(result)
    return {"turned": turned_photos, "skipped": skipped}


def _box(row) -> tuple:
    from engine.services.face_scan_worker import _stored_box

    x1, y1, x2, y2 = _stored_box(row)
    return (x1, y1, x2 - x1, y2 - y1)


def _faces_models_present() -> bool:
    """Both face models are already on this computer (a turn never starts a download)."""
    from engine.services.face_recognition_service import FACE_MODELS, get_models_dir

    folder = get_models_dir()
    return all((folder / spec["file"]).exists() for spec in FACE_MODELS.values())


def _schedule_face_rescan(photo_id: int) -> None:
    """Finds the photo's faces again in a moment; a second turn meanwhile restarts the wait."""
    earlier = _face_rescans.pop(photo_id, None)
    if earlier is not None and not earlier.done():
        earlier.cancel()
    _face_rescans[photo_id] = asyncio.create_task(_rescan_faces(photo_id))


async def _rescan_faces(photo_id: int, delay: float = 2.0) -> None:
    """Waits a moment (someone turning twice in a row is one rescan), then finds the faces again."""
    try:
        await asyncio.sleep(delay)
        if not await asyncio.to_thread(_faces_models_present):
            return
        from engine.services.face_recognition_service import ensure_face_models, get_face_thumbnails_dir
        from engine.services.face_scan_worker import scan_photo_faces

        await asyncio.to_thread(ensure_face_models)
        conn = await get_db_connection()
        try:
            async with conn.execute(
                """SELECT id, filename, filepath, mime_type, thumbnail_path, preview_path, is_encrypted
                   FROM photos WHERE id = ? AND trashed_at IS NULL;""",
                (photo_id,),
            ) as cur:
                row = await cur.fetchone()
            if row is not None:
                await scan_photo_faces(conn, row, get_face_thumbnails_dir())
        finally:
            await conn.close()
    except asyncio.CancelledError:
        pass
    except Exception as err:  # noqa: BLE001 - the turn itself is saved; faces stay as turned
        logger.warning("Couldn't find the faces of turned photo %s again: %s", photo_id, err)
    finally:
        if _face_rescans.get(photo_id) is asyncio.current_task():
            _face_rescans.pop(photo_id, None)


async def wait_for_face_rescans() -> None:
    """Waits for pending face rescans (tests and shutdown)."""
    pending = [t for t in _face_rescans.values() if not t.done()]
    if pending:
        await asyncio.gather(*pending, return_exceptions=True)
