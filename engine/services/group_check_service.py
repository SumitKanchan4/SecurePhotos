"""Check faces on a "Who is this?" card (owner report 2026-12-08, T63).

A group grows by linking faces that look alike, so it can reach a second person through faces
in between: on the owner's library one group of 16 photos was two people, 10 and 6, and six of
its faces matched its main face at only 0.19 to 0.35. Naming the group would name them all, and
Check photos on the person's page re-splits with the same rule, so it can't catch it either.

Before naming, the owner can now check a group's faces. They come sorted into the faces like the
main face and the ones that look like someone else, found with a stricter rule used only inside
this one group (:data:`CHECK_GROUP_SIMILARITY`). A stricter rule for the whole library was
measured and turned down: the owner's named people broke into 82 groups instead of 46, and no
fewer groups mixed two of them. The owner moves faces between the two rows (each face shows an
× to take it out) and takes the second row out of the group. The faces taken out aren't assumed
to be one person (owner, 2026-12-08: in a group of four, two were one person and the other two
were not): a set the engine sorted out stays together on one card, and every face picked by hand
gets a card of its own. The split is remembered (``face_splits``, one side per card) so
regrouping never joins any two sides again. A card whose group holds a second set shows
"May be two people".
"""

import json
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

from engine.services.face_clustering_service import cluster_embeddings, select_cluster_medoid

# Average similarity two sets of a group's faces need to stay together when the group is checked.
# Measured on the owner's library (2026-12-08): at 0.40 the 16-photo group split into 10 and 6,
# and 7 of 51 unnamed groups of 4 or more faces had a second set; at the library's own 0.35 none.
CHECK_GROUP_SIMILARITY = 0.40
# A second set needs at least this many faces: one or two odd faces are usually a blurry or
# turned face of the same person, and would make the hint show on most groups.
MIN_SECOND_SET = 3
# The faces a "Who is this?" card shows: same rule as the card list and its photo count.
MIN_FACE_QUALITY = 0.25
SHOWN_FACE = (
    f"f.person_id IS NULL AND f.quality_score >= {MIN_FACE_QUALITY} AND p.trashed_at IS NULL AND p.is_encrypted = 0 "
    "AND NOT EXISTS (SELECT 1 FROM photos v WHERE v.derived_from_id = p.id AND v.trashed_at IS NULL)"
)


class GroupChanged(Exception):
    """The faces sent are no longer all in the group (it was named, regrouped or changed)."""


class NothingLeft(Exception):
    """Every face was sent: at least one has to stay on the card."""


def second_sets(embeddings: np.ndarray, photo_ids: Sequence[int], main: int = 0) -> List[List[int]]:
    """Sets of a group's faces that look like someone else than the main face, largest first.

    The group is grouped again with :data:`CHECK_GROUP_SIMILARITY`; every set without the main
    face that holds at least :data:`MIN_SECOND_SET` faces counts (as sorted indices).
    """
    if len(embeddings) < 1 + MIN_SECOND_SET:
        return []
    parts = cluster_embeddings(embeddings, photo_ids=list(photo_ids), group_similarity=CHECK_GROUP_SIMILARITY)
    return [sorted(p) for p in sorted(parts, key=len, reverse=True) if main not in p and len(p) >= MIN_SECOND_SET]


def sort_group(
    embeddings: np.ndarray,
    photo_ids: Sequence[int],
    main: int = 0,
    checked: Iterable[int] = (),
) -> Tuple[List[int], List[int]]:
    """Sorts one group's faces into (like the main face, looks like someone else), as indices.

    Every :func:`second_sets` set with at least :data:`MIN_SECOND_SET` faces the owner hasn't
    already checked goes to the second row, largest set first. Everything else stays with the
    main face, in the order given (the clearest first), so a face is only moved when a whole set
    looks different.

    Args:
        embeddings: (N, D) L2-normalised embeddings of the group's faces.
        photo_ids: Photo id of each face.
        main: Index of the face the card shows big.
        checked: Indices of faces the owner already left on a card after checking it.
    """
    done: Set[int] = set(checked) | {main}
    different: List[int] = []
    for found in second_sets(embeddings, photo_ids, main):
        open_faces = [i for i in found if i not in done]
        if len(open_faces) >= MIN_SECOND_SET:
            different.extend(open_faces)
    moved = set(different)
    like = [main] + [i for i in range(len(embeddings)) if i != main and i not in moved]
    return like, different


def _vectors(raw_rows) -> Optional[np.ndarray]:
    """The rows' embeddings, L2-normalised; None when one can't be read or sizes differ."""
    vectors = []
    for row in raw_rows:
        raw = row["embedding"]
        try:
            values = json.loads(raw) if isinstance(raw, str) else list(raw)
        except (TypeError, ValueError):
            return None
        if not values:
            return None
        vectors.append(values)
    if not vectors or any(len(v) != len(vectors[0]) for v in vectors):
        return None
    arr = np.array(vectors, dtype=np.float32)
    norms = np.linalg.norm(arr, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    return arr / norms


def sort_rows(rows, checked_ids: Set[int]) -> Tuple[List[int], List[int]]:
    """:func:`sort_group` for a card's face rows (main face first), as face ids."""
    ids = [row["id"] for row in rows]
    arr = _vectors(rows)
    if arr is None:
        return ids, []
    like, different = sort_group(
        arr, [row["photo_id"] for row in rows], 0, [i for i, face_id in enumerate(ids) if face_id in checked_ids]
    )
    return [ids[i] for i in like], [ids[i] for i in different]


async def checked_faces(conn) -> Set[int]:
    """Faces the owner left on a card after checking it (side 0 of a split)."""
    async with conn.execute("SELECT DISTINCT face_id FROM face_splits WHERE side = 0;") as cursor:
        return {row["face_id"] for row in await cursor.fetchall()}


async def shown_faces(conn, cluster_id: str):
    """The faces a "Who is this?" card shows for a group, its main face first."""
    async with conn.execute(
        f"""
        SELECT f.id, f.photo_id, f.embedding FROM faces f
        JOIN photos p ON p.id = f.photo_id
        WHERE f.cluster_id = ? AND {SHOWN_FACE}
        ORDER BY f.is_anchor_medoid DESC, f.quality_score DESC, f.id;
        """,
        (cluster_id,),
    ) as cursor:
        return await cursor.fetchall()


async def load_group_check(conn, cluster_id: str) -> Optional[Dict]:
    """The group's faces sorted for checking; None when the card has no faces any more."""
    rows = await shown_faces(conn, cluster_id)
    if not rows:
        return None
    like, different = sort_rows(rows, await checked_faces(conn))
    return {"cluster_id": cluster_id, "main_face_id": rows[0]["id"], "like": like, "different": different}


async def _regroup_part(conn, face_ids: List[int]) -> str:
    """Gives these faces a group of their own, named after the oldest face like any group."""
    marks = ",".join("?" * len(face_ids))
    async with conn.execute(f"SELECT id, quality_score, embedding FROM faces WHERE id IN ({marks}) ORDER BY id;", face_ids) as cur:
        rows = await cur.fetchall()
    cluster_id = f"cluster_{rows[0]['id']}"
    arr = _vectors(rows)
    medoid = rows[0]["id"]
    if arr is not None:
        medoid = rows[select_cluster_medoid(list(range(len(rows))), arr, [float(r["quality_score"] or 1.0) for r in rows])]["id"]
    await conn.executemany(
        "UPDATE faces SET cluster_id = ?, is_anchor_medoid = ? WHERE id = ?;",
        [(cluster_id, 1 if r["id"] == medoid else 0, r["id"]) for r in rows],
    )
    return cluster_id


def _taken_out_cards(rows, apart_ids: Set[int]) -> List[List[int]]:
    """How the faces taken out are put on cards: largest first, as face ids.

    The faces of one set the engine sorted out (:func:`second_sets`) stay together: it found them
    alike enough to be one person. Every face the owner picked by hand gets a card of its own,
    even when the library's rule finds two of them alike: they were in this group because they
    looked alike, and the owner said they aren't this person, nothing more.
    """
    cards: List[List[int]] = []
    arr = _vectors(rows)
    if arr is not None:
        for found in second_sets(arr, [row["photo_id"] for row in rows], 0):
            together = [rows[i]["id"] for i in found if rows[i]["id"] in apart_ids]
            if together:
                cards.append(together)
    placed = {face_id for card in cards for face_id in card}
    return sorted(cards, key=len, reverse=True) + [[face_id] for face_id in sorted(apart_ids - placed)]


async def save_group_check(conn, cluster_id: str, apart: Sequence[int]) -> Dict:
    """Saves the owner's answer for one group. The caller commits.

    ``apart`` are the faces that aren't this person. They are taken out of the group onto cards
    of their own (:func:`_taken_out_cards`), and the split is remembered with one side per card,
    so no regrouping joins them back or to each other. With none, the owner said the faces are
    one person: they are marked as checked, so "May be two people" doesn't come back for them.

    Raises:
        GroupChanged: A face sent isn't one the card shows (any more), or the card is gone.
        NothingLeft: Every face was sent.
    """
    rows = await shown_faces(conn, cluster_id)
    shown = {row["id"] for row in rows}
    apart_ids = set(apart)
    if not shown or not apart_ids <= shown:
        raise GroupChanged()
    if apart_ids == shown:
        raise NothingLeft()

    cards = _taken_out_cards(rows, apart_ids)
    side_of = {face_id: number for number, card in enumerate(cards, start=1) for face_id in card}
    async with conn.execute("SELECT COALESCE(MAX(split_id), 0) + 1 FROM face_splits;") as cur:
        split_id = (await cur.fetchone())[0]
    await conn.executemany(
        "INSERT OR IGNORE INTO face_splits (split_id, face_id, side) VALUES (?, ?, ?);",
        [(split_id, face_id, side_of.get(face_id, 0)) for face_id in sorted(shown)],
    )
    if not apart_ids:
        return {"cluster_id": cluster_id, "apart_cluster_ids": []}

    # Every other face of the group stays with the card: named, blurry and vault faces too.
    async with conn.execute("SELECT id FROM faces WHERE cluster_id = ? ORDER BY id;", (cluster_id,)) as cur:
        staying = [row["id"] for row in await cur.fetchall() if row["id"] not in apart_ids]
    kept_cluster = await _regroup_part(conn, staying)
    return {"cluster_id": kept_cluster, "apart_cluster_ids": [await _regroup_part(conn, card) for card in cards]}
