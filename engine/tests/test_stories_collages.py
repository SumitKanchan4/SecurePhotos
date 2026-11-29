"""Stories and collage ideas show the right photos (owner feedback 2026-11-29).

- T55: a photo moved to Trash or the vault leaves every story; a story with fewer than 2 photos
  left isn't listed, and its cover moves to a photo still shown.
- T53: "Moments with {name}" uses only photos where the person is clearly in it.
- T54: stories and collages leave out photos where someone unnamed, or hidden as "Someone I
  won't name", is one of the main faces.
"""

import json
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from engine.database import get_db_connection, run_migrations
from engine.main import app
from engine.services.collage_service import collage_photo, pick_person_photos
from engine.services.photo_people import only_named_main_faces
from engine.services.stories_service import story_photo


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


_ADDED = ("photos", "stories", "persons", "albums")


@pytest.fixture(autouse=True)
async def _leave_no_rows_behind():
    """Each test removes what it added, so other test files see the library as before."""
    await run_migrations()
    conn = await get_db_connection()
    try:
        before = {}
        for table in _ADDED:
            async with conn.execute(f"SELECT COALESCE(MAX(id), 0) FROM {table};") as cur:
                before[table] = (await cur.fetchone())[0]
    finally:
        await conn.close()
    yield
    conn = await get_db_connection()
    try:
        for table in _ADDED:  # Faces, story items, album links and hidden places go with them.
            await conn.execute(f"DELETE FROM {table} WHERE id > ?;", (before[table],))
        await conn.commit()
    finally:
        await conn.close()


async def _photo(conn, *, taken="2024-05-01 10:00:00", favorite=0, encrypted=0) -> int:
    name = f"sc_{uuid.uuid4().hex}.jpg"
    cur = await conn.execute(
        "INSERT INTO photos (filename, filepath, file_hash, file_size, taken_at, is_favorite, is_encrypted) "
        "VALUES (?, ?, ?, 1, ?, ?, ?) RETURNING id;",
        (name, f"photos/{name}", uuid.uuid4().hex, taken, favorite, encrypted),
    )
    return (await cur.fetchone())[0]


async def _face(conn, photo_id, *, person_id=None, size=0.2, quality=0.9) -> int:
    cur = await conn.execute(
        "INSERT INTO faces (photo_id, person_id, box_x, box_y, box_w, box_h, quality_score, embedding) "
        "VALUES (?, ?, 0.1, 0.1, ?, ?, ?, ?) RETURNING id;",
        (photo_id, person_id, size, size, quality, json.dumps([0.0])),
    )
    return (await cur.fetchone())[0]


async def _ids(conn, sql: str, ids) -> list:
    marks = ",".join("?" * len(ids))
    async with conn.execute(sql.format(marks=marks), ids) as cur:
        return sorted(r[0] for r in await cur.fetchall())


# ── T55: deleted photos leave stories ────────────────────────────────────────

@pytest.mark.asyncio
async def test_photos_in_trash_or_the_vault_leave_a_story():
    await run_migrations()
    conn = await get_db_connection()
    try:
        photos = [await _photo(conn, taken=f"2024-05-0{i + 1} 10:00:00") for i in range(3)]
        cur = await conn.execute(
            "INSERT INTO stories (title, story_type, vibe_mood, is_saved, cover_photo_id) VALUES ('Trip', 'vacation_adventure', 'upbeat', 1, ?) RETURNING id;",
            (photos[0],),
        )
        story = (await cur.fetchone())[0]
        for order, pid in enumerate(photos):
            await conn.execute("INSERT INTO story_items (story_id, photo_id, sort_order) VALUES (?, ?, ?);", (story, pid, order))
        await conn.execute("UPDATE photos SET trashed_at = CURRENT_TIMESTAMP WHERE id = ?;", (photos[0],))
        await conn.commit()
    finally:
        await conn.close()

    async with _client() as client:
        listed = next(s for s in (await client.get("/api/stories?saved_only=true")).json() if s["id"] == story)
        assert listed["slides_count"] == 2 and listed["cover_photo_id"] == photos[1]
        assert listed["first_taken_at"].startswith("2024-05-02")
        assert [s["photo_id"] for s in (await client.get(f"/api/stories/{story}")).json()["slides"]] == photos[1:]

        # One more photo moved to the vault: one left, so the story isn't listed.
        conn = await get_db_connection()
        try:
            await conn.execute("UPDATE photos SET is_encrypted = 1 WHERE id = ?;", (photos[2],))
            await conn.commit()
        finally:
            await conn.close()
        assert story not in [s["id"] for s in (await client.get("/api/stories")).json()]
        assert [s["photo_id"] for s in (await client.get(f"/api/stories/{story}")).json()["slides"]] == [photos[1]]

        # Restored from Trash: back with its photos.
        conn = await get_db_connection()
        try:
            await conn.execute("UPDATE photos SET trashed_at = NULL WHERE id = ?;", (photos[0],))
            await conn.commit()
        finally:
            await conn.close()
        listed = next(s for s in (await client.get("/api/stories")).json() if s["id"] == story)
        assert listed["slides_count"] == 2 and listed["cover_photo_id"] == photos[0]


# ── T53: "Moments with {name}" ───────────────────────────────────────────────

def _f(photo_id, area, quality=0.9, biggest=None):
    return {"photo_id": photo_id, "area": area, "quality": quality, "biggest": biggest if biggest is not None else area}


def test_moments_with_someone_uses_only_photos_where_they_are_clearly_in_it():
    photo_map = {i: {"is_favorite": 0, "taken_at": f"2024-05-{i:02d} 10:00:00"} for i in range(1, 12)}
    photo_map[5]["is_favorite"] = 1
    photo_map[6]["taken_at"] = photo_map[7]["taken_at"]  # Two photos from the same day.
    faces = [
        _f(1, 0.0016),               # A tiny face in a crowd (4% of the photo's width).
        _f(2, 0.04, quality=0.2),    # Big but blurry.
        _f(3, 0.02, biggest=0.09),   # Someone else is the main face.
        _f(4, 0.09),
        _f(5, 0.01),                 # A favourite, clear enough: first.
        _f(6, 0.16),
        _f(7, 0.12),                 # Same day as 6: only the clearer one.
        _f(8, 0.05),
        _f(9, 0.06),
        _f(99, 0.2),                 # Not a photo collages may use (in Trash, a document...).
    ]
    assert pick_person_photos(faces, photo_map) == [5, 6, 4, 9]
    assert pick_person_photos(faces, photo_map, limit=2) == [5, 6]
    assert pick_person_photos([_f(1, 0.0016), _f(2, 0.04, quality=0.2)], photo_map) == []


# ── T54: people not to be named ──────────────────────────────────────────────

@pytest.mark.asyncio
async def test_photos_with_an_unnamed_or_hidden_main_face_stay_out_of_stories_and_collages():
    await run_migrations()
    conn = await get_db_connection()
    try:
        pid = (await (await conn.execute("INSERT INTO persons (name) VALUES ('Asha') RETURNING id;")).fetchone())[0]
        alone = await _photo(conn)
        await _face(conn, alone, person_id=pid)
        with_stranger = await _photo(conn)
        await _face(conn, with_stranger, person_id=pid)
        await _face(conn, with_stranger, size=0.18)  # An unnamed main face.
        background = await _photo(conn)
        await _face(conn, background, person_id=pid)
        await _face(conn, background, size=0.04)  # A small unnamed face behind: fine.
        hidden = await _photo(conn)
        await _face(conn, hidden, person_id=pid)
        await conn.execute(
            "INSERT INTO face_dismissals (photo_id, box_x, box_y, box_w, box_h, reason) VALUES (?, 0.5, 0.1, 0.2, 0.2, 'not_named');", (hidden,)
        )
        hidden_before = await _photo(conn)  # Hidden before reasons existed: counts as not named.
        await _face(conn, hidden_before, person_id=pid)
        await conn.execute("INSERT INTO face_dismissals (photo_id, box_x, box_y, box_w, box_h) VALUES (?, 0.5, 0.1, 0.2, 0.2);", (hidden_before,))
        cushion = await _photo(conn)  # "Not a face": never keeps a photo out.
        await _face(conn, cushion, person_id=pid)
        await conn.execute(
            "INSERT INTO face_dismissals (photo_id, box_x, box_y, box_w, box_h, reason) VALUES (?, 0.5, 0.1, 0.5, 0.5, 'not_a_face');", (cushion,)
        )
        no_faces = await _photo(conn)
        await conn.commit()

        everything = [alone, with_stranger, background, hidden, hidden_before, cushion, no_faces]
        kept = sorted([alone, background, cushion, no_faces])
        assert await _ids(conn, f"SELECT id FROM photos p WHERE id IN ({{marks}}) AND {only_named_main_faces('p')};", everything) == kept
        assert await _ids(conn, f"SELECT id FROM photos p WHERE id IN ({{marks}}) AND {story_photo('p')};", everything) == kept
        assert await _ids(conn, f"SELECT id FROM photos p WHERE id IN ({{marks}}) AND {collage_photo('p')};", everything) == kept
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_collage_ideas_never_use_a_saved_collage():
    await run_migrations()
    conn = await get_db_connection()
    try:
        photo = await _photo(conn)
        collage = await _photo(conn)
        album = (await (await conn.execute("INSERT INTO albums (name) VALUES ('Collages') RETURNING id;")).fetchone())[0]
        await conn.execute("INSERT INTO photo_album (photo_id, album_id) VALUES (?, ?);", (collage, album))
        await conn.commit()
        assert await _ids(conn, f"SELECT id FROM photos p WHERE id IN ({{marks}}) AND {collage_photo('p')};", [photo, collage]) == [photo]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_hiding_a_group_remembers_why():
    await run_migrations()
    conn = await get_db_connection()
    try:
        groups = {}
        for name in ("c_stranger", "c_toy", "c_plain"):
            photo = await _photo(conn)
            face = await _face(conn, photo)
            await conn.execute("UPDATE faces SET cluster_id = ? WHERE id = ?;", (name, face))
            groups[name] = photo
        await conn.commit()
    finally:
        await conn.close()

    async with _client() as client:
        assert (await client.post("/api/people/clusters/c_stranger/dismiss?reason=not_named")).json()["faces_removed"] == 1
        assert (await client.post("/api/people/clusters/c_toy/dismiss?reason=not_a_face")).status_code == 200
        assert (await client.post("/api/people/clusters/c_plain/dismiss")).status_code == 200
        assert (await client.post("/api/people/clusters/c_plain/dismiss?reason=whatever")).status_code == 400

    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT photo_id, reason FROM face_dismissals WHERE photo_id IN (?, ?, ?);", tuple(groups.values())) as cur:
            reasons = {r["photo_id"]: r["reason"] for r in await cur.fetchall()}
    finally:
        await conn.close()
    assert reasons == {groups["c_stranger"]: "not_named", groups["c_toy"]: "not_a_face", groups["c_plain"]: "not_a_face"}
