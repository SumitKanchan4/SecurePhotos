"""Where to aim when a photo is cropped (T59, owner 2026-12-05).

Album covers, collage ideas, collages and story frames fill a box of another shape than the photo,
so part of it is cut away. Cutting from the centre took heads off tall photos (an album cover of
900 x 1600 with the face about 22% from the top lost it). Crops aim at the photo's faces instead:

* The focus is the middle of its faces, bigger faces counting much more (by area squared, so a
  small face in the background barely moves it), raised a little so the top of the head and the
  hair stay in.
* It is used like CSS ``object-position`` and Pillow's ``ImageOps.fit(centering=...)``: the focus
  stays inside the crop, at the same relative place (a face near the top stays near the top).
* A photo without faces leans a little to its upper part (:data:`DEFAULT_FOCUS`), where heads
  usually are.

Face boxes are stored as the photo is shown (after the owner's turn, T58), so the focus is too.
"""

from __future__ import annotations

from typing import Dict, Optional, Sequence, Tuple

DEFAULT_FOCUS: Tuple[float, float] = (0.5, 0.4)
# How far above a face's middle the focus sits, as a share of the face's height.
HEADROOM = 0.15

_WEIGHT = "((f.box_w * f.box_h) * (f.box_w * f.box_h))"
FOCUS_X_SQL = f"SUM((f.box_x + f.box_w / 2.0) * {_WEIGHT}) / SUM({_WEIGHT})"
FOCUS_Y_SQL = f"SUM((f.box_y + f.box_h / 2.0 - {HEADROOM} * f.box_h) * {_WEIGHT}) / SUM({_WEIGHT})"


def _clamp(value: float) -> float:
    return min(1.0, max(0.0, float(value)))


async def focus_points(conn, photo_ids: Optional[Sequence[int]] = None) -> Dict[int, Tuple[float, float]]:
    """The focus of each library photo that has faces: all of them, or only ``photo_ids``.

    Vault photos are left out: nothing about them is shown outside the unlocked vault.
    """
    where = "WHERE f.box_w > 0 AND f.box_h > 0 AND COALESCE(p.is_encrypted, 0) = 0"
    params: list = []
    if photo_ids is not None:
        if not photo_ids:
            return {}
        where += f" AND f.photo_id IN ({', '.join('?' for _ in photo_ids)})"
        params = list(photo_ids)
    async with conn.execute(
        f"""SELECT f.photo_id, {FOCUS_X_SQL} AS fx, {FOCUS_Y_SQL} AS fy
            FROM faces f JOIN photos p ON p.id = f.photo_id
            {where}
            GROUP BY f.photo_id;""",
        params,
    ) as cur:
        rows = await cur.fetchall()
    return {int(r[0]): (_clamp(r[1]), _clamp(r[2])) for r in rows if r[1] is not None and r[2] is not None}


def centering(focus: Optional[Tuple[float, float]]) -> Tuple[float, float]:
    """The ``centering`` for ``ImageOps.fit``: the photo's focus, or the default."""
    return focus if focus is not None else DEFAULT_FOCUS
