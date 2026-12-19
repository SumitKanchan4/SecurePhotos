# Architecture

This document explains how SecurePhotos works inside: the parts it is made of, what happens to a photo from import to enhancement, how the vault keeps files safe and how deletion works. [development.md](development.md) covers running and building the app.

## 1. Principles

1. **The user's data stays with the user.** There is no tracking and nothing is uploaded. The app only goes online to check for a newer version and, if the installer couldn't, to download the old-photo models.
2. **Large libraries stay fast.** Libraries of 100,000 photos are expected. Slow work (images, files, AI) runs off the engine's request loop, and heavy work runs one job at a time.
3. **The vault is properly encrypted.** Vault files use AES-256-GCM with a key per file; the master key comes from the user's password through Argon2id; viewing decrypts in memory.
4. **A library can move.** The database, photos, thumbnails and models live in one library folder, and paths are stored relative to it, so the folder can travel on an external drive.
5. **It runs on an ordinary computer.** Every AI model is chosen and tuned to run on a CPU. A graphics card helps but is never required.

## 2. The parts

```mermaid
graph TB
    subgraph UI_Layer ["Desktop app (Tauri 2, React 19)"]
        ReactUI["React 19 app (Vite, TypeScript, Zustand)<br/>Screens, photo grid with its own windowing, viewer"]
        TauriShell["Tauri 2 shell (Rust)<br/>WebView2, strict content security policy<br/>Starts the engine with a random token<br/>Native dialogs, updater"]
        TauriShell --> ReactUI
    end

    subgraph Service_Layer ["Photo engine (FastAPI, Python 3.12)"]
        FastAPIApp["FastAPI on 127.0.0.1, port chosen at start-up"]
        AuthMiddleware["Access check: token header or session cookie"]
        subgraph Domain_Routers ["Endpoints"]
            PhotosR["Photos, import, enhancement"]
            RestoreR["Old photos"]
            VaultR["Private Vault"]
            PeopleR["Faces and people"]
            DocsR["Documents"]
            DupR["Duplicates"]
            StoriesR["Stories, collages, videos"]
            TrashR["Trash"]
            SearchR["Search (FTS5)"]
            DashR["Dashboard (highlights)"]
            PcR["Computers and graphics card"]
        end
        FastAPIApp --> AuthMiddleware
        AuthMiddleware --> Domain_Routers
    end

    subgraph Background_Workers ["Background workers"]
        AfterImport["After-import process (text, faces, checks, duplicates)"]
        Enhancer["Photo enhancer (AVIF, chosen size)"]
        Restore["Old-photo queue"]
        VaultEnhancer["Vault enhancer (only while unlocked)"]
        VideoWorker["Video queue (FFmpeg)"]
        TrashWorker["Trash purge (at start-up, then every 6 hours)"]
        Cleanup["Unused thumbnail and preview cleanup"]
    end

    subgraph Storage_Tier ["Library folder"]
        DB[(SQLite, WAL)]
        Originals["originals/ (dated folders)"]
        ThumbStore["thumbnails/, previews/"]
        EncryptedVault["Vault files *.enc (SPENC03)"]
        ModelsDir["models/ (each file checked by SHA-256)"]
    end

    ReactUI -->|HTTP with token or cookie| FastAPIApp
    TauriShell -->|Starts and watches| FastAPIApp
    Domain_Routers --> DB
    Domain_Routers --> Originals
    Domain_Routers --> ThumbStore
    Domain_Routers --> EncryptedVault
    Background_Workers --> DB
    Background_Workers --> ModelsDir
    Background_Workers --> Originals
```

**One engine, and it ends with the app.** The shell starts one engine at a time and never while its engine is still running. The engine runs inside a Windows Job Object set to stop its processes when the job closes; the shell holds the only handle, so when the app ends in any way, including a crash or a forced close, Windows stops the engine and any FFmpeg it started (`src-tauri/src/job.rs`). As a second line, the engine checks every second that the app's process (`SECUREPHOTOS_PARENT_PID`) is still running and shuts itself down when it isn't (`engine/services/parent_watch.py`). Either way nothing is left holding files open on the drive, so Windows can eject it.

**When the drive drops off (T57).** The engine's program is read from the drive as it runs, so when the drive drops off USB, Windows ends the engine with an "in-page" error (0xC0000006). When the shell finds its engine stopped, `src-tauri/src/engine_exit.rs` works out why: if the library folder can't be read, the drive is unplugged ("drive_unplugged"); if it can but the exit code says the drive went away (0xC0000006, 0xC000000E, 0xC000009D), the drive dropped off and came back ("drive_dropped"); anything else is "engine_stopped". `check_system_prerequisites` returns this as `error_kind` with a plain message. The banner then asks to plug the drive back in, or offers Restart SecurePhotos (the app itself also runs from the drive, so starting only the engine isn't enough), and hides Start Engine and View Logs for drive problems. The app checks again every 15 seconds once it has been connected, and on Recheck.

## 3. How things work

### 3.1 Import

```mermaid
flowchart TD
    Pick([User chooses files or a folder]) --> Ext{Supported type?}
    Ext -- No --> Skip[Skip]
    Ext -- Yes --> Hash[SHA-256 of the file]
    Hash --> Dup{Already in the library?}
    Dup -- Yes --> Skip
    Dup -- No --> Meta[Read the date, place and camera]
    Meta --> Copy["Copy into originals/YYYY/MM/DD<br/>temporary file, check the hash, then rename"]
    Copy --> Thumb[Make the thumbnail]
    Thumb --> Row[(Add the row, with relative paths)]
    Row --> Move{Remove the originals after importing?}
    Move -- Yes --> DelSrc[Only now delete the source file]
```

- An import always copies into the library; there is no "use in place" mode. One import runs at a time.
- **Files already imported** (T62, `engine/services/source_cleanup.py`): each row keeps where its file came from (`original_path`) and the ID of that disk (`volume_uuid`). Dashboard › Already imported counts the files still in their folders on the disks connected now, matched by disk ID: another computer's imports never show, a memory card is found at whatever letter it has now, and an ID two connected drives share (Google Drive gives every account the same one) is left out. Files inside the library, in OneDrive and other cloud folders (`recycle_bin.in_synced_folder`), or of photos in Trash or the vault are never offered (a vault photo's folder must not show outside the vault). Remove… checks each file against the SHA-256 saved at import and that the library still has its copy, then asks. Files go to the Recycle Bin (`engine/services/recycle_bin.py`) only after checking the drive has one and it has room, because Windows otherwise deletes its oldest items for good; without room the question offers "Delete permanently" instead. A drive with no Recycle Bin (memory cards, USB sticks) deletes permanently, and the question says so in red. `source_state` records files found gone or changed, and those removed, so they stop counting. Removing waits for any import to finish.
- Each new photo then goes through the after-import process (3.2).

### 3.2 After an import

Every photo goes through the same steps, in this order. Each step is recorded on the photo, so nothing is skipped or done twice, even if the app closes halfway.

1. **Read the text** with the OCR built into Windows. Documents and receipts are found from it, and the text becomes searchable.
2. **Find faces** (YuNet and SFace). Documents are skipped.
3. **Check old prints:** the old-photo rules decide whether a scan needs colour, fading fixed, faces sharpened or scratches removed. Depending on Settings this happens automatically or only when the user asks.
4. **Fingerprint for duplicates** (a dHash of the thumbnail).
5. **Enhance** to the chosen photo size (3.4).

Steps 1 to 4 are quick (under a second each) and run for every new photo first, newest first, so People, Documents and duplicates are ready within minutes of a large import. Enhancement follows, one photo at a time. Photos that need the least work go first; old prints that need fixing go last. When a run ends, duplicates are regrouped and stories are suggested.

The grid shows a progress ring on each photo still being prepared, with the steps shown as icons. The step a photo is on is sent to the app as part of the photo grid's data.

### 3.3 One heavy job at a time

Enhancement, old-photo fixes, video work and the vault enhancer would each use every CPU core. They share one slot (`engine/services/cpu_budget.py`) and take turns:

| Priority | Work |
| --- | --- |
| 1 (first) | An old-photo fix the user asked for |
| 2 | Automatic old-photo fixes |
| 3 | Photo enhancement |
| 4 | Automatic video work and the vault enhancer |

A job is never interrupted; the slot passes on when it finishes. A video the user enhances or makes smaller from the Big videos page takes the slot too, ahead of automatic work. Two extra rules keep the order sensible: automatic old-photo fixes wait while plain photos are being enhanced, and automatic video work waits while any photo is still being prepared. All of it pauses when the computer runs on battery below the level chosen in Settings. It also waits on a computer set to "Only views": every computer the drive has been plugged into is listed in the `computers` table with its choice (always does the work, asks each time, or only views), asked once on a new computer and changed in Settings → Storage ([computers.py](../engine/services/computers.py)). The quick steps after an import, and anything the user starts, run on every computer.

### 3.4 Photo enhancement

```mermaid
flowchart LR
    Ready[Earlier steps done] --> Slot[Wait for the heavy-work slot]
    Slot --> Battery{On battery, below the chosen level?}
    Battery -- yes --> Wait[Wait until charged or plugged in]
    Battery -- no --> Enhance[Turn upright, resize to the chosen size, sharpen]
    Enhance --> Save[Save one AVIF: temporary file, flush, check, replace]
    Save --> DB[(Row points at the AVIF)]
    DB --> Delete[Delete the old file]
```

- Each photo is enhanced once, and the AVIF replaces the imported file. Camera details, the date and the place are kept.
- **Photo size** (Settings) sets the long side: 2K is 2560 px, 4K is 3840 px and 8K is 7680 px. Smaller photos are enlarged to it and larger ones reduced. **Auto**, the default (T40), keeps each photo at its own size: a JPEG below quality 90 and up to about 4 MP (WhatsApp sizes) is cleaned of its compression damage by re-applying its own quantisation tables on the 64 shifted 8×8 grids and averaging (no AI; `natural_photo.py`), then every JPEG gets a light sharpen; other formats are only converted. **Photo quality** (Best, Balanced, Smaller) sets the AVIF quality.
- **One photo's size** can be changed in its details (Own size / 2K / 4K / 8K; `photo_size.py`, `size_choice` on the row). **Optimize photos** (Dashboard) brings photos an older version enlarged back to their imported size (`original_width`/`original_height`), one at a time; photos with a `size_choice` are left alone. Each change writes a new AVIF, points the row at it, then deletes the old file and preview.
- **Clean first, then fix:** an automatic old-photo job waits until its photo has been through this step (`restore_queue._next_job`), so "Fix faded colours" doesn't strengthen compression blocks. A job the user asked for runs at once, and holds this step for its photo.
- **AI enlarging (T31b, T47):** a photo of at most 2048 px that grows at least 1.5x (`enhancement_service.enlarges_with_ai`) is enlarged with Real-ESRGAN (4x, then brought to the exact size), on the graphics card where the speed test found it faster, otherwise on the processor (about 17 s for a 960 x 1280 photo). Imports: only with Settings → Photos → "Enlarge small photos with AI" (off by default). One photo's 2K / 4K / 8K in its details: always; the photo waits in a queue (`size_queued` on the row, kept across restarts; one worker in `photo_size.py`, shown in Activity) and `size_ai` records that AI made it. Anything else, or any failure, uses the resize below. Vault photos always use the resize.
- **The viewer's image** (`/preview`, `/original`) is sent with `Cache-Control: no-cache` and an ETag from the file hash and the photo's turn: the browser keeps it but checks each time, and gets 304 unless the file or the turn changed (a size change writes a new file for the same address).
- **Turning a photo by hand (T58):** `photos.rotation` (0, 90, 180 or 270, clockwise) is applied on top of the file's EXIF orientation by everything that draws the picture (`photo_turn.upright`): thumbnails (`{hash}_r90.webp`), the viewer's preview (made even for a small photo once it is turned), a full-size turned copy for zooming and downloads (`…_full.jpg` next to the preview), print copies, collages, story frames, the face scan and the vault viewer (in memory). The library's file is never changed; an improved copy has the turn written into its pixels. `width`/`height` are the size as shown: code that writes them from a new file uses `photo_turn.SHOWN_SIZE_SQL`, which decides from the row's turn in the same UPDATE. A turn (`turn_service`) makes the turned thumbnail first, then in one `BEGIN IMMEDIATE` transaction stores the turn, swaps the size and turns the face and hidden-face boxes, and finally finds the faces again in the background (names stay; only when the face models are already here). The app gives a turned photo's picture addresses a mark, so no screen keeps the old picture. The app never turns a photo by itself (owner decision).
- **Cropping around faces (T59):** album and story covers, collage ideas, Dashboard tiles and grid tiles that crop a photo use its focus point from `GET /api/photos/focus` as CSS `object-position`; collages and story video frames use it as `ImageOps.fit(centering=…)` (`photo_focus.py`). The focus is the middle of the photo's faces weighted by area squared, raised by 15% of a face's height for the hair; a photo without faces leans a little to the top (50%, 40%). Vault photos are left out.
- **The resize:** everywhere AI enlarging (above) doesn't apply, a photo is resized with Lanczos and given a fine-edge sharpen, which takes seconds per photo on a CPU. The 8K print-ready copy is made on request with Real-ESRGAN (about 40 s on a CPU) for crisper edges on large prints, falling back to the resize if the model can't be used.
- **Old photos** are fixed after the clean-up above, at the scan's own size, by AI models (DDColor for colour, GFPGAN for faces, a scratch detector with LaMa for scratches). GFPGAN gives only detail: the face's tone and light come from the photo and half its fine grain is kept (T43, `face_sharpen._keep_tone_and_texture`); "Fix faded colours" boosts colour less on skin. The improved photo is saved as a copy linked to its original (`derived_from_id`); with 2K, 4K or 8K both are then brought to that size, so they compare like for like (under Auto the AVIF copy is left as it is). The grid shows one tile per pair until the user chooses; after Keep both (`both_kept` on the copy) the original and the copy are two tiles side by side, while Stories and highlights still show the pair once (`one_per_pair`).
- **Try again** (`engine/services/try_again.py`) remakes an improved copy from its original, with other settings: one ordinary job on the original that redoes every fix the copy had (colour and faded-colour fixes take "also sharpen faces" and "also repair scratches"), marked `redo_of` in its params. It is never kept automatically. "Use the new one" (`use_new`) creates the new copy with the old copy's details (`create_version(details_from=…)`) and trashes the old copy; Undo swaps them back. The original is only read, also when it is in Trash after "Replace".
- **Videos** follow Settings, Video size: as recorded, HD (old low-quality clips enlarged to 1080p), 2K or 4K, measured on the shorter side. Nothing goes above 4K.

### 3.5 Search

```mermaid
flowchart LR
    UserQuery["Search: 'electric bill'"] --> FTS["SQLite FTS5<br/>file name, folder name, caption, tags, text in the photo"]
    FTS --> Filters["Filter: all, photos, videos, documents, favourites"]
    Filters --> Results[Results]
```

Search matches words (FTS5) and applies filters. There is no search by meaning yet.

### 3.6 The vault

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant UI as App (Private Vault)
    participant API as Vault endpoints
    participant State as Session in memory (master key)
    participant Crypto as crypto_vault / vault_storage
    participant Disk as Library folder

    Note over User,Disk: 1. Unlock
    User->>UI: Master password (or the PIN after a normal lock, or the Emergency Card)
    UI->>API: POST /api/vault/unlock
    API->>Crypto: Argon2id(password, salt), then unwrap the master key (AES-256-GCM)
    API->>State: Keep the master key in memory; lock after the chosen idle time

    Note over User,Disk: 2. Move a photo into the vault
    User->>UI: Select a photo, then Move to Vault
    UI->>API: POST /api/vault/photos/lock
    API->>Crypto: Write a journal entry, then encrypt (one vault job at a time)
    Crypto->>Crypto: File key = HKDF(master key, random salt); 64 KB chunks, AES-256-GCM
    Crypto->>Disk: Write SPENC03 (temporary file, flush, replace) and check it decrypts
    Crypto->>Disk: Save the row, then delete the original; seal its text and GPS position
    API-->>UI: 200 OK

    Note over User,Disk: 3. View a vault photo or video
    User->>UI: Open a vault photo
    UI->>API: GET /api/vault/stream/{id}
    API->>Crypto: decrypt_file_chunked_stream(file.enc, master key)
    Crypto->>Disk: Read the chunks and check each tag; refuse a missing last chunk, extra data or an old format
    Crypto-->>UI: Stream the decrypted bytes (no decrypted file on disk)
```

**Adding straight to the vault.** An import with `into_vault` saves each photo as "on its way into the vault" (`is_encrypted = 2`), which no library or vault view shows and no worker touches, then encrypts it at once with the same crash-safe lock step ([vault_import.py](../engine/services/vault_import.py)). Only after that, and only if asked (Settings → Vault, on by default), is the original removed. A stop half-way is undone at the next start: the half-imported copy is removed and the original is still where it was. Every vault step re-reads the photo once it is its turn in the one-at-a-time vault queue, because the vault enhancer may have rewritten it meanwhile. Setting up a vault again is refused while one exists, since a new key would make the photos in it unreadable.

#### The vault key in memory: what is and isn't protected

- **Protected:** the app never writes the master vault key to disk, and the vault files are useless without it. While the vault is open, the key lives in one session buffer. When the vault locks fully (no PIN set, or the PIN locked out), the buffer is overwritten with zeros and dropped. With a PIN set, a normal lock keeps the key in memory so the PIN can reopen the vault until the app closes. When the app closes, the shell ends the engine process and Windows clears its memory before reusing it; on a clean engine shutdown the engine also overwrites the key itself first.
- **Not guaranteed:** Python and the cryptography library make short-lived copies of the key (one per request, plus the cipher's own). Python can't overwrite those; they stay in freed memory until it is reused. Windows may also write memory to the page file or the hibernation file.
- **So:** someone who can read the computer's memory or page file while the app runs could find the key. Lock the vault when stepping away, and use full-disk encryption (such as BitLocker) so the page file and hibernation file are encrypted too.

### 3.7 Trash

```mermaid
sequenceDiagram
    autonumber
    actor User
    participant App as Grid or viewer
    participant API as photos.py
    participant DB as SQLite
    participant Purge as Trash purge

    User->>App: Delete
    App->>API: DELETE /api/photos/{id} (or POST /batch-trash)
    API->>DB: Mark the photo, its original and any improved copies as trashed
    API-->>App: 200 OK

    Note over DB,Purge: After 30 days
    Purge->>DB: Delete the rows first
    Purge->>Purge: Then delete their files
    Purge->>Purge: Remove thumbnails and previews nothing uses any more
```

- Every library view, search, album and face group leaves out trashed photos (`trashed_at IS NULL`).
- A story keeps its list of photos, but only those still in the library are counted, shown and played (`SHOWN_SLIDE` in `engine/api/stories.py`): a photo in Trash or the vault leaves it, and comes back with Restore. A story with fewer than 2 photos left isn't listed; its cover moves to its first photo still shown. Collage ideas are made fresh each time, so they never use a deleted photo; a collage already saved is a photo of its own and stays as saved. The Stories page reloads on `photos-changed`.
- A photo and its improved copies are deleted and restored together.
- Rows are deleted before files, so a crash can leave a stray file but never a row pointing at a missing one.

### 3.8 The Dashboard

The tiles only read. Two Worth doing cards change things, each only after a question: Optimize photos (3.4) and Already imported (3.1). Besides the counts (`GET /api/system/dashboard`) and the jobs' own summaries, one call, `GET /api/system/highlights` (`engine/services/highlights.py`), gives every tile what it shows:

- **On this day:** this week (3 days either side of today) in the earlier year with the most photos, using the same photo rules as the "On this day" stories, and that story's id when it exists.
- **Just added:** photos and videos added today, since local midnight (improved copies are not imports), and how many are still being prepared. Shown as one line under the newest photos, not as a tile.
- **Brought back:** the newest old photo the app improved whose original still exists, as the "before" (the original may be in Trash for 30 days after "Keep improved"). Once no original is left, the newest improved photo comes alone (`before_id` null): Trash deleting an original clears `derived_from_id`, and the copy keeps `ai_kind`.
- **People:** the 6 people with most photos, close ones first, and how many groups of faces wait for a name.
- **Your year:** tiles per month as the Photos grid shows them, so each bar's number matches the month it opens.
- **Trash:** how many items and their size, for "Empty Trash" under Worth doing.

Vault photos are never included. Storage detail lives in Settings › Storage; the Dashboard keeps one line.

**Who stories and collages show** (T53, T54, 2026-11-29): stories (`story_photo`), the "On this day" tile and collage ideas (`collage_photo`) leave out photos where one of the main faces is someone unnamed or hidden as "Someone I won't name" (`engine/services/photo_people.py`; a main face is at least 40% of the size of the photo's biggest face). A place hidden as "Not a face" never keeps a photo out; places hidden before the choice existed count as not to be named. "Moments with {name}" uses up to 4 photos where the person is clearly in it (their face at least 7% of the photo's width, sharp, and one of the main faces), favourites first, one per day; collage ideas never use a saved collage, a later duplicate or an original next to its improved copy.

**Story videos** (T52, `engine/services/story_video_service.py`): "Download video" makes an MP4 of a story on this computer, the way the player shows it: each photo for the mood's time (3.5 to 5.5 s), a slow zoom, one-second cross-fades and the story's song, fading in and out. The zoom uses FFmpeg's `perspective` filter, which places the picture at fractions of a pixel: `zoompan` cut on whole pixels and the video shook (owner, 2026-12-06). Each photo is first laid out on a 16:9 frame with Pillow (wide photos fill it; others are shown whole over a blurred copy), then FFmpeg (libx264, 1080p, 30 fps) puts them together. It takes the heavy-work slot as user work and runs below normal priority (the encoder on half the cores). On the owner's laptop (Ryzen 7 5700U), FFmpeg takes about 28 s for a 12-photo, 55 s story, against 18 s with the old `zoompan`; laying out the frames adds a few seconds. The video is kept in `exports/stories` in the library (`stories.rendered_video_path`), named after the photos it used, the mood and the song, so it is reused until those change and is deleted with the story. `POST /api/stories/{id}/video` starts it, `GET /api/stories/{id}/video` reports progress and `GET /api/stories/{id}/video/file` downloads it.

**A story's song** (`music_service.story_track`, `stories.music_track_id`): the first time a story is opened or made into a video it takes one of its mood's songs (the person's own first, then the included ones) and keeps it, so the player and the video always have the same song. The player's song menu lists the music library's songs and `PUT /api/stories/{id}/music` keeps a new pick. A kept song that was removed from the library is replaced the same way. There is no made-up music any more: the player's Web Audio "Ambient Chords" was removed (owner, 2026-12-06).

### 3.9 Updates

```mermaid
sequenceDiagram
    autonumber
    participant CI as Release build
    participant GH as GitHub release
    participant App as SecurePhotos
    CI->>CI: tauri build signs the installer (.exe.sig) with TAURI_SIGNING_PRIVATE_KEY
    CI->>CI: scripts/ci/updater_manifest.py writes latest.json (stops if unsigned)
    CI->>GH: installer, .sig, latest.json
    App->>GH: releases/latest/download/latest.json
    App->>GH: download the installer, check its signature with the public key in tauri.conf.json
    App->>App: stop the engine, run the installer, restart
```

- The engine is stopped only after the download has been checked; if installing fails, it is started again.
- An update that can't be checked is not installed; the app says so in plain words and links to the installer.

### 3.10 Graphics card or processor

The engine ships `onnxruntime-windowsml`: the processor path plus DirectML, which runs the AI models on any DirectX 12 graphics card (NVIDIA, AMD, Intel) with nothing installed on the computer. `engine/services/ai_device.py` decides, per model and per computer, where each runs:

- Windows is asked for its **high-performance** card (DXGI), so a separate card is picked over built-in graphics. No card, a software adapter, Remote Desktop or an old driver: the processor.
- A **speed test** (`run_test`, about 30 s) times each downloaded model on the processor and on the card; the card is kept only where it is at least 1.3× faster. The result is saved with the computer (`computers.hardware`), with the card's name and driver; a new card or driver is tested again.
- When: step 2 of the new-computer question ("Getting to know this computer"), Settings' Test again, or before the first old-photo fix on a known computer (`restore_queue._run_on_best_device`). A model that wasn't on the computer at the test (downloaded later) is measured the first time it opens. The test looks for the bundled models (face finding, the 8K print) and the downloaded ones, and never downloads anything.
- **Fallbacks:** a model that can't open on the card, or a job that fails on it, goes back to the processor for that model on that computer (`mark_cpu`), and the job is done again on the processor.
- The person can turn the card off per computer (`computers.use_graphics`).

Measured on the owner's PC (Ryzen 7 5700U, built-in Radeon): faces 3.9×, the 8K print 3.7×, finding scratches 3.6× on the card; colour not faster; scratch repair (LaMa) can't run on DirectML and stays on the processor.

### 3.11 People

- **Finding faces:** YuNet finds each face and SFace turns it into a fingerprint ([face_recognition_service.py](../engine/services/face_recognition_service.py)).
- **Grouping** ([face_clustering_service.py](../engine/services/face_clustering_service.py)): the most alike faces are linked first (similarity 0.45), and two groups join only if their faces also match on average (0.35). One person can't be twice in one photo. The average rule (2026-11-29) stops a single dark or blurry face that looks a bit like two people from chaining them into one group. When the rule changes, the library is regrouped once on the next start; names never change.
- **Naming:** a "Who is this?" card shows the group's main face and up to three others, as different from each other as possible, so a group that holds two people shows it. A name reaches only the group's unnamed faces, never faces that already have a name.
- **Same person?** offers an unnamed group that looks like someone already named ([people_merge_service.py](../engine/services/people_merge_service.py)).
- **Check photos** ([person_check_service.py](../engine/services/person_check_service.py)): on a person's page, their faces that don't group with the rest are offered one batch at a time. "Not {name}" takes them off; the photos stay and wait in "Who is this?", and the answer is remembered so they are never suggested back. "Yes, {name}" is remembered so they are never asked about again. A name only changes when the owner answers.
- **Check faces** ([group_check_service.py](../engine/services/group_check_service.py)): before a "Who is this?" group is named, its faces are sorted into the faces like the card's main face and the ones that aren't, by grouping them again with a stricter rule (0.40) inside that one group only. The owner moves faces between the rows; "Take out" takes the second row out of the group and saves the split in `face_splits`. A set the engine sorted out stays on one card and every face picked by hand gets its own; each card is its own side of the split, so no regrouping joins them back or to each other. Grouping (`cluster_embeddings`) never links faces from both sides of a split, "Same person?" never offers one side to a person named from the other, and the answer follows a face when its photo is scanned again. With nobody taken out, the faces are marked as checked. A card says "May be two people" when the stricter rule finds a second set of 3 or more unchecked faces.

## 4. The database

The schema and its migrations are in [engine/database.py](../engine/database.py), the single source of truth. The main tables:

| Table | Holds |
| --- | --- |
| `photos` | Every photo, video and document: file, dates, camera, place, flags (favourite, vault, document), the after-import steps done, links between originals and improved copies, trash dates |
| `faces`, `persons` | Faces found in photos and the people they belong to |
| `person_face_rejections`, `person_face_confirmations` | The owner's answers about faces: not this person ("Not the same", "Not {name}") and yes, this person (Check photos) |
| `face_splits` | Check faces answers: per split, the faces left on the card (side 0) and the cards the faces taken out went to (sides 1, 2, ...); grouping never joins the two sides |
| `albums`, `photo_album` | Albums and their photos |
| `document_folders`, `photo_document_folder` | Document folders |
| `duplicate_groups` | Groups of exact copies and similar shots |
| `stories`, `story_items`, `story_dismissals` | Suggested and saved stories, and suggestions the user deleted |
| `restore_jobs` | Old-photo fixes waiting, running and done |
| `computers` | Every computer the drive has been plugged into, and whether it does the background work |
| `video_processing_queue` | Automatic video work |
| `vault_configs`, `vault_pending_ops` | The wrapped vault keys and the PIN check; a journal so an interrupted vault move can be finished or undone |
| `app_settings` | Settings, stored in the library so they travel with it |
| `photos_fts` | The full-text search index |

[database_schema.md](database_schema.md) describes the database settings, indexes and search in more detail.
