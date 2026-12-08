# Changelog

This file lists the changes in each version of SecurePhotos. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.0.0/), and version numbers follow [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## Unreleased

### People
- **Check faces before you name a group.** A group could reach other people through faces in between, and naming it named them all. Each "Who is this?" card now has **Check faces**: every face of the group, sorted into the faces like the card's face and the ones that aren't. Tap the × on a face to move it to the other row, then **Take out**: those faces leave the group and wait in "Who is this?" to be named. Faces the app sorted out together stay on one card; each face you pick yourself gets a card of its own. They are never grouped back in, not even after new imports. If the faces are all one person, say so and the card stops asking.
- **"May be two people"** shows on a card when part of its group looks like someone else, so you know to check it before naming.
- **Naming no longer breaks the People screen** when you look through the name list with ↑ / ↓ and then type.

### Dashboard
- **Already imported** under Worth doing: the photos and videos you imported whose files are still in their old folders, and the space they take. Remove checks that each file is still exactly as you imported it, shows what it found, and asks before doing anything. The files go to the Recycle Bin, so you can still put them back until you empty it, or you can delete them permanently instead. Only the drives connected now count, so files imported on another computer show only there.
- **Nothing is lost by accident.** A file you changed after importing it, or whose photo is in Trash or the vault, is left alone. So are files in OneDrive or other cloud folders, because removing them here would remove them from the cloud too. A memory card or USB stick has no Recycle Bin, so the question says in red that its files will be deleted permanently. When the Recycle Bin hasn't room, the app says so and asks whether to delete permanently instead, with a button to open the Recycle Bin and make room.

## [1.2.0] - 2026-12-07

### People
- **Photos of other people no longer end up under someone's name.** One blurry face that looked a little like two people joined them into one group, and naming the group gave every photo in it that name. Groups now join only when their faces really match. Your faces are regrouped once when you start this version; the names you gave stay as they are.
- **Check photos** on a person's page. When some of their photos look different from the rest, a note offers to check them, one group at a time: "Yes, {name}", "Not {name}" or Skip. Tap a face to leave it out of the answer, or tap its eye to see it in its photo. Both answers are remembered, and photos you take off wait in "Who is this?" to be named.
- **"Who is this?" shows four faces of each group,** as different from each other as possible, so you can see if a group holds more than one person before you name it.
- **Naming a group never renames photos that already have a name.**
- **"Not {name}" is remembered,** so "Same person?" doesn't offer those photos back.
- **Name suggestions** when you name a face: everyone you've named, with their face, under Family, Friends, Relatives, Colleagues and Acquaintances, A to Z within each. Type to narrow the list.
- **Hiding a group asks why.** "Someone I won't name" also keeps their photos out of stories and collages; "Not a face" is for a toy, a cushion or a picture. Groups you hid before count as people you won't name.

### Stories and collages
- **Download a story as a video with its music,** from the story player or a saved story. It is made on your computer (about half a minute for a one-minute story) and saved to your Downloads folder. Tall phone photos are shown whole, and the slow zoom glides without shaking.
- **Each story keeps its song.** The story player's music button shows the song's name, and the video has the same song. Pick another song in the player and the story keeps that one, for the player and for its next video.
- **The made-up "Ambient Chords" music is gone.** Stories play the songs that come with SecurePhotos, or your own songs from Settings, Music.
- **Deleted photos leave stories straight away,** and a photo moved to the vault never shows in a story. A story with fewer than 2 photos left is hidden until you restore them from Trash.
- **"Moments with {name}" collages show the person clearly:** up to 4 photos where their face is big and sharp, from different days, without near-copies.
- **Stories and collages leave out photos where someone you haven't named, or won't name, is one of the main people.**

### Albums
- **Adding photos to an album from this computer shows how it's going.** The window closes as soon as you choose the files. The album then shows "Adding 12 of 43", the time left and Stop, and the photos appear one by one. At the end it says what was added, which ones were already in your library, and which files couldn't be read.
- **Add photos lists your whole library,** not only the newest 500 photos, and an empty library says so instead of "every photo is already in this album".

### Photos
- **Turn a photo.** Turn a sideways photo in the viewer with the turn button or Ctrl+R (Ctrl+Shift+R turns it left; both are also in the "…" menu), or several at once from the selection bar. The turn is remembered everywhere: the grid, albums, stories, collages, downloads and the vault. The file itself isn't changed, and the photo's faces are found again so people show up in it.
- **Covers and collages keep heads in.** Album and story covers, collage ideas, collages and story videos now crop around the faces in a photo instead of its middle, so tall photos no longer lose the top of someone's head. Collage ideas also show each photo's whole tile instead of only its top.

- **The before/after line in the photo viewer follows your mouse.** Clicking near the line made it jump far to one side, and dragging it made it shake and fall behind. It now works like the one on the Dashboard.

### Your external drive
- **When the drive is unplugged, the app says so.** Before, it showed "AI Engine process exited prematurely" with a code. Now it says the drive with your photos isn't connected and asks you to plug it back in, straight into the computer rather than through a hub if you can. Once the drive is back, a Restart SecurePhotos button starts the app again. Other engine stops are explained in plain words too.

## [1.1.0] - 2026-11-29

### Clearer photos that take less space
- **Photo size Auto keeps each photo at its own size.** Before, Auto enlarged small photos to 4K and the rest to 8K: the files grew several times bigger without any real detail. Now photos keep their own size, and photos with heavy compression, like those sent over WhatsApp, are cleaned of the blur and blocks it leaves. 2K, 4K and 8K still bring every photo to that size, and Settings says what each choice does.
- **One photo's size can be changed in its details:** Own size, 2K, 4K or 8K. Reducing a photo below its own size asks first.
- **Small photos are enlarged with AI.** When you choose 2K, 4K or 8K for a small photo, like one sent over WhatsApp, it is enlarged with AI for cleaner edges. No AI can add detail the photo never had, but it looks crisper than a plain enlargement. It takes about 20 seconds a photo, so the photo waits in a queue: the app tells you it was added, Activity shows how it's going, and a message says when it is ready. Photos enlarged earlier without AI say so in their details; choose the same size again to redo them with AI.
- **"Enlarge small photos with AI" now works on any computer,** not only on those with a fast graphics card. It applies to imports at 2K, 4K or 8K, and Settings says that it makes imports slower.
- **The viewer always shows a photo's latest version** after its size changes, instead of a copy the window kept from before.
- **No more blocks when zooming in.** Photos are cleaned of compression blocks before 2K, 4K or 8K enlarges them, so the blocks aren't magnified.
- **Optimize photos** on the Dashboard: photos an earlier version enlarged go back to the size they were imported at, and the compression blocks that enlarging magnified are cleaned away. The card shows how many there are and how much space it frees; the info button explains it. Changing such a photo's size in its details cleans it the same way. While it runs, the card and Activity show how far it has got.
- **Sharper on screen.** When the viewer shows a photo bigger than its own pixels, it sharpens it lightly.
- **Smaller thumbnails,** about a third smaller, with no visible change.
- **Less browser cache on your drive:** the window's cache of photos is limited to 64 MB.

### Improvements look natural
- **Faces keep their skin tone and texture.** "Sharpen blurry faces" now adds only detail: the skin's colour and light come from the photo, and some of its natural grain stays.
- **"Fix faded colours" leaves skin tones nearly as they are,** while other colours come back.
- **Old photos are cleaned before they are fixed,** so fixing colours doesn't bring out compression blocks.
- **"Keep both" shows both photos in your library,** side by side, original first. Before, the original was hidden behind the improved photo. Deleting one of them leaves the other. Photos you kept both of earlier show both too. Stories still show each photo once.

### Collages
- **See a collage before you save it.** Collage ideas in Stories have a Preview button (or click the collage), and Create Collage has one too: the collage opens full screen exactly as it will be saved, with Save right there. Click it to see it at its real size. Nothing is added to your library until you save.
- **Collage ideas fit their cards.** The cards next to the big collage idea were stretched to its height, so their photos looked small at the top of a mostly empty card. Now the big one is exactly two rows of the small ones.

### Zoom like Windows Photos
- Zooming uses the whole viewer, not just the photo's frame. The mouse wheel and double-click zoom towards the mouse, dragging stops at the photo's edges, and the percentage is of the photo's real pixels (100% = actual size).

### Fixes
- **Updates on another computer.** When your drive is plugged into another computer and you update from inside the app, the copy on the drive is now updated. Before, the update was installed on that computer instead, and the drive kept the old version. Nothing is added to that computer.
- **Updating from 1.0.0 or earlier on another computer.** This first update still installs the old way. Update from the computer you installed SecurePhotos on, or run the new installer and choose the folder on your drive.
- **Uninstalling** forgets the folder it removed, so a later install or update isn't sent back to it.
- **Ordinary photos are no longer "fixed" as old prints.** Photos sent over WhatsApp carry no camera details, so SecurePhotos mistook them for scanned prints and brightened their colours and smoothed faces. Now only black-and-white photos and photos whose colours have really faded are fixed automatically. Fixes still waiting for such photos are cancelled.
- **Originals come back.** If "Keep original" was off, those mistaken fixes had moved the originals to Trash. They are back in your library, waiting on What to keep.
- **What to keep** has a new button: Keep originals for all.

## [1.0.0] - 2026-11-26

SecurePhotos 1.0 is ready for everyday use. It keeps your photos, videos and documents in a private library on your own drive, improves them on your own computer, and never sends them anywhere. From here on, fixes come as 1.0.x and new features as 1.x.

### What SecurePhotos does
- **Your library on your drive.** Install it on an external drive and open it on any Windows computer, with nothing to install there. You choose which computers may improve your photos.
- **Better photos.** Every photo is made sharper and saved in a lighter format. Old prints can get colour, their faded colours back, clearer faces and fewer scratches, always next to the original. Not happy with a result? Try again.
- **People, documents and stories.** Name a face once and find that person everywhere. Receipts and papers are kept apart and their words can be searched. Stories come with music.
- **Private Vault.** Sensitive photos and documents stay encrypted behind your password, with an Emergency Card if you forget it.
- **Dashboard.** This week in earlier years, an old photo brought back, the people you photograph most, your year month by month, and what is worth tidying.
- **Faster with a graphics card.** When the computer has one, SecurePhotos uses it wherever it is faster, with nothing to install.
- **Updates itself.** New versions are signed and installed from inside the app.

### Changes since 0.3.2
- New setting, off by default: **Enlarge small photos with AI**. On computers whose graphics card is fast enough, small photos such as WhatsApp pictures are enlarged with AI instead of the usual resize. Settings, under Photos & AI.
- **Privacy:** the AI runtime's usage events (sent to Microsoft through Windows' diagnostic data, never your photos) are now switched off. SECURITY.md explains what remains.
- **Fix:** messages about the graphics card now point to Settings, under Storage, where your computers are listed (they named a "Computers" section that doesn't exist).

## [0.3.2] - 2026-11-24

### Faster on computers with a graphics card
- SecurePhotos can use the computer's graphics card for its AI work: sharpening faces, 8K print copies, finding scratches and more. It works with NVIDIA, AMD and Intel graphics, with nothing to install.
- The first time a computer improves photos, SecurePhotos gets to know it in about half a minute and uses the graphics card only where it is faster. Settings, under Storage, shows what runs where, can turn the card off and can test again.
- Settings, under About, shows the real version number and the graphics card.

### Installing and updating
- The update window shows what's new as headings and lists, with the SecurePhotos logo and the new version number.

## [0.3.1] - 2026-11-24

### Stories
- Three songs now come with SecurePhotos, so every story has real music: Between the Frames, Sunday on the Veranda and Where We Once Stood. They show as Included in Settings, under Music; you can pick their mood, and your own songs are still used first.

### Dashboard
- What you added today is one line under your newest photos, with how many are still being prepared, instead of a card that repeated the same photos.
- The tiles share each row, so the Dashboard has no empty gaps.

### Installing and updating
- Removing SecurePhotos explains on its one screen what stays: your photos, videos, albums and Private Vault stay in the library folder, and vault photos open again with your vault password when SecurePhotos is installed into the same folder. The "Delete the application data" box and the second popup are gone.

## [0.3.0] - 2026-11-22

### A new Dashboard
- The Dashboard is about your library, not settings: **On this day** shows photos from this week in an earlier year and plays them as a story, **Just added** shows your last import, **Brought back** compares an old photo before and after, **People** shows the people you photograph most and the faces still waiting for a name, and **Your year** shows your photos month by month (click a month to open it). Before there is anything to show, Brought back, People and Your year say what they will show and how to start.
- **Worth doing** always shows the same four cards, Duplicates, Big videos, What to keep and Empty Trash, each with the space it frees, or "All good" when there is nothing to do.
- Storage is one line with a link to Settings, and warns when the drive is almost full. What enhancing saved is in a pill beside the title.

### Sharper, lighter photos
- New **Auto** photo size, now the default: full-size photos from your phone or camera are kept at 8K, smaller ones like WhatsApp photos at 4K, so they stay light. Videos get **Auto** too: they stay as recorded, and old, small clips are brought up to HD.
- The Dashboard shows what enhancing did: the space saved (when there is a saving), and how many photos were kept at 8K or enlarged to 4K (press the pill beside the title).
- What to keep, Duplicates and Big videos say how much space they free, in a pill beside the title; What to keep also shows each pair's sizes.
- The print-ready copy is made at 8K with an AI model for crisp edges on large prints, about a minute per photo.

### Photos, videos and people
- **Try again** on an improved old photo: make it again from the original with other settings, such as the other colour style, and compare it with the one you have. Use the new one, or keep the current one; Undo is there if you change your mind. The earlier one waits in Trash for 30 days.
- Faces are found in videos on several moments through each video, not only on its first picture; each person is kept once.
- Make a video Full HD, 2K or 4K from the viewer's menu, even after it was processed.
- When adding colour, switching between Natural and Vivid shows the earlier result straight away instead of colouring again.
- Collages use every cell: two photos make two, five make a row of two and a row of three.
- The Collages album is always there, next to Favourites and Saved stories.
- A video's quality tag (SD, HD, 2K, 4K) is the same on its tile and in the viewer.

### Installing and updating
- **Coming from 0.2.0? Run this installer once.** From this version on, SecurePhotos updates itself: it finds a new version on its own, or from Settings, under About.
- If an update can't be installed, SecurePhotos says why in plain words, with a link to download the installer, and keeps working.
- The installer shows the progress of the old-photo model download, and their results in its own window.
- Choosing to install on the computer itself asks only once.

## [0.2.0] - 2026-11-21

### Your library on an external drive
- Install SecurePhotos on your external drive: the installer suggests a folder on it, and asks before installing on the computer itself.
- On any other Windows computer, open SecurePhotos from the drive. Nothing needs installing first, and SecurePhotos keeps nothing about your photos on that computer.
- The first time a computer is used, choose whether it improves your photos there too, just this time, or only lets you view them. Settings, under Storage, lists every computer your drive has been plugged into, and you can change each one.
- Settings, under Storage, shows your drive (SecurePhotos, other files and free space) next to what SecurePhotos keeps.

### Private Vault
- Add photos straight to the vault with **Add photos**. Each one is locked as it is copied, and by default the original is removed once its locked copy has been checked. You can change that in Settings, and for each import.
- Select photos in the vault to move them back to your library or to Trash.

### A new look
- The whole app has been redesigned: a slim side bar, a cleaner photo grid with a year and month bar, and a dark photo viewer with details when you want them.
- New Dashboard: your library in one sentence, how your space is used, and the jobs worth doing, with the space each one frees.
- New Stories page, with the newest story playing at the top.
- Albums made for you (Favourites, Saved stories, Collages) have their own covers.
- A welcome screen when your library is empty, and clearer messages wherever a page has nothing to show yet.

### Old photos
- Add colour to black-and-white prints, bring back faded colours, sharpen blurry faces and remove scratches and spots.
- The original is always kept next to the improved copy. A new "What to keep" page lets you choose between them, one pair at a time or all at once.
- Choose in Settings whether each improvement happens only when you ask or automatically.

### After an import
- Every new photo is now prepared in a set order: its text is read, faces are found, old prints are checked, duplicates are looked for, and then it is enhanced. Photos needing the least work are finished first, and videos come after the photos.
- Heavy work runs one job at a time, so the app stays smooth.
- A small ring on each photo shows how far it has got, and the steps it goes through are shown as icons.
- Stories are suggested after imports and over time, and a story you delete is not suggested again.

### Settings
- Photo quality is now three plain choices: Best, Balanced and Smaller.
- New Photo size (2K, 4K or 8K) and Video size (as recorded, HD, 2K or 4K) settings.
- Pause background work when the battery is low.
- Music for stories has its own page.

### People and faces
- Faces are found straight after an import, on the photo turned the right way up.
- "Same person?" shows several large faces side by side.
- Choose a relationship when you name someone new.
- Remove anything wrongly taken for a face, and it won't be found again.

### Fixes
- Deleting an improved photo now deletes its original too, and restoring from Trash brings both back.
- The vault no longer locks again a moment after you unlock it.
- Thumbnails and previews nobody uses any more are cleaned up.
- Pictures come back by themselves if the photo engine restarts.
- Videos are enlarged by their shorter side, so a portrait video made 4K really is 4K.
- If the app stops unexpectedly, its photo engine now stops too, so Windows lets you eject the drive.
- Setting up the vault a second time could replace its key and make the photos in it unreadable. It is now refused.
- Closed "Who is this?" cards no longer come back.
- The Dashboard counts a photo and its improved copies once, as Photos shows them.
- A pale, foggy colour photo is no longer taken for a black-and-white print.
- A video you enhance or make smaller yourself now waits its turn instead of slowing everything else down.
- Moving photos out of the vault no longer skips a photo that was just enhanced.

### Licence
- SecurePhotos is free software under the MIT License. The installer shows a short page in plain words instead of a licence agreement.

## [0.1.0] - 2026-09-06

The first public release.

### Privacy and the vault
- Runs entirely on your own computer, with no tracking.
- A Private Vault that encrypts photos and documents (AES-256-GCM, with the key made from your password using Argon2id).
- Vault photos are decrypted in memory while you view them; no unencrypted copy is written to disk.
- The app and its photo engine talk only on your own computer, protected by a random access token.

### Browsing
- A fast photo grid for very large libraries.
- A full-screen viewer with photo details and keyboard shortcuts.
- Dark and light themes.

### People
- Face recognition on your computer.
- Name a person once and they are found across your library.
- Close ones are kept at the top.

### Search and organising
- Search by words, file names, camera details and the text printed on documents and receipts.
- Albums, and filters by year, month and type.
- A duplicate finder for exact copies and bursts.
- Deleted items stay in Trash for 30 days.

### Stories and collages
- Slideshow stories with gentle pan and zoom, and music.
- High-resolution collages.

### External drives
- Keep your library on an external drive, and use it even when Windows gives the drive a different letter.
