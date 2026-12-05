"""Importing from this computer straight into an album (T56, owner 2026-12-05).

The album fills while the import runs (each photo goes in as soon as it is imported, not all at
the end), the progress says how many have gone in, and the result names the files that couldn't
be read.
"""

import tempfile
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from engine.api import photos as photos_api
from engine.database import get_db_connection, run_migrations
from engine.main import app


def _client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test", timeout=120)


def _jpeg(path: Path, colour) -> Path:
    Image.new("RGB", (64, 48), colour).save(path, "JPEG")
    return path


async def _new_album(name: str) -> int:
    conn = await get_db_connection()
    try:
        cur = await conn.execute("INSERT INTO albums (name) VALUES (?);", (name,))
        await conn.commit()
        return int(cur.lastrowid)
    finally:
        await conn.close()


async def _album_photo_ids(album_id: int) -> list:
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT photo_id FROM photo_album WHERE album_id = ? ORDER BY photo_id;", (album_id,)) as cur:
            return [r[0] for r in await cur.fetchall()]
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_photos_go_into_the_album_while_the_import_runs(monkeypatch):
    await run_migrations()
    album_id = await _new_album("Fills as it goes")
    real_ingest = photos_api.ingest_single_photo
    seen_while_importing = []

    async def watching_ingest(conn, file_path, **kwargs):
        # Before each file after the first: what the album already holds and what progress says.
        seen_while_importing.append(
            (file_path.name, len(await _album_photo_ids(album_id)), photos_api.import_progress_state["album_linked"])
        )
        return await real_ingest(conn, file_path, **kwargs)

    monkeypatch.setattr(photos_api, "ingest_single_photo", watching_ingest)
    with tempfile.TemporaryDirectory() as tmp:
        files = [_jpeg(Path(tmp) / f"fill_{i}.jpg", (40 * i, 90, 160)) for i in range(1, 4)]
        async with _client() as client:
            res = await client.post(
                "/api/photos/import",
                json={"file_paths": [str(f) for f in files], "mode": "managed", "album_id": album_id},
            )
    assert res.status_code == 201
    data = res.json()
    assert data["imported"] == 3 and data["album_linked_count"] == 3
    # The second file starts with the first already in the album; the third with two.
    assert [(albums, progress) for _name, albums, progress in seen_while_importing] == [(0, 0), (1, 1), (2, 2)]
    album = await _album_photo_ids(album_id)
    assert sorted(album) == sorted(data["imported_photo_ids"])
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT cover_photo_id FROM albums WHERE id = ?;", (album_id,)) as cur:
            assert (await cur.fetchone())[0] == data["imported_photo_ids"][0]  # the first photo is the cover
    finally:
        await conn.close()


@pytest.mark.asyncio
async def test_the_result_names_files_that_could_not_be_read(monkeypatch):
    await run_migrations()
    album_id = await _new_album("Some unreadable")
    real_ingest = photos_api.ingest_single_photo

    async def failing_for_broken(conn, file_path, **kwargs):
        if file_path.name.startswith("broken"):
            raise OSError("cannot identify image file")
        return await real_ingest(conn, file_path, **kwargs)

    monkeypatch.setattr(photos_api, "ingest_single_photo", failing_for_broken)
    with tempfile.TemporaryDirectory() as tmp:
        good = _jpeg(Path(tmp) / "good_one.jpg", (12, 200, 30))
        broken = _jpeg(Path(tmp) / "broken_one.jpg", (200, 12, 30))
        async with _client() as client:
            res = await client.post(
                "/api/photos/import",
                json={"file_paths": [str(good), str(broken)], "mode": "managed", "album_id": album_id},
            )
    data = res.json()
    assert data["imported"] == 1 and data["failed"] == 1
    assert data["failed_names"] == ["broken_one.jpg"]
    assert len(await _album_photo_ids(album_id)) == 1


@pytest.mark.asyncio
async def test_an_album_deleted_during_the_import_stops_only_the_adding(monkeypatch):
    await run_migrations()
    album_id = await _new_album("Deleted halfway")
    real_ingest = photos_api.ingest_single_photo
    calls = {"n": 0}

    async def deleting_album_after_first(conn, file_path, **kwargs):
        calls["n"] += 1
        if calls["n"] == 2:
            c2 = await get_db_connection()
            try:
                await c2.execute("DELETE FROM albums WHERE id = ?;", (album_id,))
                await c2.commit()
            finally:
                await c2.close()
        return await real_ingest(conn, file_path, **kwargs)

    monkeypatch.setattr(photos_api, "ingest_single_photo", deleting_album_after_first)
    with tempfile.TemporaryDirectory() as tmp:
        files = [_jpeg(Path(tmp) / f"gone_{i}.jpg", (90, 40 * i, 10)) for i in range(1, 4)]
        async with _client() as client:
            res = await client.post(
                "/api/photos/import",
                json={"file_paths": [str(f) for f in files], "mode": "managed", "album_id": album_id},
            )
    assert res.status_code == 201
    data = res.json()
    assert data["imported"] == 3 and data["failed"] == 0  # every photo is still imported
    assert data["album_linked_count"] == 1
    assert await _album_photo_ids(album_id) == []  # the album and its links are gone
