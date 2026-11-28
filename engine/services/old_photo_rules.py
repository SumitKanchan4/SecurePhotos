"""Automatic old-photo improvements after import (H10 / A6).

Settings → Photos & AI → Old photos has one row per improvement, each "When I ask" (default)
or "Automatically". After an import, every new photo is looked at once, in the background:

- **Only scans of prints** (owner decision 2026-11-17): a photo with no camera exposure data
  (no ISO, aperture or shutter speed), which is how PhotoScan and flatbed scans look. Phone
  and camera photos are never changed automatically. All 19 of the owner's scans qualify.
- **And grey or faded** (T37, owner 2026-11-29): WhatsApp strips the camera data from every
  photo it sends, so a colour photo also has to look faded (``looks_faded``) before anything
  is queued for it. Grey and sepia photos are unchanged.
- Grey or sepia scan  -> "Add colour" (Natural) if that row is Automatic.
- Colour scan         -> "Fix faded colours" if that row is Automatic.
- Faces: if "Sharpen blurry faces" is Automatic they are sharpened too, in the same job (one
  improved copy, not a chain of copies); if only that row is Automatic, a "Sharpen faces" job.
  With faces on "When I ask", an automatic colour fix leaves faces alone.
- Scratches (A7): if "Remove scratches and spots" is Automatic, they are repaired first in the
  same job, only where the strict detector is sure and only on clearly scratched scans; if it
  is the only Automatic row, a "Remove scratches and spots" job (which keeps nothing when
  there is nothing to fix).

Jobs are queued as ``origin="auto"``: they run after anything the user asked for, wait while
the laptop is on battery, and keep their result by the "Keep original" switch (see
``restore_queue``). Vault photos, videos and improved copies are skipped. Since the after-import
process (P2) this runs as its step 4, after text and faces, before 8K (``check_photo``).

Drawings, pages of text and screenshots that look like scans (A8, owner decision 2026-11-17)
are improved like any scan, but always keep their original, even with "Keep original" off.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Dict, Iterable, List, Optional, Tuple

from engine.database import db_connection
from engine.services import restore_queue

logger = logging.getLogger("securephotos.old_photo_rules")

ROWS = ("colour", "fade", "faces", "scratches")


def looks_like_a_scan(iso: Any, aperture: Any, shutter_speed: Any) -> bool:
    """No exposure data at all: a scan of a print, not a photo taken with a phone or camera."""
    return iso is None and aperture is None and shutter_speed is None


def plan(grey: bool, has_faces: bool, auto: Dict[str, bool]) -> Optional[Tuple[str, Dict[str, Any]]]:
    """The one job to queue for a scanned photo, or None. ``auto`` = which rows are Automatic."""
    faces = bool(auto.get("faces"))
    extra = {"scratches": True} if auto.get("scratches") else {}
    if grey and auto.get("colour"):
        return "colour", {"style": "natural", "faces": faces, **extra}
    if not grey and auto.get("fade"):
        return "fade", {"faces": faces, **extra}
    if faces and has_faces:
        return "faces", extra
    if extra:
        return "scratches", {"strict": True}
    return None


async def automatic_rows() -> Dict[str, bool]:
    from engine.api.system import get_app_settings

    settings = (await get_app_settings())["settings"]
    return {row: settings.get(f"old_photos_{row}") == "auto" for row in ROWS}


def _look(stored: str) -> Optional[Tuple[bool, int, bool]]:
    """(grey?, number of faces, drawing / document / screenshot?) from the photo's thumbnail, or
    None for a colour photo that isn't faded: an ordinary photo, not an old print (T37)."""
    from engine.services import face_sharpen, photo_versions
    from engine.services.old_photo_processors import decode_rgb, is_black_and_white, looks_faded, looks_like_a_graphic

    rgb = decode_rgb(photo_versions.read_photo_bytes(stored, False, None))
    grey = is_black_and_white(rgb)
    if not grey and not looks_faded(rgb):
        return None
    try:
        faces = face_sharpen.count_faces(rgb, 10)  # Small on a 1024 px thumbnail is fine.
    except Exception:  # Face finder unavailable: colour rules still work.
        faces = 0
    return grey, faces, looks_like_a_graphic(rgb)


async def check_photo(photo_id: int, auto: Optional[Dict[str, bool]] = None) -> Optional[int]:
    """The after-import step (P2): queues the automatic improvement for one photo, if any, and
    records that the rules have looked at it (8K enhancement waits for that). Returns the job id.

    Documents, drawings and screenshots are improved too but always keep their original (A8).
    """
    auto = auto if auto is not None else await automatic_rows()
    job_id: Optional[int] = None
    try:
        if any(auto.values()):
            async with db_connection() as conn:
                async with conn.execute(
                    """SELECT thumbnail_path, filepath, iso, aperture, shutter_speed, COALESCE(is_document, 0) FROM photos
                       WHERE id = ? AND trashed_at IS NULL AND COALESCE(is_encrypted, 0) = 0
                         AND derived_from_id IS NULL AND (mime_type IS NULL OR mime_type NOT LIKE 'video/%');""",
                    (photo_id,),
                ) as cur:
                    row = await cur.fetchone()
            if row is not None and looks_like_a_scan(row[2], row[3], row[4]):
                try:
                    seen = await asyncio.to_thread(_look, row[0] or row[1])
                except Exception as err:
                    logger.warning("Couldn't look at photo %s for the automatic rules: %s", photo_id, err)
                    seen = None
                if seen is not None:
                    grey, faces, graphic = seen
                    job = plan(grey, faces > 0, auto)
                    if job is not None:
                        kind, params = job
                        if graphic or row[5]:  # Improved too, but the original always stays (A8).
                            params = {**params, "keep_both": True}
                        queued = await restore_queue.enqueue([photo_id], kind, params, origin="auto")
                        job_id = queued[0] if queued else None
    finally:
        async with db_connection() as conn:
            await conn.execute("UPDATE photos SET restore_checked = 1 WHERE id = ?;", (photo_id,))
            await conn.commit()
    return job_id


async def still_an_old_print(photo_id: int) -> bool:
    """T38: whether an automatic job may still run on this photo: it must be grey or faded now
    (T37), whatever the version that queued it decided. False when the photo can't be looked at:
    an automatic change is never made when in doubt."""
    async with db_connection() as conn:
        async with conn.execute("SELECT thumbnail_path, filepath FROM photos WHERE id = ?;", (photo_id,)) as cur:
            row = await cur.fetchone()
    if row is None:
        return False
    try:
        return await asyncio.to_thread(_look, row[0] or row[1]) is not None
    except Exception as err:
        logger.warning("Couldn't look at photo %s again before its automatic job: %s", photo_id, err)
        return False


MISTAKEN_ORIGINALS_KEY = "t39_mistaken_originals_checked"


async def bring_back_mistaken_originals() -> int:
    """T39 (owner, 2026-11-29), once per library: brings back the originals an automatic fix
    replaced by mistake. Returns how many came back.

    Before T37, ordinary phone photos (no camera data, e.g. sent over WhatsApp) were "fixed"
    automatically; with "Keep original" off, the original went to Trash. Such an original
    comes back and the pair waits on the What to keep page, as with "Keep original" on.

    Only automatic replacements: the original was trashed by the job itself (no later than the
    job finished), not by the user's own "Keep improved" afterwards. A real old print (grey or
    faded) stays as it is. Runs before the Trash purge (see ``trash.run_trash_purge_loop``).
    """
    async with db_connection() as conn:
        async with conn.execute("SELECT 1 FROM app_settings WHERE key = ?;", (MISTAKEN_ORIGINALS_KEY,)) as cur:
            if await cur.fetchone():
                return 0
        async with conn.execute(
            """SELECT o.id, c.id, o.thumbnail_path, o.filepath FROM restore_jobs j
               JOIN photos o ON o.id = j.photo_id
               JOIN photos c ON c.id = j.result_photo_id AND c.derived_from_id = o.id
               WHERE j.origin = 'auto' AND j.status = 'done'
                 AND o.trashed_at IS NOT NULL AND o.trashed_at <= j.finished_at
                 AND c.trashed_at IS NULL AND COALESCE(o.is_encrypted, 0) = 0;"""
        ) as cur:
            replaced = await cur.fetchall()
    back = 0
    for original_id, copy_id, thumbnail, filepath in replaced:
        try:
            seen = await asyncio.to_thread(_look, thumbnail or filepath)
        except Exception as err:  # Can't tell: leave it as it is.
            logger.warning("Couldn't look at replaced original %s: %s", original_id, err)
            continue
        if seen is not None:  # A real old print: replacing it was intended.
            continue
        async with db_connection() as conn:
            await conn.execute(
                "UPDATE photos SET trashed_at = NULL, trash_expires_at = NULL WHERE id = ? AND trashed_at IS NOT NULL;", (original_id,)
            )
            await conn.execute("UPDATE photos SET choice_pending = 1 WHERE id = ?;", (copy_id,))
            await conn.commit()
        back += 1
    async with db_connection() as conn:
        await conn.execute("INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, '1');", (MISTAKEN_ORIGINALS_KEY,))
        await conn.commit()
    if back:
        logger.info("Brought back %d original(s) replaced by mistake; they wait on What to keep.", back)
    return back


async def on_imported(photo_ids: Iterable[int]) -> List[int]:
    """Queues the automatic improvements for the given photos (each once). Returns the job ids."""
    auto = await automatic_rows()
    queued: List[int] = []
    for photo_id in dict.fromkeys(int(p) for p in photo_ids):
        job_id = await check_photo(photo_id, auto)
        if job_id is not None:
            queued.append(job_id)
    return queued
