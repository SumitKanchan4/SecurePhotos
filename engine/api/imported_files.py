"""Dashboard › Already imported (T62): files already imported that are still in their old folders."""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from engine.services import recycle_bin, source_cleanup

router = APIRouter(prefix="/api/imported-files", tags=["Already imported"])

_running: Dict[str, Any] = {"task": None}


class RemoveRequest(BaseModel):
    permanent: bool = False  # Delete for good instead of moving to the Recycle Bin.


@router.get("")
async def imported_files_summary() -> Dict[str, Any]:
    """How many imported files are still in their old folders (on disks connected now), their
    size, and the check or removal as it goes. Files found gone are remembered."""
    return await source_cleanup.summary()


@router.get("/progress")
async def imported_files_progress() -> Dict[str, Any]:
    """The check or removal as it goes (no disk work), for the card's poll."""
    return source_cleanup.progress()


@router.post("/check", status_code=status.HTTP_202_ACCEPTED)
async def check_imported_files() -> Dict[str, Any]:
    """Starts checking each file is exactly as imported; the result waits for the person's answer."""
    task = _running["task"]
    if task is None or task.done():
        _running["task"] = asyncio.get_running_loop().create_task(source_cleanup.run_check())
        await asyncio.sleep(0)
    return source_cleanup.progress()


@router.post("/remove", status_code=status.HTTP_202_ACCEPTED)
async def remove_imported_files(payload: RemoveRequest) -> Dict[str, Any]:
    """Moves the checked files to the Recycle Bin (or deletes them for good when asked).

    409 ``not_checked`` when there's no checked result; 409 ``no_room`` (with the result, its
    drives looked at again) when a Recycle Bin hasn't room, and nothing is touched.
    """
    try:
        _running["task"] = await source_cleanup.start_remove(payload.permanent)
    except source_cleanup.NoRoom as err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"reason": "no_room", "result": err.result})
    except source_cleanup.NotChecked:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail={"reason": "not_checked"})
    return source_cleanup.progress()


@router.post("/cancel")
async def cancel_imported_files() -> Dict[str, Any]:
    """Stops a check, or drops a result the person said no to (or has read)."""
    source_cleanup.stop_check()
    return source_cleanup.progress()


@router.post("/open-recycle-bin", status_code=status.HTTP_204_NO_CONTENT)
async def open_recycle_bin() -> None:
    """Opens the Recycle Bin in File Explorer, so the person can empty it."""
    try:
        await asyncio.to_thread(recycle_bin.open_recycle_bin)
    except OSError as err:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(err))
