"""Wrong photos under a name (owner report 2026-11-29, T50).

One look-alike face chained different people into one group, naming the group named all of
them, and the naming card showed only one face. Covers the stricter grouping, the varied faces
on "Who is this?", naming that never renames, and Check photos on a person's page.
"""

import json
import uuid

import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from engine.database import get_db_connection, run_migrations
from engine.main import app
from engine.services.face_clustering_service import (
    GROUPING_RULE_KEY,
    cluster_embeddings,
    regroup_if_rule_changed,
    varied_faces,
)
from engine.services.face_recognition_service import EMBEDDING_MODEL
from engine.services.person_check_service import split_for_check

DIM = 128


def unit(seed: int, base: np.ndarray | None = None, mix: float = 0.0) -> np.ndarray:
    """A random unit vector; with `base`, (1 - mix) * base + mix * noise, normalised."""
    rng = np.random.default_rng(seed)
    v = rng.normal(size=DIM).astype(np.float32)
    v /= np.linalg.norm(v)
    if base is not None:
        v = (1 - mix) * base + mix * v
        v /= np.linalg.norm(v)
    return v


def two_people_and_a_bridge():
    """Three faces of A, three of B (A and B unalike) and one blurry face halfway between."""
    a, b = unit(1), unit(2)
    b = b - (b @ a) * a
    b /= np.linalg.norm(b)
    bridge = (a + b) / np.linalg.norm(a + b)  # 0.71 like A and like B.
    faces = [unit(10 + i, a, 0.1) for i in range(3)] + [unit(20 + i, b, 0.1) for i in range(3)] + [bridge]
    return np.stack(faces)


# ── Grouping ─────────────────────────────────────────────────────────────────

def test_one_look_alike_face_no_longer_chains_two_people_together():
    embs = two_people_and_a_bridge()
    # The old rule (any one pair is enough) put all seven in one group.
    assert cluster_embeddings(embs, group_similarity=-1.0) == [[0, 1, 2, 3, 4, 5, 6]]
    groups = cluster_embeddings(embs)
    assert not any({0, 3} <= set(g) for g in groups)
    assert sorted(sorted(g) for g in groups if 6 not in g) in ([[3, 4, 5]], [[0, 1, 2]])


def test_varied_faces_show_both_people_of_a_mixed_group():
    embs = two_people_and_a_bridge()
    # Starting from a face of A, the next pick is a face of B (not more of A).
    picked = varied_faces(embs, 2, first=0)
    assert picked[0] == 0 and picked[1] in (3, 4, 5)
    assert len(varied_faces(embs, 10)) == 7
    assert varied_faces(embs[:0], 3) == []


# ── Check photos: batches ────────────────────────────────────────────────────

def test_split_for_check_keeps_the_largest_group_and_batches_the_rest():
    meera, woman = unit(1), unit(2)
    embs = np.stack(
        [unit(10 + i, meera, 0.2) for i in range(4)]
        + [unit(20 + i, woman, 0.2) for i in range(3)]
        + [unit(99)]  # Someone else, alone.
    )
    photos = list(range(100, 108))
    main, batches = split_for_check(embs, photos, cover_index=0)
    assert sorted(main) == [0, 1, 2, 3]
    assert [sorted(b) for b in batches] == [[4, 5, 6], [7]]
    # Faces the owner already kept are never asked about again.
    main, batches = split_for_check(embs, photos, cover_index=0, confirmed=[4, 5, 6])
    assert [sorted(b) for b in batches] == [[7]]
    # A tie goes to the group with the profile face.
    main, _ = split_for_check(embs[[0, 1, 4, 5]], photos[:4], cover_index=2)
    assert sorted(main) == [2, 3]
    assert split_for_check(embs[:0], []) == ([], [])


# ── API ──────────────────────────────────────────────────────────────────────

async def _photo(conn) -> int:
    name = f"pc_{uuid.uuid4().hex}.jpg"
    cur = await conn.execute(
        "INSERT INTO photos (filename, filepath, file_hash, file_size) VALUES (?, ?, ?, 1) RETURNING id;",
        (name, f"photos/{name}", uuid.uuid4().hex),
    )
    return (await cur.fetchone())[0]


async def _face(conn, photo_id, vector, *, person_id=None, cluster_id=None, quality=0.9, medoid=0) -> int:
    cur = await conn.execute(
        "INSERT INTO faces (photo_id, person_id, cluster_id, box_x, box_y, box_w, box_h, quality_score, "
        "is_anchor_medoid, embedding, embedding_model) VALUES (?, ?, ?, 0.1, 0.1, 0.2, 0.2, ?, ?, ?, ?) RETURNING id;",
        (photo_id, person_id, cluster_id, quality, medoid, json.dumps([float(x) for x in vector]), EMBEDDING_MODEL),
    )
    return (await cur.fetchone())[0]


async def _person(conn, name: str) -> int:
    return (await (await conn.execute("INSERT INTO persons (name) VALUES (?) RETURNING id;", (name,))).fetchone())[0]


async def _fresh(conn):
    await conn.execute("DELETE FROM faces;")
    await conn.execute("DELETE FROM persons;")


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _rows(sql: str, args=()):
    conn = await get_db_connection()
    try:
        async with conn.execute(sql, args) as cur:
            return [tuple(r) for r in await cur.fetchall()]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_check_photos_offers_batches_and_remembers_both_answers():
    await run_migrations()
    meera_vec, woman_vec = unit(1), unit(2)
    conn = await get_db_connection()
    try:
        await _fresh(conn)
        meera = await _person(conn, "Meera")
        hers = [await _face(conn, await _photo(conn), unit(10 + i, meera_vec, 0.2), person_id=meera) for i in range(4)]
        woman = [await _face(conn, await _photo(conn), unit(20 + i, woman_vec, 0.2), person_id=meera) for i in range(3)]
        lone = await _face(conn, await _photo(conn), unit(99), person_id=meera)
        await conn.execute("UPDATE persons SET cover_face_id = ?, confirmed_count = 8 WHERE id = ?;", (hers[0], meera))
        await conn.commit()
    finally:
        await conn.close()

    async with _client() as client:
        check = (await client.get(f"/api/people/{meera}/check")).json()
        assert check["reference_face_ids"][0] == hers[0] and set(check["reference_face_ids"]) == set(hers)
        assert [sorted(b["face_ids"]) for b in check["batches"]] == [sorted(woman), [lone]]
        assert [b["photo_count"] for b in check["batches"]] == [3, 1]
        assert check["photo_count"] == 4

        # "Yes, Meera" for the lone face, "Not Meera" for the woman's.
        answer = (await client.post(f"/api/people/{meera}/check", json={"keep": [lone], "remove": woman})).json()
        assert answer["kept"] == 1 and answer["removed"] == 3 and answer["photo_count"] == 5
        assert answer["cover_face_id"] == hers[0]
        assert (await client.get(f"/api/people/{meera}/check")).json()["batches"] == []

        # Faces of someone else can't be answered for through this person.
        assert (await client.post(f"/api/people/{meera}/check", json={"keep": woman})).json()["kept"] == 0
        assert (await client.get("/api/people/999999/check")).status_code == 404
        assert (await client.post("/api/people/999999/check", json={"keep": []})).status_code == 404

    assert await _rows(f"SELECT COUNT(*) FROM faces WHERE person_id IS NULL AND id IN ({','.join('?' * 3)});", woman) == [(3,)]
    assert sorted(r[0] for r in await _rows("SELECT face_id FROM person_face_rejections WHERE person_id = ?;", (meera,))) == sorted(woman)
    assert await _rows("SELECT face_id FROM person_face_confirmations WHERE person_id = ?;", (meera,)) == [(lone,)]


@pytest.mark.asyncio
async def test_not_this_person_on_a_photo_is_remembered_and_moves_the_profile_face():
    await run_migrations()
    vec = unit(1)
    conn = await get_db_connection()
    try:
        await _fresh(conn)
        asha = await _person(conn, "Asha")
        photos = [await _photo(conn) for _ in range(3)]
        faces = [await _face(conn, p, unit(10 + i, vec, 0.2), person_id=asha, quality=0.5 + i / 10) for i, p in enumerate(photos)]
        await conn.execute("UPDATE persons SET cover_face_id = ? WHERE id = ?;", (faces[0], asha))
        await conn.execute("INSERT INTO person_face_confirmations (person_id, face_id) VALUES (?, ?);", (asha, faces[0]))
        await conn.commit()
    finally:
        await conn.close()

    async with _client() as client:
        res = (await client.post(f"/api/people/{asha}/unlink-photo/{photos[0]}")).json()
    assert res["unlinked_faces"] == 1 and res["remaining_photos"] == 2
    assert await _rows("SELECT face_id FROM person_face_rejections WHERE person_id = ?;", (asha,)) == [(faces[0],)]
    assert await _rows("SELECT COUNT(*) FROM person_face_confirmations;") == [(0,)]
    assert await _rows("SELECT cover_face_id, confirmed_count FROM persons WHERE id = ?;", (asha,)) == [(faces[2], 2)]


@pytest.mark.asyncio
async def test_naming_a_group_never_renames_faces_that_already_have_a_name():
    await run_migrations()
    vec = unit(1)
    conn = await get_db_connection()
    try:
        await _fresh(conn)
        asha = await _person(conn, "Asha")
        named = [await _face(conn, await _photo(conn), unit(10 + i, vec, 0.2), person_id=asha, cluster_id="cluster_x") for i in range(2)]
        new = await _face(conn, await _photo(conn), unit(20, vec, 0.2), cluster_id="cluster_x")
        await conn.commit()
    finally:
        await conn.close()

    async with _client() as client:
        res = await client.post("/api/people/tag-cluster", json={"cluster_id": "cluster_x", "name": "Riya"})
    assert res.status_code == 200 and res.json()["photos_tagged"] == 1
    riya = res.json()["person_id"]
    placeholders = ",".join("?" * 3)
    rows = dict(await _rows(f"SELECT id, person_id FROM faces WHERE id IN ({placeholders});", (*named, new)))
    assert rows == {named[0]: asha, named[1]: asha, new: riya}


@pytest.mark.asyncio
async def test_who_is_this_shows_varied_faces_so_a_mixed_group_is_visible():
    await run_migrations()
    a, b = unit(1), unit(2)
    conn = await get_db_connection()
    try:
        await _fresh(conn)
        medoid = await _face(conn, await _photo(conn), unit(10, a, 0.1), cluster_id="cluster_m", quality=1.0, medoid=1)
        for i in range(4):  # Clearer faces of A than the one face of B.
            await _face(conn, await _photo(conn), unit(11 + i, a, 0.1), cluster_id="cluster_m", quality=0.9)
        other = await _face(conn, await _photo(conn), unit(20, b, 0.1), cluster_id="cluster_m", quality=0.4)
        await conn.commit()
    finally:
        await conn.close()

    async with _client() as client:
        clusters = (await client.get("/api/people/clusters")).json()
    card = next(c for c in clusters if c["cluster_id"] == "cluster_m")
    assert card["medoid_face_id"] == medoid
    assert card["anchor_face_ids"][0] == medoid and card["anchor_face_ids"][1] == other
    assert len(card["anchor_face_ids"]) == 4


@pytest.mark.asyncio
async def test_a_kept_answer_follows_the_face_when_the_photo_is_scanned_again(tmp_path):
    from engine.services.face_scan_worker import save_scanned_faces

    await run_migrations()
    conn = await get_db_connection()
    try:
        await _fresh(conn)
        asha = await _person(conn, "Asha")
        photo = await _photo(conn)
        old = await _face(conn, photo, unit(1), person_id=asha)
        await conn.execute("INSERT INTO person_face_confirmations (person_id, face_id) VALUES (?, ?);", (asha, old))
        await conn.commit()
        found = [{
            "box_x": 0.11, "box_y": 0.1, "box_w": 0.2, "box_h": 0.2, "quality_score": 0.9,
            "embedding": [float(x) for x in unit(1)], "embedding_model": EMBEDDING_MODEL,
            "crop_thumbnail": Image.new("RGB", (8, 8)),
        }]
        inserted, deleted = await save_scanned_faces(conn, photo, found, tmp_path)
        await conn.commit()
        async with conn.execute("SELECT id, person_id FROM faces WHERE photo_id = ?;", (photo,)) as cur:
            (new_id, person), = [tuple(r) for r in await cur.fetchall()]
        async with conn.execute("SELECT person_id, face_id FROM person_face_confirmations;") as cur:
            confirmations = [tuple(r) for r in await cur.fetchall()]
    finally:
        await conn.close()
    assert inserted == 1 and deleted == [old] and person == asha
    assert confirmations == [(asha, new_id)]


@pytest.mark.asyncio
async def test_the_library_is_regrouped_once_when_the_rule_changes():
    await run_migrations()
    embs = two_people_and_a_bridge()
    conn = await get_db_connection()
    try:
        await _fresh(conn)
        await conn.execute("DELETE FROM app_settings WHERE key = ?;", (GROUPING_RULE_KEY,))
        ids = [await _face(conn, await _photo(conn), v, cluster_id="cluster_old") for v in embs]
        await conn.commit()
    finally:
        await conn.close()

    assert await regroup_if_rule_changed() is True
    groups = dict(await _rows(f"SELECT id, cluster_id FROM faces WHERE id IN ({','.join('?' * 7)});", ids))
    assert groups[ids[0]] != groups[ids[3]]  # A and B are no longer one group.
    assert await regroup_if_rule_changed() is False
