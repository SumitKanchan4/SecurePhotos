"""Photo size after import (T40): one photo's size, and Optimize photos (Dashboard)."""

from __future__ import annotations

import asyncio
from typing import Any, Dict

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel

from engine.services import photo_size

router = APIRouter(prefix="/api/photo-size", tags=["Photo size"])

_running: Dict[str, Any] = {"task": None}


class SizeRequest(BaseModel):
    size: str  # "auto" (own size) | "2k" | "4k" | "8k"


@router.get("/optimize")
async def optimize_status() -> Dict[str, Any]:
    """How many photos are bigger than their own size, their size now, about what optimizing
    frees, and the progress while it runs."""
    return await photo_size.optimize_summary()


@router.get("/progress")
async def optimize_progress() -> Dict[str, Any]:
    """Optimize photos while it runs, and the AI enlarging queue (T47) under ``enlarge`` (cheap: no
    database), for Activity's once-a-second poll."""
    return {**photo_size.state, "enlarge": {**photo_size.queue_state, "finished": list(photo_size.queue_state["finished"])}}


@router.post("/optimize", status_code=status.HTTP_202_ACCEPTED)
async def start_optimize() -> Dict[str, Any]:
    """Starts Optimize photos in the background (once; a second press while it runs does nothing)."""
    task = _running["task"]
    if task is None or task.done():
        _running["task"] = asyncio.get_running_loop().create_task(photo_size.run_optimize())
        await asyncio.sleep(0)
    return await photo_size.optimize_summary()


@router.post("/{photo_id}")
async def set_photo_size(photo_id: int, payload: SizeRequest) -> Dict[str, Any]:
    """One photo's size, from its details panel; remembered on the photo. Enlarging a small photo
    with AI waits in the queue (T47): the reply says ``queued``."""
    try:
        return await photo_size.choose_size(photo_id, payload.size.lower())
    except ValueError as err:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(err))
    except photo_size.SizeError as err:
        code = status.HTTP_404_NOT_FOUND if str(err) in ("not_found", "file_missing") else status.HTTP_409_CONFLICT
        raise HTTPException(status_code=code, detail=str(err))
