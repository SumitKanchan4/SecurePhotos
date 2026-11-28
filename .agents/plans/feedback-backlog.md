# Backlog

Owner feedback and open tasks, kept until done. New feedback is added the same day; an item is
removed once its fix is merged (the commit and pull request keep the details). Standing
decisions are in `.agents/decisions.md`.

Status: **Next** (to do now), **Owner decision**, **Release blocker**, **Later**.

## 1.0.1 fixes (owner, 2026-11-29)

| # | Task | Status | Notes |
|---|------|--------|-------|
| T36 | An update installs into the folder the app runs from, on any PC | Next | The updater dropped `/D=<app folder>` (it keeps extra installer arguments only when `plugins.updater.windows` is set), so updates went to this PC's remembered folder or `%LOCALAPPDATA%`. An update registers the app only where this PC already has that folder registered; an uninstall touches the registration only for its own folder, and clears the remembered folder. Copies up to 1.0.0 still land the old way on the hop to 1.0.1: say so in the release notes (the installer can't find the old app's folder: it has already exited). |
| T37 | Automatic old-photo fixes only for real scans | Next | "No camera data" also matches every WhatsApp photo (WhatsApp strips it): 473 of 497 phone photos got "fade + faces". Also require a measurably faded photo; never decide by file name. The owner's 19 scans must all still qualify. |
| T38 | Clean up after the wrong automatic fixes | Next | On first start of the fixed version, cancel queued automatic jobs that no longer qualify. One step, "Keep all originals", for the waiting choices (improved copies go to Trash, so it can be undone). |
| T39 | Originals replaced by mistake ("Keep original" off) | Next | Those originals are in Trash for 30 days: the earliest could go from about 2026-12-22. Hold them and offer "Restore originals changed by mistake". |

## 1.1.0 (owner, 2026-11-29): less space, same quality

| # | Task | Status | Notes |
|---|------|--------|-------|
| T40 | Imported photos: clear, crisp, natural, at their own size | Next after 1.0.1 | Owner chose "C" (2026-11-29, side-by-side of 12 photos: original / 4K resize / cleaned / AI-enlarged). At import: clean JPEG compression damage at the photo's own size (re-apply its own quantisation on the 64 shifted 8×8 grids and average; no AI), light sharpen, AVIF; skip the clean-up for high-quality JPEGs (camera photos: 30–55 s as prototyped, must be ~1 s). Clean before the old-photo fixes. Viewer: sharpen when enlarging for the screen. Never enlarge in the library; the 8K print-ready copy stays. The Vault follows the same rule. Existing enlarged photos stay (their sources were deleted). Open: what becomes of the Photo size setting and the "Enlarge small photos with AI" switch (T31b). Prototype and comparison page: `.agents/research/t40/` (no photos in it). |
| T41 | Smaller thumbnails | Next after 1.0.1 | Keep 1024 px (Stories, video posters and the viewer show them full screen; the duplicate fingerprint is made from them); quality 88 → about 78. No mass regeneration on update. |
| T42 | Cap the browser cache in `data/webview` | Next after 1.0.1 | 248 MB in a 500-photo library. Limit the cache only: the folder also holds the window's saved local data. |
| T43 | Improvements keep skin tones and texture | Next after 1.0.1 | Cap brightness and colour change on skin; blend the face restorer with the original face. |
| T44 | Zooming uses the whole window, like Windows Photos | Next after 1.0.1 | Owner, 2026-11-29: zooming stays inside the photo's fitted box (the viewer clips the scaled photo to it). Zoomed photo fills the viewer; wheel and double-click zoom towards the mouse; panning stops at the photo's edges (now a fixed 450 px); the percentage is of the photo's real pixels (100% = one photo pixel per screen pixel), "Fit" when fitted. |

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
