"""Stories & Cinematic Montages API Router.

Delivers multi-dimensional story retrieval, intelligent timeline generation,
and custom audio soundtrack management with automatic mood tagging.
"""

import logging
import os
from pathlib import Path
from typing import List, Optional
from fastapi import APIRouter, File, Form, HTTPException, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import BaseModel

from engine.database import get_db_connection
from engine.services.music_service import (
    MusicTrack,
    delete_track,
    get_track_by_id,
    scan_music_library,
    save_uploaded_music,
    story_track,
    update_track_mood,
)
from engine.services.stories_planner import FOR_YOU  # For you keeps ~6 suggestions (P3).
from engine.services.stories_service import (
    StoryModel,
    StorySlide,
    _resolve_audio_url_for_mood,
    delete_story,
    generate_old_photos_story,
    generate_on_this_day_stories,
    generate_recent_highlights_story,
    generate_seasonal_retrospectives,
    generate_through_the_years_story,
    generate_vacation_and_trip_stories,
    generate_year_in_review_story,
    prune_ephemeral_stories,
    toggle_save_story,
)
from engine.services.story_video_service import ready_video, start_video, video_state

logger = logging.getLogger("securephotos.api.stories")

# Photos per story sent with the list, for the Stories page's moving cover.
STORY_PREVIEW_PHOTOS = 4
# A story's photo is shown only while it is in the library: not in Trash, not in the vault
# (T55, owner 2026-11-29: deleted photos kept playing, and a photo moved to the vault could too).
SHOWN_SLIDE = "{a}.trashed_at IS NULL AND COALESCE({a}.is_encrypted, 0) = 0"

router = APIRouter(prefix="/api/stories", tags=["Stories"])


class SaveStoryRequest(BaseModel):
    """Payload for saving/bookmarking a story."""
    is_saved: bool = True


class UpdateMusicMoodRequest(BaseModel):
    """Payload for updating a track's mood."""
    mood: str


class StoriesInsightsResponse(BaseModel):
    """Photographic intelligence and nostalgia metrics payload."""
    total_stories: int
    most_captured_people: List[dict]
    photos_by_month: List[dict]
    time_of_day_distribution: List[dict]
    camera_breakdown: List[dict]
    top_years: List[dict]


# ── 1. Story Listing & Timeline Synthesizer ──────────────────────────────────

@router.get("", response_model=List[StoryModel], status_code=status.HTTP_200_OK)
async def list_stories(
    limit: int = 50,
    offset: int = 0,
    saved_only: bool = False,
    ephemeral_only: bool = False,
) -> List[StoryModel]:
    """Returns curated cinematic stories with lightweight card metadata, slides_count, and high-scale indexing."""
    conn = await get_db_connection()
    try:
        # Pre-resolve mood audio URLs once upfront across the 4 mood keys (<0.1ms)
        mood_urls = {
            m: _resolve_audio_url_for_mood(m)
            for m in ("acoustic", "upbeat", "nostalgic", "cinematic")
        }

        # Self-healing: if loading initial page and unbounded un-saved stories accumulated, prune down to cap
        if offset == 0 and not saved_only:
            try:
                await prune_ephemeral_stories(keep_cap=FOR_YOU)
            except Exception as e:
                # Trimming old suggestions is housekeeping; listing stories must still work.
                logger.warning("Could not trim old story suggestions: %s", e)

        where_clause = ""
        if saved_only:
            where_clause = "WHERE COALESCE(s.is_saved, 0) = 1"
        elif ephemeral_only:
            where_clause = "WHERE COALESCE(s.is_saved, 0) = 0"

        # T55 (owner, 2026-11-29): only photos still in the library count. A photo in Trash or
        # the vault leaves the story; a story with fewer than 2 photos left isn't listed (it
        # comes back if its photos are restored from Trash).
        query = f"""
            SELECT s.id, s.title, s.story_type, s.vibe_mood, s.music_track_path, s.music_track_id,
                   s.cover_photo_id, COALESCE(s.is_saved, 0) as is_saved, s.created_at,
                   COUNT(sp.id) as slides_count,
                   MIN(sp.taken_at) as first_taken_at,
                   MAX(sp.taken_at) as last_taken_at
            FROM stories s
            LEFT JOIN story_items si ON si.story_id = s.id
            LEFT JOIN photos sp ON sp.id = si.photo_id AND {SHOWN_SLIDE.format(a='sp')}
            {where_clause}
            GROUP BY s.id
            HAVING COUNT(sp.id) >= 2
            ORDER BY s.is_saved DESC, s.created_at DESC
            LIMIT ? OFFSET ?;
        """
        async with conn.execute(query, (limit, offset)) as cursor:
            rows = await cursor.fetchall()

        # A few photos per story, in story order, for the page's moving cover (round 2, #8).
        previews: dict = {}
        shown_covers: set = set()
        ids = [r["id"] for r in rows]
        if ids:
            marks = ",".join("?" * len(ids))
            async with conn.execute(
                f"""SELECT si.story_id, si.photo_id FROM story_items si JOIN photos p ON p.id = si.photo_id
                    WHERE si.story_id IN ({marks}) AND {SHOWN_SLIDE.format(a='p')}
                      AND (p.mime_type IS NULL OR p.mime_type NOT LIKE 'video/%')
                    ORDER BY si.story_id, si.sort_order;""",
                ids,
            ) as cursor:
                for item in await cursor.fetchall():
                    shown = previews.setdefault(item["story_id"], [])
                    if len(shown) < STORY_PREVIEW_PHOTOS:
                        shown.append(item["photo_id"])
            # A cover in Trash or the vault is replaced by the story's first photo still shown.
            covers = [r["cover_photo_id"] for r in rows if r["cover_photo_id"]]
            if covers:
                async with conn.execute(
                    f"SELECT id FROM photos p WHERE p.id IN ({','.join('?' * len(covers))}) AND {SHOWN_SLIDE.format(a='p')};",
                    covers,
                ) as cursor:
                    shown_covers = {c["id"] for c in await cursor.fetchall()}

        stories = []
        for r in rows:
            mood = r["vibe_mood"] or "acoustic"
            cover = r["cover_photo_id"]
            if cover not in shown_covers:
                cover = (previews.get(r["id"]) or [None])[0]
            kept = get_track_by_id(r["music_track_id"]) if r["music_track_id"] else None
            stories.append(
                StoryModel(
                    id=r["id"],
                    title=r["title"],
                    story_type=r["story_type"],
                    vibe_mood=mood,
                    music_track_path=r["music_track_path"],
                    audio_url=kept.stream_url if kept else mood_urls.get(mood),
                    music_track_id=kept.id if kept else None,
                    music_title=kept.title if kept else None,
                    cover_photo_id=cover,
                    is_saved=bool(r["is_saved"]),
                    slides_count=r["slides_count"],
                    first_taken_at=str(r["first_taken_at"]) if r["first_taken_at"] else None,
                    last_taken_at=str(r["last_taken_at"]) if r["last_taken_at"] else None,
                    preview_photo_ids=previews.get(r["id"], []),
                    slides=[],  # Lightweight summary: slides fetched on-demand via GET /api/stories/{id}
                )
            )

        return stories
    finally:
        await conn.close()


@router.post("/generate", response_model=List[StoryModel], status_code=status.HTTP_200_OK)
async def generate_stories() -> List[StoryModel]:
    """Curates and synthesizes multi-dimensional stories, auto-pruning stale un-saved suggestions."""
    conn = await get_db_connection()
    try:
        # Unsaved suggestions made before story keys existed (R7f) would sit next to their
        # fresh, keyed copies; they are only suggestions, so drop them.
        await conn.execute("DELETE FROM stories WHERE story_key IS NULL AND COALESCE(is_saved, 0) = 0;")
        await conn.commit()

        # 1. Close people 'Through the Years' stories
        async with conn.execute(
            "SELECT id FROM persons ORDER BY is_close_one DESC, affinity_score DESC LIMIT 5;"
        ) as cursor:
            person_rows = await cursor.fetchall()

        for pr in person_rows:
            await generate_through_the_years_story(pr["id"])


        # 3. Vacation & trip bursts
        await generate_vacation_and_trip_stories()

        # 4. Seasonal retrospectives
        await generate_seasonal_retrospectives()

        # 5. Year in Review highlight stories
        await generate_year_in_review_story()

        # 6. Recent Highlights / Golden Moments fallback story
        await generate_recent_highlights_story()

        # 6b. Old prints the app brought back (after-import P3)
        await generate_old_photos_story()

        # 2. 'This week, years ago' last: For you keeps the newest ~6 (P3), and this one leads.
        await generate_on_this_day_stories()

        # 7. Prune older un-saved ephemeral stories to maintain a focused 10-15 reel
        await prune_ephemeral_stories(keep_cap=FOR_YOU)
    finally:
        await conn.close()

    return await list_stories()


@router.get("/insights", response_model=StoriesInsightsResponse, status_code=status.HTTP_200_OK)
async def get_stories_insights() -> StoriesInsightsResponse:
    """Returns aggregated memory velocity, camera insights, and social presence metrics."""
    conn = await get_db_connection()
    try:
        # 1. Total stories
        async with conn.execute("SELECT count(*) as cnt FROM stories;") as c:
            story_count = (await c.fetchone())["cnt"]

        # 2. Most captured people (strictly active, unencrypted library photos)
        async with conn.execute(
            """
            SELECT p.id, p.name, p.relationship_type, p.is_close_one, count(DISTINCT ph.id) as photo_count
            FROM persons p
            JOIN faces f ON f.person_id = p.id
            JOIN photos ph ON f.photo_id = ph.id
            WHERE ph.trashed_at IS NULL AND ph.is_encrypted = 0
            GROUP BY p.id
            HAVING photo_count > 0
            ORDER BY photo_count DESC
            LIMIT 5;
            """
        ) as c:
            people_rows = await c.fetchall()
            top_people = [dict(r) for r in people_rows]

        # 3. Monthly distribution (01..12)
        async with conn.execute(
            """
            SELECT strftime('%m', taken_at) as month, count(*) as count
            FROM photos
            WHERE taken_at IS NOT NULL AND trashed_at IS NULL AND is_encrypted = 0
            GROUP BY month
            ORDER BY month ASC;
            """
        ) as c:
            monthly_rows = await c.fetchall()

        # 4. Time of day breakdown
        async with conn.execute(
            """
            SELECT 
                CASE 
                    WHEN cast(strftime('%H', taken_at) as integer) BETWEEN 5 AND 11 THEN 'Morning'
                    WHEN cast(strftime('%H', taken_at) as integer) BETWEEN 12 AND 16 THEN 'Afternoon'
                    WHEN cast(strftime('%H', taken_at) as integer) BETWEEN 17 AND 20 THEN 'Golden Hour'
                    ELSE 'Night'
                END as period,
                count(*) as count
            FROM photos
            WHERE taken_at IS NOT NULL AND trashed_at IS NULL AND is_encrypted = 0
            GROUP BY period;
            """
        ) as c:
            time_rows = await c.fetchall()

        # 5. Camera breakdown
        async with conn.execute(
            """
            SELECT COALESCE(camera_model, 'Smartphone / Other') as camera, count(*) as count
            FROM photos
            WHERE trashed_at IS NULL AND is_encrypted = 0
            GROUP BY camera
            ORDER BY count DESC
            LIMIT 5;
            """
        ) as c:
            cam_rows = await c.fetchall()

        # 6. Top years
        async with conn.execute(
            """
            SELECT strftime('%Y', taken_at) as yr, count(*) as count
            FROM photos
            WHERE taken_at IS NOT NULL AND trashed_at IS NULL AND is_encrypted = 0
            GROUP BY yr
            ORDER BY count DESC
            LIMIT 5;
            """
        ) as c:
            year_rows = await c.fetchall()

        return StoriesInsightsResponse(
            total_stories=story_count,
            most_captured_people=top_people,
            photos_by_month=[dict(r) for r in monthly_rows],
            time_of_day_distribution=[dict(r) for r in time_rows],
            camera_breakdown=[dict(r) for r in cam_rows],
            top_years=[dict(r) for r in year_rows],
        )
    finally:
        await conn.close()


# ── 2. Music & Custom Soundtracks Endpoints ──────────────────────────────────

@router.get("/music", response_model=List[MusicTrack], status_code=status.HTTP_200_OK)
async def get_music_library() -> List[MusicTrack]:
    """Returns all available user soundtracks categorized by mood with auto-tag info."""
    return scan_music_library()


@router.post("/music/upload", response_model=MusicTrack, status_code=status.HTTP_200_OK)
async def upload_music_track(
    file: UploadFile = File(...),
    mood: Optional[str] = Form(default=None),
) -> MusicTrack:
    """Uploads an audio soundtrack, auto-tagging its mood from genre and filename cues."""
    file_bytes = await file.read()
    if not file_bytes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )

    track = save_uploaded_music(
        file_bytes=file_bytes,
        filename=file.filename or "soundtrack.mp3",
        explicit_mood=mood,
    )
    return track


@router.patch("/music/{track_id}", response_model=MusicTrack, status_code=status.HTTP_200_OK)
async def update_track(
    track_id: str,
    payload: UpdateMusicMoodRequest,
) -> MusicTrack:
    """Manually overrides or updates the mood of a music track."""
    success = update_track_mood(track_id=track_id, new_mood=payload.mood)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid mood or track not found.",
        )
    track = get_track_by_id(track_id)
    if not track:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Track not found.",
        )
    return track


@router.delete("/music/{track_id}", status_code=status.HTTP_200_OK)
async def delete_music_track(track_id: str):
    """Deletes an audio soundtrack from the music library and manifest."""
    track = get_track_by_id(track_id)
    if track is not None and track.included:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Songs that come with SecurePhotos can't be removed.")
    success = delete_track(track_id)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Track not found or could not be deleted.",
        )
    return {"status": "deleted", "id": track_id, "track_id": track_id}


@router.get("/music/{track_id}/stream", status_code=status.HTTP_200_OK)
async def stream_music_track(track_id: str):
    """Streams the audio file for the story player with HTML5 audio compatibility."""
    track = get_track_by_id(track_id)
    if not track or not os.path.exists(track.filepath):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Audio track file not found on disk.",
        )

    ext = Path(track.filepath).suffix.lower()
    media_types = {
        ".mp3": "audio/mpeg",
        ".m4a": "audio/mp4",
        ".aac": "audio/aac",
        ".wav": "audio/wav",
        ".flac": "audio/flac",
        ".ogg": "audio/ogg",
    }
    media_type = media_types.get(ext, "audio/mpeg")

    return FileResponse(
        path=track.filepath,
        media_type=media_type,
        filename=track.filename,
    )


class StoryMusicChoice(BaseModel):
    track_id: str


class StoryMusic(BaseModel):
    music_track_id: str
    music_title: str
    audio_url: str


@router.put("/{story_id}/music", response_model=StoryMusic, status_code=status.HTTP_200_OK)
async def choose_story_music(story_id: int, choice: StoryMusicChoice) -> StoryMusic:
    """Keeps the song picked in the player for the story, so its video has it too."""
    track = get_track_by_id(choice.track_id)
    if track is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="That song isn't in the music library.")
    conn = await get_db_connection()
    try:
        cur = await conn.execute("UPDATE stories SET music_track_id = ? WHERE id = ?;", (track.id, story_id))
        if cur.rowcount == 0:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Story with ID {story_id} was not found.")
        await conn.commit()
    finally:
        await conn.close()
    return StoryMusic(music_track_id=track.id, music_title=track.title, audio_url=track.stream_url)


# ── 3. Single Story Details Endpoint ─────────────────────────────────────────

@router.get("/{story_id}", response_model=StoryModel, status_code=status.HTTP_200_OK)
async def get_story(story_id: int) -> StoryModel:
    """Returns a specific curated story with its ordered slide items and transitions."""
    conn = await get_db_connection()
    try:
        async with conn.execute(
            """
            SELECT s.id, s.title, s.story_type, s.vibe_mood, s.music_track_path, s.music_track_id,
                   s.cover_photo_id, COALESCE(s.is_saved, 0) as is_saved
            FROM stories s
            WHERE s.id = ?;
            """,
            (story_id,),
        ) as cursor:
            r = await cursor.fetchone()
            if not r:
                raise HTTPException(
                    status_code=status.HTTP_404_NOT_FOUND,
                    detail=f"Story with ID {story_id} was not found.",
                )

        async with conn.execute(
            """
            SELECT si.photo_id, si.transition_type, si.focal_x, si.focal_y, p.filename, p.taken_at,
                   p.mime_type, strftime('%Y', p.taken_at) as yr
            FROM story_items si
            JOIN photos p ON si.photo_id = p.id
            WHERE si.story_id = ? AND """ + SHOWN_SLIDE.format(a="p") + """
            ORDER BY si.sort_order ASC;
            """,
            (story_id,),
        ) as s_cursor:
            slide_rows = await s_cursor.fetchall()

        slides = [
            StorySlide(
                photo_id=sr["photo_id"],
                filename=sr["filename"],
                taken_at=sr["taken_at"],
                year_label=sr["yr"] or "2026",
                transition_type=sr["transition_type"],
                focal_x=sr["focal_x"],
                focal_y=sr["focal_y"],
                mime_type=sr["mime_type"],
            )
            for sr in slide_rows
        ]

        mood = r["vibe_mood"] or "acoustic"
        track = await story_track(conn, story_id, mood, r["music_track_id"])
        return StoryModel(
            id=r["id"],
            title=r["title"],
            story_type=r["story_type"],
            vibe_mood=mood,
            music_track_path=r["music_track_path"],
            audio_url=track.stream_url if track else None,
            music_track_id=track.id if track else None,
            music_title=track.title if track else None,
            cover_photo_id=r["cover_photo_id"],
            is_saved=bool(r["is_saved"]),
            slides_count=len(slides),
            slides=slides,
        )
    finally:
        await conn.close()


@router.delete("/{story_id}", status_code=status.HTTP_200_OK)
async def remove_story(story_id: int):
    """Deletes a story from database, cascading to slide items and unlinking cached exports.
    The owner deleted it, so the same story is never suggested again (after-import P3)."""
    success = await delete_story(story_id, remember=True)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Story with ID {story_id} was not found or could not be deleted.",
        )
    return {"status": "deleted", "id": story_id}


@router.patch("/{story_id}/save", response_model=StoryModel, status_code=status.HTTP_200_OK)
async def save_story_toggle(story_id: int, payload: SaveStoryRequest):
    """Toggles the permanent saved state of a story (Google Photos-style keep)."""
    success = await toggle_save_story(story_id, payload.is_saved)
    if not success:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Story with ID {story_id} was not found.",
        )
    return await get_story(story_id)


# ── 4. Story video to download (T52) ─────────────────────────────────────────

@router.post("/{story_id}/video", status_code=status.HTTP_200_OK)
async def make_story_video(story_id: int) -> dict:
    """Starts making the story's video (or says it is ready): ``{state, progress, error}``.

    ``state`` is ``waiting`` (other heavy work first), ``making``, ``ready`` or ``failed``.
    """
    state = await start_video(story_id)
    if state is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Story with ID {story_id} was not found.")
    return state


@router.get("/{story_id}/video", status_code=status.HTTP_200_OK)
async def story_video_progress(story_id: int) -> dict:
    """How the story's video is coming along (``none`` until it is asked for)."""
    return await video_state(story_id)


@router.get("/{story_id}/video/file", status_code=status.HTTP_200_OK)
async def download_story_video(story_id: int) -> FileResponse:
    """The finished video, as a download named after the story."""
    path = await ready_video(story_id)
    if path is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="The video isn't ready.")
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT title FROM stories WHERE id = ?;", (story_id,)) as cur:
            row = await cur.fetchone()
    finally:
        await conn.close()
    # Windows can't have \ / : * ? " < > | in a file name.
    cleaned = "".join(c if c not in '\\/:*?"<>|' else " " for c in (row["title"] if row else ""))
    title = " ".join(cleaned.split()) or "Story"
    return FileResponse(path, media_type="video/mp4", filename=f"{title}.mp4")
