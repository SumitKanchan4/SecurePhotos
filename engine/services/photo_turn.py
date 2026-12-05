"""Turning a photo by hand (T58, owner 2026-12-05).

Some photos are stored sideways with nothing in the file saying which way is up (no EXIF
orientation), so the app can't know. The owner turns them by hand; the app never turns a photo by
itself (decision 2026-12-05).

The turn is kept in ``photos.rotation`` (degrees clockwise: 0, 90, 180 or 270), on top of the turn
the file's own EXIF orientation asks for. The library's file is never changed. Everything that
shows or uses the picture applies it:

* :func:`upright` is ``ImageOps.exif_transpose`` plus the turn, for code that opens the file.
* ``photos.width`` / ``height`` are the size as shown (after the turn). Code that writes them from a
  newly made file uses :data:`SHOWN_SIZE_SQL` with :func:`shown_size_params`, which decides inside
  the same UPDATE from the row's current turn, so a turn made meanwhile is never undone.
* Face boxes are stored as shown (after the turn); turning moves them with :func:`turn_face_box`.
* Thumbnails and previews of a turned photo have the turn in them (their file names say which).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import List, Tuple

from PIL import Image, ImageOps

TURNS = (0, 90, 180, 270)

# Turn the size as written by the code that made a file into the size as shown.
SHOWN_SIZE_SQL = (
    "width = CASE WHEN COALESCE(rotation, 0) % 180 = 90 THEN ? ELSE ? END, "
    "height = CASE WHEN COALESCE(rotation, 0) % 180 = 90 THEN ? ELSE ? END"
)


def normalize(turn: object) -> int:
    """A stored turn as 0, 90, 180 or 270 (anything else counts as 0)."""
    try:
        value = int(turn or 0) % 360
    except (TypeError, ValueError):
        return 0
    return value if value in TURNS else 0


def turned(current: object, direction: str) -> int:
    """The turn after one quarter turn ``"right"`` (clockwise) or ``"left"``."""
    step = 90 if direction == "right" else -90
    return (normalize(current) + step) % 360


def apply_turn(img: Image.Image, turn: object) -> Image.Image:
    """The picture turned clockwise by ``turn`` degrees (no change for 0)."""
    t = normalize(turn)
    if t == 90:
        return img.transpose(Image.Transpose.ROTATE_270)  # PIL turns counter-clockwise.
    if t == 180:
        return img.transpose(Image.Transpose.ROTATE_180)
    if t == 270:
        return img.transpose(Image.Transpose.ROTATE_90)
    return img


def upright(img: Image.Image, turn: object = 0) -> Image.Image:
    """The picture as shown: its EXIF orientation applied, then the owner's turn."""
    return apply_turn(ImageOps.exif_transpose(img), turn)


def shown_size(width: int, height: int, turn: object) -> Tuple[int, int]:
    """The size as shown once a picture of ``width`` x ``height`` is turned."""
    return (height, width) if normalize(turn) % 180 == 90 else (width, height)


def shown_size_params(width: int, height: int) -> Tuple[int, int, int, int]:
    """Parameters for :data:`SHOWN_SIZE_SQL`, given the size of the newly made (unturned) file."""
    return (height, width, width, height)


def turn_face_box(box: Tuple[float, float, float, float], degrees: int) -> Tuple[float, float, float, float]:
    """A relative face box (x, y, w, h) after the picture is turned clockwise by ``degrees``."""
    x, y, w, h = box
    t = normalize(degrees)
    if t == 90:  # A point (px, py) goes to (1 - py, px).
        return (1.0 - (y + h), x, h, w)
    if t == 180:
        return (1.0 - (x + w), 1.0 - (y + h), w, h)
    if t == 270:  # A point (px, py) goes to (py, 1 - px).
        return (y, 1.0 - (x + w), h, w)
    return (x, y, w, h)


def thumbnail_variants(thumbnail: Path) -> List[Path]:
    """A thumbnail and its turned siblings ("{hash}.webp", "{hash}_r90.webp", ...), in its folder.

    Used when a photo is deleted for good, so the thumbnails of its other turns go too.
    """
    base = re.sub(r"_r(90|180|270)$", "", thumbnail.stem)
    return [thumbnail.with_name(f"{base}{suffix}{thumbnail.suffix}") for suffix in ("", "_r90", "_r180", "_r270")]
