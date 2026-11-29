"""Download a story as a video with its music (T52, owner 2026-11-29)."""

import asyncio
import subprocess
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from engine.config import settings
from engine.database import get_db_connection, run_migrations
from engine.main import app
from engine.services import story_video_service as svc
from engine.services.media_paths import to_db_path
from engine.services.stories_service import delete_story
from engine.services.video_runtime import get_ffmpeg_path, get_ffprobe_path


def test_the_ffmpeg_command_follows_the_player():
    frames = [Path(f"f{i}.jpg") for i in range(3)]
    args = svc.build_ffmpeg_args("ffmpeg", frames, 4.5, Path("song.mp3"), Path("out.mp4"), threads=4)
    graph = args[args.index("-filter_complex") + 1]
    # Each photo for its time plus the fade; a cross-fade at 4.5 s and 9 s; music looped, trimmed, faded.
    assert args.count("-loop") == 3 and args.count("5.500") == 3
    assert "offset=4.500" in graph and "offset=9.000" in graph
    assert "atrim=0:14.500" in graph and "afade=t=out:st=12.500:d=2" in graph
    assert args[args.index("-stream_loop") + 1] == "-1"
    assert args[args.index("-t", args.index("-movflags")) + 1] == "14.500"
    assert svc.video_length(3, 4.5) == 14.5
    # Without music there is no sound track; one photo needs no cross-fade.
    silent = svc.build_ffmpeg_args("ffmpeg", frames[:1], 3.5, None, Path("out.mp4"), threads=2)
    assert "-an" in silent and "xfade" not in silent[silent.index("-filter_complex") + 1]
    assert svc.seconds_for("nostalgic") == 5.5 and svc.seconds_for(None) == svc.DEFAULT_SECONDS


def test_tall_photos_are_shown_whole_and_wide_ones_fill_the_frame(tmp_path):
    tall = tmp_path / "tall.jpg"
    Image.new("RGB", (900, 1600), (250, 0, 0)).save(tall)
    wide = tmp_path / "wide.jpg"
    Image.new("RGB", (1600, 900), (0, 0, 250)).save(wide)
    svc.compose_frame(tall, tmp_path / "tall_frame.jpg")
    svc.compose_frame(wide, tmp_path / "wide_frame.jpg")
    t = Image.open(tmp_path / "tall_frame.jpg")
    w = Image.open(tmp_path / "wide_frame.jpg")
    assert t.size == w.size == (svc.FRAME_W, svc.FRAME_H)
    centre, side = t.getpixel((svc.FRAME_W // 2, svc.FRAME_H // 2)), t.getpixel((10, svc.FRAME_H // 2))
    assert centre[0] > 200 and side[0] < centre[0] * 0.7  # The photo whole, a darker blurred copy beside it.
    assert w.getpixel((10, svc.FRAME_H // 2))[2] > 200  # Filled edge to edge.


async def _story_with_photos(count: int, mood: str = "upbeat") -> tuple:
    folder = settings.data_dir / "originals" / f"story_video_{uuid.uuid4().hex[:6]}"
    folder.mkdir(parents=True, exist_ok=True)
    conn = await get_db_connection()
    try:
        photos = []
        for i in range(count):
            path = folder / f"p{i}.jpg"
            Image.new("RGB", (480, 360) if i % 2 else (360, 480), (40 * i, 120, 200)).save(path)
            cur = await conn.execute(
                "INSERT INTO photos (filename, filepath, file_hash, file_size, taken_at) VALUES (?, ?, ?, 1, '2024-05-01 10:00:00') RETURNING id;",
                (path.name, to_db_path(path), uuid.uuid4().hex),
            )
            photos.append((await cur.fetchone())[0])
        cur = await conn.execute(
            "INSERT INTO stories (title, story_type, vibe_mood, is_saved) VALUES ('Goa: beach / day', 'vacation_adventure', ?, 1) RETURNING id;",
            (mood,),
        )
        story = (await cur.fetchone())[0]
        for order, pid in enumerate(photos):
            await conn.execute("INSERT INTO story_items (story_id, photo_id, sort_order) VALUES (?, ?, ?);", (story, pid, order))
        await conn.commit()
    finally:
        await conn.close()
    return story, photos


async def _until_settled(story_id: int) -> dict:
    for _ in range(240):
        state = await svc.video_state(story_id)
        if state["state"] not in ("waiting", "making"):
            return state
        await asyncio.sleep(0.25)
    raise AssertionError("The video took too long.")


@pytest.mark.asyncio
@pytest.mark.skipif(get_ffmpeg_path() is None, reason="FFmpeg isn't available")
async def test_a_story_becomes_a_video_that_downloads_and_is_kept_until_the_story_changes():
    await run_migrations()
    story, photos = await _story_with_photos(2)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.get(f"/api/stories/{story}/video")).json()["state"] == "none"
        assert (await client.get(f"/api/stories/{story}/video/file")).status_code == 404
        started = (await client.post(f"/api/stories/{story}/video")).json()
        assert started["state"] in ("waiting", "making", "ready")
        assert (await _until_settled(story))["state"] == "ready"

        res = await client.get(f"/api/stories/{story}/video/file")
        assert res.status_code == 200 and res.headers["content-type"] == "video/mp4"
        # Named after the story, without characters Windows can't have in a file name.
        assert res.headers["content-disposition"].endswith("Goa%20beach%20day.mp4")
        first = await svc.ready_video(story)
        probe = subprocess.run(
            [get_ffprobe_path(), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(first)],
            capture_output=True, text=True,
        )
        assert abs(float(probe.stdout.strip()) - svc.video_length(2, 3.5)) < 0.2

        # Asked again: the same video, straight away.
        assert (await client.post(f"/api/stories/{story}/video")).json()["state"] == "ready"

        # A photo moved to Trash: the kept video no longer matches the story.
        conn = await get_db_connection()
        try:
            await conn.execute("UPDATE photos SET trashed_at = CURRENT_TIMESTAMP WHERE id = ?;", (photos[1],))
            await conn.commit()
        finally:
            await conn.close()
        assert (await client.get(f"/api/stories/{story}/video")).json()["state"] == "none"
        assert (await client.get(f"/api/stories/{story}/video/file")).status_code == 404

        assert (await client.post("/api/stories/999999/video")).status_code == 404

    # Deleting the story deletes its video.
    assert first.exists()
    assert await delete_story(story)
    assert not first.exists()

    conn = await get_db_connection()  # Leave the library as other tests expect it.
    try:
        await conn.execute(f"DELETE FROM photos WHERE id IN ({','.join('?' * len(photos))});", photos)
        await conn.commit()
    finally:
        await conn.close()
