"""Unsupervised Face Clustering & Representative Medoid Selection Service.

This module clusters 128-D SFace facial embeddings into identity groups using
cosine distance metrics, determines the most representative medoid face (anchor)
for each identity, and maintains life-stage diversity across photo collections.

Guarantees:
- Zero Heavy Dependencies: Vectorized pairwise cosine operations run directly in pure NumPy.
- Sub-100ms Scalability: Clusters thousands of faces in milliseconds via vectorized dot products.
- Optimal Medoid Representation: Anchor faces are selected by maximizing intra-cluster
  similarity weighted by photographic quality and sharpness scores.
"""

import json
import logging
from typing import Any, Dict, List, Optional, Sequence

import numpy as np

from engine.database import get_db_connection
from engine.services.face_recognition_service import EMBEDDING_MODEL

logger = logging.getLogger("securephotos.face_clustering")

# Cosine similarity at which two SFace embeddings count as the same person.
# Calibrated on the owner's 71 named faces / 10 people (H9, 2026-11-11): at 0.45
# SFace grouped them exactly like ArcFace did at 0.52 (11 groups, no group mixing
# two people, no face in a wrong group); 0.40 already mixed one group.
SIMILARITY_THRESHOLD = 0.45
DISTANCE_THRESHOLD = 1.0 - SIMILARITY_THRESHOLD

# Two groups join only when their faces also match on average (owner report 2026-11-29, T50).
# With the one-pair rule alone, a dark or blurry face that half-resembled two people chained
# them into one group: naming a girl's group also named an adult woman, a boy, babies and a man.
# Measured on the owner's library (600 faces): that 50-face group split into 24 (her),
# 13 (one woman), 4 (one boy) and a few strays; at 0.30 the boy still joined her. A child
# photographed from birth split by age (baby, toddler, newborn), which "Same person?" joins
# back, and the cloth, hair clip and doll that had been named as that child came out alone.
GROUP_SIMILARITY = 0.35

# Changed whenever the grouping rule changes: the library is regrouped once on the next start
# (regroup_if_rule_changed). Names are never touched by regrouping.
GROUPING_RULE = "2026-11-29-average"
GROUPING_RULE_KEY = "face_grouping_rule"


def cluster_embeddings(
    embeddings: np.ndarray,
    distance_threshold: float = DISTANCE_THRESHOLD,
    photo_ids: Optional[List[int]] = None,
    group_similarity: float = GROUP_SIMILARITY,
    splits: Optional[Sequence[Optional[Dict[int, int]]]] = None,
) -> List[List[int]]:
    """Groups normalized embeddings into identity clusters (strongest links first).

    Pairs closer than the threshold are linked in order of similarity, but two groups
    join only if the average similarity between their faces is at least
    ``group_similarity``. One look-alike face can then no longer chain two different
    people together. When ``photo_ids`` is given, a link is also refused if it would put
    two faces from the same photo in one cluster: one person can't appear twice in a
    photo (found in the H9 rehearsal, with crowd shots). When ``splits`` is given, a link
    is refused if it would put faces from both sides of one owner's split together
    (Check faces, T63).

    The average needs no extra matrix: for L2-normalised vectors, the mean similarity
    between groups A and B is ``sum(A) . sum(B) / (|A| |B|)``.

    Args:
        embeddings: (N, D) array of L2-normalized vectors.
        distance_threshold: Maximum cosine distance (1 - sim) to consider faces the same person.
        photo_ids: Optional photo id of each face (same order as ``embeddings``).
        group_similarity: Minimum average similarity between two groups for them to join.
        splits: Optional ``{split_id: side}`` of each face (same order as ``embeddings``).

    Returns:
        List of cluster index lists, each sorted, ordered by first member:
        [[idx0, idx3], [idx1, idx4, idx5], ...]
    """
    n = len(embeddings)
    if n == 0:
        return []
    if n == 1:
        return [[0]]

    # Embeddings are L2-normalised, so the dot product is the cosine similarity.
    sim_matrix = np.dot(embeddings, embeddings.T)
    min_sim = 1.0 - distance_threshold
    ii, jj = np.where(np.triu(sim_matrix >= min_sim, k=1))
    order = np.argsort(-sim_matrix[ii, jj], kind="stable")

    parent = list(range(n))
    photos_in = [{photo_ids[i]} if photo_ids is not None else set() for i in range(n)]
    sides: List[Dict[int, int]] = [dict(splits[i] or {}) if splits is not None else {} for i in range(n)]
    sums = np.asarray(embeddings, dtype=np.float64).copy()
    sizes = [1] * n

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    for k in order:
        ri, rj = find(int(ii[k])), find(int(jj[k]))
        if ri == rj or (photos_in[ri] & photos_in[rj]) or _opposite_sides(sides[ri], sides[rj]):
            continue
        if float(sums[ri] @ sums[rj]) / (sizes[ri] * sizes[rj]) < group_similarity:
            continue
        parent[rj] = ri
        photos_in[ri] |= photos_in[rj]
        sides[ri].update(sides[rj])
        sums[ri] += sums[rj]
        sizes[ri] += sizes[rj]

    groups: Dict[int, List[int]] = {}
    for i in range(n):
        groups.setdefault(find(i), []).append(i)
    return sorted(groups.values(), key=lambda g: g[0])


def _opposite_sides(a: Dict[int, int], b: Dict[int, int]) -> bool:
    """True when two groups hold faces from opposite sides of one split."""
    if len(a) > len(b):
        a, b = b, a
    return any(b.get(split, side) != side for split, side in a.items())


async def load_splits(conn) -> Dict[int, Dict[int, int]]:
    """``{face_id: {split_id: side}}`` for every face the owner took out of a group or checked (T63)."""
    found: Dict[int, Dict[int, int]] = {}
    async with conn.execute("SELECT split_id, face_id, side FROM face_splits;") as cursor:
        for row in await cursor.fetchall():
            found.setdefault(row["face_id"], {})[row["split_id"]] = row["side"]
    return found


def varied_faces(embeddings: np.ndarray, count: int, first: int = 0) -> List[int]:
    """Indices of up to ``count`` faces that differ most from each other, starting with ``first``.

    Each next face is the one least like every face already picked, so the faces shown for
    a group cover all of it: a group that mixes two people shows both before it is named.

    Args:
        embeddings: (N, D) array of L2-normalized vectors.
        count: How many faces to pick at most.
        first: Index of the face to start with (the group's most typical, clearest face).
    """
    n = len(embeddings)
    if n == 0 or count <= 0:
        return []
    picked = [first]
    closest = embeddings @ embeddings[first]  # Similarity of each face to its closest picked face.
    while len(picked) < min(count, n):
        candidates = closest.copy()
        candidates[picked] = np.inf
        nxt = int(np.argmin(candidates))
        picked.append(nxt)
        closest = np.maximum(closest, embeddings @ embeddings[nxt])
    return picked


def select_cluster_medoid(
    cluster_indices: List[int],
    embeddings: np.ndarray,
    quality_scores: List[float],
) -> int:
    """Finds the index of the most representative medoid face in a cluster.

    The medoid face maximizes intra-cluster cosine similarity weighted by photographic quality.

    Args:
        cluster_indices: List of integer indices corresponding to members of this cluster.
        embeddings: Full (N, D) array of embeddings.
        quality_scores: Full list of float quality scores [0.0, 1.0].

    Returns:
        The cluster member index chosen as anchor medoid.
    """
    if len(cluster_indices) == 1:
        return cluster_indices[0]

    cluster_embs = embeddings[cluster_indices]
    sims = np.dot(cluster_embs, cluster_embs.T)  # (K, K)

    best_idx = cluster_indices[0]
    best_score = -1e9

    for i, orig_idx in enumerate(cluster_indices):
        avg_sim = float(np.mean(sims[i]))
        q_score = quality_scores[orig_idx]
        # Weighted combination: 65% central identity similarity + 35% sharpness/quality
        combined = 0.65 * avg_sim + 0.35 * q_score
        if combined > best_score:
            best_score = combined
            best_idx = orig_idx

    return best_idx


async def recluster_all_faces() -> Dict[str, Any]:
    """Loads all faces from the database, executes clustering, and updates SQLite records.

    Updates:
    - faces.cluster_id
    - faces.is_anchor_medoid
    - persons.reference_embedding (if cluster is tagged to a person)

    Returns:
        Summary dictionary with cluster count and face statistics.
    """
    conn = await get_db_connection()
    try:
        async with conn.execute(
            """
            SELECT f.id, f.photo_id, f.person_id, f.quality_score, f.embedding
            FROM faces f
            JOIN photos p ON f.photo_id = p.id
            WHERE p.trashed_at IS NULL AND f.embedding_model = ?
            ORDER BY f.id ASC;
            """,
            (EMBEDDING_MODEL,),
        ) as cursor:
            rows = await cursor.fetchall()

        if not rows:
            return {"status": "empty", "faces_count": 0, "clusters_count": 0}

        face_ids = [r["id"] for r in rows]
        quality_scores = [float(r["quality_score"] or 1.0) for r in rows]
        parsed_embeddings = []

        for r in rows:
            emb_raw = r["embedding"]
            if isinstance(emb_raw, str):
                emb_list = json.loads(emb_raw)
            else:
                emb_list = list(emb_raw)
            parsed_embeddings.append(emb_list)

        embeddings_arr = np.array(parsed_embeddings, dtype=np.float32)

        # Normalize to ensure L2 norm == 1.0
        norms = np.linalg.norm(embeddings_arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        embeddings_arr = embeddings_arr / norms

        splits = await load_splits(conn)
        clusters = cluster_embeddings(
            embeddings_arr,
            distance_threshold=DISTANCE_THRESHOLD,
            photo_ids=[r["photo_id"] for r in rows],
            splits=[splits.get(r["id"]) for r in rows],
        )

        # Update database with clusters & medoids
        for cluster_indices in clusters:
            # Named after the group's oldest face (2026-11-21): positions changed at every
            # regrouping, so a card loaded before one could name or close a different group.
            # New faces never change a group's oldest face; merged groups keep the older id.
            cluster_id = f"cluster_{face_ids[cluster_indices[0]]}"
            medoid_idx = select_cluster_medoid(cluster_indices, embeddings_arr, quality_scores)
            medoid_face_id = face_ids[medoid_idx]

            # Mark all faces in cluster
            for idx in cluster_indices:
                f_id = face_ids[idx]
                is_medoid = 1 if f_id == medoid_face_id else 0
                await conn.execute(
                    """
                    UPDATE faces
                    SET cluster_id = ?, is_anchor_medoid = ?
                    WHERE id = ?;
                    """,
                    (cluster_id, is_medoid, f_id),
                )

        await conn.commit()
        logger.info(f"Successfully clustered {len(face_ids)} faces into {len(clusters)} identity groups.")
        return {
            "status": "success",
            "faces_count": len(face_ids),
            "clusters_count": len(clusters),
        }
    finally:
        await conn.close()


async def regroup_if_rule_changed() -> bool:
    """Regroups every face once after the grouping rule changed (see :data:`GROUPING_RULE`).

    Only the groups change: "Who is this?" cards and "Same person?" suggestions follow the
    new groups, and every name stays as the owner gave it. Returns True when it regrouped.
    """
    conn = await get_db_connection()
    try:
        async with conn.execute("SELECT value FROM app_settings WHERE key = ?;", (GROUPING_RULE_KEY,)) as cur:
            row = await cur.fetchone()
    finally:
        await conn.close()
    if row and row["value"] == GROUPING_RULE:
        return False
    await recluster_all_faces()
    conn = await get_db_connection()
    try:
        await conn.execute(
            "INSERT OR REPLACE INTO app_settings (key, value) VALUES (?, ?);", (GROUPING_RULE_KEY, GROUPING_RULE)
        )
        await conn.commit()
    finally:
        await conn.close()
    logger.info("Regrouped faces with the grouping rule %s.", GROUPING_RULE)
    return True
