# Backlog

Owner feedback and open tasks, kept until done. New feedback is added the same day; an item is
removed once its fix is merged (the commit and pull request keep the details). Standing
decisions are in `.agents/decisions.md`.

Status: **Next** (to do now), **Owner decision**, **Release blocker**, **Later**.

## Next phase (owner, 2026-11-21)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T50 | People: wrong photos under a name (owner, 2026-11-29: a person's page showed many photos she isn't in) | Next (fix on `fix/people-grouping`) | Measured on the owner's library: 25 of one girl's 50 photos were an adult woman, a boy, babies and a man. One dark face chained them into her group, the "Who is this?" card showed one face, and naming named all 50. Fix: groups join only when their faces match on average, the card shows four varied faces, naming never renames named faces, "Not {name}" is remembered, and Check photos on the person page (owner chose A). |
| T51 | Name suggestions when naming a face: Family first, then Friends, Relatives, Colleagues, Acquaintances; A to Z within each; a better list than the plain browser one | Done on `fix/people-grouping` (PR #89), waiting to merge | The plain browser list followed the People order (relationship, then photo count). Now our own list under the name box with each person's face and group headings. |
| T52 | Download a story as a video with its music | Done on `feature/story-video` (PR #91), waiting to merge (owner, 2026-11-29: in this release) | Measured: a 12-photo, 61 s story at 1080p with slow pan, cross-fades and music took 26 s with the bundled FFmpeg on the owner's laptop (16.6 MB). `stories.rendered_video_path` already exists for a kept copy. |
| T53 | "Moments with {name}" collage: the person is in only one or two of its photos | Done on `fix/stories-collages` (PR #90), waiting to merge | Ideas take 3 photos (favourites, then newest) without looking at how big or clear the person's face is; duplicates and an original next to its improved copy can both appear. |
| T54 | Collages show photos of people the owner doesn't want named | Done on `fix/stories-collages` (PR #90), waiting to merge | Owner chose A: stories and collages leave out photos where someone unnamed or hidden as "Someone I won't name" is a main face; the × now asks why. Nothing today lets the owner keep someone out of stories or collages (`persons.generate_stories` exists but isn't used). |
| T55 | Deleted photos still show in stories and collage ideas | Done on `fix/stories-collages` (PR #90), waiting to merge | A story's photos are read without checking Trash or the vault (`GET /api/stories/{id}`); story cards count them too; the Stories page doesn't reload when photos are deleted. |
| T35 | AI enlarging for videos | Later idea (owner, 2026-11-24) | About 10–30 minutes per minute of video even on built-in graphics; only practical with a separate graphics card, which we can't test yet. Videos keep the resize to HD/2K/4K. |

## Found during the release review (2026-11-20)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T11 | `data_location.txt` points the dev app at the JointTest library | Later | Remove it once joint testing is over. It is ignored by git. |

## Later

| # | Task | Status | Notes |
|---|------|--------|-------|
| T13 | Windows Hello quick unlock | Later | Owner: not now. Optional, per PC, on top of the master password. |
