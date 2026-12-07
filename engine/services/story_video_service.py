"""Story videos to download (T52, owner 2026-11-29).

A story becomes an MP4 the way the player shows it: each photo for the mood's time (3.5 to 5.5 s,
as in StoryPlayerModal), a slow zoom (in, then out, taking turns), a one-second cross-fade, and
the story's music fading in at the start and out at the end. Measured on the owner's laptop
(Ryzen 7 5700U): FFmpeg takes about 28 s for a 12-photo, 55 s story at 1080p with the smooth
zoom (18 s with the old zoompan, 2026-12-06).

- Each photo is first laid out on a 16:9 frame (Pillow): wide photos fill it; others are shown
  whole over a blurred, darker copy of themselves, so tall phone photos keep their heads. A
  video in a story shows its preview picture.
- Only photos still in the library are used (not in Trash or the vault), at most MAX_PHOTOS.
- The video is kept in the library (``exports/stories``) and reused until the story's photos or
  its song or mood change; it is deleted with the story (``stories.rendered_video_path``).
- Its music is the story's song (``music_service.story_track``): the one the player plays and
  the person can change in the player's song menu.
- It takes the one heavy-work slot as work the user asked for (``cpu_budget.USER``) and runs
  below normal priority on half the cores, like the other video work.
"""

import asyncio
import hashlib
import json
import logging
import os
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from PIL import Image, ImageEnhance, ImageFilter, ImageOps

from engine.config import settings
from engine.database import get_db_connection
from engine.services import cpu_budget, photo_focus, photo_turn
from engine.services.media_paths import resolve_stored_path, to_db_path
from engine.services.music_service import story_track
from engine.services.video_runtime import get_ffmpeg_path

logger = logging.getLogger("securephotos.story_video")

# Seconds each photo shows, by mood (the same as the player's getSlidePacing).
SECONDS_BY_MOOD = {"upbeat": 3.5, "nostalgic": 5.5, "acoustic": 4.5, "cinematic": 5.0}
DEFAULT_SECONDS = 4.5
FADE = 1.0
FPS = 30
OUT_W, OUT_H = 1920, 1080
# Frames are laid out 10% bigger than the video, so the slow zoom never runs out of picture.
ZOOM = 1.10
FRAME_W, FRAME_H = int(OUT_W * ZOOM), int(OUT_H * ZOOM)
# Wide enough to fill the frame (a little is cropped); narrower photos go over a blurred copy.
FILL_ASPECT = 1.5
MAX_PHOTOS = 40
# Changes whenever the look of the video changes, so videos made before are made again.
RENDER_VERSION = "2"

# A story's photo is used only while it is in the library (as in engine/api/stories.py).
_SHOWN = "p.trashed_at IS NULL AND COALESCE(p.is_encrypted, 0) = 0"

# What each story's video is doing: {"state": "waiting" | "making" | "ready" | "failed", "progress": 0..1}.
_jobs: Dict[int, Dict[str, Any]] = {}


def seconds_for(mood: Optional[str]) -> float:
    return SECONDS_BY_MOOD.get(mood or "", DEFAULT_SECONDS)


def video_length(photos: int, seconds: float) -> float:
    """Length of the video: every photo shows for ``seconds``, the last one also during the fade."""
    return photos * seconds + FADE


def compose_frame(source: Path, dest: Path, turn: int = 0, focus: Optional[Tuple[float, float]] = None) -> None:
    """Lays a photo out on a FRAME_W x FRAME_H frame and saves it as a JPEG.

    ``turn`` is the owner's turn (T58) when ``source`` is the photo's own file; ``focus`` (T59) is
    where a wide photo is cut to fill the frame, so heads stay in.
    """
    with Image.open(source) as raw:
        img = photo_turn.upright(raw, turn).convert("RGB")
    if img.width / max(img.height, 1) >= FILL_ASPECT:
        frame = ImageOps.fit(img, (FRAME_W, FRAME_H), Image.Resampling.LANCZOS, centering=photo_focus.centering(focus))
    else:
        # Blurred background made small first: the same look, many times faster.
        small = ImageOps.fit(img, (FRAME_W // 8, FRAME_H // 8), Image.Resampling.BILINEAR)
        small = small.filter(ImageFilter.GaussianBlur(6))
        frame = ImageEnhance.Brightness(small.resize((FRAME_W, FRAME_H), Image.Resampling.BILINEAR)).enhance(0.55)
        fg = img.copy()
        fg.thumbnail((FRAME_W, FRAME_H), Image.Resampling.LANCZOS)
        frame.paste(fg, ((FRAME_W - fg.width) // 2, (FRAME_H - fg.height) // 2))
    frame.save(dest, "JPEG", quality=92)


def _zoom_filter(zoom_in: bool, frame_count: int) -> str:
    """The slow zoom (in, or out) over ``frame_count`` frames, centred on the photo.

    Done with ``perspective``, which places the picture at fractions of a pixel. FFmpeg's
    zoompan cuts on whole pixels, so its zoom moved in uneven steps and the video shook
    (owner, 2026-12-06)."""
    share = f"on/{frame_count - 1}"
    zoom = f"(1+{ZOOM - 1:.3f}*{share})" if zoom_in else f"({ZOOM:.3f}-{ZOOM - 1:.3f}*{share})"
    left, right = f"W/2-W/(2*{zoom})", f"W/2+W/(2*{zoom})"
    top, bottom = f"H/2-H/(2*{zoom})", f"H/2+H/(2*{zoom})"
    corners = {"x0": left, "y0": top, "x1": right, "y1": top, "x2": left, "y2": bottom, "x3": right, "y3": bottom}
    return "perspective=" + ":".join(f"{k}='{v}'" for k, v in corners.items()) + ":interpolation=linear:eval=frame"


def build_ffmpeg_args(ffmpeg: str, frames: List[Path], seconds: float, music: Optional[Path], out: Path, threads: int) -> List[str]:
    """The FFmpeg command for a story video made of ``frames`` (see the module docstring)."""
    total = video_length(len(frames), seconds)
    frame_count = int(round((seconds + FADE) * FPS))
    args = [ffmpeg, "-y", "-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-threads", str(threads)]
    for frame in frames:
        # Read once; the loop filter below repeats it for all of the photo's frames.
        args += ["-i", str(frame)]
    if music is not None:
        args += ["-stream_loop", "-1", "-i", str(music)]
    parts = []
    for i in range(len(frames)):
        parts.append(
            f"[{i}:v]loop=loop={frame_count - 1}:size=1:start=0,setpts=N/({FPS}*TB),"
            f"{_zoom_filter(i % 2 == 0, frame_count)},scale={OUT_W}:{OUT_H}:flags=bicubic,"
            f"setsar=1,format=yuv420p[v{i}]"
        )
    last = "v0"
    for i in range(1, len(frames)):
        parts.append(f"[{last}][v{i}]xfade=transition=fade:duration={FADE}:offset={i * seconds:.3f}[x{i}]")
        last = f"x{i}"
    maps = ["-map", f"[{last}]"]
    if music is not None:
        parts.append(
            f"[{len(frames)}:a]atrim=0:{total:.3f},asetpts=N/SR/TB,"
            f"afade=t=in:d=1,afade=t=out:st={max(total - 2, 0):.3f}:d=2[a]"
        )
        maps += ["-map", "[a]", "-c:a", "aac", "-b:a", "160k"]
    else:
        maps += ["-an"]
    return args + [
        "-filter_complex", ";".join(parts), *maps,
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-r", str(FPS),
        "-movflags", "+faststart", "-t", f"{total:.3f}", str(out),
    ]


def _run_ffmpeg(args: List[str], total: float, on_progress: Callable[[float], None]) -> None:
    """Runs FFmpeg below normal priority, reporting 0..1 as it goes; raises on failure."""
    flags = 0x00004000 if sys.platform == "win32" else 0  # BELOW_NORMAL_PRIORITY_CLASS
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=flags)
    assert proc.stdout is not None and proc.stderr is not None
    for line in proc.stdout:
        key, _, value = line.strip().partition("=")
        if key in ("out_time_us", "out_time_ms") and value.isdigit():  # Both are microseconds.
            on_progress(min(1.0, int(value) / 1_000_000 / total))
    error = proc.stderr.read()
    if proc.wait() != 0:
        raise RuntimeError(error.strip()[-400:] or f"FFmpeg stopped with code {proc.returncode}")


def _exports_dir() -> Path:
    return settings.data_dir / "exports" / "stories"


async def _story_inputs(story_id: int) -> Optional[Dict[str, Any]]:
    """The story's mood, title, song, kept video and photos still shown (in order), or None."""
    conn = await get_db_connection()
    try:
        async with conn.execute(
            "SELECT title, vibe_mood, music_track_id, rendered_video_path FROM stories WHERE id = ?;", (story_id,)
        ) as cur:
            story = await cur.fetchone()
        if not story:
            return None
        mood = story["vibe_mood"] or "acoustic"
        track = await story_track(conn, story_id, mood, story["music_track_id"])
        async with conn.execute(
            f"""SELECT p.id, p.filepath, p.preview_path, p.thumbnail_path, p.mime_type, p.rotation
                FROM story_items si JOIN photos p ON p.id = si.photo_id
                WHERE si.story_id = ? AND {_SHOWN}
                ORDER BY si.sort_order LIMIT ?;""",
            (story_id, MAX_PHOTOS),
        ) as cur:
            photos = [dict(r) for r in await cur.fetchall()]
        focus = await photo_focus.focus_points(conn, [p["id"] for p in photos])
        for p in photos:
            p["focus"] = focus.get(p["id"])
    finally:
        await conn.close()
    music = Path(track.filepath) if track and os.path.exists(track.filepath) else None
    return {
        "title": story["title"], "mood": mood, "kept": story["rendered_video_path"], "photos": photos,
        "song": track.id if music else None, "music": music,
    }


def _source_picture(photo: Dict[str, Any]) -> Optional[Path]:
    """The picture a slide uses: the 2560 px preview (upright), else the photo itself, else its
    thumbnail (a photo whose file isn't on this computer); a video's preview picture."""
    is_video = (photo.get("mime_type") or "").startswith("video/")
    if is_video:
        candidates = [photo.get("preview_path"), photo.get("thumbnail_path")]
    else:
        candidates = [photo.get("preview_path"), photo.get("filepath"), photo.get("thumbnail_path")]
    for stored in candidates:
        path = resolve_stored_path(stored) if stored else None
        if path is not None and path.exists() and path.stat().st_size > 0:
            return path
    return None


def _video_name(story_id: int, photo_ids: List[Any], mood: str, song: Optional[str]) -> str:
    """Named after what it shows and plays, so a new song for the story makes the video again.
    A turned photo (T58) is named with its turn (see :func:`_usable_pictures`), so turning it
    makes the video again too."""
    digest = hashlib.sha256(json.dumps([photo_ids, mood, song, RENDER_VERSION]).encode()).hexdigest()[:12]
    return f"story_{story_id}_{digest}.mp4"


async def video_state(story_id: int) -> Dict[str, Any]:
    """What the story's video is doing; ``ready`` when the kept video is still up to date."""
    job = _jobs.get(story_id)
    if job and job["state"] in ("waiting", "making", "failed"):
        return {"state": job["state"], "progress": round(job["progress"], 3), "error": job.get("error")}
    if await ready_video(story_id):
        return {"state": "ready", "progress": 1.0, "error": None}
    return {"state": "none", "progress": 0.0, "error": None}


async def ready_video(story_id: int) -> Optional[Path]:
    """The kept video, if it was made from the story as it is now."""
    inputs = await _story_inputs(story_id)
    if not inputs or not inputs["kept"]:
        return None
    path = resolve_stored_path(inputs["kept"])
    if path is None or not path.exists():
        return None
    used = await asyncio.to_thread(_usable_pictures, inputs["photos"])
    expected = _video_name(story_id, [u["key"] for u in used], inputs["mood"], inputs["song"])
    return path if path.name == expected else None


def _usable_pictures(photos: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """How to draw each of the story's photos whose picture is on this computer.

    Each has ``key`` (what the video is named after: the photo id, with its turn if it has one),
    ``source`` (the picture), ``turn`` (the owner's turn to apply: only when the picture is the
    photo's own file, since its preview and thumbnail are already turned) and ``focus``.

    The video is named after these, so one made while a file was missing (an unplugged drive)
    is made again once it is back."""
    used = []
    for p in photos:
        source = _source_picture(p)
        if source is None:
            continue
        turn = photo_turn.normalize(p.get("rotation"))
        own_file = resolve_stored_path(p["filepath"]) if p.get("filepath") else None
        used.append({
            "key": f"{p['id']}r{turn}" if turn else p["id"],
            "source": source,
            "turn": turn if own_file is not None and source == own_file else 0,
            "focus": p.get("focus"),
        })
    return used


async def start_video(story_id: int) -> Optional[Dict[str, Any]]:
    """Starts making the story's video unless it is ready or already being made; None if no story."""
    inputs = await _story_inputs(story_id)
    if inputs is None:
        return None
    job = _jobs.get(story_id)
    if job and job["state"] in ("waiting", "making"):
        return await video_state(story_id)
    if await ready_video(story_id):
        return {"state": "ready", "progress": 1.0, "error": None}
    if not inputs["photos"]:
        return {"state": "failed", "progress": 0.0, "error": "This story has no photos left."}
    _jobs[story_id] = {"state": "waiting", "progress": 0.0, "error": None}
    asyncio.create_task(_make_video(story_id, inputs))
    return await video_state(story_id)


async def _make_video(story_id: int, inputs: Dict[str, Any]) -> None:
    job = _jobs[story_id]
    work = _exports_dir() / f".work_{story_id}_{uuid.uuid4().hex[:8]}"
    try:
        ffmpeg = get_ffmpeg_path()
        if not ffmpeg:
            raise RuntimeError("FFmpeg isn't available.")
        music = inputs["music"]
        sources = await asyncio.to_thread(_usable_pictures, inputs["photos"])
        if not sources:
            raise RuntimeError("The story's photos aren't on this computer.")
        seconds = seconds_for(inputs["mood"])
        name = _video_name(story_id, [u["key"] for u in sources], inputs["mood"], inputs["song"])
        dest = _exports_dir() / name

        async with cpu_budget.heavy(cpu_budget.USER, f"Story video {story_id}"):
            job["state"] = "making"
            work.mkdir(parents=True, exist_ok=True)
            frames = []
            for i, used in enumerate(sources):
                frame = work / f"{i:03d}.jpg"
                await asyncio.to_thread(compose_frame, used["source"], frame, used["turn"], used["focus"])
                frames.append(frame)
                job["progress"] = 0.1 * (i + 1) / len(sources)
            temp_out = work / "story.mp4"
            threads = max(1, (os.cpu_count() or 4) // 2)
            args = build_ffmpeg_args(ffmpeg, frames, seconds, music, temp_out, threads)
            total = video_length(len(frames), seconds)

            def report(share: float) -> None:
                job["progress"] = 0.1 + 0.9 * share

            await asyncio.to_thread(_run_ffmpeg, args, total, report)
            if not temp_out.exists() or temp_out.stat().st_size == 0:
                raise RuntimeError("The video came out empty.")
            await asyncio.to_thread(shutil.move, str(temp_out), str(dest))

        old = resolve_stored_path(inputs["kept"]) if inputs["kept"] else None
        conn = await get_db_connection()
        try:
            await conn.execute("UPDATE stories SET rendered_video_path = ? WHERE id = ?;", (to_db_path(dest), story_id))
            await conn.commit()
        finally:
            await conn.close()
        if old is not None and old != dest:
            old.unlink(missing_ok=True)
        _jobs.pop(story_id, None)
        logger.info("Made the video of story %s (%d photos).", story_id, len(frames))
    except Exception as err:  # noqa: BLE001 - shown to the person as "couldn't be made"
        logger.warning("Story %s video couldn't be made: %s", story_id, err)
        job.update(state="failed", error=str(err))
    finally:
        shutil.rmtree(work, ignore_errors=True)
