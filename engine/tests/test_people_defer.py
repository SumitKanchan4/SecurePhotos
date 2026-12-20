"""Tests for 'Name later' on unnamed 'Who is this?' face groups."""

import uuid

import numpy as np
import pytest
from httpx import ASGITransport, AsyncClient

from engine.database import get_db_connection, run_migrations
from engine.main import app


async def _add_cluster(conn, cluster_id: str, photo_count: int) -> None:
    for i in range(photo_count):
        sha = uuid.uuid4().hex
        cur = await conn.execute(
            """
            INSERT INTO photos (filename, filepath, file_hash, file_size, mime_type, is_encrypted, trashed_at)
            VALUES (?, ?, ?, 1000, 'image/jpeg', 0, NULL);
            """,
            (f"{cluster_id}_{i}.jpg", f"photos/{cluster_id}_{i}.jpg", sha),
        )
        photo_id = cur.lastrowid
        embedding = np.zeros(128, dtype=np.float32).tobytes()
        await conn.execute(
            """
            INSERT INTO faces (photo_id, cluster_id, box_x, box_y, box_w, box_h, embedding, quality_score, is_anchor_medoid)
            VALUES (?, ?, 0.1, 0.1, 0.2, 0.2, ?, 0.9, ?);
            """,
            (photo_id, cluster_id, embedding, 1 if i == 0 else 0),
        )


@pytest.mark.asyncio
async def test_defer_moves_cluster_to_back_without_deleting_faces():
    await run_migrations()
    conn = await get_db_connection()
    try:
        await _add_cluster(conn, "cluster_a", 5)
        await _add_cluster(conn, "cluster_b", 3)
        await _add_cluster(conn, "cluster_c", 1)
        await conn.commit()
    finally:
        await conn.close()

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        before = [c["cluster_id"] for c in (await client.get("/api/people/clusters")).json()]
        assert before == ["cluster_a", "cluster_b", "cluster_c"]

        res = await client.post("/api/people/clusters/cluster_a/defer")
        assert res.status_code == 200
        assert res.json() == {"status": "deferred", "cluster_id": "cluster_a"}

        after = [c["cluster_id"] for c in (await client.get("/api/people/clusters")).json()]
        assert after == ["cluster_b", "cluster_c", "cluster_a"]

        # Deferring another cluster puts it behind the previously deferred one.
        res2 = await client.post("/api/people/clusters/cluster_b/defer")
        assert res2.status_code == 200
        after_second = [c["cluster_id"] for c in (await client.get("/api/people/clusters")).json()]
        assert after_second == ["cluster_c", "cluster_a", "cluster_b"]

        # Re-deferring cluster_a moves it to the very end again.
        res3 = await client.post("/api/people/clusters/cluster_a/defer")
        assert res3.status_code == 200
        after_third = [c["cluster_id"] for c in (await client.get("/api/people/clusters")).json()]
        assert after_third == ["cluster_c", "cluster_b", "cluster_a"]

        # Naming a deferred cluster clears its deferred entry.
        tag_res = await client.post(
            "/api/people/tag-cluster",
            json={"cluster_id": "cluster_b", "name": "Priya"},
        )
        assert tag_res.status_code == 200

    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT COUNT(*) FROM faces WHERE cluster_id = 'cluster_a';") as cur:
            assert (await cur.fetchone())[0] == 5
        async with conn.execute("SELECT cluster_id FROM deferred_clusters;") as cur:
            assert [r[0] for r in await cur.fetchall()] == ["cluster_a"]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_defer_unknown_cluster_returns_404():
    await run_migrations()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post("/api/people/clusters/does_not_exist/defer")
        assert res.status_code == 404
