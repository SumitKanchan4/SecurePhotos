import asyncio
import os
import time
import logging
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from engine.database import get_db_connection
from engine.config import settings, resolve_media_path
from engine.services.after_import import PREPARING, PREPARING_STEP
from engine.services.photo_versions import pair_order, stack_top, with_versions
from engine.services import photo_turn
from engine.services.ingestion_service import ingest_single_photo

logger = logging.getLogger("securephotos.api.photos")

router = APIRouter(prefix="/api/photos", tags=["Photos"])


class PhotoResponse(BaseModel):
    """Media item response payload."""
    id: int
    filename: str = ""
    filepath: str
    file_size: int
    original_file_size: Optional[int] = None
    mime_type: str
    width: Optional[int] = None
    height: Optional[int] = None
    taken_at: Optional[str] = None
    camera_make: Optional[str] = None
    camera_model: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    iso: Optional[int] = None
    aperture: Optional[float] = None
    shutter_speed: Optional[str] = None
    focal_length: Optional[float] = None
    is_favorite: bool
    is_encrypted: bool
    is_optimized: bool
    is_enhanced: bool
    caption: Optional[str] = None
    thumbnail_path: Optional[str] = None
    preview_path: Optional[str] = None
    derived_from_id: Optional[int] = None  # H10: set on an improved copy (points to the original).
    ai_kind: Optional[str] = None          # H10: 'colour', 'fade', 'faces', 'scratches' (comma-joined).
    rotation: int = 0                      # T58: the owner's turn, degrees clockwise.


_PHOTO_COLUMNS = """
    id, filename, filepath, file_size, original_file_size, mime_type, width, height,
    taken_at, camera_make, camera_model,
    latitude, longitude, iso, aperture, shutter_speed, focal_length,
    is_favorite, is_encrypted,
    is_optimized, is_enhanced, caption, thumbnail_path, preview_path,
    derived_from_id, ai_kind, rotation
"""


def _photo_from_row(row) -> "PhotoResponse":
    """Maps a photos row (selected with _PHOTO_COLUMNS) to the API response."""
    return PhotoResponse(
        id=row["id"],
        filename=row["filename"],
        filepath=row["filepath"],
        file_size=row["file_size"],
        original_file_size=row["original_file_size"] if row["original_file_size"] is not None else row["file_size"],
        mime_type=row["mime_type"],
        width=row["width"],
        height=row["height"],
        taken_at=row["taken_at"],
        camera_make=row["camera_make"],
        camera_model=row["camera_model"],
        latitude=row["latitude"],
        longitude=row["longitude"],
        iso=row["iso"],
        aperture=row["aperture"],
        shutter_speed=row["shutter_speed"],
        focal_length=row["focal_length"],
        is_favorite=bool(row["is_favorite"]),
        is_encrypted=bool(row["is_encrypted"]),
        is_optimized=bool(row["is_optimized"]),
        is_enhanced=bool(row["is_enhanced"]),
        caption=row["caption"],
        thumbnail_path=row["thumbnail_path"],
        preview_path=row["preview_path"],
        derived_from_id=row["derived_from_id"],
        ai_kind=row["ai_kind"],
        rotation=photo_turn.normalize(row["rotation"]),
    )


# Timeline row flags (redesign R2): one small integer instead of three booleans per photo.
TIMELINE_FAVORITE = 1
TIMELINE_OPTIMIZED = 2
TIMELINE_ENHANCED = 4
TIMELINE_AI = 8  # H10: an improved copy (the grid shows the AI badge).
TIMELINE_PREPARING = 16  # After-import P4: still being prepared (the grid's progress ring).
# The step a photo being prepared is on (after_import.PREPARING_STEP, 1-5), in bits 9-11.
TIMELINE_STEP_SHIFT = 9
# Owner feedback 2026-11-18: what an improved copy had done, one icon each on its grid tag.
TIMELINE_KIND_BITS = {"colour": 32, "fade": 64, "faces": 128, "scratches": 256}


def _kind_bits(ai_kind: Optional[str]) -> int:
    return sum(TIMELINE_KIND_BITS.get(k.strip(), 0) for k in set((ai_kind or "").split(",")))
DETAILS_MAX_IDS = 500


class TimelineResponse(BaseModel):
    """Every library photo in display order, as compact rows.

    Each item is ``[id, taken_at or null, width, height, kind, flags, seconds]``: kind is
    "v" for videos and "p" otherwise; flags combine TIMELINE_* bits (and the improved copy's
    kinds, TIMELINE_KIND_BITS); seconds is a video's length (0 for photos or when unknown).
    """
    total: int
    items: List[List[Any]]


class ImportRequest(BaseModel):
    """Payload to trigger batch ingestion."""
    source_directory: Optional[str] = None
    file_paths: Optional[List[str]] = None
    # Only copying into the library is supported (M4); anything else is rejected with 422.
    mode: Literal["managed"] = "managed"
    delete_source: bool = False
    album_id: Optional[int] = None
    # Owner, 2026-11-21: straight into the private vault (needs the vault open). Each photo is
    # encrypted as soon as it is copied; ``delete_source`` then removes the original.
    into_vault: bool = False


class ImportPreviewRequest(BaseModel):
    """What the Import dialog is about to bring in (redesign R6)."""
    source_directory: Optional[str] = None
    file_paths: Optional[List[str]] = None


class ImportPreviewResponse(BaseModel):
    """'Goa trip: 48 photos, 3 videos (2.1 GB); 4 are already in your library'."""
    name: str
    is_folder: bool
    photos: int
    videos: int
    documents: int
    total_bytes: int
    already_in_library: int
    to_import: int
    unsupported: int


class ImportResponse(BaseModel):
    """Summary of batch ingestion."""
    total_found: int
    imported: int
    skipped: int
    failed: int = 0
    imported_photo_ids: List[int] = []
    album_linked_count: int = 0
    cancelled: bool = False
    unsupported: int = 0
    # Into the vault: "vault_locked" when the vault locked during the import and the rest stopped.
    stopped_reason: Optional[str] = None
    # Names of the files that couldn't be read (the first MAX_FAILED_NAMES), so the app can say which.
    failed_names: List[str] = []


class OptimizationProgressResponse(BaseModel):
    """Payload reflecting real-time 8K optimization progress."""
    is_active: bool
    active_photo_id: Optional[int] = None
    active_filename: Optional[str] = None
    item_progress: int = 0
    completed_count: int = 0
    total_count: int = 0
    last_completed_photo_id: Optional[int] = None
    paused_reason: Optional[str] = None  # "on_battery" while waiting for the charger


class BatchTrashRequest(BaseModel):
    """Payload to soft-delete multiple photos to trash."""
    photo_ids: List[int]


class BatchTrashResponse(BaseModel):
    """Summary of batch trash operation."""
    status: str
    trashed_count: int


class TimelineYearItem(BaseModel):
    """Represents a specific calendar year and its media item count."""
    year: str
    count: int


class TimelineYearsResponse(BaseModel):
    """Summary of active timeline years with photo counts."""
    total_count: int
    years: List[TimelineYearItem]



# Global in-memory progress tracker
optimization_state = {
    "is_active": False,
    "active_photo_id": None,
    "active_filename": None,
    "item_progress": 0,
    "completed_count": 0,
    "total_count": 0,
    "last_completed_photo_id": None,
    "paused_reason": None,  # "on_battery" while waiting for the charger, "by_user" from Activity's Pause all
}

# H10 / A4: "Pause all" in Activity also pauses photo enhancement (it had no pause before).
enhancement_paused_by_user = False

_optimization_lock = asyncio.Lock()

BATTERY_RECHECK_SECONDS = 30


def _running_on_battery() -> bool:
    """True if the PC reports it is running on battery (desktops without a battery: False)."""
    try:
        import psutil

        battery = psutil.sensors_battery()
    except Exception:
        return False
    return bool(battery) and not battery.power_plugged


def _battery_percent() -> Optional[float]:
    """The battery charge in percent, or None if the PC doesn't report one."""
    try:
        import psutil

        battery = psutil.sensors_battery()
    except Exception:
        return None
    return float(battery.percent) if battery and battery.percent is not None else None


# Settings → "Pause background work on battery": waits only below this charge (100 = always on battery).
DEFAULT_BATTERY_PAUSE_BELOW = 20


def battery_guard_applies(app_settings: Dict[str, Any]) -> bool:
    """True while background work must wait: unplugged, guard on, and the charge below the chosen level.

    A battery that doesn't report its charge is treated as low (safe side).
    """
    if not app_settings.get("pause_on_battery", True) or not _running_on_battery():
        return False
    try:
        below = int(app_settings.get("battery_pause_below", DEFAULT_BATTERY_PAUSE_BELOW))
    except (TypeError, ValueError):
        below = DEFAULT_BATTERY_PAUSE_BELOW
    if below >= 100:
        return True
    percent = _battery_percent()
    return percent is None or percent < below


async def _load_enhancement_settings() -> Dict[str, Any]:
    """Reads the enhancement-related user settings (quality slider, battery guard)."""
    from engine.api.system import get_app_settings

    return (await get_app_settings())["settings"]


def pause_enhancement(paused: bool) -> None:
    """Pauses or resumes photo enhancement after the current photo (Activity's Pause all)."""
    global enhancement_paused_by_user
    enhancement_paused_by_user = paused


async def _wait_while_paused_by_user() -> None:
    """Waits while the user has paused background work; the photo in progress is never cut off."""
    if not enhancement_paused_by_user:
        return
    optimization_state["paused_reason"] = "by_user"
    while enhancement_paused_by_user:
        await asyncio.sleep(1)
    optimization_state["paused_reason"] = None


async def _wait_while_on_battery() -> None:
    """Waits while the battery guard is on and the PC runs on battery.

    Settings are re-read on every check, so turning the guard off resumes at once.
    """
    from engine.services import computers

    while True:
        app_settings = await _load_enhancement_settings()
        # T3: a computer set to "Only views" leaves enhancing to the others.
        reason = computers.hold_reason() or ("on_battery" if battery_guard_applies(app_settings) else None)
        if reason is None:
            break
        if optimization_state["paused_reason"] != reason:
            logger.info("Photo enhancement paused: %s.", reason)
        optimization_state["paused_reason"] = reason
        await asyncio.sleep(BATTERY_RECHECK_SECONDS if reason == "on_battery" else 2)
    if optimization_state["paused_reason"]:
        logger.info("Photo enhancement resumed.")
    optimization_state["paused_reason"] = None


async def _mark_optimized_without_change(photo_id: int) -> None:
    """Marks a photo that cannot be enhanced so it isn't retried forever."""
    conn = await get_db_connection()
    try:
        await conn.execute("UPDATE photos SET is_optimized = 1 WHERE id = ?;", (photo_id,))
        await conn.commit()
    finally:
        await conn.close()


async def run_background_optimization():
    """Enhances every not-yet-enhanced photo, one at a time, replacing it with an AVIF.

    Per photo: enhance to a new AVIF (in a worker thread, so the app stays
    responsive), commit the row pointing at it, then delete the old file. A
    crash before the commit leaves the original untouched; a crash after it
    leaves at most an orphaned old file, never a lost photo.

    Photos whose file can't be found (e.g. drive asleep or unplugged) are
    skipped without being marked, so they're retried on the next run.
    """
    global optimization_state
    if optimization_state["is_active"]:
        return

    from engine.services import enhancement_service
    from engine.services.media_paths import resolve_stored_path, to_db_path
    from engine.services.thumbnail_service import calculate_file_hash

    async with _optimization_lock:
        optimization_state["is_active"] = True
        optimization_state["last_completed_photo_id"] = None
        try:
            from engine.services import cpu_budget

            skipped: set = set()  # Missing files: retried on the next run, not in a loop now.
            optimization_state["completed_count"] = 0
            idx = -1

            # After-import order: a photo is enhanced once its earlier steps are done (text,
            # faces, the old-photo rules and any open old-photo job), so an old print is fixed at
            # its own size first and 8K runs once. Picked one at a time (newly ready photos join):
            # plain photos first (quick wins), then improved copies, then originals; newest first.
            while True:
                await _wait_while_paused_by_user()
                await _wait_while_on_battery()
                row = await _next_to_enhance(skipped)
                if row is None:
                    break
                idx += 1
                optimization_state["total_count"] = idx + await _count_to_enhance(skipped)
                photo_id = row["id"]
                filename = row["filename"]

                optimization_state["active_photo_id"] = photo_id
                optimization_state["active_filename"] = filename
                optimization_state["item_progress"] = 10

                source = resolve_stored_path(row["filepath"])
                if source is None:
                    logger.warning("Photo %s not found on disk; will retry on the next run: %s", photo_id, row["filepath"])
                    skipped.add(photo_id)
                    continue

                # One heavy job at a time (owner D2); what the user asked for goes first.
                await _enhance_one(row, source, cpu_budget, enhancement_service, calculate_file_hash, to_db_path, resolve_stored_path)
                optimization_state["item_progress"] = 100
                optimization_state["completed_count"] = idx + 1
                optimization_state["last_completed_photo_id"] = photo_id
                await asyncio.sleep(0)

        finally:
            optimization_state["is_active"] = False
            optimization_state["active_photo_id"] = None
            # 8K gives photos new files: their old thumbnails/previews are now unused (2026-11-19).
            if optimization_state.get("completed_count") and not os.environ.get("PYTEST_CURRENT_TEST"):
                from engine.services.storage_cleanup import sweep_unused_files

                asyncio.get_running_loop().create_task(sweep_unused_files())
            optimization_state["active_filename"] = None
            optimization_state["item_progress"] = 0
            optimization_state["last_completed_photo_id"] = None
            optimization_state["paused_reason"] = None


# Ready for 8K: everything earlier in the after-import process is done for this photo.
# T40: automatic old-photo fixes now wait for this step (clean first, then fix: "Fix faded
# colours" would make compression blocks stronger), so only a job the user asked for holds it.
ENHANCE_READY = """
    (mime_type IS NULL OR mime_type NOT LIKE 'video/%')
    AND is_optimized = 0 AND trashed_at IS NULL AND is_encrypted = 0
    AND ocr_text IS NOT NULL
    AND (faces_scanned = 1 OR COALESCE(is_document, 0) = 1)
    AND (restore_checked = 1 OR derived_from_id IS NOT NULL)
    AND NOT EXISTS (SELECT 1 FROM restore_jobs j WHERE j.photo_id = photos.id AND j.origin = 'manual'
                    AND j.status IN ('queued', 'working', 'review'))
"""


# Quick wins first (owner, 2026-11-18): a plain photo needs only 8K (~12 s); an old print needs its
# fix and then 8K for the copy and the original (~40 s). Plain photos are enhanced first, then
# improved copies, then their originals; newest first within each.
PAIR_MEMBER = "(derived_from_id IS NOT NULL OR EXISTS (SELECT 1 FROM photos c WHERE c.derived_from_id = photos.id))"


async def plain_photos_first() -> bool:
    """True while automatic old-print fixes should wait: plain photos are ready for 8K and the
    8K pass is running (not paused by the user). Starts the pass if it isn't running yet."""
    if enhancement_paused_by_user:
        return False
    conn = await get_db_connection()
    try:
        async with conn.execute(f"SELECT 1 FROM photos WHERE {ENHANCE_READY} AND NOT {PAIR_MEMBER} LIMIT 1;") as cur:
            waiting = await cur.fetchone() is not None
    finally:
        await conn.close()
    if not waiting:
        return False
    if optimization_state["is_active"]:
        return True
    if not os.environ.get("PYTEST_CURRENT_TEST"):
        asyncio.get_running_loop().create_task(run_background_optimization())
    return False  # Not running yet: never hold the old prints on a pass that may not start.


async def _next_to_enhance(skipped: set):
    conn = await get_db_connection()
    try:
        marks = ",".join(str(int(i)) for i in skipped) or "0"
        async with conn.execute(
            f"""SELECT id, filename, filepath, preview_path FROM photos
                WHERE {ENHANCE_READY} AND id NOT IN ({marks})
                ORDER BY {PAIR_MEMBER}, (derived_from_id IS NULL), id DESC LIMIT 1;"""
        ) as cursor:
            return await cursor.fetchone()
    finally:
        await conn.close()


async def _count_to_enhance(skipped: set) -> int:
    conn = await get_db_connection()
    try:
        marks = ",".join(str(int(i)) for i in skipped) or "0"
        async with conn.execute(f"SELECT COUNT(*) FROM photos WHERE {ENHANCE_READY} AND id NOT IN ({marks});") as cursor:
            return int((await cursor.fetchone())[0])
    finally:
        await conn.close()


async def _enhance_one(row, source, cpu_budget, enhancement_service, calculate_file_hash, to_db_path, resolve_stored_path) -> None:
    """Enhances one photo to 8K (holding the heavy-work slot) and points its row at the AVIF."""
    photo_id, filename = row["id"], row["filename"]
    async with cpu_budget.heavy(cpu_budget.ENHANCE, f"enhance:{photo_id}"):
        # The photo was picked before waiting for the slot: if it was enhanced, moved or deleted
        # meanwhile, leave it (2026-11-19: a stale pick tried to read a file already replaced).
        conn = await get_db_connection()
        try:
            async with conn.execute("SELECT filepath, is_optimized, trashed_at FROM photos WHERE id = ?;", (photo_id,)) as cur:
                now = await cur.fetchone()
        finally:
            await conn.close()
        if not now or now["is_optimized"] or now["trashed_at"] or now["filepath"] != row["filepath"]:
            return
        try:
            app_settings = await _load_enhancement_settings()
            quality = enhancement_service.slider_to_avif_quality(
                app_settings.get("quality_crf", enhancement_service.DEFAULT_QUALITY_SLIDER)
            )
            long_edge = enhancement_service.photo_size_to_long_edge(app_settings.get("photo_resolution"))
            # T40: under Auto an AVIF (an improved copy) has nothing to clean or resize; encoding
            # it again would only lose a little quality.
            if long_edge == enhancement_service.AUTO and source.suffix.lower() == ".avif":
                await _mark_optimized_without_change(photo_id)
                return
            optimization_state["item_progress"] = 30
            result = await asyncio.to_thread(
                enhancement_service.enhance_to_avif,
                source,
                quality,
                long_edge,
                bool(app_settings.get("photo_enlarge_ai", False)),  # T31b
            )
            optimization_state["item_progress"] = 80
            new_hash = await asyncio.to_thread(calculate_file_hash, result.path)

            conn = await get_db_connection()
            try:
                await conn.execute(
                    f"""
                    UPDATE photos
                    SET filepath = ?, filename = ?, mime_type = ?,
                        original_file_size = COALESCE(original_file_size, file_size),
                        original_file_hash = COALESCE(original_file_hash, file_hash),
                        file_hash = ?, file_size = ?, {photo_turn.SHOWN_SIZE_SQL},
                        is_optimized = 1, is_enhanced = 1, preview_path = NULL, size_ai = ?
                    WHERE id = ?;
                    """,
                    (
                        to_db_path(result.path),
                        result.path.name,
                        result.mime_type,
                        new_hash,
                        result.size,
                        # T58: the size as shown, if the owner turned the photo.
                        *photo_turn.shown_size_params(result.width, result.height),
                        1 if getattr(result, "ai", False) else 0,  # T47
                        photo_id,
                    ),
                )
                await conn.commit()
            finally:
                await conn.close()

            # The row now points at the AVIF: the old files are no longer needed.
            if result.path.resolve() != source.resolve():
                source.unlink(missing_ok=True)
            old_preview = resolve_stored_path(row["preview_path"])
            if old_preview is not None and old_preview.resolve() != result.path.resolve():
                old_preview.unlink(missing_ok=True)
            # A8: the viewer's 2560 px preview now, so the first view is quick too.
            await ensure_display_preview(photo_id, to_db_path(result.path), new_hash)

        except Exception as err:
            logger.warning("Could not enhance photo %s (%s): %s", photo_id, filename, err)
            # Mark it so an unreadable file isn't retried on every run.
            await _mark_optimized_without_change(photo_id)


thumbnail_regen_state = {
    "is_active": False,
    "total_count": 0,
    "completed_count": 0,
    "active_photo_id": None,
    "active_filename": None,
}

_thumbnail_regen_lock = asyncio.Lock()


THUMBNAIL_LONG_EDGE = 1024


def _thumbnail_is_current(stored: Optional[str], mime_type: str, photo_long_edge: int) -> bool:
    """True when the thumbnail exists and is already the current size (only its header is read).

    A video's thumbnail only needs to exist. A photo's must be 1024 px on its long side, or as
    big as the photo itself when the photo is smaller than that.
    """
    from PIL import Image

    from engine.services.media_paths import resolve_stored_path

    path = resolve_stored_path(stored) if stored else None
    if path is None or not path.is_file():
        return False
    if mime_type.startswith("video/"):
        return True
    try:
        with Image.open(path) as im:
            thumb_long_edge = max(im.size)
    except Exception:
        return False
    wanted = min(THUMBNAIL_LONG_EDGE, photo_long_edge) if photo_long_edge > 0 else THUMBNAIL_LONG_EDGE
    return thumb_long_edge >= wanted - 2  # Rounding when scaling.


async def run_background_thumbnail_regeneration():
    """Iterates through photos in the library and regenerates 512px Retina thumbnails with UnsharpMask."""
    global thumbnail_regen_state
    if thumbnail_regen_state["is_active"]:
        return

    async with _thumbnail_regen_lock:
        thumbnail_regen_state["is_active"] = True
        try:
            conn = await get_db_connection()
            try:
                async with conn.execute(
                    """
                    SELECT id, filename, filepath, file_hash, thumbnail_path, mime_type, is_encrypted, width, height
                    FROM photos
                    WHERE trashed_at IS NULL AND is_encrypted = 0 
                    ORDER BY id ASC;
                    """
                ) as cursor:
                    photos_list = await cursor.fetchall()
            finally:
                await conn.close()

            if not photos_list:
                thumbnail_regen_state["is_active"] = False
                return

            thumbnail_regen_state["total_count"] = len(photos_list)
            thumbnail_regen_state["completed_count"] = 0

            from engine.services.thumbnail_service import generate_micro_thumbnail, get_sharded_thumbnail_path
            from engine.services.video_service import generate_video_thumbnail

            for row in photos_list:
                photo_id = row["id"]
                filename = row["filename"]
                filepath = row["filepath"]
                file_hash = row["file_hash"]
                mime_type = row["mime_type"] or ""
                is_encrypted = bool(row["is_encrypted"])

                thumbnail_regen_state["active_photo_id"] = photo_id
                thumbnail_regen_state["active_filename"] = filename

                # Zero-trust safety defense: strictly skip encrypted vault media
                if is_encrypted:
                    thumbnail_regen_state["completed_count"] += 1
                    continue

                try:
                    # Stored paths are relative to the data folder, not the working directory.
                    from engine.services.media_paths import resolve_stored_path, to_db_path
                    # A8: this runs at every start; rebuilding good thumbnails (decoding every 8K
                    # photo and every video) kept the CPU busy while the grid was loading.
                    long_edge = max(row["width"] or 0, row["height"] or 0)
                    if await asyncio.to_thread(_thumbnail_is_current, row["thumbnail_path"], mime_type, long_edge):
                        thumbnail_regen_state["completed_count"] += 1
                        continue
                    target_file = resolve_stored_path(filepath) or Path(filepath)
                    if target_file.exists() and target_file.suffix.lower() != ".enc":
                        is_video = bool(
                            mime_type.startswith("video/")
                            or target_file.suffix.lower() in [".mp4", ".mov", ".avi", ".mkv", ".webm", ".ts"]
                        )
                        if is_video:
                            raw_thumb = Path(row["thumbnail_path"]) if row["thumbnail_path"] else None
                            thumb_dest = raw_thumb if (raw_thumb and raw_thumb.is_absolute()) else (
                                (settings.data_dir / raw_thumb) if raw_thumb else get_sharded_thumbnail_path(file_hash, is_encrypted=False)
                            )
                            # Generate video thumbnail via ffmpeg/OpenCV frame extraction
                            success = await asyncio.to_thread(generate_video_thumbnail, str(target_file), str(thumb_dest))
                            thumb_path = thumb_dest if success else None
                        else:
                            thumb_path, tw, th = await asyncio.to_thread(
                                generate_micro_thumbnail,
                                target_file,
                                file_hash=file_hash,
                                size=1024,
                                force=True,
                            )

                        if thumb_path and Path(thumb_path).exists():
                            update_conn = await get_db_connection()
                            try:
                                await update_conn.execute(
                                    "UPDATE photos SET thumbnail_path = ? WHERE id = ?;",
                                    (to_db_path(Path(thumb_path)), photo_id),
                                )
                                await update_conn.commit()
                            finally:
                                await update_conn.close()
                except Exception as e:
                    logger.error("Failed to regenerate thumbnail for photo %s: %s", photo_id, e)

                thumbnail_regen_state["completed_count"] += 1
                await asyncio.sleep(0.005)

        finally:
            thumbnail_regen_state["is_active"] = False
            thumbnail_regen_state["active_photo_id"] = None
            thumbnail_regen_state["active_filename"] = None


@router.get("", response_model=List[PhotoResponse], status_code=status.HTTP_200_OK)
async def list_photos(
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    year: Optional[str] = None,
    favorite_only: bool = False,
    is_encrypted: bool = False,
) -> List[PhotoResponse]:
    """Retrieves paginated photo items with optional year or favorite filtering."""
    conn = await get_db_connection()
    
    query = f"""
        SELECT {_PHOTO_COLUMNS}
        FROM photos
        WHERE is_encrypted = ? AND trashed_at IS NULL AND {stack_top()}
    """
    params = [1 if is_encrypted else 0]

    if favorite_only:
        query += " AND is_favorite = 1"

    if year == "Undated":
        query += " AND taken_at IS NULL"
    elif year and year != "All Years":
        query += " AND strftime('%Y', taken_at) = ?"
        params.append(year)

    query += f" ORDER BY taken_at DESC, {pair_order()} LIMIT ? OFFSET ?;"
    params.extend([limit, offset])

    async with conn.execute(query, params) as cursor:
        results = [_photo_from_row(row) for row in await cursor.fetchall()]

    await conn.close()
    return results


@router.get("/timeline", response_model=TimelineResponse, status_code=status.HTTP_200_OK)
async def get_photo_timeline() -> TimelineResponse:
    """Returns the whole library (not vault, not trash) as compact rows for the photo grid.

    The grid needs only id, date, shape and type; full details are fetched with
    ``/details`` when a photo is opened (redesign R2: the grid used to load only 500).
    """
    conn = await get_db_connection()
    try:
        async with conn.execute(
            f"""
            SELECT id, taken_at, width, height, mime_type, is_favorite, is_optimized, is_enhanced, ai_kind,
                   duration_seconds, CASE WHEN {PREPARING} THEN 1 ELSE 0 END AS preparing, {PREPARING_STEP} AS prep_step
            FROM photos
            WHERE is_encrypted = 0 AND trashed_at IS NULL AND {stack_top()}
            ORDER BY taken_at DESC, {pair_order()};
            """
        ) as cursor:
            rows = await cursor.fetchall()
    finally:
        await conn.close()
    items = [
        [
            r["id"],
            r["taken_at"],
            r["width"] or 0,
            r["height"] or 0,
            "v" if (r["mime_type"] or "").startswith("video/") else "p",
            (TIMELINE_FAVORITE if r["is_favorite"] else 0)
            | (TIMELINE_OPTIMIZED if r["is_optimized"] else 0)
            | (TIMELINE_ENHANCED if r["is_enhanced"] else 0)
            | (TIMELINE_AI if r["ai_kind"] else 0)
            | (TIMELINE_PREPARING if r["preparing"] else 0)
            | ((r["prep_step"] or 0) << TIMELINE_STEP_SHIFT)
            | _kind_bits(r["ai_kind"]),
            # A video's length in whole seconds (0: unknown or a photo).
            int(round(r["duration_seconds"] or 0)) if (r["mime_type"] or "").startswith("video/") else 0,
        ]
        for r in rows
    ]
    return TimelineResponse(total=len(items), items=items)


@router.get("/details", response_model=List[PhotoResponse], status_code=status.HTTP_200_OK)
async def get_photo_details(ids: str = Query(..., description="Comma-separated photo ids, at most 500")) -> List[PhotoResponse]:
    """Full records for the given library photos, in the order asked (vault and trash excluded)."""
    try:
        wanted = [int(part) for part in ids.split(",") if part.strip()]
    except ValueError:
        raise HTTPException(status_code=400, detail="ids must be comma-separated numbers")
    if not wanted:
        return []
    if len(wanted) > DETAILS_MAX_IDS:
        raise HTTPException(status_code=400, detail=f"At most {DETAILS_MAX_IDS} ids per request")
    conn = await get_db_connection()
    try:
        placeholders = ",".join("?" for _ in wanted)
        async with conn.execute(
            f"SELECT {_PHOTO_COLUMNS} FROM photos WHERE id IN ({placeholders}) AND is_encrypted = 0 AND trashed_at IS NULL;",
            wanted,
        ) as cursor:
            by_id = {row["id"]: _photo_from_row(row) for row in await cursor.fetchall()}
    finally:
        await conn.close()
    return [by_id[i] for i in wanted if i in by_id]


@router.get("/timeline-years", response_model=TimelineYearsResponse, status_code=status.HTTP_200_OK)
async def get_timeline_years() -> TimelineYearsResponse:
    """Returns distinct years that actually have photos, along with photo counts."""
    conn = await get_db_connection()
    try:
        # Total count of active, non-trashed, non-encrypted photos
        async with conn.execute(
            f"SELECT COUNT(*) AS total FROM photos WHERE is_encrypted = 0 AND trashed_at IS NULL AND {stack_top()};"
        ) as cursor:
            row = await cursor.fetchone()
            total_count = row["total"] if row else 0

        # Aggregated photo count grouped by year
        query = f"""
            SELECT
                CASE
                    WHEN taken_at IS NULL OR taken_at = '' THEN 'Undated'
                    ELSE strftime('%Y', taken_at)
                END AS year_label,
                COUNT(*) AS photo_count
            FROM photos
            WHERE is_encrypted = 0 AND trashed_at IS NULL AND {stack_top()}
            GROUP BY year_label
            ORDER BY 
                CASE WHEN year_label = 'Undated' THEN 1 ELSE 0 END ASC,
                year_label DESC;
        """
        async with conn.execute(query) as cursor:
            rows = await cursor.fetchall()
            years = [
                TimelineYearItem(year=row["year_label"], count=row["photo_count"])
                for row in rows
                if row["year_label"]
            ]
    finally:
        await conn.close()

    return TimelineYearsResponse(total_count=total_count, years=years)


class ContextPerson(BaseModel):
    id: int
    name: str
    face_id: Optional[int] = None


class ContextAlbum(BaseModel):
    id: int
    name: str


class PhotoContextResponse(BaseModel):
    """What the viewer's details panel shows besides EXIF: who is in it, where it is, when it came in."""
    people: List[ContextPerson]
    albums: List[ContextAlbum]
    imported_at: Optional[str] = None
    copied_into_library: bool = False
    # T40: the details panel's size choice (Own size / 2K / 4K / 8K).
    width: Optional[int] = None
    height: Optional[int] = None
    original_width: Optional[int] = None
    original_height: Optional[int] = None
    size_choice: Optional[str] = None
    # T47: a size waiting in the AI enlarging queue; the size now was made with AI.
    size_queued: Optional[str] = None
    size_ai: bool = False


@router.get("/{photo_id}/context", response_model=PhotoContextResponse, status_code=status.HTTP_200_OK)
async def get_photo_context(photo_id: int) -> PhotoContextResponse:
    """Named people (with their best face crop in this photo) and library albums for one library photo.

    Vault and trashed photos are refused: their people and albums are not shown outside the vault.
    """
    conn = await get_db_connection()
    try:
        async with conn.execute(
            """SELECT created_at, is_managed, width, height, original_width, original_height, size_choice, size_queued, size_ai
               FROM photos WHERE id = ? AND is_encrypted = 0 AND trashed_at IS NULL;""",
            (photo_id,),
        ) as cursor:
            photo = await cursor.fetchone()
        if not photo:
            raise HTTPException(status_code=404, detail="Photo not found")
        async with conn.execute(
            """
            SELECT p.id, p.name,
                   (SELECT f2.id FROM faces f2
                     WHERE f2.photo_id = ? AND f2.person_id = p.id
                     ORDER BY f2.quality_score DESC, f2.id LIMIT 1) AS face_id
            FROM persons p
            WHERE p.id IN (SELECT person_id FROM faces WHERE photo_id = ? AND person_id IS NOT NULL)
            ORDER BY p.name COLLATE NOCASE;
            """,
            (photo_id, photo_id),
        ) as cursor:
            people = [ContextPerson(id=r["id"], name=r["name"], face_id=r["face_id"]) for r in await cursor.fetchall()]
        async with conn.execute(
            """
            SELECT a.id, a.name FROM albums a
            JOIN photo_album pa ON pa.album_id = a.id
            WHERE pa.photo_id = ? AND COALESCE(a.is_vault, 0) = 0
            ORDER BY a.name COLLATE NOCASE;
            """,
            (photo_id,),
        ) as cursor:
            albums = [ContextAlbum(id=r["id"], name=r["name"]) for r in await cursor.fetchall()]
    finally:
        await conn.close()
    return PhotoContextResponse(
        people=people,
        albums=albums,
        imported_at=photo["created_at"],
        copied_into_library=bool(photo["is_managed"]),
        width=photo["width"],
        height=photo["height"],
        original_width=photo["original_width"],
        original_height=photo["original_height"],
        size_choice=photo["size_choice"],
        size_queued=photo["size_queued"],
        size_ai=bool(photo["size_ai"]),
    )


@router.get("/{photo_id}/thumbnail")
async def get_photo_thumbnail(photo_id: int):
    """Streams the 512px Retina WebP micro-thumbnail for a photo or video."""
    conn = await get_db_connection()
    try:
        async with conn.execute(
            "SELECT filepath, file_hash, thumbnail_path, mime_type, is_encrypted, rotation FROM photos WHERE id = ?;", (photo_id,)
        ) as cursor:
            row = await cursor.fetchone()
    finally:
        await conn.close()

    if not row or not row["thumbnail_path"]:
        raise HTTPException(status_code=404, detail="Thumbnail not found")

    if row["is_encrypted"]:
        raise HTTPException(status_code=403, detail="Encrypted thumbnail requires vault authentication")

    raw_thumb = Path(row["thumbnail_path"])
    thumb_path = raw_thumb if raw_thumb.is_absolute() else (settings.data_dir / raw_thumb)

    is_video = bool(row["mime_type"] and row["mime_type"].startswith("video/"))

    # Auto-upgrade or regenerate if missing or 0 bytes on disk
    if (not thumb_path.exists() or thumb_path.stat().st_size == 0) and row["filepath"]:
        src_path = resolve_media_path(row["filepath"])
        if src_path.exists():
            if is_video:
                from engine.services.video_service import generate_video_thumbnail
                await asyncio.to_thread(generate_video_thumbnail, str(src_path), str(thumb_path))  # H7
            else:
                from engine.services.thumbnail_service import generate_micro_thumbnail
                thumb_path, _, _ = await asyncio.to_thread(  # H7
                    generate_micro_thumbnail, src_path, file_hash=row["file_hash"], size=1024, turn=row["rotation"]
                )

    if not thumb_path.exists() or thumb_path.stat().st_size == 0:
        raise HTTPException(status_code=404, detail="Thumbnail file missing on disk")

    return FileResponse(
        str(thumb_path),
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=604800, stale-while-revalidate=86400"}
    )


_preview_locks: Dict[int, asyncio.Lock] = {}


async def ensure_display_preview(
    photo_id: int, stored_path: Optional[str], file_hash: Optional[str], turn: int = 0
) -> Optional[Path]:
    """The photo's 2560 px viewer preview, made and recorded on first use. None: show the photo itself.

    Never for vault photos (callers check), never changes the photo. ``turn`` is the owner's turn
    (T58): a turned photo always gets one, and it is recorded only while the photo still has it.
    """
    from engine.services import display_preview
    from engine.services.media_paths import resolve_stored_path, to_db_path

    source = resolve_stored_path(stored_path) if stored_path else None
    if source is None or not source.exists():
        return None
    turn = photo_turn.normalize(turn)
    dest = display_preview.preview_path_for(settings.previews_dir, photo_id, file_hash, turn)
    lock = _preview_locks.setdefault(photo_id, asyncio.Lock())
    async with lock:
        try:
            if not dest.exists() and not await asyncio.to_thread(display_preview.make_preview, source, dest, turn):
                return None
        except Exception as err:
            logger.warning("Couldn't make a preview for photo %s: %s", photo_id, err)
            return None
        finally:
            _preview_locks.pop(photo_id, None)
    conn = await get_db_connection()
    try:
        # Only if the photo is still the same file, with the same turn, and still outside the vault.
        await conn.execute(
            "UPDATE photos SET preview_path = ? WHERE id = ? AND is_encrypted = 0 AND COALESCE(file_hash, '') = COALESCE(?, '') "
            "AND COALESCE(rotation, 0) = ?;",
            (to_db_path(dest), photo_id, file_hash, turn),
        )
        await conn.commit()
    finally:
        await conn.close()
    return dest


@router.get("/{photo_id}/preview")
async def get_photo_preview(photo_id: int, request: Request):
    """Streams the display image for Lightbox rendering.

    If an explicit preview file exists, streams it. Otherwise, serves the in-place
    optimized original photo directly with zero overhead.
    """
    conn = await get_db_connection()
    try:
        async with conn.execute(
            "SELECT preview_path, filepath, mime_type, is_encrypted, file_hash, rotation FROM photos WHERE id = ?;", (photo_id,)
        ) as cursor:
            row = await cursor.fetchone()
    finally:
        await conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Photo not found")

    if row["is_encrypted"]:
        raise HTTPException(status_code=403, detail="Encrypted photo requires vault authentication")

    # Seamless fallback to filepath, resolving relative preview path against data_dir
    preview_file = None
    if row["preview_path"]:
        raw_prev = Path(row["preview_path"])
        p_prev = raw_prev if raw_prev.is_absolute() else (settings.data_dir / raw_prev)
        if p_prev.exists():
            preview_file = p_prev

    if not preview_file and (row["mime_type"] or "").startswith("image/"):
        # A8: a 2560 px preview, made once, instead of decoding the 8K photo on every view.
        preview_file = await ensure_display_preview(photo_id, row["filepath"], row["file_hash"], row["rotation"])

    if not preview_file:
        preview_file = resolve_media_path(row["filepath"])

    if not preview_file.exists():
        raise HTTPException(status_code=404, detail="Photo file missing on disk")

    suffix = preview_file.suffix.lower()
    if suffix == ".webp":
        mime = "image/webp"
    elif suffix in (".jpg", ".jpeg"):
        mime = "image/jpeg"
    elif suffix == ".png":
        mime = "image/png"
    else:
        mime = row["mime_type"] or "image/jpeg"

    return _checked_file(request, preview_file, mime, row["file_hash"], "p", row["rotation"])


def _checked_file(request: Request, path: Path, mime: str, file_hash: Optional[str], kind: str, turn: object = 0) -> Response:
    """The viewer's image, which the browser keeps but checks each time (T47): a size change or the
    AI enlarging queue writes a new file for the same address, and a turn (T58) a new picture.
    Unchanged (same file hash and turn) answers 304 at once, without the file."""
    headers = {"Cache-Control": "no-cache"}
    if file_hash:
        t = photo_turn.normalize(turn)
        turn_tag = f"-r{t}" if t else ""
        etag = f'"{file_hash[:32]}-{kind}{turn_tag}"'
        headers["ETag"] = etag
        if request.headers.get("if-none-match") == etag:
            return Response(status_code=304, headers=headers)
    return FileResponse(str(path), media_type=mime, headers=headers)


@router.get("/{photo_id}/original")
async def get_photo_original(photo_id: int, request: Request):
    """Streams the pristine, unenhanced original photo for Before/After comparison."""
    conn = await get_db_connection()
    try:
        async with conn.execute(
            "SELECT filepath, mime_type, is_encrypted, file_hash, rotation FROM photos WHERE id = ?;", (photo_id,)
        ) as cursor:
            row = await cursor.fetchone()
    finally:
        await conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Photo not found")

    if row["is_encrypted"]:
        raise HTTPException(status_code=403, detail="Encrypted photo requires vault authentication")

    src_file = resolve_media_path(row["filepath"])
    if not src_file.exists():
        raise HTTPException(status_code=404, detail="Original photo file missing on disk")

    turn = photo_turn.normalize(row["rotation"])
    if turn and (row["mime_type"] or "").startswith("image/"):
        # T58: the file itself isn't turned; zooming into a turned photo shows a turned copy.
        turned_full = await _turned_full_copy(photo_id, src_file, row["file_hash"], turn)
        if turned_full is not None:
            return _checked_file(request, turned_full, "image/jpeg", row["file_hash"], "o", turn)
    return _checked_file(request, src_file, row["mime_type"] or "image/jpeg", row["file_hash"], "o", turn)


async def _turned_full_copy(photo_id: int, source: Path, file_hash: Optional[str], turn: int) -> Optional[Path]:
    """The full-size turned copy of a turned photo (T58), made once next to its preview.

    None if it can't be made (the caller then shows the file as it is).
    """
    from engine.services import display_preview

    dest = display_preview.full_path_for(display_preview.preview_path_for(settings.previews_dir, photo_id, file_hash, turn))
    if dest.exists():
        return dest
    lock = _preview_locks.setdefault(-photo_id, asyncio.Lock())  # Its own lock: not the preview's.
    async with lock:
        try:
            if not dest.exists():
                await asyncio.to_thread(display_preview.make_turned_full, source, dest, turn)  # H7
        except Exception as err:
            logger.warning("Couldn't make the turned full-size copy of photo %s: %s", photo_id, err)
            return None
        finally:
            _preview_locks.pop(-photo_id, None)
    return dest


# T28: the long edge of a print-ready copy (8K: 7680 px, about 65 x 43 cm at 300 DPI).
PRINT_LONG_EDGE = 7680


def _print_upscale(img):
    """Brings a photo below 8K to exactly 8K for printing (T28, owner 2026-11-21).

    Real-ESRGAN (AI) first: crisper edges and no enlarged noise or JPEG blocks, which matter on
    a large print; about 40 s on a CPU, which is fine for a print made on request. The library's
    own enhancement stays the fast resize. If the model can't be used, the fast resize is used, so
    a print copy is always made.
    """
    from PIL import Image

    from engine.services.super_resolution_service import enhance_pixels

    try:
        from engine.services.neural_sr_service import neural_upscale

        up = neural_upscale(img)
    except Exception as err:  # Model missing or ONNX failure: still make the print.
        logger.warning("Print copy: Real-ESRGAN unavailable (%s); using the standard resize.", err)
        return enhance_pixels(img, PRINT_LONG_EDGE)
    scale = PRINT_LONG_EDGE / max(up.size)
    if abs(scale - 1) > 0.001:
        up = up.resize((max(1, round(up.width * scale)), max(1, round(up.height * scale))), Image.Resampling.LANCZOS)
    return up


@router.get("/{photo_id}/download")
async def download_photo(photo_id: int, mode: str = Query("original", pattern="^(original|studio_print)$")):
    """Streams the photo file as an attachment download to the client machine.

    If mode == 'studio_print', converts the photo to a 300 DPI studio master
    with full 4:4:4 chroma subsampling (no color compression) and embedded
    JFIF/EXIF print headers for professional photo lab RIP systems.
    """
    conn = await get_db_connection()
    try:
        async with conn.execute(
            "SELECT filepath, mime_type, is_encrypted, filename, file_hash, rotation FROM photos WHERE id = ?;",
            (photo_id,),
        ) as cursor:
            row = await cursor.fetchone()
    finally:
        await conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Photo not found")

    if row["is_encrypted"]:
        raise HTTPException(status_code=403, detail="Encrypted photo requires vault authentication")

    src_file = resolve_media_path(row["filepath"])
    if not src_file.exists():
        raise HTTPException(status_code=404, detail="Photo file missing on disk")
    turn = photo_turn.normalize(row["rotation"])

    if mode == "studio_print":
        import os
        import time as _time
        from PIL import Image
        from starlette.background import BackgroundTask

        from engine.services import cpu_budget
        stem = src_file.stem
        dl_filename = f"{stem}_print_8k_300dpi.jpg"

        # T28 (owner, 2026-11-21): the print copy is made at 8K, so prints are crisp even when the
        # library keeps the photo at 4K. Its temporary file stays in the library (never the PC's
        # own temp folder) and is removed after the download; leftovers from a crash an hour later.
        temp_dir = settings.data_dir / "tmp"
        temp_dir.mkdir(parents=True, exist_ok=True)
        for old in temp_dir.glob("securephotos_print_*.jpg"):
            try:
                if _time.time() - old.stat().st_mtime > 3600:
                    old.unlink()
            except OSError:
                pass
        temp_print = temp_dir / f"securephotos_print_{photo_id}_{os.getpid()}_{int(_time.time())}.jpg"

        def _write_studio_print() -> None:  # H7: image work runs off the event loop.
            with Image.open(src_file) as img:
                exif = img.getexif()
                img = photo_turn.upright(img, turn)  # T58: the owner's turn too.
                img = img.convert("RGB")
            if 0x0112 in exif:
                exif[0x0112] = 1  # The pixels are upright now.
            if max(img.size) < PRINT_LONG_EDGE:
                img = _print_upscale(img)
            save_kwargs = {
                "format": "JPEG",
                "quality": 95,
                "subsampling": 0,  # 4:4:4 full colour, no chroma bleeding
                "dpi": (300, 300),  # 300 DPI header for photo lab software
                "optimize": True,
            }
            if len(exif):
                save_kwargs["exif"] = exif.tobytes()
            img.save(temp_print, **save_kwargs)

        # What the user asked for goes ahead of automatic work, one heavy job at a time.
        async with cpu_budget.heavy(cpu_budget.USER, f"print:{photo_id}"):
            await asyncio.to_thread(_write_studio_print)

        def cleanup_temp():
            try:
                if temp_print.exists():
                    temp_print.unlink()
            except OSError:
                pass

        return FileResponse(
            str(temp_print),
            media_type="image/jpeg",
            filename=dl_filename,
            headers={
                "Content-Disposition": f'attachment; filename="{dl_filename}"',
                "X-Print-DPI": "300",
            },
            background=BackgroundTask(cleanup_temp),
        )

    if turn and (row["mime_type"] or "").startswith("image/"):
        # T58: a turned photo downloads turned (the library's file itself isn't).
        turned_full = await _turned_full_copy(photo_id, src_file, row["file_hash"], turn)
        if turned_full is not None:
            dl_filename = f"{Path(row['filename'] or src_file.name).stem}.jpg"
            return FileResponse(
                str(turned_full),
                media_type="image/jpeg",
                filename=dl_filename,
                headers={"Content-Disposition": f'attachment; filename="{dl_filename}"'},
            )

    mime = row["mime_type"] or "image/jpeg"
    dl_filename = row["filename"] or src_file.name
    return FileResponse(
        str(src_file),
        media_type=mime,
        filename=dl_filename,
        headers={"Content-Disposition": f'attachment; filename="{dl_filename}"'},
    )



@router.post("/{photo_id}/neural-enhance", status_code=status.HTTP_200_OK)
async def trigger_neural_enhancement(photo_id: int):
    """Executes on-demand neural Real-ESRGAN texture synthesis for a photo."""
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT filepath, preview_path, is_encrypted FROM photos WHERE id = ?;", (photo_id,)) as cursor:
            row = await cursor.fetchone()
    finally:
        await conn.close()

    if not row:
        raise HTTPException(status_code=404, detail="Photo not found")

    if row["is_encrypted"]:
        raise HTTPException(status_code=403, detail="Encrypted photo requires vault authentication")

    src_file = resolve_media_path(row["filepath"])
    if not src_file.exists():
        raise HTTPException(status_code=404, detail="Original photo file missing")

    from engine.config import settings
    from engine.services.neural_sr_service import neural_enhance_image

    neural_dir = settings.data_dir / "previews"
    neural_dest = neural_dir / f"{photo_id}_neural.webp"

    try:
        loop = asyncio.get_running_loop()
        out_path, w, h, sz = await loop.run_in_executor(
            None,
            neural_enhance_image,
            src_file,
            neural_dest,
        )
        return {
            "status": "ok",
            "photo_id": photo_id,
            "neural_preview_url": f"/api/photos/{photo_id}/neural-preview",
            "width": w,
            "height": h,
            "size": sz,
        }
    except Exception as err:
        logger.error(f"Neural enhancement failed for photo {photo_id}: {err}")
        raise HTTPException(status_code=500, detail=f"Neural enhancement error: {str(err)}")


@router.get("/{photo_id}/neural-preview")
async def get_neural_preview(photo_id: int):
    """Streams the neural-reconstructed high-frequency texture proxy."""
    from engine.config import settings
    neural_path = settings.data_dir / "previews" / f"{photo_id}_neural.webp"
    if not neural_path.exists():
        raise HTTPException(status_code=404, detail="Neural preview not generated yet")

    return FileResponse(
        str(neural_path),
        media_type="image/webp",
        headers={"Cache-Control": "public, max-age=86400"}
    )


class TurnRequest(BaseModel):
    """T58: a quarter turn, "right" (clockwise) or "left"."""
    direction: Literal["left", "right"]


class BatchTurnRequest(BaseModel):
    photo_ids: List[int]
    direction: Literal["left", "right"]


# Why a photo can't be turned, in the owner's words.
_TURN_REFUSALS = {
    "video": (400, "Videos can't be turned."),
    "vault": (403, "Photos in the vault can't be turned."),
    "trash": (400, "This photo is in Trash. Restore it first."),
    "missing": (404, "This photo's file isn't on this computer."),
    "busy": (409, "This photo was just turned. Try again."),
}


@router.post("/{photo_id}/turn", status_code=status.HTTP_200_OK)
async def turn_photo(photo_id: int, payload: TurnRequest) -> Dict[str, Any]:
    """Turns a photo a quarter and remembers it (T58); the library's file isn't changed."""
    from engine.services import turn_service

    try:
        result = await turn_service.turn_photo(photo_id, payload.direction)
    except turn_service.TurnRefused as refused:
        code, message = _TURN_REFUSALS.get(refused.reason, (400, "This photo can't be turned."))
        raise HTTPException(status_code=code, detail=message)
    if result is None:
        raise HTTPException(status_code=404, detail="Photo not found")
    return result


@router.post("/batch-turn", status_code=status.HTTP_200_OK)
async def turn_photos(payload: BatchTurnRequest) -> Dict[str, Any]:
    """Turns several photos a quarter (T58); those that can't be turned are counted as skipped."""
    from engine.services import turn_service

    return await turn_service.turn_photos(payload.photo_ids[:1000], payload.direction)


@router.get("/focus", status_code=status.HTTP_200_OK)
async def photo_focus_points() -> Dict[str, Any]:
    """Where to aim when each photo with faces is cropped (T59): ``[[id, x, y], ...]``, 0 to 1.

    Photos without faces aren't listed; the app then leans the crop a little to the top.
    """
    from engine.services import photo_focus

    conn = await get_db_connection()
    try:
        points = await photo_focus.focus_points(conn)
    finally:
        await conn.close()
    return {"points": [[pid, round(x, 3), round(y, 3)] for pid, (x, y) in points.items()]}


@router.post("/{photo_id}/toggle-favorite", status_code=status.HTTP_200_OK)
async def toggle_photo_favorite(photo_id: int) -> dict:
    """Toggles the favorite (liked) state of a photo."""
    conn = await get_db_connection()
    try:
        cursor = await conn.execute(
            "UPDATE photos SET is_favorite = NOT is_favorite WHERE id = ? RETURNING is_favorite;",
            (photo_id,),
        )
        row = await cursor.fetchone()
        await conn.commit()
        if not row:
            raise HTTPException(status_code=404, detail="Photo not found")
        return {"status": "ok", "photo_id": photo_id, "is_favorite": bool(row["is_favorite"])}
    finally:
        await conn.close()


@router.delete("/{photo_id}", status_code=status.HTTP_200_OK)
async def delete_photo(photo_id: int) -> dict:
    """Soft-deletes a photo by moving it to the trash."""
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT id, trashed_at FROM photos WHERE id = ?;", (photo_id,)) as cursor:
            row = await cursor.fetchone()

        if not row:
            raise HTTPException(status_code=404, detail="Photo not found")

        if row["trashed_at"] is not None:
            return {"status": "ok", "photo_id": photo_id, "already_trashed": True}

        # The tile stands for the whole group: its original and improved copies go too.
        group = await with_versions(conn, [photo_id])
        marks = ",".join("?" * len(group))
        await conn.execute(
            f"UPDATE photos SET trashed_at = CURRENT_TIMESTAMP WHERE id IN ({marks}) AND trashed_at IS NULL;", group
        )
        await conn.execute(f"DELETE FROM video_processing_queue WHERE photo_id IN ({marks});", group)
        await conn.commit()
    finally:
        await conn.close()

    return {"status": "ok", "photo_id": photo_id}


@router.post("/batch-trash", response_model=BatchTrashResponse, status_code=status.HTTP_200_OK)
async def batch_trash_photos(payload: BatchTrashRequest) -> BatchTrashResponse:
    """Soft-deletes multiple photos to the trash atomically."""
    if not payload.photo_ids:
        return BatchTrashResponse(status="ok", trashed_count=0)

    conn = await get_db_connection()
    try:
        # Each tile stands for its whole group: originals and improved copies go together.
        ids = await with_versions(conn, payload.photo_ids)
        placeholders = ",".join("?" for _ in ids)
        cursor = await conn.execute(
            f"UPDATE photos SET trashed_at = CURRENT_TIMESTAMP WHERE id IN ({placeholders}) AND trashed_at IS NULL;",
            ids,
        )
        trashed_count = cursor.rowcount
        await conn.execute(f"DELETE FROM video_processing_queue WHERE photo_id IN ({placeholders});", ids)
        await conn.commit()
    finally:
        await conn.close()

    return BatchTrashResponse(status="ok", trashed_count=trashed_count)


@router.post("/{photo_id}/favorite", status_code=status.HTTP_200_OK)
async def toggle_favorite(photo_id: int) -> dict:
    """Toggles the favorite star status of a photo."""
    conn = await get_db_connection()
    await conn.execute("UPDATE photos SET is_favorite = NOT is_favorite WHERE id = ?;", (photo_id,))
    await conn.commit()
    await conn.close()
    return {"status": "ok", "photo_id": photo_id}


@router.get("/optimization-progress", response_model=OptimizationProgressResponse, status_code=status.HTTP_200_OK)
async def get_optimization_progress() -> OptimizationProgressResponse:
    """Returns the real-time background optimization state."""
    return OptimizationProgressResponse(**optimization_state)


@router.post("/start-optimization", status_code=status.HTTP_202_ACCEPTED)
async def trigger_optimization(background_tasks: BackgroundTasks) -> dict:
    """Triggers background 8K ULTRA optimization pass for all unoptimized photos."""
    background_tasks.add_task(run_background_optimization)
    return {"status": "started"}


@router.get("/preparing", status_code=status.HTTP_200_OK)
async def get_preparing_progress() -> dict:
    """The after-import process (P1): what it is doing and how many photos still wait per step."""
    from engine.services import after_import

    counts = await after_import.counts()
    conn = await get_db_connection()
    try:
        async with conn.execute(f"SELECT COUNT(*) FROM photos WHERE trashed_at IS NULL AND {PREPARING};") as cursor:
            preparing_total = (await cursor.fetchone())[0]
    finally:
        await conn.close()
    return {
        "active": bool(after_import.state["active"]),
        "step": after_import.state["step"],
        "photo_id": after_import.state["photo_id"],
        "paused_reason": after_import.state["paused_reason"],
        **counts,
        # P4: photos with any step left (8K included), and the last import's summary when ready.
        "preparing_total": int(preparing_total),
        "import_summary": await after_import.import_summary(),
    }


@router.post("/regenerate-thumbnails", status_code=status.HTTP_202_ACCEPTED)
async def trigger_thumbnail_regeneration(background_tasks: BackgroundTasks) -> dict:
    """Triggers background regeneration of all library thumbnails to 512px Retina resolution."""
    background_tasks.add_task(run_background_thumbnail_regeneration)
    return {"status": "started"}


@router.get("/thumbnail-regeneration-progress", status_code=status.HTTP_200_OK)
async def get_thumbnail_regeneration_progress() -> dict:
    """Returns the real-time background thumbnail regeneration state."""
    return thumbnail_regen_state



VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".avi", ".webm"}
DOCUMENT_EXTENSIONS = {".pdf"}


def _usable_import_path(raw: Optional[str]) -> Optional[Path]:
    """A path the user picked, or None. Only full paths count: an empty or relative one would
    mean "the folder the engine runs from" (2026-11-21: an empty path imported the whole working
    folder; in the installed app that could be any folder on the computer)."""
    text = (raw or "").strip()
    if not text:
        return None
    path = Path(text)
    if not path.is_absolute():
        logger.warning("Ignoring an import path that isn't a full path: %r", text)
        return None
    return path


def _collect_import_files(source_directory: Optional[str], file_paths: Optional[List[str]]) -> tuple[List[Path], int, bool]:
    """(supported files, number of unsupported files, whether anything was found at all).

    Shared by the import and its preview so both count the same files. Runs in a thread:
    walking a large folder must not block the engine.
    """
    from engine.services.ingestion_service import SUPPORTED_EXTENSIONS

    found: List[Path] = []
    # P4 ("Add more"): file_paths may also hold folders (several places in one import); a file
    # picked twice (on its own and inside a chosen folder) is counted and imported once.
    for fp in file_paths or []:
        path = _usable_import_path(fp)
        if path is None:
            continue
        if path.exists() and path.is_file():
            found.append(path)
        elif path.exists() and path.is_dir():
            found.extend(child for child in path.rglob("*") if child.is_file())
        else:
            logger.warning("Specified file path could not be located on disk: %s", fp)
    source_dir = _usable_import_path(source_directory) if source_directory else None
    if source_dir is not None:
        if source_dir.exists() and source_dir.is_dir():
            found.extend(path for path in source_dir.rglob("*") if path.is_file())
    seen: set = set()
    unique: List[Path] = []
    for path in found:
        key = os.path.normcase(str(path.resolve()))
        if key not in seen:
            seen.add(key)
            unique.append(path)
    found = unique
    supported = [path for path in found if path.suffix.lower() in SUPPORTED_EXTENSIONS]
    return supported, len(found) - len(supported), bool(found)


@router.post("/import-preview", response_model=ImportPreviewResponse, status_code=status.HTTP_200_OK)
async def preview_import(payload: ImportPreviewRequest) -> ImportPreviewResponse:
    """Counts what an import would bring in, and how many files are already in the library.

    Only files whose size matches a library photo are hashed, so a folder of new photos
    is counted without reading every byte.
    """
    from engine.services.thumbnail_service import calculate_file_hash

    files, unsupported, found_any = await asyncio.to_thread(_collect_import_files, payload.source_directory, payload.file_paths)
    if not found_any:
        raise HTTPException(status_code=400, detail="Nothing was found at that location.")

    sizes = await asyncio.to_thread(lambda: {path: path.stat().st_size for path in files})
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT DISTINCT file_size FROM photos UNION SELECT DISTINCT original_file_size FROM photos;") as cursor:
            library_sizes = {row[0] for row in await cursor.fetchall() if row[0]}
        already = 0
        for path, size in sizes.items():
            if size not in library_sizes:
                continue
            digest = await asyncio.to_thread(calculate_file_hash, path)
            async with conn.execute(
                "SELECT 1 FROM photos WHERE file_hash = ? OR original_file_hash = ? LIMIT 1;", (digest, digest)
            ) as cursor:
                if await cursor.fetchone():
                    already += 1
    finally:
        await conn.close()

    videos = sum(1 for path in files if path.suffix.lower() in VIDEO_EXTENSIONS)
    documents = sum(1 for path in files if path.suffix.lower() in DOCUMENT_EXTENSIONS)
    sources = (1 if payload.source_directory else 0) + len(payload.file_paths or [])
    folders = [p for p in (payload.file_paths or []) if Path(p).is_dir()]
    if payload.source_directory and not payload.file_paths:
        name, is_folder = Path(payload.source_directory).name or payload.source_directory, True
    elif len(folders) == 1 and sources == 1:
        name, is_folder = Path(folders[0]).name or folders[0], True
    elif folders:  # P4: several places chosen with "Add more".
        name, is_folder = f"{sources} places", True
    elif len(files) == 1:
        name, is_folder = files[0].name, False
    else:
        name, is_folder = f"{len(files)} files", False
    return ImportPreviewResponse(
        name=name,
        is_folder=is_folder,
        photos=len(files) - videos - documents,
        videos=videos,
        documents=documents,
        total_bytes=sum(sizes.values()),
        already_in_library=already,
        to_import=len(files) - already,
        unsupported=unsupported,
    )


# Real-time background media ingestion progress state
import_progress_state: Dict[str, Any] = {
    "is_active": False,
    "started_at": None,
    "cancel_requested": False,
    "total_count": 0,
    "completed_count": 0,
    "current_filename": "",
    "album_id": None,
    "album_name": None,
    "imported": 0,
    "skipped": 0,
    "failed": 0,
    # Importing into an album: how many have been added to it so far (T56).
    "album_linked": 0,
}

# At most this many unreadable file names are reported back after an import.
MAX_FAILED_NAMES = 20


async def _add_to_album_now(conn: Any, album_id: int, photo_id: int) -> bool:
    """Adds one just-imported photo to the album and saves it straight away (T56).

    The album then fills while the import runs, instead of all at once at the end. The first
    photo becomes the cover of an album that has none.

    Returns:
        True when the photo is new in the album, False when it was already there.
    """
    cur = await conn.execute(
        "INSERT OR IGNORE INTO photo_album (photo_id, album_id) VALUES (?, ?);",
        (photo_id, album_id),
    )
    added = cur.rowcount > 0
    await conn.execute(
        "UPDATE albums SET cover_photo_id = ? WHERE id = ? AND cover_photo_id IS NULL;",
        (photo_id, album_id),
    )
    await conn.commit()
    return added


@router.get("/import-progress")
async def get_import_progress() -> Dict[str, Any]:
    """Returns real-time background media ingestion progress and active telemetry."""
    return import_progress_state


@router.post("/import/cancel", status_code=status.HTTP_200_OK)
async def cancel_import() -> dict:
    """Stop import: the running import finishes the file it is on and stops.

    Photos already imported stay. When moving, each original is removed only after its copy
    is verified, so stopping never loses a file.
    """
    if not import_progress_state["is_active"]:
        return {"status": "idle"}
    import_progress_state["cancel_requested"] = True
    return {"status": "stopping"}


@router.post("/import", response_model=ImportResponse, status_code=status.HTTP_201_CREATED)
async def import_folder(payload: ImportRequest, background_tasks: BackgroundTasks) -> ImportResponse:
    """Recursively ingests media files from a directory or specific file paths into the library.

    Imports run one batch at a time (H7): a second import waits for the first.
    """
    from engine.services.work_queues import imports

    async with imports():
        return await _import_batch(payload, background_tasks)


async def _import_batch(payload: ImportRequest, background_tasks: BackgroundTasks) -> ImportResponse:
    files_to_process, unsupported, found_any = await asyncio.to_thread(
        _collect_import_files, payload.source_directory, payload.file_paths
    )

    if not found_any:
        if payload.file_paths and not payload.source_directory:
            raise HTTPException(
                status_code=400,
                detail="Selected file paths could not be located on disk. Ensure absolute filesystem paths are provided.",
            )
        raise HTTPException(status_code=400, detail="No valid media files or source directory provided")
    if not files_to_process:
        raise HTTPException(status_code=400, detail="No photos or videos were found there.")
    if payload.into_vault:
        from engine.api.vault import get_active_mvk

        get_active_mvk()  # The vault must be open to add to it (refuses with 403 otherwise).

    conn = await get_db_connection()
    total_found = len(files_to_process)
    imported = 0
    skipped = 0
    failed = 0
    imported_photo_ids: List[int] = []
    failed_names: List[str] = []

    album_name = None
    # Photos go into the album as they come in (T56), while the album exists.
    linking_to_album = False
    if payload.album_id:
        try:
            async with conn.execute("SELECT name FROM albums WHERE id = ?;", (payload.album_id,)) as a_cur:
                a_row = await a_cur.fetchone()
                if a_row:
                    album_name = a_row["name"]
                    linking_to_album = True
        except Exception as e:
            # Only the progress label needs the name; the import itself goes on.
            logger.warning("Could not read the album name for import progress: %s", e)

    global import_progress_state
    import_progress_state.update({
        "is_active": True,
        "started_at": time.time(),
        "cancel_requested": False,
        "total_count": total_found,
        "completed_count": 0,
        "current_filename": files_to_process[0].name if files_to_process else "",
        "album_id": payload.album_id,
        "album_name": album_name,
        "imported": 0,
        "skipped": 0,
        "failed": 0,
        "album_linked": 0,
    })

    album_linked_count = 0
    cancelled = False
    stopped_reason: Optional[str] = None
    added_to_vault = 0
    try:
        for idx, file_path in enumerate(files_to_process):
            if import_progress_state["cancel_requested"]:
                cancelled = True
                logger.info("Import stopped by the owner after %d of %d files.", idx, total_found)
                break
            import_progress_state["current_filename"] = file_path.name
            if payload.into_vault:
                from engine.api.vault import peek_active_mvk
                from engine.services import vault_import

                try:
                    outcome = await vault_import.import_one(conn, file_path, peek_active_mvk(), payload.delete_source)
                except vault_import.VaultLockedError:
                    cancelled, stopped_reason = True, "vault_locked"
                    logger.info("The vault locked during an import; stopped after %d of %d files.", idx, total_found)
                    break
                except Exception as err:
                    logger.error("Failed to add %s to the vault: %s", file_path.name, err, exc_info=True)
                    outcome = vault_import.FAILED
                if outcome == vault_import.ADDED:
                    imported += 1
                    added_to_vault += 1
                elif outcome == vault_import.FAILED:
                    failed += 1
                    if len(failed_names) < MAX_FAILED_NAMES:
                        failed_names.append(file_path.name)
                else:
                    skipped += 1
                import_progress_state.update(imported=imported, skipped=skipped, failed=failed, completed_count=idx + 1)
                await asyncio.sleep(0)
                continue
            try:
                res = await ingest_single_photo(
                    conn,
                    file_path,
                    mode=payload.mode,
                    delete_source=payload.delete_source,
                    return_is_new=True,
                )
                photo_id, is_new = res
                if photo_id:
                    if is_new:
                        imported += 1
                        imported_photo_ids.append(photo_id)
                        import_progress_state["imported"] = imported
                    else:
                        # Already in the library: it still goes into the album.
                        skipped += 1
                        import_progress_state["skipped"] = skipped
                    if linking_to_album:
                        try:
                            if await _add_to_album_now(conn, payload.album_id, photo_id):
                                album_linked_count += 1
                                import_progress_state["album_linked"] = album_linked_count
                        except Exception as album_err:  # noqa: BLE001 - the photo itself is safely imported
                            # Most likely the album was deleted during the import: stop adding to it.
                            linking_to_album = False
                            await conn.rollback()
                            logger.warning("Stopped adding imported photos to album %s: %s", payload.album_id, album_err)
                else:
                    skipped += 1
                    import_progress_state["skipped"] = skipped
            except Exception as err:
                logger.error("Failed to ingest %s: %s", file_path, err, exc_info=True)
                failed += 1
                import_progress_state["failed"] = failed
                if len(failed_names) < MAX_FAILED_NAMES:
                    failed_names.append(file_path.name)
            finally:
                import_progress_state["completed_count"] = idx + 1
                # Cooperative yield to allow concurrent /import-progress polling requests
                await asyncio.sleep(0)

    finally:
        import_progress_state["is_active"] = False
        import_progress_state["cancel_requested"] = False
        await conn.close()

    if added_to_vault:
        from engine.api.vault import _start_vault_enhancement

        _start_vault_enhancement()  # 8K for vault photos, while the vault is open (C7).
    if imported > 0 and not payload.into_vault:
        # The after-import process: text, faces, the old-photo rules (Settings → Old photos),
        # then 8K, which it starts itself once a photo's earlier steps are done.
        from engine.services import after_import

        after_import.remember_import(imported_photo_ids)  # For the summary once it's ready (P4).
        after_import.wake()

    return ImportResponse(
        total_found=total_found,
        imported=imported,
        skipped=skipped,
        failed=failed,
        imported_photo_ids=imported_photo_ids,
        album_linked_count=album_linked_count,
        cancelled=cancelled,
        unsupported=unsupported,
        stopped_reason=stopped_reason,
        failed_names=failed_names,
    )
