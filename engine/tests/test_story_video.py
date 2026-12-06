"""Download a story as a video with its music (T52, owner 2026-11-29)."""

import asyncio
import subprocess
import uuid
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image, ImageDraw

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
    # Each photo read once and shown for its time plus the fade (165 frames); a cross-fade at
    # 4.5 s and 9 s; music looped, trimmed, faded.
    assert args.count("-i") == 4 and "-loop" not in args
    assert graph.count("loop=loop=164:size=1") == 3 and graph.count("perspective=") == 3
    assert "zoompan" not in graph  # It cut on whole pixels: the zoom shook (owner, 2026-12-06).
    assert "offset=4.500" in graph and "offset=9.000" in graph
    assert "atrim=0:14.500" in graph and "afade=t=out:st=12.500:d=2" in graph
    assert args[args.index("-stream_loop") + 1] == "-1"
    assert args[args.index("-t", args.index("-movflags")) + 1] == "14.500"
    assert svc.video_length(3, 4.5) == 14.5
    # Without music there is no sound track; one photo needs no cross-fade.
    silent = svc.build_ffmpeg_args("ffmpeg", frames[:1], 3.5, None, Path("out.mp4"), threads=2)
    assert "-an" in silent and "xfade" not in silent[silent.index("-filter_complex") + 1]
    assert svc.seconds_for("nostalgic") == 5.5 and svc.seconds_for(None) == svc.DEFAULT_SECONDS


@pytest.mark.skipif(get_ffmpeg_path() is None, reason="FFmpeg isn't available")
def test_the_slow_zoom_glides_without_shaking(tmp_path):
    """Owner, 2026-12-06: the downloaded video shook. A dot on the photo must move along a smooth
    path, in even steps; with zoompan it jumped by whole pixels (steps off by 0.85 px)."""
    import numpy as np

    frame = tmp_path / "dot.jpg"
    img = Image.new("RGB", (svc.FRAME_W, svc.FRAME_H), (20, 20, 20))
    cx, cy = int(svc.FRAME_W * 0.8), int(svc.FRAME_H * 0.75)
    ImageDraw.Draw(img).ellipse((cx - 12, cy - 12, cx + 12, cy + 12), fill=(255, 255, 255))
    img.save(frame, quality=95)
    out = tmp_path / "zoom.mp4"
    ffmpeg = get_ffmpeg_path()
    subprocess.run(svc.build_ffmpeg_args(ffmpeg, [frame], 3.5, None, out, threads=2), check=True, capture_output=True)
    # Only the corner the dot moves through (it drifts out from about x 1536, y 810).
    w, h = 200, 140
    raw = subprocess.run(
        [ffmpeg, "-v", "error", "-i", str(out), "-vf", f"crop={w}:{h}:1480:760", "-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True, check=True,
    ).stdout
    video = np.frombuffer(raw, np.uint8).reshape(-1, h, w).astype(np.float64)[: int(3.5 * svc.FPS)]
    path = []
    for f in video:
        ys, xs = np.nonzero(f > 128)
        weight = f[ys, xs]
        path.append((np.sum(xs * weight) / np.sum(weight), np.sum(ys * weight) / np.sum(weight)))
    path = np.array(path)
    steps = np.arange(len(path))
    assert path[-1, 0] - path[0, 0] > 30  # It does zoom in: the dot moves out from the middle.
    for axis in (0, 1):
        smooth = np.polyval(np.polyfit(steps, path[:, axis], 3), steps)
        assert np.max(np.abs(path[:, axis] - smooth)) < 0.4
        assert np.std(np.diff(path[:, axis])) < 0.3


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
async def test_a_story_keeps_its_song_and_its_video_has_it():
    """Owner, 2026-12-06: the video had another song than the player. Each time a story was
    opened, and again for its video, one of the mood's songs was picked at random."""
    await run_migrations()
    story, photos = await _story_with_photos(2)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        first = (await client.get(f"/api/stories/{story}")).json()
        assert first["music_track_id"] and first["music_title"]
        assert first["audio_url"] == f"/api/stories/music/{first['music_track_id']}/stream"
        for _ in range(8):  # Every time the same song (3 songs come with the app).
            assert (await client.get(f"/api/stories/{story}")).json()["music_track_id"] == first["music_track_id"]
        assert (await svc._story_inputs(story))["song"] == first["music_track_id"]

        # Picked in the player's song menu: kept, shown in the list, and used for the video.
        other = next(t for t in ("included-between-the-frames", "included-where-we-once-stood") if t != first["music_track_id"])
        res = await client.put(f"/api/stories/{story}/music", json={"track_id": other})
        assert res.status_code == 200
        assert res.json() == {"music_track_id": other, "music_title": res.json()["music_title"], "audio_url": f"/api/stories/music/{other}/stream"}
        again = (await client.get(f"/api/stories/{story}")).json()
        assert again["music_track_id"] == other and again["music_title"] == res.json()["music_title"]
        listed = next(s for s in (await client.get("/api/stories?saved_only=true")).json() if s["id"] == story)
        assert listed["music_track_id"] == other and listed["audio_url"].endswith(f"/{other}/stream")
        inputs = await svc._story_inputs(story)
        assert inputs["song"] == other and inputs["music"].stem == other.removeprefix("included-").replace("-", "_")

        assert (await client.put(f"/api/stories/{story}/music", json={"track_id": "no-such-song"})).status_code == 404
        assert (await client.put("/api/stories/999999/music", json={"track_id": other})).status_code == 404

    assert await delete_story(story)
    conn = await get_db_connection()
    try:
        await conn.execute(f"DELETE FROM photos WHERE id IN ({','.join('?' * len(photos))});", photos)
        await conn.commit()
    finally:
        await conn.close()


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

        # Another song picked in the player: the video is made again, with it.
        song = (await client.get(f"/api/stories/{story}")).json()["music_track_id"]
        other = next(t for t in ("included-between-the-frames", "included-where-we-once-stood") if t != song)
        assert (await client.put(f"/api/stories/{story}/music", json={"track_id": other})).status_code == 200
        assert (await client.get(f"/api/stories/{story}/video")).json()["state"] == "none"
        await client.post(f"/api/stories/{story}/video")
        assert (await _until_settled(story))["state"] == "ready"
        assert first.exists() is False  # The video with the old song is gone.
        first = await svc.ready_video(story)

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
