# Owner decisions

Decisions that later work must respect. One line each, with the date. When a decision
changes, edit its line; don't add a second one. How things work is in `docs/`; why a fix was
made is in its commit and pull request.

## The product
- The app and the whole library live on one external drive and work on any Windows PC it is plugged into (2026-11-21).
- Every computer the drive is plugged into is listed in the library with one of three choices: always does the background work, asks each time, or only views (heavy work waits for another computer). The first time, the app asks; Settings → Storage changes it or forgets the computer (2026-11-21).
- CPU only: every AI model must run well on an ordinary CPU; a graphics card is an optional speed-up (2026-11-15).
- Everything works offline; downloads are only the update check and the old-photo models (2026-11-15).
- ONNX Runtime's usage events are switched off at engine start (owner, 2026-11-26). DirectML has no switch; it follows Windows' diagnostic data settings, as SECURITY.md says.
- The library is always the `data` folder next to the app; the app offers no way to open a library elsewhere. A backup is restored by copying its `data` folder back (2026-11-21).
- The repository is public (2026-11-21). The old-photo models are in the `models-v1` release, which must never become "latest" (the updater reads the latest release).
- Updates are signed with a new key made 2026-11-22 (the first key was lost). The owner keeps the private key and its password; they are only in the GitHub secrets `TAURI_SIGNING_PRIVATE_KEY` and `TAURI_SIGNING_PRIVATE_KEY_PASSWORD`, never in the repository. A public release stops if the installer isn't signed or `latest.json` is missing. People on 0.2.0 run the next installer by hand once.
- The installer uses our copy of Tauri's NSIS template (`src-tauri/nsis/installer.nsi`, from tauri-cli 2.11.4) to replace the uninstaller's "Delete the application data" checkbox with a note on what stays (T34, 2026-11-24), and so an update of a drive copy on another PC registers nothing there (T36, 2026-11-29). When @tauri-apps/cli is updated, take its new template and repeat the marked changes.
- An update installs into the folder the app runs from, on any PC (T36, 2026-11-29). It needs `plugins.updater.windows` in `tauri.conf.json`: without it the updater drops the folder argument (a test guards it).
- A release (version, installer, tag) waits for the owner's final go-ahead (2026-11-20).
- Licence: MIT, copyright Sumit Kanchan. No plan to sell; donations may come later. The installer shows a short plain page (your photos are yours, keep backups, the vault, no warranty) and the MIT text (2026-11-21).
- GFPGAN (Sharpen blurry faces) stays: the app is free and not sold, which fits its non-commercial parts and FFHQ. If SecurePhotos is ever sold, face sharpening must be reviewed first (2026-11-21).
- Three songs by the owner ship with the app under its MIT licence (owner made them with an AI tool and holds the rights, 2026-11-24): `engine/assets/music/`, credited in the README. Own songs are used first; included songs can't be removed (2026-11-24).

## Photos and videos
- Imports copy into the library. "Remove the originals after importing" is off by default (2026-11-18).
- Improvements are always new copies linked to the original; the original is kept while "Keep original" is on. One tile per original and its copies; deleting the tile trashes them all (2026-11-18). Changed 2026-11-29 (T46, owner chose "Two tiles"): after Keep both, the original and the improved photo are two tiles side by side, and deleting one leaves the other; a pair still waiting for the choice stays one tile; Stories and highlights still show the pair once.
- Try again (approved mock-up, 2026-11-22): redoes all of a copy's fixes from the original in one job; the person compares with the current copy and chooses "Use the new one" (the current copy goes to Trash, its favourite, caption, albums and faces carry over; Undo swaps back) or "Keep the current one". Never kept automatically; the remembered keep choice doesn't apply.
- Automatic old-photo fixes only for scans: no camera data, and grey or measurably faded. Missing camera data alone isn't enough: WhatsApp strips it from every photo (T37, 2026-11-29).
- Originals an automatic fix replaced by mistake before 1.0.1 come back from Trash once and wait on What to keep (T39, owner 2026-11-29).
- Trash keeps items for 30 days, then deletes them for good; the Windows Recycle Bin is not used (2026-11-10).
- Files already imported that are still on the computer (T62, owner 2026-12-07): a Worth doing card offers to remove them, counting only disks connected now. They go to the Windows Recycle Bin and the person empties it; the question also offers "delete permanently". Disks with no Recycle Bin (memory cards, USB sticks, network drives) get a small red line saying those files are deleted permanently. When the Recycle Bin hasn't enough room (Windows would quietly delete its oldest items for good), the app says so and asks whether to delete permanently instead; otherwise nothing is deleted.
- After an import: the quick steps (text, faces, old-print check, duplicates) for every new photo first, then 8K one photo at a time, least work first; videos after the photos (2026-11-19).
- Photo size (T40, owner 2026-11-29): **Auto** (default) keeps each photo at its own size and looks natural (owner chose "C" in a side-by-side of 12 photos): a compressed JPEG (e.g. from WhatsApp) is cleaned of its compression damage without AI, lightly sharpened and stored as AVIF; the clean-up runs before the old-photo fixes. **2K / 4K / 8K** bring every photo to that size, as before (smaller ones are enlarged; "Enlarge small photos with AI" applies only there). Settings explains each choice. Each photo can be changed on its own (Own size / 2K / 4K / 8K). The viewer sharpens when it enlarges a photo for the screen. Before this, Auto enlarged small photos to 4K and others to 8K (2026-11-21).
- Video size: Auto (default, = HD) / as recorded / HD / 2K / 4K; videos are resized, not AI-enlarged, and never go above 4K (2026-11-21).
- Graphics card (T31 part 1, 2026-11-24): the engine uses `onnxruntime-windowsml` (the DirectML-only package stops at 1.24.4 and can't load the scratch-repair model). The card is used per model only where a speed test on that computer found it at least 1.3× faster; the processor always works and is the fallback for any failure. New computers are tested in step 2 of the new-computer question; the card can be turned off per computer.
- AI enlarging of small photos (T31b, owner 2026-11-26): kept as a switch in Settings › Photos, off by default. Compared on the owner's old prints: crisper edges, but texture and faces look smoothed. Videos stay on the resize (T35, later).
- AI enlarging, changed 2026-11-29 (T47, owner): 8K made a 2015 WhatsApp photo (960 x 1280) six times bigger without making it crisper. **Auto** stays as it is. **One photo's 2K / 4K / 8K** (its details) always enlarges a small photo with AI, in a queue: the app says it was added ("check back later"), Activity shows it, and a message says when it is ready. **Imports** use AI only with the Settings switch (still off by default), which says imports get slower. The AI runs on the graphics card where faster, otherwise on the processor (about 17 s a photo on the owner's laptop); before, only a fast card ran it.
- Turning a photo (T58, owner 2026-12-05): by hand only. The app never turns a photo by itself and doesn't suggest turns, even though a face check can spot sideways photos.
- Photos still being prepared show their steps' icons taking turns and a ring bottom-left; tags show once done (2026-11-19).

## People
- No stricter automatic face filter: it also drops real faces. "Not a face" is remembered instead (2026-11-18).
- Groups are not merged more readily: siblings can look more alike than one person's own faces (2026-11-21).
- Wrong names already saved are fixed with Check photos on the person's page, one batch at a time; a name is never removed without the owner's answer (owner chose A, 2026-11-29, T50). Groups join only when their faces also match on average, so one look-alike face can't chain two people together (2026-11-29).
- A "Who is this?" group that still holds two people is split by the owner before naming, with Check faces: the faces come sorted by a stricter rule (0.40) used only inside that group, the owner moves faces and takes the second row out of the group, and the split is remembered by every later regrouping and by "Same person?". The faces taken out aren't assumed to be one person: a set the engine sorted out stays on one card, every face picked by hand gets its own, and no regrouping joins them back or to each other. Each face shows an × (an undo arrow once taken out) so a tap plainly moves it (owner, 2026-12-08: in a group of four, two were one person and two were not, and there seemed to be no way to remove them). A card says "May be two people" when the stricter rule finds a second set of 3 or more faces. A stricter rule for the whole library was measured and turned down: named people broke into 82 groups instead of 46, with no fewer mix-ups (owner chose it with the hint, 2026-12-08, T63).
- Stories and collages leave out photos where someone unnamed, or hidden as "Someone I won't name", is one of the main faces (owner chose A, 2026-11-29, T54). The "Who is this?" × asks "Someone I won't name" or "Not a face"; places hidden before that count as not to be named.

## Vault
- The Emergency Card (image or its 16 numbers) is the only way back in after a forgotten password; there is no back door (2026-11-11).
- The 4-digit PIN reopens the vault only while the app stays open (2026-11-11).
- Windows Hello: not now (2026-11-15).
- Photos can be added straight to the vault. "Remove the originals" is on by default for the vault (Settings → Vault), shown and changeable on each import (2026-11-21).

## Look and words
- Dashboard (approved mock-up, 2026-11-22): the library sentence and newest photos, one storage line (detail stays in Settings › Storage), then tiles On this day, Just added, Brought back, People, Your year, and Worth doing. On this day and Just added are left out when empty; Brought back, People and Your year then invite you to start (Add photos / Open People), and Brought back shows the improved photo alone once no original is left. Worth doing always shows its four cards in the same order, each with the space it frees or "All good" (owner, 2026-11-22). Just added became one line under the newest photos (it repeated them as a card), and the tiles share each row so there are no gaps (owner, 2026-11-24). Optimize photos (T40, owner 2026-11-29): a Dashboard card with the number of photos that are bigger than they need to be, the space optimizing frees, an info icon that says what it does, and an Optimize button.
- Mono + acid lime design (`docs/design_system.md`). Background work is reached from the rail's ring and the header pill, not a rail item (2026-11-16).
- Plain, human words on screen and in documents; no technical terms, no marketing words, no em dashes (2026-11-20).
- The public roadmap was removed (2026-11-20).

## Housekeeping
- No npm advisory exceptions in CI. The picomatch one (GHSA-fc5q-39xc-vjpf) was removed after GitHub withdrew the advisory (2026-11-22).
