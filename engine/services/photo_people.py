"""Who a photo is about, for stories and collages (T54, owner 2026-11-29).

The owner chose that stories and collages leave out photos where one of the main faces is
someone the owner hasn't named, or hid as "Someone I won't name" (option A). A small face in
the background doesn't count: a face is a main face when it is at least
:data:`MAIN_FACE_SHARE` of the size of the photo's biggest face.

Hidden places (``face_dismissals``) carry a reason: ``not_named`` for people the owner won't
name, ``not_a_face`` for a cushion, feet or a toy. Only the first counts here. Places hidden
before the choice existed have no reason and count as ``not_named``: the owner used the "Who is
this?" × for people they didn't want to name.
"""

# A face at least this share of the biggest face's area (about 63% of its width) is a main face.
MAIN_FACE_SHARE = 0.4

NOT_NAMED = "not_named"
NOT_A_FACE = "not_a_face"
DISMISSAL_REASONS = (NOT_NAMED, NOT_A_FACE)


def _hidden_person(dismissal: str, photo: str) -> str:
    """A place on ``photo`` hidden as someone not to be named (or hidden before reasons existed)."""
    return f"{dismissal}.photo_id = {photo} AND COALESCE({dismissal}.reason, '{NOT_NAMED}') = '{NOT_NAMED}'"


def only_named_main_faces(photo_alias: str) -> str:
    """SQL condition: none of the photo's main faces is unnamed or hidden as not to be named.

    Works on older SQLite (CI, the built engine): only scalar subqueries, no correlated
    subquery in a FROM clause.
    """
    photo = f"{photo_alias}.id"
    biggest = (
        f"MAX(COALESCE((SELECT MAX(bf.box_w * bf.box_h) FROM faces bf WHERE bf.photo_id = {photo}), 0), "
        f"COALESCE((SELECT MAX(bd.box_w * bd.box_h) FROM face_dismissals bd WHERE {_hidden_person('bd', photo)}), 0))"
    )
    return (
        f"NOT EXISTS (SELECT 1 FROM faces uf WHERE uf.photo_id = {photo} AND uf.person_id IS NULL "
        f"AND uf.box_w * uf.box_h >= {MAIN_FACE_SHARE} * {biggest}) "
        f"AND NOT EXISTS (SELECT 1 FROM face_dismissals ud WHERE {_hidden_person('ud', photo)} "
        f"AND ud.box_w * ud.box_h >= {MAIN_FACE_SHARE} * {biggest})"
    )
