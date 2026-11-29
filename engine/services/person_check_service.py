"""Check photos on a person's page (owner report 2026-11-29, T50).

Naming a group named every face in it, and a group could hold more than one person (see
``face_clustering_service.GROUP_SIMILARITY``): one girl's 50 photos held an adult woman, a
boy, babies and a man. This finds the faces of a person that don't belong with the rest and
offers them in batches the owner answers at once:

- "Not {name}" takes the faces off the person. It is remembered (``person_face_rejections``),
  so "Same person?" never offers them back, and they turn up in "Who is this?" as their own group.
- "Yes, {name}" keeps them. It is remembered (``person_face_confirmations``), so they are never
  asked about again.

Nothing changes a name without the owner's answer (owner decision 2026-11-29).
"""

import asyncio
import json
from typing import Dict, Iterable, List, Optional, Sequence, Set, Tuple

import numpy as np

from engine.services.face_clustering_service import cluster_embeddings
from engine.services.face_recognition_service import EMBEDDING_MODEL

# Photos the library shows: not in Trash, not in the vault, and not an original whose improved
# copy is shown instead. Same rule as the person page's photo list.
SHOWN_PHOTO = (
    "p.trashed_at IS NULL AND p.is_encrypted = 0 "
    "AND NOT EXISTS (SELECT 1 FROM photos v WHERE v.derived_from_id = p.id AND v.trashed_at IS NULL)"
)
REFERENCE_FACES = 6
# Older SQLite (CI, the built engine) allows 999 values per statement.
_CHUNK = 500


def split_for_check(
    embeddings: np.ndarray,
    photo_ids: Sequence[int],
    cover_index: Optional[int] = None,
    confirmed: Iterable[int] = (),
) -> Tuple[List[int], List[List[int]]]:
    """Splits one person's faces into their main group and batches to check (all as indices).

    The faces are grouped with the library's rule. The largest group is the person (the one
    holding the profile face wins a tie). Every other group of two or more faces is a batch,
    largest first; faces that are alone form one last batch, least like the main group first.
    Faces the owner already confirmed are never in a batch.

    Args:
        embeddings: (N, D) L2-normalised embeddings of the person's faces.
        photo_ids: Photo id of each face (one person can't be twice in a photo).
        cover_index: Index of the person's profile face, if it is among them.
        confirmed: Indices of faces the owner already said are this person.

    Returns:
        (main group indices, list of batches of indices).
    """
    if len(embeddings) == 0:
        return [], []
    groups = cluster_embeddings(embeddings, photo_ids=list(photo_ids))
    main = max(groups, key=lambda g: (len(g), cover_index in g))
    done: Set[int] = set(confirmed)
    batches: List[List[int]] = []
    alone: List[int] = []
    for group in groups:
        if group is main:
            continue
        if len(group) == 1:
            alone.extend(i for i in group if i not in done)
        else:
            open_faces = [i for i in group if i not in done]
            if open_faces:
                batches.append(open_faces)
    batches.sort(key=len, reverse=True)
    if alone:
        centre = embeddings[main].mean(axis=0)
        alone.sort(key=lambda i: float(embeddings[i] @ centre))
        batches.append(alone)
    return list(main), batches


def reference_faces(embeddings: np.ndarray, main: List[int], cover_index: Optional[int], count: int = REFERENCE_FACES) -> List[int]:
    """The faces that show who the person is: the profile face first, then the most typical ones."""
    if not main:
        return []
    centre = embeddings[main].mean(axis=0)
    ordered = sorted(main, key=lambda i: -float(embeddings[i] @ centre))
    if cover_index in main:
        ordered.remove(cover_index)
        ordered.insert(0, cover_index)
    return ordered[:count]


def _vector(raw) -> Optional[List[float]]:
    try:
        values = json.loads(raw) if isinstance(raw, str) else list(raw)
    except (TypeError, ValueError):
        return None
    return values if values else None


async def load_check(conn, person_id: int) -> Dict:
    """What to show in Check photos for one person.

    Returns:
        ``{"reference_face_ids": [...], "batches": [{"face_ids": [...], "photo_count": n}],
        "photo_count": n}``, where ``photo_count`` counts the photos with a face to check.
    """
    async with conn.execute("SELECT cover_face_id FROM persons WHERE id = ?;", (person_id,)) as cur:
        person = await cur.fetchone()
    async with conn.execute(
        f"""
        SELECT f.id, f.photo_id, f.embedding FROM faces f
        JOIN photos p ON p.id = f.photo_id
        WHERE f.person_id = ? AND f.embedding_model = ? AND {SHOWN_PHOTO}
        ORDER BY f.id;
        """,
        (person_id, EMBEDDING_MODEL),
    ) as cur:
        rows = await cur.fetchall()
    async with conn.execute("SELECT face_id FROM person_face_confirmations WHERE person_id = ?;", (person_id,)) as cur:
        confirmed_ids = {r["face_id"] for r in await cur.fetchall()}
    faces = [(r["id"], r["photo_id"], r["embedding"]) for r in rows]
    cover = person["cover_face_id"] if person else None
    # The grouping is plain CPU work: off the event loop, like the merge suggestions.
    return await asyncio.to_thread(build_check, faces, cover, confirmed_ids)


def build_check(raw_faces: List[Tuple[int, int, object]], cover: Optional[int], confirmed_ids: Set[int]) -> Dict:
    """The Check photos answer from (face id, photo id, stored embedding) rows; see :func:`load_check`."""
    faces = [(face_id, photo_id, v) for face_id, photo_id, raw in raw_faces if (v := _vector(raw))]
    if faces and any(len(f[2]) != len(faces[0][2]) for f in faces):
        faces = [f for f in faces if len(f[2]) == len(faces[0][2])]
    if not faces:
        return {"reference_face_ids": [], "batches": [], "photo_count": 0}
    ids = [f[0] for f in faces]
    embeddings = np.array([f[2] for f in faces], dtype=np.float32)
    norms = np.linalg.norm(embeddings, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    embeddings /= norms
    cover_index = ids.index(cover) if cover in ids else None
    confirmed = [i for i, face_id in enumerate(ids) if face_id in confirmed_ids]

    main, batches = split_for_check(embeddings, [f[1] for f in faces], cover_index, confirmed)
    photo_of = {f[0]: f[1] for f in faces}
    out = [
        {"face_ids": [ids[i] for i in batch], "photo_count": len({faces[i][1] for i in batch})}
        for batch in batches
    ]
    return {
        "reference_face_ids": [ids[i] for i in reference_faces(embeddings, main, cover_index)],
        "batches": out,
        "photo_count": len({photo_of[f] for b in out for f in b["face_ids"]}),
    }


def _chunks(values: List[int]):
    for start in range(0, len(values), _CHUNK):
        yield values[start:start + _CHUNK]


async def confirm_faces(conn, person_id: int, face_ids: Iterable[int]) -> int:
    """"Yes, this is them": remembers the faces (only ones named this person). The caller commits."""
    kept = 0
    for chunk in _chunks([int(i) for i in face_ids]):
        marks = ",".join("?" * len(chunk))
        cur = await conn.execute(
            f"""INSERT OR IGNORE INTO person_face_confirmations (person_id, face_id)
                SELECT ?, id FROM faces WHERE id IN ({marks}) AND person_id = ?;""",
            (person_id, *chunk, person_id),
        )
        kept += max(cur.rowcount, 0)
    return kept


async def take_faces_off(conn, person_id: int, face_ids: Iterable[int]) -> int:
    """Takes faces off a person and remembers that they aren't them. The caller commits.

    The faces become unnamed (the photos stay in the library). The answer is remembered per
    face, so "Same person?" never offers them back to this person. Returns how many faces
    were taken off.
    """
    removed = 0
    for chunk in _chunks([int(i) for i in face_ids]):
        marks = ",".join("?" * len(chunk))
        await conn.execute(
            f"""INSERT OR IGNORE INTO person_face_rejections (person_id, face_id)
                SELECT ?, id FROM faces WHERE id IN ({marks}) AND person_id = ?;""",
            (person_id, *chunk, person_id),
        )
        await conn.execute(
            f"DELETE FROM person_face_confirmations WHERE person_id = ? AND face_id IN ({marks});",
            (person_id, *chunk),
        )
        cur = await conn.execute(
            f"UPDATE faces SET person_id = NULL WHERE id IN ({marks}) AND person_id = ?;",
            (*chunk, person_id),
        )
        removed += max(cur.rowcount, 0)
    return removed


async def refresh_person(conn, person_id: int) -> Tuple[int, Optional[int]]:
    """Recounts a person's photos and, if their profile face was taken off, picks a new one.

    The caller commits. Returns (photo count, profile face id).
    """
    async with conn.execute(
        f"SELECT COUNT(DISTINCT f.photo_id) FROM faces f JOIN photos p ON p.id = f.photo_id WHERE f.person_id = ? AND {SHOWN_PHOTO};",
        (person_id,),
    ) as cur:
        photos = int((await cur.fetchone())[0] or 0)
    async with conn.execute("SELECT cover_face_id FROM persons WHERE id = ?;", (person_id,)) as cur:
        row = await cur.fetchone()
    cover = row["cover_face_id"] if row else None
    if cover:
        async with conn.execute("SELECT 1 FROM faces WHERE id = ? AND person_id = ?;", (cover, person_id)) as cur:
            still_theirs = await cur.fetchone() is not None
        if not still_theirs:
            async with conn.execute(
                f"""SELECT f.id FROM faces f JOIN photos p ON p.id = f.photo_id
                    WHERE f.person_id = ? AND {SHOWN_PHOTO}
                    ORDER BY f.is_anchor_medoid DESC, f.quality_score DESC LIMIT 1;""",
                (person_id,),
            ) as cur:
                best = await cur.fetchone()
            cover = best["id"] if best else None
    await conn.execute("UPDATE persons SET confirmed_count = ?, cover_face_id = ? WHERE id = ?;", (photos, cover, person_id))
    return photos, cover
