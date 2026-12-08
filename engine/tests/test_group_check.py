"""Check faces on a "Who is this?" card (owner report 2026-12-08, T63).

A group reached a second person through a face in between, and naming it would have named both.
Covers the stricter sorting inside one group, the "May be two people" hint, taking faces out
(grouped again only among themselves; remembered by every later regrouping and by "Same
person?"), "all one person", and the answer following its face when the photo is scanned again.
"""

import json
import uuid

import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from engine.database import get_db_connection, run_migrations
from engine.main import app
from engine.services.face_clustering_service import cluster_embeddings, recluster_all_faces
from engine.services.face_recognition_service import EMBEDDING_MODEL
from engine.services.group_check_service import sort_group

DIM = 128
A_FACES = 6  # Then one face of A leaning towards B, then four faces of B.


def unit(seed: int, base: np.ndarray | None = None, mix: float = 0.0) -> np.ndarray:
    """A random unit vector; with `base`, (1 - mix) * base + mix * noise, normalised."""
    rng = np.random.default_rng(seed)
    v = rng.normal(size=DIM).astype(np.float32)
    v /= np.linalg.norm(v)
    if base is not None:
        v = (1 - mix) * base + mix * v
        v /= np.linalg.norm(v)
    return v


def two_people_chained() -> np.ndarray:
    """Six faces of A, one of A turned towards B, and four of B (A and B 0.36 alike).

    The turned face matches B at about 0.50, so the library's rule joins all eleven (the
    sets average 0.38 alike, above its 0.35), but not the stricter 0.40 Check faces uses.
    """
    a, other = unit(1), unit(2)
    other = other - (other @ a) * a
    other /= np.linalg.norm(other)
    b = 0.36 * a + np.sqrt(1 - 0.36**2) * other
    turned = 0.85 * a + 0.15 * b
    turned /= np.linalg.norm(turned)
    faces = [unit(10 + i, a, 0.03) for i in range(A_FACES)] + [turned] + [unit(20 + i, b, 0.03) for i in range(4)]
    return np.stack(faces).astype(np.float32)


A = list(range(A_FACES + 1))  # Indices of A's faces, the turned one included.
B = list(range(A_FACES + 1, A_FACES + 5))


# ── Grouping and sorting ─────────────────────────────────────────────────────

def test_the_library_rule_joins_the_two_people_and_the_check_rule_does_not():
    embs = two_people_chained()
    assert cluster_embeddings(embs) == [A + B]
    assert sorted(cluster_embeddings(embs, group_similarity=0.40)) == [A, B]


def test_faces_kept_apart_are_never_grouped_together_again():
    embs = two_people_chained()
    # Only one face of each side is marked: the rest still can't bring the two together.
    splits = [None] * len(embs)
    splits[0] = {1: 0}
    splits[B[0]] = {1: 1}
    assert sorted(cluster_embeddings(embs, splits=splits)) == [A, B]
    # Faces on the same side of a split, or in another split, still join as usual.
    same_side = [{1: 0}] * len(embs)
    assert cluster_embeddings(embs, splits=same_side) == [A + B]


def test_sort_group_puts_the_second_person_in_the_second_row():
    embs = two_people_chained()
    photos = list(range(100, 100 + len(embs)))
    assert sort_group(embs, photos, main=0) == (A, B)
    # With B's main face, A's faces are the someone else.
    like, different = sort_group(embs, photos, main=B[1])
    assert like[0] == B[1] and sorted(like) == B and different == A


def test_sort_group_leaves_checked_faces_and_small_sets_with_the_main_face():
    embs = two_people_chained()
    photos = list(range(100, 100 + len(embs)))
    # Two of B already left on a card: two faces are too few to be someone else.
    assert sort_group(embs, photos, checked=B[:2]) == (A + B, [])
    # A group of one person only: nothing to move.
    assert sort_group(embs[:A_FACES], photos[:A_FACES]) == (list(range(A_FACES)), [])
    assert sort_group(embs[:2], photos[:2]) == ([0, 1], [])


# ── API ──────────────────────────────────────────────────────────────────────

async def _photo(conn) -> int:
    name = f"gc_{uuid.uuid4().hex}.jpg"
    cur = await conn.execute(
        "INSERT INTO photos (filename, filepath, file_hash, file_size) VALUES (?, ?, ?, 1) RETURNING id;",
        (name, f"photos/{name}", uuid.uuid4().hex),
    )
    return (await cur.fetchone())[0]


async def _face(conn, photo_id, vector, *, person_id=None, cluster_id=None, quality=0.9) -> int:
    cur = await conn.execute(
        "INSERT INTO faces (photo_id, person_id, cluster_id, box_x, box_y, box_w, box_h, quality_score, "
        "is_anchor_medoid, embedding, embedding_model) VALUES (?, ?, ?, 0.1, 0.1, 0.2, 0.2, ?, 0, ?, ?) RETURNING id;",
        (photo_id, person_id, cluster_id, quality, json.dumps([float(x) for x in vector]), EMBEDDING_MODEL),
    )
    return (await cur.fetchone())[0]


async def _seed_chained_group() -> list:
    """The eleven faces, one photo each, grouped the way the library groups them."""
    await run_migrations()
    conn = await get_db_connection()
    try:
        await conn.execute("DELETE FROM faces;")
        await conn.execute("DELETE FROM persons;")
        await conn.execute("DELETE FROM face_splits;")
        # A's faces are the clearest, so the group's main face is one of A's.
        ids = [
            await _face(conn, await _photo(conn), v, quality=0.95 if i in A else 0.6)
            for i, v in enumerate(two_people_chained())
        ]
        await conn.commit()
    finally:
        await conn.close()
    await recluster_all_faces()
    return ids


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def _cards(client) -> dict:
    return {c["cluster_id"]: c for c in (await client.get("/api/people/clusters")).json()}


@pytest.mark.asyncio
async def test_check_faces_takes_the_second_person_out_for_good():
    ids = await _seed_chained_group()
    a_ids, b_ids = [ids[i] for i in A], [ids[i] for i in B]
    group = f"cluster_{ids[0]}"

    async with _client() as client:
        cards = await _cards(client)
        assert list(cards) == [group]
        assert cards[group]["photo_count"] == 11 and cards[group]["may_be_two"] is True

        check = (await client.get(f"/api/people/clusters/{group}/check")).json()
        assert check["main_face_id"] == cards[group]["medoid_face_id"] == check["like"][0]
        assert sorted(check["like"]) == a_ids and check["different"] == b_ids

        answer = await client.post(f"/api/people/clusters/{group}/check", json={"apart": b_ids})
        assert answer.status_code == 200
        assert answer.json() == {
            "cluster_id": group,
            "photo_count": 7,
            "apart_cluster_ids": [f"cluster_{b_ids[0]}"],
            "apart_photo_count": 4,
        }

        cards = await _cards(client)
        assert {c: (cards[c]["photo_count"], cards[c]["may_be_two"]) for c in cards} == {
            group: (7, False),
            f"cluster_{b_ids[0]}": (4, False),
        }

    # Every later regrouping (after an import or a face scan) keeps them out.
    await recluster_all_faces()
    async with _client() as client:
        assert sorted((await _cards(client)).keys()) == sorted([group, f"cluster_{b_ids[0]}"])


@pytest.mark.asyncio
async def test_faces_picked_by_hand_each_get_a_card_and_stay_apart():
    """Owner, 2026-12-08: in a group of four, two were one person and the other two were not."""
    await run_migrations()
    a, b = unit(1), unit(2)
    conn = await get_db_connection()
    try:
        await conn.execute("DELETE FROM faces;")
        await conn.execute("DELETE FROM face_splits;")
        same = [await _face(conn, await _photo(conn), unit(10 + i, a, 0.05), cluster_id="cluster_four") for i in range(2)]
        # Alike to each other: the library's rule would put these two together.
        others = [await _face(conn, await _photo(conn), unit(90 + i, b, 0.05), cluster_id="cluster_four", quality=0.5) for i in range(2)]
        await conn.commit()
    finally:
        await conn.close()

    async with _client() as client:
        check = (await client.get("/api/people/clusters/cluster_four/check")).json()
        assert check["different"] == []  # Too few to sort out: the owner picks them.
        res = (await client.post("/api/people/clusters/cluster_four/check", json={"apart": others})).json()
        assert res["photo_count"] == 2 and res["apart_photo_count"] == 2
        assert res["cluster_id"] == f"cluster_{same[0]}"
        assert res["apart_cluster_ids"] == [f"cluster_{others[0]}", f"cluster_{others[1]}"]

    # Not after the next regrouping either: not back with the two left, not with each other.
    await recluster_all_faces()
    async with _client() as client:
        cards = await _cards(client)
    assert {c: cards[c]["photo_count"] for c in cards} == {f"cluster_{same[0]}": 2, **{f"cluster_{f}": 1 for f in others}}


@pytest.mark.asyncio
async def test_a_sorted_out_set_stays_together_and_a_face_picked_by_hand_goes_alone():
    ids = await _seed_chained_group()
    a_ids, b_ids = [ids[i] for i in A], [ids[i] for i in B]
    group = f"cluster_{ids[0]}"
    async with _client() as client:
        res = (await client.post(f"/api/people/clusters/{group}/check", json={"apart": b_ids + [a_ids[-1]]})).json()
    assert res["apart_cluster_ids"] == [f"cluster_{b_ids[0]}", f"cluster_{a_ids[-1]}"]
    assert res["photo_count"] == 6 and res["apart_photo_count"] == 5


@pytest.mark.asyncio
async def test_all_one_person_stops_the_hint():
    ids = await _seed_chained_group()
    group = f"cluster_{ids[0]}"
    async with _client() as client:
        res = await client.post(f"/api/people/clusters/{group}/check", json={"apart": []})
        assert res.status_code == 200 and res.json()["apart_cluster_ids"] == []
        assert res.json()["photo_count"] == 11
        assert (await _cards(client))[group]["may_be_two"] is False
        assert (await client.get(f"/api/people/clusters/{group}/check")).json()["different"] == []


@pytest.mark.asyncio
async def test_check_faces_refuses_a_stale_or_empty_answer():
    ids = await _seed_chained_group()
    group = f"cluster_{ids[0]}"
    async with _client() as client:
        assert (await client.get("/api/people/clusters/cluster_0/check")).status_code == 404
        # A face that isn't on the card (any more): the card changed, nothing is saved.
        res = await client.post(f"/api/people/clusters/{group}/check", json={"apart": [ids[-1], 999999]})
        assert res.status_code == 409
        assert (await client.post("/api/people/clusters/cluster_0/check", json={"apart": []})).status_code == 409
        # Every face: one has to stay.
        assert (await client.post(f"/api/people/clusters/{group}/check", json={"apart": ids})).status_code == 400
        assert len(await _cards(client)) == 1
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT COUNT(*) FROM face_splits;") as cur:
            assert (await cur.fetchone())[0] == 0
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_same_person_never_offers_faces_kept_apart_from_that_person():
    await run_migrations()
    vec = unit(1)
    conn = await get_db_connection()
    try:
        await conn.execute("DELETE FROM faces;")
        await conn.execute("DELETE FROM persons;")
        person = (await (await conn.execute("INSERT INTO persons (name) VALUES ('Person A') RETURNING id;")).fetchone())[0]
        named = [await _face(conn, await _photo(conn), unit(10 + i, vec, 0.2), person_id=person) for i in range(3)]
        open_faces = [await _face(conn, await _photo(conn), unit(20 + i, vec, 0.2), cluster_id="cluster_open") for i in range(2)]
        await conn.commit()
    finally:
        await conn.close()

    async with _client() as client:
        offered = (await client.get("/api/people/merge-suggestions")).json()
        assert [(s["person_id"], s["cluster_id"]) for s in offered] == [(person, "cluster_open")]

        conn = await get_db_connection()
        try:
            await conn.execute("INSERT INTO face_splits (split_id, face_id, side) VALUES (1, ?, 0), (1, ?, 1);", (named[0], open_faces[0]))
            await conn.commit()
        finally:
            await conn.close()
        assert (await client.get("/api/people/merge-suggestions")).json() == []


@pytest.mark.asyncio
async def test_a_check_faces_answer_follows_the_face_when_the_photo_is_scanned_again(tmp_path):
    from engine.services.face_scan_worker import save_scanned_faces

    await run_migrations()
    conn = await get_db_connection()
    try:
        await conn.execute("DELETE FROM faces;")
        photo = await _photo(conn)
        old = await _face(conn, photo, unit(1))
        await conn.execute("INSERT INTO face_splits (split_id, face_id, side) VALUES (7, ?, 1);", (old,))
        await conn.commit()
        found = [{
            "box_x": 0.11, "box_y": 0.1, "box_w": 0.2, "box_h": 0.2, "quality_score": 0.9,
            "embedding": [float(x) for x in unit(1)], "embedding_model": EMBEDDING_MODEL,
            "crop_thumbnail": Image.new("RGB", (8, 8)),
        }, {
            "box_x": 0.6, "box_y": 0.6, "box_w": 0.2, "box_h": 0.2, "quality_score": 0.9,
            "embedding": [float(x) for x in unit(2)], "embedding_model": EMBEDDING_MODEL,
            "crop_thumbnail": Image.new("RGB", (8, 8)),
        }]
        inserted, deleted = await save_scanned_faces(conn, photo, found, tmp_path)
        await conn.commit()
        async with conn.execute("SELECT id FROM faces WHERE photo_id = ? ORDER BY box_x;", (photo,)) as cur:
            same_place, elsewhere = [r[0] for r in await cur.fetchall()]
        async with conn.execute("SELECT split_id, face_id, side FROM face_splits;") as cur:
            rows = [tuple(r) for r in await cur.fetchall()]
    finally:
        await conn.close()
    assert inserted == 2 and deleted == [old]
    assert rows == [(7, same_place, 1)]
