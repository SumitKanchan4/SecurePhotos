# Backlog

Owner feedback and open tasks, kept until done. New feedback is added the same day; an item is
removed once its fix is merged (the commit and pull request keep the details). Standing
decisions are in `.agents/decisions.md`.

Status: **Next** (to do now), **Owner decision**, **Release blocker**, **Later**.

## 1.1.0 (owner, 2026-11-29): less space, same quality

Branch `feat/natural-photos-and-zoom` (owner: T40–T49 in one branch), PR #87.

| # | Task | Status | Notes |
|---|------|--------|-------|
| T40 | Imported photos: clear, crisp, natural | Done on the branch, owner to check | Owner chose "C" (2026-11-29, side-by-side of 12 photos). **Auto (default)**: own size; a compressed JPEG is cleaned of its compression damage (re-apply its own quantisation on the 64 shifted 8×8 grids and average; no AI), light sharpen, AVIF; high-quality JPEGs (camera) skip the clean-up (prototype took 30–55 s on them). Clean before the old-photo fixes. **2K/4K/8K** keep today's rule (enlarge or reduce to that size; the AI switch applies only there). Settings explains each in plain words. Record each photo's original pixel size at import. **Per photo**: Own size / 2K / 4K / 8K in the details panel. **Optimize photos** (Dashboard card, owner 2026-11-29): count, space it frees, info icon saying what it does, Optimize button; existing photos enlarged by older versions go back to the size recorded at import (all 969 drive photos have it), cleaned of their enlarged JPEG blocks (T45). Viewer: sharpen when enlarging for the screen. The Vault follows the same rules. Prototype: `.agents/research/t40/`. |
| T41 | Smaller thumbnails | Done on the branch, owner to check | Keep 1024 px (Stories, video posters and the viewer show them full screen; the duplicate fingerprint is made from them); quality 88 → about 78. No mass regeneration on update. |
| T42 | Cap the browser cache in `data/webview` | Done on the branch, owner to check | 248 MB in a 500-photo library. Limit the cache only: the folder also holds the window's saved local data. |
| T43 | Improvements keep skin tones and texture | Done on the branch, owner to check | Cap brightness and colour change on skin; blend the face restorer with the original face. |
| T44 | Zooming uses the whole window, like Windows Photos | Done on the branch, owner to check | Owner, 2026-11-29: zooming stays inside the photo's fitted box (the viewer clips the scaled photo to it). Zoomed photo fills the viewer; wheel and double-click zoom towards the mouse; panning stops at the photo's edges (now a fixed 450 px); the percentage is of the photo's real pixels (100% = one photo pixel per screen pixel), "Fit" when fitted. |
| T45 | Photo pixelates at 100% | Done on the branch, owner to check | Owner, 2026-11-29: a 2014 WhatsApp photo (960×1280) stored at 2K showed blocks at 95%: its 8×8 JPEG blocks, enlarged to 16 px steps. New imports: 2K/4K/8K clean the JPEG before enlarging. Enlarged copies (JPEG gone): Optimize and the per-photo size bring them to their own size, where the grid lines up again; if a grid shows (`natural_photo.blockiness` ≥ 1.04; photos without blocks measured 1.01–1.02, enlarged copies 1.10–1.34), the brightness is cleaned with standard tables at quality 65, colour untouched. The owner's photo went from 211 KB with blocks to 101 KB without. |
| T46 | "Keep both" shows both photos | Done on the branch, owner to check | Owner, 2026-11-29: chose Keep both and the original didn't appear in the library (it was stacked behind the copy, A8). Owner chose "Two tiles": after Keep both (What to keep, the viewer's choice bar, Keep both after a manual fix, or Restore original) the copy gets `both_kept = 1` and the original is a tile of its own beside it, original first; deleting one tile leaves the other. Pairs waiting for the choice stay one tile. Stories and highlights still one per pair (`one_per_pair`). Existing decided pairs are marked once by the migration. |
| T47 | "8K doesn't make it crisper: what is 8K for?" | Done on the branch, owner to check | Owner, 2026-11-29: a 2015 WhatsApp photo (960×1280) set to 8K still looks soft at 23%. Enlarging adds no detail: 8K is 36× the pixels, each one blended from its neighbours; at the same screen size 8K, own size and AI look almost the same, and 8K is 646 KB against about 70 KB. Real-ESRGAN 4× (already in the app, off; only on a fast graphics card) took 17 s on this PC's processor and gives cleaner edges but no lashes or texture. Comparison (owner photo, local only) in the session scratchpad. Today 2K/4K/8K use AI only when the Settings switch is on (off in the owner's library) and the graphics card test chose the card (no result saved on the owner's laptop), so photo 304 got the plain resize. Owner, 2026-11-29: Auto stays as it is; the switch stays for imports and says they get slower; one photo's 2K/4K/8K always uses AI, in a queue, with a message that it was added ("check back later"). Done: `size_queued` / `size_ai` on the photo, one worker (resumes after a restart), Activity item, a message when ready, details say "with AI" / "without AI, choose again"; AI on the processor where the card isn't faster; the viewer's image is checked each time (ETag), so a new file at the same address shows. |
| T48 | See a collage before saving it | Done on the branch, owner to check | Owner, 2026-11-29: a collage couldn't be seen in the viewer until it was saved. `POST /api/creatives/preview` renders it in memory exactly as Save does (JPEG, `no-store`, nothing written). `CollagePreview` shows it full screen (viewer style; click for real size, Esc back) with Save. Stories → Collage ideas: Preview button, and the mosaic opens it (saved ones open in the viewer). Create Collage: Preview button. |
| T49 | Collage idea cards too tall, photos small | Done on the branch, owner to check | Owner, 2026-11-29 (screenshot, Stories on the drive): the first idea spans two rows with no fixed height, so its portrait thumbnails set the rows' height and the small cards beside it stretched, their 16:9 mosaics small at the top. `contain: size` on the big mosaic: it fills the two rows the small cards make. Checked in Edge with the app's CSS (before/after, 3 ideas, narrow). |

## Next phase (owner, 2026-11-21)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T35 | AI enlarging for videos | Later idea (owner, 2026-11-24) | About 10–30 minutes per minute of video even on built-in graphics; only practical with a separate graphics card, which we can't test yet. Videos keep the resize to HD/2K/4K. |

## Found during the release review (2026-11-20)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T11 | `data_location.txt` points the dev app at the JointTest library | Later | Remove it once joint testing is over. It is ignored by git. |

## Later

| # | Task | Status | Notes |
|---|------|--------|-------|
| T13 | Windows Hello quick unlock | Later | Owner: not now. Optional, per PC, on top of the master password. |
