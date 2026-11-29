"""T40: a photo's size after import: one photo at a time, and Optimize photos (Dashboard)."""

import secrets
import shutil

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from engine.config import settings
from engine.database import db_connection, run_migrations
from engine.main import app
from engine.services import photo_size
from engine.services.media_paths import resolve_stored_path, to_db_path


@pytest.fixture
async def library():
    await run_migrations()
    folder = settings.data_dir / "originals" / f"t40_{secrets.token_hex(3)}"
    folder.mkdir(parents=True)
    ids = {}
    async with db_connection() as conn:
        # Only this test's photos count for Optimize.
        await conn.execute("UPDATE photos SET size_choice = 'auto' WHERE size_choice IS NULL;")
        for name, now, own, extra in (
            ("enlarged.avif", (1600, 1200), (400, 300), {}),        # An older version made it "4K".
            ("own_size.avif", (400, 300), (400, 300), {}),          # Already its own size.
            ("chosen_8k.avif", (1600, 1200), (400, 300), {"size_choice": "8k"}),  # Sized by hand.
            ("vault.avif", (1600, 1200), (400, 300), {"is_encrypted": 1}),
            ("trashed.avif", (1600, 1200), (400, 300), {"trashed_at": "2026-11-28 10:00:00"}),
        ):
            Image.new("RGB", now, (120, 140, 160)).save(folder / name, "AVIF", quality=80)
            cols = {
                "filename": name, "filepath": to_db_path(folder / name), "file_size": (folder / name).stat().st_size,
                "mime_type": "image/avif", "width": now[0], "height": now[1], "original_width": own[0], "original_height": own[1],
                "is_optimized": 1, "is_enhanced": 1, **extra,
            }
            cur = await conn.execute(f"INSERT INTO photos ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))});", tuple(cols.values()))
            ids[name] = cur.lastrowid
        await conn.commit()
    yield ids
    async with db_connection() as conn:
        await conn.execute(f"DELETE FROM photos WHERE id IN ({','.join('?' * len(ids))});", tuple(ids.values()))
        await conn.execute("UPDATE photos SET size_choice = NULL WHERE size_choice = 'auto';")
        await conn.commit()
    shutil.rmtree(folder, ignore_errors=True)


async def _row(photo_id):
    async with db_connection() as conn:
        async with conn.execute("SELECT filepath, width, height, file_size, size_choice FROM photos WHERE id = ?;", (photo_id,)) as cur:
            return await cur.fetchone()


async def test_optimize_counts_only_photos_bigger_than_their_own_size(library):
    summary = await photo_size.optimize_summary()
    assert summary["count"] == 1  # Not the one at its own size, sized by hand, in the vault or in Trash.
    assert 0 < summary["frees_bytes"] < summary["bytes"]


async def test_optimize_brings_enlarged_photos_back_to_their_own_size(library):
    before = await _row(library["enlarged.avif"])
    old_file = resolve_stored_path(before[0])
    assert old_file is not None and old_file.exists()
    assert await photo_size.run_optimize() == 1
    after = await _row(library["enlarged.avif"])
    assert (after[1], after[2]) == (400, 300)
    assert after[3] < before[3]
    assert after[4] is None  # Not a choice of the owner's: Settings still applies to it.
    assert resolve_stored_path(after[0]) is not None and not old_file.exists()
    assert (await _row(library["chosen_8k.avif"]))[1:3] == (1600, 1200)  # Left alone.
    assert (await photo_size.optimize_summary())["count"] == 0
    assert photo_size.state["running"] is False and photo_size.state["freed_bytes"] > 0


async def test_one_photo_can_be_enlarged_and_brought_back(library):
    photo = library["own_size.avif"]
    result = await photo_size.resize_photo(photo, "2k")
    assert result["changed"] and (result["width"], result["height"]) == (2560, 1920)
    assert (await _row(photo))[4] == "2k"
    assert (await photo_size.optimize_summary())["count"] == 1  # Sized by hand: not counted (only "enlarged.avif").
    result = await photo_size.resize_photo(photo, "auto")
    assert (result["width"], result["height"]) == (400, 300)
    assert (await _row(photo))[4] == "auto"
    # Already at its own size: nothing is redone.
    assert (await photo_size.resize_photo(photo, "auto"))["changed"] is False


async def test_the_api_refuses_vault_photos_and_unknown_sizes(library):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        assert (await client.post(f"/api/photo-size/{library['vault.avif']}", json={"size": "4k"})).status_code == 409
        assert (await client.post(f"/api/photo-size/{library['own_size.avif']}", json={"size": "16k"})).status_code == 400
        assert (await client.post("/api/photo-size/999999999", json={"size": "4k"})).status_code == 404
        res = await client.get("/api/photo-size/optimize")
        assert res.status_code == 200 and res.json()["count"] == 1


async def test_pressing_optimize_says_at_once_that_it_runs(library):
    """Owner, 2026-11-29: nothing showed while optimizing (the reply came before it started)."""
    from engine.api import photo_sizes

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post("/api/photo-size/optimize")
        assert res.status_code == 202 and res.json()["running"] is True
        progress = (await client.get("/api/photo-size/progress")).json()
        assert progress["running"] is True
        await photo_sizes._running["task"]
        progress = (await client.get("/api/photo-size/progress")).json()
    assert progress["running"] is False and progress["done"] == progress["total"] == 1
    assert progress["photo_id"] is None


# ── T47: one photo's 2K / 4K / 8K enlarges it with AI, in a queue ───────────


@pytest.fixture
def fake_ai(monkeypatch):
    """A stand-in for Real-ESRGAN (4x), on the processor."""
    from engine.services import ai_device, neural_sr_service

    calls = []

    def fake(img, tile_size=512, tile_pad=32):
        calls.append(img.size)
        return img.resize((img.width * 4, img.height * 4))

    monkeypatch.setattr(neural_sr_service, "neural_upscale", fake)
    monkeypatch.setattr(ai_device, "device_for", lambda key: ai_device.CPU)
    return calls


async def _queue_facts(photo_id):
    async with db_connection() as conn:
        async with conn.execute("SELECT size_queued, size_ai, size_choice FROM photos WHERE id = ?;", (photo_id,)) as cur:
            return tuple(await cur.fetchone())


async def test_enlarging_a_small_photo_waits_in_the_queue_and_is_made_with_ai(library, fake_ai):
    """Owner, 2026-11-29: 8K didn't make a WhatsApp photo crisper. Choosing 2K/4K/8K for one small
    photo now enlarges it with AI; that takes a while, so it waits in a queue and the app says so."""
    photo = library["own_size.avif"]  # 400 x 300
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(f"/api/photo-size/{photo}", json={"size": "4k"})
        assert res.status_code == 200
        assert res.json()["queued"] is True and res.json()["waiting"] == 1 and res.json()["changed"] is False
        context = (await client.get(f"/api/photos/{photo}/context")).json()
        assert context["size_queued"] == "4k"
        await photo_size._queue_task
        progress = (await client.get("/api/photo-size/progress")).json()["enlarge"]
        context = (await client.get(f"/api/photos/{photo}/context")).json()
    row = await _row(photo)
    assert (row[1], row[2]) == (3840, 2880) and row[4] == "4k"
    assert fake_ai == [(400, 300)]
    assert await _queue_facts(photo) == (None, 1, "4k")
    assert context["size_queued"] is None and context["size_ai"] is True
    assert progress["running"] is False and progress["waiting"] == 0
    made = progress["finished"][-1]
    assert made["photo_id"] == photo and made["size"] == "4k" and made["ai"] is True and made["n"] == progress["made"]


async def test_a_photo_enlarged_without_ai_can_be_made_again_with_it(library, fake_ai):
    photo = library["own_size.avif"]
    await photo_size.resize_photo(photo, "8k", ai=False)  # As an older version made it.
    assert await _queue_facts(photo) == (None, 0, "8k")
    result = await photo_size.choose_size(photo, "8k")
    assert result["queued"] is True
    await photo_size._queue_task
    assert await _queue_facts(photo) == (None, 1, "8k")
    assert fake_ai == [(400, 300)]  # From its own size, not from the enlarged copy.


async def test_photos_left_waiting_when_the_app_closed_are_made_at_the_next_start(library, fake_ai):
    photo = library["own_size.avif"]
    async with db_connection() as conn:
        await conn.execute("UPDATE photos SET size_queued = '2k' WHERE id = ?;", (photo,))
        await conn.commit()
    assert (await photo_size.optimize_summary())["count"] == 1  # Only "enlarged.avif".
    photo_size.start_queue()
    await photo_size._queue_task
    assert (await _row(photo))[1:3] == (2560, 1920)
    assert await _queue_facts(photo) == (None, 1, "2k")


async def test_a_size_without_ai_is_made_at_once_and_drops_a_waiting_one(library, fake_ai):
    photo = library["chosen_8k.avif"]  # 1600 x 1200, imported at 400 x 300
    async with db_connection() as conn:
        await conn.execute("UPDATE photos SET size_queued = '8k' WHERE id = ?;", (photo,))
        await conn.commit()
    result = await photo_size.choose_size(photo, "auto")
    assert "queued" not in result and result["changed"] and (result["width"], result["height"]) == (400, 300)
    assert await _queue_facts(photo) == (None, 0, "auto")
    assert fake_ai == []


async def test_optimize_leaves_a_waiting_photo_alone(library):
    photo = library["enlarged.avif"]
    async with db_connection() as conn:
        await conn.execute("UPDATE photos SET size_queued = '8k' WHERE id = ?;", (photo,))
        await conn.commit()
    assert (await photo_size.optimize_summary())["count"] == 0
    # Chosen after Optimize listed it: Optimize skips it too.
    assert (await photo_size.resize_photo(photo, "auto", remember=False))["changed"] is False
    async with db_connection() as conn:
        await conn.execute("UPDATE photos SET size_queued = NULL WHERE id = ?;", (photo,))
        await conn.commit()


async def test_the_viewer_sees_a_new_file_at_the_same_address(library):
    """The viewer keeps photos but checks them: after a size change it gets the new file."""
    photo = library["own_size.avif"]
    async with db_connection() as conn:
        await conn.execute("UPDATE photos SET file_hash = ? WHERE id = ?;", ("a" * 64, photo))
        await conn.commit()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        for kind in ("preview", "original"):
            first = await client.get(f"/api/photos/{photo}/{kind}")
            assert first.status_code == 200 and first.headers["cache-control"] == "no-cache"
            etag = first.headers["etag"]
            again = await client.get(f"/api/photos/{photo}/{kind}", headers={"If-None-Match": etag})
            assert again.status_code == 304 and not again.content
        await photo_size.resize_photo(photo, "2k", ai=False)
        changed = await client.get(f"/api/photos/{photo}/preview", headers={"If-None-Match": etag.replace("-o", "-p")})
        assert changed.status_code == 200 and changed.headers["etag"] != etag
