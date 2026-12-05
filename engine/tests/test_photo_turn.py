"""Turning a photo by hand (T58) and cropping around faces (T59), owner 2026-12-05.

A sideways photo (no EXIF orientation) is turned in the app; the turn is remembered, the file is
never changed, and everything that shows the photo follows it. Crops (album covers, collages,
story frames) aim at the photo's faces instead of its centre.
"""

import io
import tempfile
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from engine.config import settings
from engine.database import get_db_connection, run_migrations
from engine.main import app
from engine.services import collage_service, photo_focus, photo_turn, photo_versions, turn_service
from engine.services.media_paths import resolve_stored_path

RED, BLUE = (220, 20, 20), (20, 20, 220)


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", timeout=120)


def _red_top(path: Path, size=(600, 400)) -> Path:
    """A landscape photo, red in its top half and blue below (no EXIF orientation), with random
    speckles at the bottom-left so no two are duplicates of each other."""
    import random

    img = Image.new("RGB", size, BLUE)
    img.paste(RED, (0, 0, size[0], size[1] // 2))
    rng = random.Random(str(path))
    for _ in range(400):
        x, y = rng.randrange(0, size[0] // 4), rng.randrange(size[1] * 3 // 4, size[1])
        img.putpixel((x, y), (rng.randrange(256), rng.randrange(256), rng.randrange(256)))
    img.paste((rng.randrange(256), 255, rng.randrange(256)), (0, size[1] - 40, size[0] // 4, size[1]))
    img.save(path, "JPEG", quality=95)
    return path


def _is_red(pixel) -> bool:
    return pixel[0] > 150 and pixel[2] < 100


async def _import(path: Path) -> int:
    async with _client() as client:
        res = await client.post("/api/photos/import", json={"file_paths": [str(path)], "mode": "managed"})
    assert res.status_code == 201, res.text
    return res.json()["imported_photo_ids"][0]


async def _photo(photo_id: int):
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT * FROM photos WHERE id = ?;", (photo_id,)) as cur:
            return await cur.fetchone()
    finally:
        await conn.close()


async def _execute(sql: str, params=()) -> int:
    conn = await get_db_connection()
    try:
        cur = await conn.execute(sql, params)
        await conn.commit()
        return cur.lastrowid
    finally:
        await conn.close()


@pytest.fixture(autouse=True)
def _no_face_rescan(monkeypatch):
    """Finding faces again needs the face models; that part is tested on its own."""
    monkeypatch.setattr(turn_service, "_schedule_face_rescan", lambda photo_id: None)


def test_turn_helpers():
    box = (0.1, 0.2, 0.3, 0.4)
    once = photo_turn.turn_face_box(box, 90)
    assert once == pytest.approx((0.4, 0.1, 0.4, 0.3))  # the top-left box moves to the top-right
    four = box
    for _ in range(4):
        four = photo_turn.turn_face_box(four, 90)
    assert four == pytest.approx(box)
    assert photo_turn.turn_face_box(photo_turn.turn_face_box(box, 90), 270) == pytest.approx(box)
    assert photo_turn.turned(0, "left") == 270 and photo_turn.turned(270, "right") == 0
    assert photo_turn.normalize("90") == 90 and photo_turn.normalize(45) == 0 and photo_turn.normalize(None) == 0
    assert photo_turn.shown_size(4000, 3000, 90) == (3000, 4000)
    img = Image.new("RGB", (60, 40), BLUE)
    img.paste(RED, (0, 0, 60, 20))
    right = photo_turn.apply_turn(img, 90)
    assert right.size == (40, 60) and _is_red(right.getpixel((35, 30))) and not _is_red(right.getpixel((4, 30)))
    variants = photo_turn.thumbnail_variants(Path("t/ab/abc_r90.webp"))
    assert [v.name for v in variants] == ["abc.webp", "abc_r90.webp", "abc_r180.webp", "abc_r270.webp"]


@pytest.mark.asyncio
async def test_turning_is_remembered_and_everything_shows_it():
    await run_migrations()
    with tempfile.TemporaryDirectory() as tmp:
        photo_id = await _import(_red_top(Path(tmp) / "sideways_one.jpg"))
    before = await _photo(photo_id)
    source = resolve_stored_path(before["filepath"])
    file_bytes = source.read_bytes()
    face_id = await _execute(
        "INSERT INTO faces (photo_id, box_x, box_y, box_w, box_h, embedding) VALUES (?, 0.1, 0.2, 0.3, 0.4, '[]');", (photo_id,)
    )
    await _execute(
        "INSERT INTO face_dismissals (photo_id, box_x, box_y, box_w, box_h) VALUES (?, 0.5, 0.5, 0.2, 0.2);", (photo_id,)
    )

    async with _client() as client:
        res = await client.post(f"/api/photos/{photo_id}/turn", json={"direction": "right"})
        assert res.status_code == 200, res.text
        assert res.json()["rotation"] == 90
        after = await _photo(photo_id)
        assert (after["rotation"], after["width"], after["height"]) == (90, before["height"], before["width"])
        assert source.read_bytes() == file_bytes  # the library's file is never changed

        # The thumbnail is turned: red (the old top) is now on the right.
        thumb = resolve_stored_path(after["thumbnail_path"])
        assert thumb.name.endswith("_r90.webp")
        with Image.open(thumb) as t:
            assert t.height > t.width and _is_red(t.getpixel((t.width - 5, t.height // 2)))

        # The viewer's preview is turned even though the photo is small, with a new check tag.
        prev = await client.get(f"/api/photos/{photo_id}/preview")
        assert prev.status_code == 200 and prev.headers["etag"].endswith('-r90"')
        with Image.open(io.BytesIO(prev.content)) as p:
            assert p.height > p.width and _is_red(p.getpixel((p.width - 5, p.height // 2)))
        assert (await client.get(f"/api/photos/{photo_id}/preview", headers={"if-none-match": prev.headers["etag"]})).status_code == 304

        # Zooming in and downloading give the turned picture too.
        for url in (f"/api/photos/{photo_id}/original", f"/api/photos/{photo_id}/download"):
            full = await client.get(url)
            assert full.status_code == 200, url
            with Image.open(io.BytesIO(full.content)) as f:
                assert f.size == (before["height"], before["width"]) and _is_red(f.getpixel((f.width - 5, f.height // 2))), url

        # Faces and hidden faces turned with the picture.
        conn = await get_db_connection()
        try:
            async with conn.execute("SELECT box_x, box_y, box_w, box_h FROM faces WHERE id = ?;", (face_id,)) as cur:
                assert tuple(await cur.fetchone()) == pytest.approx((0.4, 0.1, 0.4, 0.3))
            async with conn.execute("SELECT box_x, box_y, box_w, box_h FROM face_dismissals WHERE photo_id = ?;", (photo_id,)) as cur:
                assert tuple(await cur.fetchone()) == pytest.approx((0.3, 0.5, 0.2, 0.2))
        finally:
            await conn.close()

        # Turning back: the size and the plain thumbnail return.
        res = await client.post(f"/api/photos/{photo_id}/turn", json={"direction": "left"})
        assert res.json()["rotation"] == 0
        back = await _photo(photo_id)
        assert (back["width"], back["height"]) == (before["width"], before["height"])
        assert not resolve_stored_path(back["thumbnail_path"]).name.endswith("_r90.webp")
        prev = await client.get(f"/api/photos/{photo_id}/preview")
        assert '-r' not in prev.headers.get("etag", "")


@pytest.mark.asyncio
async def test_videos_vault_and_trash_photos_are_not_turned():
    await run_migrations()
    with tempfile.TemporaryDirectory() as tmp:
        photo_id = await _import(_red_top(Path(tmp) / "refused.jpg"))
    async with _client() as client:
        await _execute("UPDATE photos SET mime_type = 'video/mp4' WHERE id = ?;", (photo_id,))
        assert (await client.post(f"/api/photos/{photo_id}/turn", json={"direction": "right"})).status_code == 400
        await _execute("UPDATE photos SET mime_type = 'image/jpeg', is_encrypted = 1 WHERE id = ?;", (photo_id,))
        assert (await client.post(f"/api/photos/{photo_id}/turn", json={"direction": "right"})).status_code == 403
        await _execute("UPDATE photos SET is_encrypted = 0, trashed_at = CURRENT_TIMESTAMP WHERE id = ?;", (photo_id,))
        assert (await client.post(f"/api/photos/{photo_id}/turn", json={"direction": "right"})).status_code == 400
        assert (await client.post("/api/photos/999999/turn", json={"direction": "right"})).status_code == 404
        await _execute("UPDATE photos SET trashed_at = NULL WHERE id = ?;", (photo_id,))
        batch = await client.post("/api/photos/batch-turn", json={"photo_ids": [photo_id, 999999], "direction": "left"})
        assert batch.json()["skipped"] == 1 and batch.json()["turned"][0]["rotation"] == 270
    assert (await _photo(photo_id))["rotation"] == 270


@pytest.mark.asyncio
async def test_a_turn_made_meanwhile_is_never_undone(monkeypatch):
    """Two turns at once: the second finds the turn changed and is refused, not applied on top."""
    await run_migrations()
    with tempfile.TemporaryDirectory() as tmp:
        photo_id = await _import(_red_top(Path(tmp) / "race.jpg"))
    from engine.services import thumbnail_service

    real = thumbnail_service.generate_micro_thumbnail

    def thumbnail_while_another_turn_lands(*args, **kwargs):
        import sqlite3

        with sqlite3.connect(settings.database_path) as other:  # another request turns it now
            other.execute("UPDATE photos SET rotation = 180 WHERE id = ?;", (photo_id,))
        return real(*args, **kwargs)

    monkeypatch.setattr(thumbnail_service, "generate_micro_thumbnail", thumbnail_while_another_turn_lands)
    async with _client() as client:
        res = await client.post(f"/api/photos/{photo_id}/turn", json={"direction": "right"})
    assert res.status_code == 409
    assert (await _photo(photo_id))["rotation"] == 180


@pytest.mark.asyncio
async def test_new_files_made_later_keep_the_turned_size():
    """8K, size changes and the vault write the size of the file they make; a turned photo keeps
    its size as shown."""
    await run_migrations()
    with tempfile.TemporaryDirectory() as tmp:
        photo_id = await _import(_red_top(Path(tmp) / "later.jpg"))
    await _execute("UPDATE photos SET rotation = 90 WHERE id = ?;", (photo_id,))
    await _execute(f"UPDATE photos SET {photo_turn.SHOWN_SIZE_SQL} WHERE id = ?;", (*photo_turn.shown_size_params(7680, 5120), photo_id))
    row = await _photo(photo_id)
    assert (row["width"], row["height"]) == (5120, 7680)
    await _execute("UPDATE photos SET rotation = 0 WHERE id = ?;", (photo_id,))
    await _execute(f"UPDATE photos SET {photo_turn.SHOWN_SIZE_SQL} WHERE id = ?;", (*photo_turn.shown_size_params(7680, 5120), photo_id))
    row = await _photo(photo_id)
    assert (row["width"], row["height"]) == (7680, 5120)


def test_an_improved_copy_of_a_turned_photo_is_written_upright():
    source = io.BytesIO()
    _red_top_img = Image.new("RGB", (60, 40), BLUE)
    _red_top_img.paste(RED, (0, 0, 60, 20))
    _red_top_img.save(source, "JPEG")
    data, width, height = photo_versions.encode_version(source.getvalue(), source.getvalue(), "colour", 60, turn=90)
    assert (width, height) == (40, 60)
    with Image.open(io.BytesIO(data)) as im:
        assert im.size == (40, 60) and _is_red(im.convert("RGB").getpixel((35, 30)))


def test_collages_turn_photos_and_cut_around_faces(tmp_path):
    """A tall photo with a face at the very top, in a wide box: the centre cut lost the face."""
    tall = Image.new("RGB", (400, 1600), BLUE)
    tall.paste(RED, (0, 0, 400, 200))  # the "face", in the top eighth
    path = tall_path = tmp_path / "tall.jpg"
    tall.save(tall_path, "JPEG")
    other = tmp_path / "other.jpg"
    Image.new("RGB", (400, 400), (20, 200, 20)).save(other, "JPEG")

    def top_of_first_box(focus):
        canvas = collage_service.render_collage([path, other], layout="mosaic", canvas_width=1600, canvas_height=400, focus=focus)
        box = collage_service.compute_mosaic_boxes(2, 1600, 400)[0]
        return canvas.getpixel((box[0] + 20, box[1] + 10))

    assert not _is_red(top_of_first_box(None))  # leaning a little to the top isn't enough here
    assert _is_red(top_of_first_box([(0.5, 0.05), None]))  # aimed at the face: it is in

    sideways = tmp_path / "sideways.jpg"
    _red_top(sideways, (800, 400))
    canvas = collage_service.render_collage([sideways, other], layout="mosaic", canvas_width=800, canvas_height=800, turns=[90, 0])
    box = collage_service.compute_mosaic_boxes(2, 800, 800)[0]
    assert _is_red(canvas.getpixel((box[2] - 10, (box[1] + box[3]) // 2)))  # the turned top is on the right


@pytest.mark.asyncio
async def test_focus_points_follow_the_bigger_faces_and_skip_the_vault():
    await run_migrations()
    with tempfile.TemporaryDirectory() as tmp:
        group = await _import(_red_top(Path(tmp) / "group.jpg"))
        secret = await _import(_red_top(Path(tmp) / "secret.jpg", (500, 300)))
    # A big face top-left and a small one bottom-right: the focus stays near the big face.
    await _execute("INSERT INTO faces (photo_id, box_x, box_y, box_w, box_h, embedding) VALUES (?, 0.1, 0.1, 0.3, 0.3, '[]');", (group,))
    await _execute("INSERT INTO faces (photo_id, box_x, box_y, box_w, box_h, embedding) VALUES (?, 0.8, 0.8, 0.1, 0.1, '[]');", (group,))
    await _execute("INSERT INTO faces (photo_id, box_x, box_y, box_w, box_h, embedding) VALUES (?, 0.4, 0.4, 0.2, 0.2, '[]');", (secret,))
    await _execute("UPDATE photos SET is_encrypted = 1 WHERE id = ?;", (secret,))
    conn = await get_db_connection()
    try:
        points = await photo_focus.focus_points(conn)
    finally:
        await conn.close()
    x, y = points[group]
    assert 0.25 < x < 0.27 and 0.2 < y < 0.23  # big face's middle (0.25, 0.25), raised for the hair
    assert secret not in points
    async with _client() as client:
        listed = {p[0]: p[1:] for p in (await client.get("/api/photos/focus")).json()["points"]}
    assert listed[group] == [round(x, 3), round(y, 3)] and secret not in listed


@pytest.mark.asyncio
async def test_story_slow_zoom_aims_at_the_middle_of_the_face():
    await run_migrations()
    from engine.services.stories_service import generate_through_the_years_story

    with tempfile.TemporaryDirectory() as tmp:
        first = await _import(_red_top(Path(tmp) / "year_one.jpg"))
        second = await _import(_red_top(Path(tmp) / "year_two.jpg", (640, 400)))
    person = await _execute("INSERT INTO persons (name) VALUES ('Zoom test');")
    for pid, year in ((first, "2019"), (second, "2020")):
        await _execute("UPDATE photos SET taken_at = ? WHERE id = ?;", (f"{year}-05-01 10:00:00", pid))
        await _execute(
            "INSERT INTO faces (photo_id, person_id, box_x, box_y, box_w, box_h, embedding) VALUES (?, ?, 0.1, 0.2, 0.3, 0.4, '[]');",
            (pid, person),
        )
    story = await generate_through_the_years_story(person)
    assert story is not None
    for slide in story.slides:
        assert (slide.focal_x, slide.focal_y) == pytest.approx((0.25, 0.4))


@pytest.mark.asyncio
async def test_faces_are_found_again_after_a_turn(monkeypatch):
    """The rescan uses the turned picture and only runs when the face models are already here."""
    await run_migrations()
    monkeypatch.undo()  # the real scheduling, for this test
    with tempfile.TemporaryDirectory() as tmp:
        photo_id = await _import(_red_top(Path(tmp) / "rescan.jpg"))
    seen = []

    async def fake_scan(conn, row, thumbnails_dir):
        seen.append(row["id"])
        return 0

    from engine.services import face_recognition_service, face_scan_worker

    monkeypatch.setattr(face_scan_worker, "scan_photo_faces", fake_scan)
    monkeypatch.setattr(face_recognition_service, "ensure_face_models", lambda: None)
    monkeypatch.setattr(turn_service, "_faces_models_present", lambda: True)
    real_rescan = turn_service._rescan_faces
    monkeypatch.setattr(turn_service, "_rescan_faces", lambda pid: real_rescan(pid, delay=0))
    await turn_service.turn_photo(photo_id, "right")
    await turn_service.wait_for_face_rescans()
    assert seen == [photo_id]

    seen.clear()
    monkeypatch.setattr(turn_service, "_faces_models_present", lambda: False)
    await turn_service.turn_photo(photo_id, "right")
    await turn_service.wait_for_face_rescans()
    assert seen == []  # no models here: nothing is downloaded or scanned
