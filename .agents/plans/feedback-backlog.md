# Backlog

Owner feedback and open tasks, kept until done. New feedback is added the same day; an item is
removed once its fix is merged (the commit and pull request keep the details). Standing
decisions are in `.agents/decisions.md`.

Status: **Next** (to do now), **Owner decision**, **Release blocker**, **Later**.

## Next phase (owner, 2026-11-21)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T35 | AI enlarging for videos | Later idea (owner, 2026-11-24) | About 10–30 minutes per minute of video even on built-in graphics; only practical with a separate graphics card, which we can't test yet. Videos keep the resize to HD/2K/4K. |

## Owner feedback (2026-12-05)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T57 | Engine "exited" message when the external drive disconnects | Owner decision | 2026-12-05: the drive (F:) dropped off USB, and Windows closed the engine with 0xc0000006 (it couldn't read the program from the drive). The app only says the engine exited. Suggested: recognise that exit code and say the drive was disconnected (check the cable and port). |
| T58 | Turn a photo (rotate) by hand, remembered | Next | Owner 2026-12-05: manual only, no automatic turning or suggestions. Some photos are stored sideways with no orientation tag at all (a 1600×900 AVIF with 0 EXIF tags), so nothing in the file says which way is up; the app already follows the tag everywhere. **Turn:** viewer button, Ctrl+R (like Windows Photos), the … menu (left/right), and the selection bar for several photos. Saved in the library as a per-photo turn; the original file is untouched. Thumbnails and previews are remade, and face boxes are turned with the existing `turn_box` so names stay. One shared "upright" step replaces the ~15 `exif_transpose` calls, so collages, stories, downloads, 8K and the vault all follow it. (Tested and not used: the face finder run 4 ways flagged exactly the 2 sideways photos of a 43-photo album in 4.8 s.) |
| T59 | Album covers, collage ideas and collages cut off heads | Next | Every crop keeps the exact centre: CSS `object-fit: cover` (album covers, collage-idea tiles and ~15 other cropped tiles) and the engine's collage maker (`ImageOps.fit(..., centering=(0.5, 0.5))`, so the preview and saved collages too), although its docstring says "face-aware". Tall photos lose the top: the album's cover is 900×1600 with the face about 22% from the top. Fix: a focus point per photo from its stored face boxes (41 of the album's 43 photos have them), used as `object-position` on screen and as `centering` in the collage maker; a photo without faces leans to the upper part when cropped. Stories' Ken Burns focus uses the face box's corner, not its centre; fix it with the same point. Collages already saved stay as they are. |

## Found during the release review (2026-11-20)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T11 | `data_location.txt` points the dev app at the JointTest library | Later | Remove it once joint testing is over. It is ignored by git. |

## Later

| # | Task | Status | Notes |
|---|------|--------|-------|
| T13 | Windows Hello quick unlock | Later | Owner: not now. Optional, per PC, on top of the master password. |
