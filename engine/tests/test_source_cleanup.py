"""T62: Dashboard › Already imported removes files already imported from their old folders.

The Recycle Bin, disk IDs and cloud folders are stand-ins here, so no test touches the real
Recycle Bin or depends on the drives of the computer running it.
"""

import secrets
import shutil
from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from PIL import Image

from engine import volume_tracker
from engine.config import settings
from engine.database import db_connection, run_migrations
from engine.main import app
from engine.services import recycle_bin, source_cleanup
from engine.services.media_paths import to_db_path
from engine.services.thumbnail_service import calculate_file_hash

HERE = "T62-0001"  # The disk the test files are on, connected now.
ELSEWHERE = "T62-9999"  # Another computer's disk.
GB = 1024**3


def _photo(path: Path, colour) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 48), colour).save(path, "JPEG")
    return path


@pytest.fixture
async def imported(tmp_path, monkeypatch):
    """Files on "this computer", each imported into the library, then some changed or removed."""
    await run_migrations()
    pc = tmp_path / "Pictures"
    bin_dir = tmp_path / "RecycleBin"
    bin_dir.mkdir()
    library = settings.data_dir / "originals" / f"t62_{secrets.token_hex(3)}"
    library.mkdir(parents=True)
    root = tmp_path.anchor  # The test files' real drive, e.g. "C:\\".

    files = {
        "keep1": _photo(pc / "Trip" / "keep1.jpg", (200, 10, 10)),
        "keep2": _photo(pc / "Trip" / "keep2.jpg", (10, 200, 10)),
        "edited": _photo(pc / "Trip" / "edited.jpg", (10, 10, 200)),
        "gone": _photo(pc / "Old" / "gone.jpg", (90, 90, 90)),
        "trashed": _photo(pc / "Old" / "trashed.jpg", (120, 60, 30)),
        "other_pc": _photo(pc / "Old" / "other_pc.jpg", (30, 60, 120)),
        "cloud": _photo(pc / "OneDrive" / "cloud.jpg", (60, 120, 30)),
        "vault": _photo(pc / "Private" / "vault.jpg", (150, 30, 150)),  # Moved to the vault later.
    }
    ids = {}
    async with db_connection() as conn:
        for key, src in files.items():
            copy = library / src.name
            shutil.copy2(src, copy)
            cols = {
                "filename": src.name, "filepath": to_db_path(copy), "file_size": copy.stat().st_size,
                "mime_type": "image/jpeg", "file_hash": calculate_file_hash(copy),
                "original_file_hash": calculate_file_hash(src), "is_managed": 1, "original_path": str(src),
                "volume_uuid": ELSEWHERE if key == "other_pc" else HERE,
                "trashed_at": "2026-12-01 10:00:00" if key == "trashed" else None,
                "is_encrypted": 1 if key == "vault" else 0,
            }
            cur = await conn.execute(f"INSERT INTO photos ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))});", tuple(cols.values()))
            ids[key] = cur.lastrowid
        await conn.commit()
    # After the import: one file edited on the computer, one deleted by hand.
    _photo(files["edited"], (250, 250, 0))
    files["gone"].unlink()

    rooms = {"capacity": 50 * GB, "used": 0}
    monkeypatch.setattr(source_cleanup, "connected_drives", lambda: {HERE: root})
    monkeypatch.setattr(recycle_bin, "has_recycle_bin", lambda r: True)
    monkeypatch.setattr(recycle_bin, "room", lambda r: (rooms["capacity"], rooms["used"]))
    monkeypatch.setattr(recycle_bin, "move_to_recycle_bin", lambda p: shutil.move(str(p), str(bin_dir / p.name)))
    monkeypatch.setattr(recycle_bin, "in_synced_folder", lambda folder: folder.name == "OneDrive")
    monkeypatch.setattr(recycle_bin, "is_cloud_file", lambda st: False)
    source_cleanup.stop_check()
    source_cleanup.forget_summary()
    source_cleanup.state.update(phase="idle", done=0, total=0, result=None, finished=None, error=None)

    yield {"files": files, "ids": ids, "bin": bin_dir, "rooms": rooms, "library": library, "root": root}

    source_cleanup.state.update(phase="idle", done=0, total=0, result=None, finished=None, error=None)
    source_cleanup._plan.clear()
    source_cleanup.forget_summary()
    async with db_connection() as conn:
        await conn.execute(f"DELETE FROM photos WHERE id IN ({','.join('?' * len(ids))});", tuple(ids.values()))
        await conn.commit()
    shutil.rmtree(library, ignore_errors=True)


async def _states(ids):
    async with db_connection() as conn:
        async with conn.execute(
            f"SELECT id, source_state FROM photos WHERE id IN ({','.join('?' * len(ids))});", tuple(ids.values())
        ) as cur:
            by_id = dict(await cur.fetchall())
    return {key: by_id[i] for key, i in ids.items()}


async def _check_and_wait():
    await source_cleanup.run_check()
    assert source_cleanup.state["phase"] == "checked"
    return source_cleanup.state["result"]


async def test_the_card_counts_files_still_there_on_disks_connected_now(imported):
    files = imported["files"]
    summary = await source_cleanup.summary()
    # keep1, keep2 and edited are still there; the edit is only found by the check.
    assert summary["count"] == 3
    assert summary["bytes"] == sum(files[k].stat().st_size for k in ("keep1", "keep2", "edited"))
    assert summary["cloud"] == 1
    states = await _states(imported["ids"])
    assert states["gone"] == "gone"  # Remembered, so it isn't looked for again.
    assert states["other_pc"] is None and states["trashed"] is None
    assert states["vault"] is None  # Vault photos never show outside the vault, not even a folder.


async def test_the_card_count_is_kept_a_while_and_counted_again_when_its_rows_change(imported):
    """Opening the Dashboard again doesn't look at every file again; a change to the rows does."""
    assert (await source_cleanup.summary())["count"] == 3
    imported["files"]["keep1"].unlink()  # Deleted by hand: not noticed straight away.
    assert (await source_cleanup.summary())["count"] == 3
    async with db_connection() as conn:  # A photo goes to Trash: its rows changed.
        await conn.execute("UPDATE photos SET trashed_at = CURRENT_TIMESTAMP WHERE id = ?;", (imported["ids"]["keep2"],))
        await conn.commit()
    assert (await source_cleanup.summary())["count"] == 1  # Only "edited" is left.
    assert (await _states(imported["ids"]))["keep1"] == "gone"


async def test_the_check_offers_only_files_exactly_as_imported(imported):
    result = await _check_and_wait()
    assert result["count"] == 2 and result["changed"] == 1 and result["gone"] == 1 and result["cloud"] == 1
    assert result["bytes"] == sum(imported["files"][k].stat().st_size for k in ("keep1", "keep2"))
    assert result["folders"] == [{"folder": str(imported["files"]["keep1"].parent), "count": 2}]
    assert result["drives"][0]["bin"] is True and result["drives"][0]["fits"] is True
    assert (await _states(imported["ids"]))["edited"] == "changed"


async def test_files_go_to_the_recycle_bin_and_stop_counting(imported):
    files = imported["files"]
    sizes = files["keep1"].stat().st_size + files["keep2"].stat().st_size
    await _check_and_wait()
    await (await source_cleanup.start_remove(permanent=False))
    assert sorted(p.name for p in imported["bin"].iterdir()) == ["keep1.jpg", "keep2.jpg"]
    assert source_cleanup.state["phase"] == "done"
    assert source_cleanup.state["finished"] == {"recycled": 2, "recycled_bytes": sizes, "deleted": 0, "deleted_bytes": 0, "failed": 0}
    states = await _states(imported["ids"])
    assert states["keep1"] == states["keep2"] == "recycled"
    # Everything else is untouched, and the card counts nothing left to remove.
    assert files["edited"].exists() and files["other_pc"].exists() and files["trashed"].exists() and files["cloud"].exists()
    assert files["vault"].exists()
    assert (await source_cleanup.summary())["count"] == 0


async def test_without_room_in_the_recycle_bin_nothing_moves_until_asked(imported):
    files = imported["files"]
    await _check_and_wait()
    imported["rooms"].update(capacity=10 * GB, used=10 * GB)  # Full since the check.
    with pytest.raises(source_cleanup.NoRoom) as err:
        await source_cleanup.start_remove(permanent=False)
    drive = err.value.result["drives"][0]
    assert drive["fits"] is False and drive["room_bytes"] == 0
    assert files["keep1"].exists() and files["keep2"].exists() and not any(imported["bin"].iterdir())
    # "Delete permanently" was chosen.
    await (await source_cleanup.start_remove(permanent=True))
    assert not files["keep1"].exists() and not files["keep2"].exists() and not any(imported["bin"].iterdir())
    states = await _states(imported["ids"])
    assert states["keep1"] == states["keep2"] == "deleted"
    assert source_cleanup.state["finished"]["deleted"] == 2


async def test_a_file_bigger_than_the_whole_recycle_bin_needs_asking(imported):
    await _check_and_wait()
    imported["rooms"].update(capacity=imported["files"]["keep1"].stat().st_size // 2, used=0)
    with pytest.raises(source_cleanup.NoRoom):
        await source_cleanup.start_remove(permanent=False)


async def test_a_drive_without_a_recycle_bin_deletes_permanently(imported, monkeypatch):
    monkeypatch.setattr(recycle_bin, "has_recycle_bin", lambda r: False)
    result = await _check_and_wait()
    assert result["drives"][0]["bin"] is False and result["drives"][0]["room_bytes"] is None
    await (await source_cleanup.start_remove(permanent=False))
    assert not imported["files"]["keep1"].exists() and not any(imported["bin"].iterdir())
    assert source_cleanup.state["finished"]["deleted"] == 2 and source_cleanup.state["finished"]["recycled"] == 0


async def test_a_file_changed_after_the_check_is_left_alone(imported):
    files = imported["files"]
    await _check_and_wait()
    _photo(files["keep1"], (1, 2, 3))  # Edited while the question was open.
    await (await source_cleanup.start_remove(permanent=False))
    assert files["keep1"].exists() and not files["keep2"].exists()
    states = await _states(imported["ids"])
    assert states["keep1"] == "changed" and states["keep2"] == "recycled"


async def test_a_file_whose_library_copy_is_missing_is_left_alone(imported):
    (imported["library"] / "keep1.jpg").unlink()
    result = await _check_and_wait()
    assert result["count"] == 1 and result["skipped"] == 1
    assert (await _states(imported["ids"]))["keep1"] is None  # Not forgotten: asked again later.


async def test_files_inside_the_library_are_never_offered(imported):
    async with db_connection() as conn:
        await conn.execute(
            "UPDATE photos SET original_path = ? WHERE id = ?;",
            (str(imported["library"] / "keep1.jpg"), imported["ids"]["keep1"]),
        )
        await conn.commit()
    result = await _check_and_wait()
    assert result["count"] == 1
    assert (imported["library"] / "keep1.jpg").exists()


async def test_saying_no_drops_the_check(imported):
    await _check_and_wait()
    source_cleanup.stop_check()
    assert source_cleanup.state["phase"] == "idle"
    with pytest.raises(source_cleanup.NotChecked):
        await source_cleanup.start_remove(permanent=True)
    assert imported["files"]["keep1"].exists()


async def test_the_api_checks_asks_and_removes(imported):
    from engine.api import imported_files

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post("/api/imported-files/remove", json={"permanent": True})
        assert res.status_code == 409 and res.json()["detail"]["reason"] == "not_checked"

        res = await client.post("/api/imported-files/check")
        assert res.status_code == 202 and res.json()["phase"] == "checking"
        await imported_files._running["task"]
        progress = (await client.get("/api/imported-files/progress")).json()
        assert progress["phase"] == "checked" and progress["result"]["count"] == 2

        imported["rooms"].update(capacity=GB, used=GB)
        res = await client.post("/api/imported-files/remove", json={"permanent": False})
        assert res.status_code == 409 and res.json()["detail"]["reason"] == "no_room"
        assert res.json()["detail"]["result"]["drives"][0]["fits"] is False

        imported["rooms"].update(used=0)
        res = await client.post("/api/imported-files/remove", json={"permanent": False})
        assert res.status_code == 202 and res.json()["phase"] == "removing"
        await imported_files._running["task"]
        summary = (await client.get("/api/imported-files")).json()
    assert summary["phase"] == "done" and summary["finished"]["recycled"] == 2 and summary["count"] == 0


def test_the_file_is_found_at_its_drive_letter_today():
    assert source_cleanup.where_now("E:\\DCIM\\100\\a.jpg", "F:\\") == Path("F:\\DCIM\\100\\a.jpg")
    assert source_cleanup.where_now("\\\\server\\share\\a.jpg", "F:\\") is None


def test_google_drive_and_disks_sharing_an_id_are_left_out(monkeypatch):
    def vol(letter, serial, name="Local Disk"):
        return volume_tracker.VolumeInfo(drive_letter=f"{letter}:\\", volume_name=name, volume_serial=serial, file_system="NTFS")

    monkeypatch.setattr(volume_tracker, "list_connected_volumes", lambda: [
        vol("C", "0A59-D2AF"),
        vol("G", "1983-1116", "someone - Google Drive"),
        vol("H", "1983-1116", "else - Google Drive"),
        vol("X", "BBBB-0001"),
        vol("Y", "BBBB-0001"),
        vol("F", "fa37-2358"),
    ])
    assert source_cleanup.connected_drives() == {"0A59-D2AF": "C:\\", "FA37-2358": "F:\\"}
