# Backlog

Owner feedback and open tasks, kept until done. New feedback is added the same day; an item is
removed once its fix is merged (the commit and pull request keep the details). Standing
decisions are in `.agents/decisions.md`.

Status: **Next** (to do now), **Owner decision**, **Release blocker**, **Later**.

## Next phase (owner, 2026-11-21)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T35 | AI enlarging for videos | Later idea (owner, 2026-11-24) | About 10–30 minutes per minute of video even on built-in graphics; only practical with a separate graphics card, which we can't test yet. Videos keep the resize to HD/2K/4K. |

## Owner, 2026-12-08

| # | Task | Status | Notes |
|---|------|--------|-------|
| T63 | "Who is this?" groups can hold two people; no way to split one before naming | Next | A group joins through in-between faces, so some of its faces barely match its main face. Naming names them all, and Check photos re-splits with the same rule, so it can't catch it. Owner chose: Check faces on the card (faces pre-sorted into "Like this face" / "Looks like someone else" by a stricter rule inside the group only, tap to move, Keep apart), the split remembered by the grouping, and a "May be two people" hint. A stricter rule for the whole library was measured and rejected: named people broke into far more groups with no fewer mix-ups. |
| T64 | Naming crashes the view: pick through the name list with ↑ / ↓, then type | Next | `NameCombobox`: the highlighted position stays from the longer list for one render after typing shortens it, so `options[active].id` reads past the end (TypeError reading 'id'). Reset it as the text changes and guard the read. |

## Found during the release review (2026-11-20)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T11 | `data_location.txt` points the dev app at the JointTest library | Later | Remove it once joint testing is over. It is ignored by git. |

## Later

| # | Task | Status | Notes |
|---|------|--------|-------|
| T13 | Windows Hello quick unlock | Later | Owner: not now. Optional, per PC, on top of the master password. |
