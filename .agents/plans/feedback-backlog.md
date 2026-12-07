# Backlog

Owner feedback and open tasks, kept until done. New feedback is added the same day; an item is
removed once its fix is merged (the commit and pull request keep the details). Standing
decisions are in `.agents/decisions.md`.

Status: **Next** (to do now), **Owner decision**, **Release blocker**, **Later**.

## Next phase (owner, 2026-11-21)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T35 | AI enlarging for videos | Later idea (owner, 2026-11-24) | About 10–30 minutes per minute of video even on built-in graphics; only practical with a separate graphics card, which we can't test yet. Videos keep the resize to HD/2K/4K. |

## Owner, 2026-12-07

| # | Task | Status | Notes |
|---|------|--------|-------|
| T62 | Worth doing card: delete the files already imported that are still on this computer | Next | Count only files on disks connected now (by the source disk's ID, so PC1's imports don't show on PC2). The click checks each file is still the same as imported, shows the real numbers, asks, deletes, says how much was freed. Owner chose: Recycle Bin by default, "delete permanently" offered in the question, a small red line for disks with no Recycle Bin; not enough room in the Recycle Bin → say so and ask whether to delete permanently, else delete nothing. |

## Found during the release review (2026-11-20)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T11 | `data_location.txt` points the dev app at the JointTest library | Later | Remove it once joint testing is over. It is ignored by git. |

## Later

| # | Task | Status | Notes |
|---|------|--------|-------|
| T13 | Windows Hello quick unlock | Later | Owner: not now. Optional, per PC, on top of the master password. |
