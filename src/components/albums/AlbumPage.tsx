/**
 * One album, opened from Albums (redesign R7d, approved board). The photos use the Photos grid;
 * rare actions (rename, cover, Vault, delete) live behind one "…" menu. The same page shows
 * Favourites, the automatic Collages album and Saved stories.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, Download, FolderPlus, Heart, Images, LayoutGrid, Loader2, MoreHorizontal, Play, RotateCcw, RotateCw, Trash2, X } from "lucide-react";
import type { AlbumItem, ImportProgressState, PhotoItem, StoryModel } from "../../types";
import { useAppStore } from "../../store/useAppStore";
import { apiFetch, getApiUrl, getThumbnailUrl } from "../../services/api";
import { fromPhotoItem, sortNewestFirst } from "../../utils/photoTimeline";
import { PhotoTimeline } from "../photos/PhotoTimeline";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { turnMessage, turnPhotos, type TurnDirection } from "../photos/turnPhotos";
import { AlbumSlideshowModal } from "../AlbumSlideshowModal";
import { AddToAlbumModal } from "../AddToAlbumModal";
import { CollageModal } from "../CollageModal";
import type { ImportResult } from "../import/importFormat";
import { AddPhotosDialog } from "./AddPhotosDialog";
import { AlbumImportStrip, type AlbumImportRunning } from "./AlbumImportStrip";
import { albumImportSummary, albumPageMeta, isCollagesAlbum, plural } from "./albumsFormat";
import { usePhotoFocus } from "../../hooks/usePhotoFocus";
import { focusStyle } from "../../utils/photoFocus";

export type AlbumPageTarget = { kind: "album"; album: AlbumItem } | { kind: "favourites" } | { kind: "stories" };

interface AlbumPageProps {
  target: AlbumPageTarget;
  savedStories: StoryModel[];
  refreshKey?: number;
  onBack: () => void;
  /** Something changed that the Albums overview shows (counts, covers, names). */
  onChanged: () => void;
  onPhotoClick?: (index: number, photos: PhotoItem[]) => void;
  onToggleFavorite?: (photoId: number) => void;
  onPlayStory?: (storyId: number) => void;
  onLockAlbumToVault?: (albumId: number, isVault?: boolean) => void | Promise<void>;
  /** The app's import progress (polled once a second), to follow an import into this album (T56). */
  importProgress?: ImportProgressState | null;
}

/** How often the album's photos are fetched again while files come into it (T56). */
const LIVE_REFRESH_MS = 2500;

export const AlbumPage: React.FC<AlbumPageProps> = ({
  target,
  savedStories,
  refreshKey = 0,
  onBack,
  onChanged,
  onPhotoClick,
  onToggleFavorite,
  onPlayStory,
  onLockAlbumToVault,
  importProgress = null,
}) => {
  const showToast = useAppStore((s) => s.showToast);
  const setActiveTab = useAppStore((s) => s.setActiveTab);
  const selectedPhotoIds = useAppStore((s) => s.selectedPhotoIds);
  const clearSelection = useAppStore((s) => s.clearSelection);

  const album = target.kind === "album" ? target.album : null;
  const isCollages = album ? isCollagesAlbum(album) : false;
  const isUserAlbum = !!album && !isCollages;
  const [name, setName] = useState(album?.name ?? (target.kind === "favourites" ? "Favourites" : "Saved stories"));
  const [photos, setPhotos] = useState<PhotoItem[]>([]);
  const [loading, setLoading] = useState(target.kind !== "stories");
  const [menuOpen, setMenuOpen] = useState(false);
  const [renaming, setRenaming] = useState(false);
  const [renameValue, setRenameValue] = useState("");
  const [choosingCover, setChoosingCover] = useState(false);
  const [confirm, setConfirm] = useState<"delete" | "vault" | null>(null);
  const [busy, setBusy] = useState(false);
  const [adding, setAdding] = useState(false);
  const [slideshow, setSlideshow] = useState(false);
  const [addToAlbum, setAddToAlbum] = useState(false);
  const [collage, setCollage] = useState(false);
  // T56: files chosen on this computer coming into this album. `result` is set once they are in.
  const [importRun, setImportRun] = useState<{ total: number; result: ImportResult | null } | null>(null);
  const [stopRequested, setStopRequested] = useState(false);
  const menuRef = useRef<HTMLDivElement>(null);
  const mounted = useRef(false);
  const focusPoints = usePhotoFocus(); // T59: saved stories' covers crop around faces.

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  const load = useCallback(async () => {
    if (target.kind === "stories") return;
    try {
      const res = await apiFetch(target.kind === "favourites" ? "/api/photos?favorite_only=true" : `/api/albums/${target.album.id}`);
      if (res.ok) {
        const data = await res.json();
        const list = target.kind === "favourites" ? data : data?.photos;
        setPhotos(Array.isArray(list) ? list : []);
        if (target.kind === "album" && data?.name) setName(data.name);
      }
    } catch (err) {
      console.error("Failed to load album:", err);
    } finally {
      setLoading(false);
    }
  }, [target]);

  useEffect(() => {
    load();
  }, [load, refreshKey]);

  // T56: an import into this album (also one started before this page was opened).
  const importingHere = !!album && !!importProgress?.is_active && importProgress.album_id === album.id;
  const ourImportPending = !!importRun && !importRun.result;
  const importRunning: AlbumImportRunning | null = importRun?.result
    ? null
    : importingHere && importProgress
    ? {
        completed: importProgress.completed_count,
        total: importProgress.total_count,
        startedAt: importProgress.started_at ?? null,
        stopping: stopRequested || !!importProgress.cancel_requested,
        waiting: false,
      }
    : ourImportPending
    ? { completed: 0, total: importRun.total, startedAt: null, stopping: stopRequested, waiting: !!importProgress?.is_active }
    : null;

  // The photos appear while they come in: fetch the album again when more have gone into it.
  const linkedSoFar = importingHere ? importProgress?.album_linked ?? 0 : 0;
  const linkedRef = useRef(linkedSoFar);
  linkedRef.current = linkedSoFar;
  useEffect(() => {
    if (!importingHere) return;
    let shown = 0;
    const timer = setInterval(() => {
      if (linkedRef.current > shown) {
        shown = linkedRef.current;
        load();
      }
    }, LIVE_REFRESH_MS);
    return () => clearInterval(timer);
  }, [importingHere, load]);

  useEffect(() => {
    if (!importingHere && !ourImportPending) setStopRequested(false);
  }, [importingHere, ourImportPending]);

  // T58: a photo turned here or in the viewer has a new size: lay the album out again.
  useEffect(() => {
    const onPhotosChanged = (e: Event) => {
      if ((e as CustomEvent<{ action?: string }>).detail?.action === "turned") load();
    };
    window.addEventListener("photos-changed", onPhotosChanged);
    return () => window.removeEventListener("photos-changed", onPhotosChanged);
  }, [load]);

  // Selection belongs to this page: start empty and leave nothing selected behind.
  useEffect(() => {
    clearSelection();
    return () => clearSelection();
  }, [clearSelection]);

  useEffect(() => {
    if (!menuOpen) return;
    const onDown = (e: MouseEvent) => {
      if (menuRef.current && !menuRef.current.contains(e.target as Node)) setMenuOpen(false);
    };
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setMenuOpen(false);
    window.addEventListener("mousedown", onDown);
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("mousedown", onDown);
      window.removeEventListener("keydown", onKey);
    };
  }, [menuOpen]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || menuOpen || confirm || adding || slideshow || addToAlbum || collage) return;
      if (choosingCover) setChoosingCover(false);
      else if (useAppStore.getState().selectedPhotoIds.size) clearSelection();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [menuOpen, confirm, adding, slideshow, addToAlbum, collage, choosingCover, clearSelection]);

  const sorted = useMemo(() => sortNewestFirst(photos), [photos]);
  const timeline = useMemo(() => sorted.map(fromPhotoItem), [sorted]);
  const existingIds = useMemo(() => new Set(photos.map((p) => p.id)), [photos]);
  const selected = useMemo(() => sorted.filter((p) => selectedPhotoIds.has(p.id)), [sorted, selectedPhotoIds]);
  const canCollage = selected.length >= 2 && selected.length <= 9 && !selected.some((p) => p.mime_type?.startsWith("video/"));

  const dropFromView = (ids: number[]) => {
    const gone = new Set(ids);
    setPhotos((prev) => prev.filter((p) => !gone.has(p.id)));
    clearSelection();
    onChanged();
  };

  const openPhoto = (index: number) => {
    const photo = sorted[index];
    if (choosingCover && album && photo) {
      setCover(photo.id);
      return;
    }
    onPhotoClick?.(index, sorted);
  };

  const setCover = async (photoId: number) => {
    if (!album) return;
    try {
      const res = await apiFetch(`/api/albums/${album.id}/cover`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_id: photoId }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setChoosingCover(false);
      showToast("Cover photo changed.", "success");
      onChanged();
    } catch {
      showToast("The cover couldn't be changed. Try again.", "warning");
    }
  };

  const toggleFavorite = (photoId: number) => {
    onToggleFavorite?.(photoId);
    if (target.kind === "favourites") {
      setPhotos((prev) => prev.filter((p) => p.id !== photoId));
      onChanged();
    } else {
      setPhotos((prev) => prev.map((p) => (p.id === photoId ? { ...p, is_favorite: !p.is_favorite } : p)));
    }
  };

  const saveRename = async () => {
    if (!album) return;
    const next = renameValue.trim();
    if (!next) {
      showToast("An album needs a name.", "warning");
      return;
    }
    if (next === name) {
      setRenaming(false);
      return;
    }
    try {
      const res = await apiFetch(`/api/albums/${album.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name: next }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "rename failed");
      setName(data.name ?? next);
      setRenaming(false);
      onChanged();
    } catch (err) {
      showToast(err instanceof Error && err.message !== "rename failed" ? err.message : "The album couldn't be renamed. Try again.", "warning");
    }
  };

  const deleteAlbum = async () => {
    if (!album) return;
    setBusy(true);
    try {
      const res = await apiFetch(`/api/albums/${album.id}`, { method: "DELETE" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      showToast(`Deleted the album ${name}. Its photos are still in your library.`, "success");
      onChanged();
      onBack();
    } catch {
      showToast("The album couldn't be deleted. Try again.", "warning");
      setBusy(false);
      setConfirm(null);
    }
  };

  const moveToVault = async () => {
    if (!album) return;
    setConfirm(null);
    await onLockAlbumToVault?.(album.id, false);
    onChanged();
    onBack();
  };

  const removeFromAlbum = async () => {
    const ids = selected.map((p) => p.id);
    if (!album || !ids.length) return;
    try {
      const res = await apiFetch(`/api/albums/${album.id}/photos/batch-remove`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_ids: ids }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      dropFromView(ids);
      showToast(`Removed ${plural(ids.length, "photo")} from ${name}. They're still in your library.`, "success");
    } catch {
      showToast("Those photos couldn't be removed from the album. Try again.", "warning");
    }
  };

  const removeFromFavourites = async () => {
    const ids = selected.map((p) => p.id);
    const results = await Promise.all(
      ids.map((id) => apiFetch(`/api/photos/${id}/toggle-favorite`, { method: "POST" }).then((r) => r.ok).catch(() => false)),
    );
    const done = ids.filter((_, i) => results[i]);
    if (done.length) {
      dropFromView(done);
      showToast(`Removed ${plural(done.length, "photo")} from Favourites.`, "success");
    }
    if (done.length < ids.length) showToast("Some photos couldn't be removed from Favourites. Try again.", "warning");
  };

  const moveToTrash = async () => {
    const ids = selected.map((p) => p.id);
    if (!ids.length) return;
    try {
      const res = await apiFetch("/api/photos/batch-trash", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_ids: ids }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      dropFromView(ids);
      window.dispatchEvent(new CustomEvent("photos-changed", { detail: { action: "trashed", photoIds: ids } }));
      showToast(`Moved ${plural(ids.length, "photo")} to Trash. You can restore them for 30 days.`, "success");
    } catch {
      showToast("Those photos couldn't be moved to Trash. Try again.", "warning");
    }
  };

  // T58: turn the selected photos; the selection stays, so they can be turned again.
  const [turning, setTurning] = useState(false);
  const turnSelected = async (direction: TurnDirection) => {
    const ids = selected.map((p) => p.id);
    if (!ids.length || turning) return;
    setTurning(true);
    try {
      const outcome = await turnPhotos(ids, direction);
      const message = turnMessage(outcome, direction);
      showToast(message.text, message.tone);
      if (outcome.turned) onChanged(); // the album reloads on the "turned" event
    } catch {
      showToast("Those photos couldn't be turned. Please try again.", "warning");
    } finally {
      setTurning(false);
    }
  };

  const download = () => {
    selected.forEach((p, i) => {
      setTimeout(() => {
        const link = document.createElement("a");
        link.href = getApiUrl(`/api/photos/${p.id}/download`);
        link.setAttribute("download", p.filename || `photo_${p.id}.jpg`);
        document.body.appendChild(link);
        link.click();
        document.body.removeChild(link);
      }, i * 150);
    });
    showToast(`Downloading ${plural(selected.length, "photo")} to your Downloads folder.`, "info");
  };

  /** Brings files from this computer straight into this album (T56); the dialog is already closed. */
  const importFiles = async (paths: string[]) => {
    if (!album) return;
    const albumId = album.id;
    const albumName = name;
    setAdding(false);
    setStopRequested(false);
    setImportRun({ total: paths.length, result: null });
    try {
      const res = await apiFetch("/api/photos/import", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ file_paths: paths, album_id: albumId, mode: "managed" }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "");
      window.dispatchEvent(new CustomEvent("photos-changed", { detail: { action: "imported", albumId } }));
      if (mounted.current) {
        setImportRun({ total: paths.length, result: data as ImportResult });
        load();
        onChanged();
      } else {
        // The page was left meanwhile: say what happened in a message instead.
        const summary = albumImportSummary(data as ImportResult, albumName);
        showToast(`${[summary.headline, ...summary.details].join(". ")}.`, summary.tone);
      }
    } catch (err) {
      if (mounted.current) setImportRun(null);
      showToast(err instanceof Error && err.message ? err.message : `Those files couldn't be added to ${albumName}. Try again.`, "warning");
    }
  };

  const stopImport = async () => {
    setStopRequested(true);
    try {
      const res = await apiFetch("/api/photos/import/cancel", { method: "POST" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
    } catch {
      setStopRequested(false);
      showToast("The import couldn't be stopped. Try again.", "warning");
    }
  };

  const importSummary = importRun?.result ? albumImportSummary(importRun.result, name) : null;

  const subtitle =
    target.kind === "stories"
      ? plural(savedStories.length, "story", "stories")
      : loading
      ? ""
      : albumPageMeta(photos);

  return (
    <div className="alb-page">
      <div>
        <button type="button" className="dash-back" onClick={onBack}>
          <ArrowLeft size={15} /> Albums
        </button>
      </div>

      <div className="dash-header alb-header">
        {renaming ? (
          <form
            className="alb-rename"
            onSubmit={(e) => {
              e.preventDefault();
              saveRename();
            }}
          >
            <input
              aria-label="Album name"
              value={renameValue}
              autoFocus
              maxLength={120}
              onChange={(e) => setRenameValue(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Escape") {
                  e.stopPropagation();
                  setRenaming(false);
                }
              }}
            />
            <button type="submit" className="dash-btn dash-btn-primary dash-btn-small">
              Save
            </button>
            <button type="button" className="dash-btn dash-btn-small" onClick={() => setRenaming(false)}>
              Cancel
            </button>
          </form>
        ) : (
          <h1 className="dash-title">{name}</h1>
        )}
        <span className="dash-subtitle">{subtitle}</span>
        <div style={{ flex: 1 }} />
        {target.kind !== "stories" && photos.length > 0 && (
          <button type="button" className="dash-btn" onClick={() => setSlideshow(true)}>
            <Play size={13} fill="currentColor" /> Slideshow
          </button>
        )}
        {isUserAlbum && (
          <button type="button" className="dash-btn dash-btn-primary" onClick={() => setAdding(true)}>
            + Add photos
          </button>
        )}
        {album && (
          <div className="alb-menu-wrap" ref={menuRef}>
            <button
              type="button"
              className="dash-icon-btn"
              aria-label="More"
              aria-haspopup="menu"
              aria-expanded={menuOpen}
              onClick={() => setMenuOpen((v) => !v)}
            >
              <MoreHorizontal size={16} />
            </button>
            {menuOpen && (
              <div className="alb-menu" role="menu">
                {isUserAlbum && (
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setRenameValue(name);
                      setRenaming(true);
                    }}
                  >
                    Rename
                  </button>
                )}
                <button
                  type="button"
                  role="menuitem"
                  disabled={photos.length === 0}
                  onClick={() => {
                    setMenuOpen(false);
                    clearSelection();
                    setChoosingCover(true);
                  }}
                >
                  Choose cover photo
                </button>
                {isUserAlbum && onLockAlbumToVault && (
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setMenuOpen(false);
                      setConfirm("vault");
                    }}
                  >
                    Move album to Vault
                  </button>
                )}
                {isUserAlbum && (
                  <>
                    <div className="alb-menu-divider" />
                    <button
                      type="button"
                      role="menuitem"
                      className="is-danger"
                      onClick={() => {
                        setMenuOpen(false);
                        setConfirm("delete");
                      }}
                    >
                      Delete album (photos stay)
                    </button>
                  </>
                )}
              </div>
            )}
          </div>
        )}
      </div>

      {choosingCover && (
        <div className="dash-note dash-note-row" role="status">
          <span>Click the photo you want as the cover.</span>
          <button type="button" className="dash-btn dash-btn-small" onClick={() => setChoosingCover(false)}>
            Cancel
          </button>
        </div>
      )}

      {(importRunning || importSummary) && (
        <AlbumImportStrip
          running={importRunning}
          summary={importSummary}
          failedNames={importRun?.result?.failed_names}
          nowSec={Date.now() / 1000}
          onStop={stopImport}
          onDismiss={() => setImportRun(null)}
        />
      )}

      {target.kind === "stories" ? (
        savedStories.length === 0 ? (
          <div className="dash-empty">
            <Play aria-hidden="true" />
            <h2>No saved stories yet</h2>
            <p>Save a story you like from Stories and it will stay here.</p>
            <button type="button" className="dash-btn" onClick={() => setActiveTab("stories")}>
              Go to Stories
            </button>
          </div>
        ) : (
          <div className="alb-stories">
            {savedStories.map((story) => (
              <button key={story.id} type="button" className="alb-story" onClick={() => onPlayStory?.(story.id)}>
                <span className="alb-story-cover">
                  {story.cover_photo_id ? <img src={getThumbnailUrl(story.cover_photo_id)} alt="" loading="lazy" draggable={false} style={focusStyle(focusPoints, story.cover_photo_id)} /> : null}
                  <span className="alb-story-play" aria-hidden="true">
                    <Play size={14} fill="currentColor" />
                  </span>
                </span>
                <span className="alb-cover-name">{story.title}</span>
                {story.slides_count ? <span className="dash-muted">{plural(story.slides_count, "photo")}</span> : null}
              </button>
            ))}
          </div>
        )
      ) : loading ? (
        <div className="dash-empty">
          <Loader2 size={22} className="spin" />
        </div>
      ) : (
        <div className="alb-grid">
          <PhotoTimeline
            photos={timeline}
            onOpen={openPhoto}
            onToggleFavorite={toggleFavorite}
            minScrubberSections={4}
            empty={
              <div className="dash-empty">
                {importRunning ? (
                  <>
                    <Loader2 size={22} className="spin" />
                    <h2>Bringing your photos in</h2>
                    <p>They show up here as they come in. You can keep using the app.</p>
                  </>
                ) : target.kind === "favourites" ? (
                  <>
                    <Heart aria-hidden="true" />
                    <h2>No favourites yet</h2>
                    <p>Tap the heart on a photo you love, in Photos or while viewing it, and it will be kept here.</p>
                    <button type="button" className="dash-btn dash-btn-primary" onClick={() => setActiveTab("photos")}>
                      Go to Photos
                    </button>
                  </>
                ) : (
                  <>
                    <Images aria-hidden="true" />
                    <h2>This album is empty</h2>
                    <p>{isUserAlbum ? "Add photos from your library or from this computer." : "Collages you save will show up here."}</p>
                    {isUserAlbum && (
                      <button type="button" className="dash-btn dash-btn-primary" onClick={() => setAdding(true)}>
                        + Add photos
                      </button>
                    )}
                  </>
                )}
              </div>
            }
          />
        </div>
      )}

      {selected.length > 0 && (
        <div className="alb-selbar" role="toolbar" aria-label="Selected photos">
          <span className="alb-selbar-count">{selected.length} selected</span>
          <button
            type="button"
            className="alb-selbar-btn"
            onClick={() =>
              selected.length === sorted.length ? clearSelection() : useAppStore.setState({ selectedPhotoIds: new Set(sorted.map((p) => p.id)) })
            }
          >
            {selected.length === sorted.length ? "Select none" : "Select all"}
          </button>
          <span className="alb-selbar-divider" />
          {album && !isCollages && (
            <button type="button" className="alb-selbar-btn" onClick={removeFromAlbum}>
              <X size={14} /> Remove from album
            </button>
          )}
          {target.kind === "favourites" && (
            <button type="button" className="alb-selbar-btn" onClick={removeFromFavourites}>
              <X size={14} /> Remove from Favourites
            </button>
          )}
          <button type="button" className="alb-selbar-btn" onClick={() => setAddToAlbum(true)}>
            <FolderPlus size={14} /> Add to album
          </button>
          {canCollage && (
            <button type="button" className="alb-selbar-btn" onClick={() => setCollage(true)}>
              <LayoutGrid size={14} /> Make collage
            </button>
          )}
          <button type="button" className="alb-selbar-btn" onClick={download}>
            <Download size={14} /> Download
          </button>
          <button type="button" className="alb-selbar-btn" aria-label="Turn left" title="Turn left" disabled={turning} onClick={() => void turnSelected("left")}>
            <RotateCcw size={14} />
          </button>
          <button type="button" className="alb-selbar-btn" aria-label="Turn right" title="Turn right" disabled={turning} onClick={() => void turnSelected("right")}>
            <RotateCw size={14} />
          </button>
          <button type="button" className="alb-selbar-btn" onClick={moveToTrash}>
            <Trash2 size={14} /> Move to Trash
          </button>
          <button type="button" className="alb-selbar-btn alb-selbar-close" aria-label="Clear selection" onClick={clearSelection}>
            <X size={14} />
          </button>
        </div>
      )}

      {confirm === "delete" && (
        <ConfirmDialog
          title={`Delete the album ${name}?`}
          message="Only the album goes. Its photos stay in your library."
          confirmLabel="Delete album"
          busy={busy}
          onConfirm={deleteAlbum}
          onCancel={() => setConfirm(null)}
        />
      )}
      {confirm === "vault" && (
        <ConfirmDialog
          title={`Move ${name} to the Private Vault?`}
          message={`Its ${plural(photos.length, "photo")} will be encrypted and shown only in the Private Vault, not in Photos or Albums.`}
          confirmLabel="Move to Vault"
          onConfirm={moveToVault}
          onCancel={() => setConfirm(null)}
        />
      )}

      {adding && album && (
        <AddPhotosDialog
          albumId={album.id}
          albumName={name}
          existingIds={existingIds}
          onClose={() => setAdding(false)}
          onAdded={() => {
            setAdding(false);
            load();
            onChanged();
          }}
          onImportFiles={importFiles}
        />
      )}
      <AlbumSlideshowModal isOpen={slideshow} albumName={name} photos={sorted} onClose={() => setSlideshow(false)} />
      <AddToAlbumModal
        isOpen={addToAlbum}
        selectedPhotoIds={selected.map((p) => p.id)}
        onClose={() => setAddToAlbum(false)}
        onSuccess={(albumName) => {
          setAddToAlbum(false);
          clearSelection();
          showToast(`Added to ${albumName}.`, "success");
          onChanged();
        }}
      />
      <CollageModal
        isOpen={collage}
        selectedPhotoIds={selected.map((p) => p.id)}
        onClose={() => setCollage(false)}
        onSuccess={() => {
          // The dialog shows its own "Saved" state; keep it open like the Photos tab does.
          clearSelection();
          onChanged();
        }}
      />
    </div>
  );
};
