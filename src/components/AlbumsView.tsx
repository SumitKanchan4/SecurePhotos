/**
 * Albums (redesign R7d, approved board). Favourites, Saved stories and the automatic Collages
 * album sit on top as albums made for you; your own albums follow as big covers. Opening one
 * shows the album page (photos in the Photos grid, rare actions behind one menu).
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { FolderPlus, Heart, Images, LayoutGrid, Play } from "lucide-react";
import type { AlbumItem, ImportProgressState, PhotoItem, StoryModel } from "../types";
import { useAppStore } from "../store/useAppStore";
import { apiFetch, getThumbnailUrl } from "../services/api";
import { AlbumPage, type AlbumPageTarget } from "./albums/AlbumPage";
import { InlineSearch } from "./ui/InlineSearch";
import { albumMeta, filterAlbums, isCollagesAlbum, plural } from "./albums/albumsFormat";
import { usePhotoFocus } from "../hooks/usePhotoFocus";
import { focusStyle } from "../utils/photoFocus";

interface AlbumsViewProps {
  onLockAlbumToVault?: (albumId: number, isVault?: boolean) => void | Promise<void>;
  onPhotoClick?: (idx: number, albumPhotos: PhotoItem[]) => void;
  onToggleFavorite?: (photoId: number) => void;
  onPlayStory?: (storyId: number) => void;
  importProgress?: ImportProgressState | null;
}

/**
 * Fixed, designed cover for an album made for you (owner feedback, round 1 #17): always the same
 * picture, so Favourites, Saved stories and Collages are recognisable at a glance and never
 * look empty or change with their contents. Pure CSS art; the lime badge names it.
 */
type MadeKind = "favourites" | "stories" | "collages";
const SystemCover: React.FC<{ kind: MadeKind; icon: React.ReactNode; badge: string }> = ({ kind, icon, badge }) => (
  <span className={`alb-made-cover is-art is-${kind}`}>
    <span className="alb-art" aria-hidden="true">
      {kind === "favourites" && (
        <>
          <Heart className="alb-art-heart is-big" fill="currentColor" strokeWidth={0} />
          <Heart className="alb-art-heart is-mid" fill="currentColor" strokeWidth={0} />
          <Heart className="alb-art-heart is-small" fill="currentColor" strokeWidth={0} />
        </>
      )}
      {kind === "stories" && (
        <>
          <span className="alb-art-frame is-back" />
          <span className="alb-art-frame is-mid" />
          <span className="alb-art-frame is-front">
            <Play fill="currentColor" strokeWidth={0} />
          </span>
        </>
      )}
      {kind === "collages" && (
        <span className="alb-art-mosaic">
          {Array.from({ length: 6 }, (_, i) => (
            <span key={i} />
          ))}
        </span>
      )}
    </span>
    <span className="alb-made-badge" aria-hidden="true">
      {icon}
      {badge}
    </span>
  </span>
);

const Cover: React.FC<{ photoId?: number | null; className: string; icon?: React.ReactNode }> = ({ photoId, className, icon }) => {
  const [failed, setFailed] = useState(false);
  const focus = usePhotoFocus(); // T59: the crop aims at the faces.
  return (
    <span className={className}>
      {photoId && !failed ? (
        <img src={getThumbnailUrl(photoId)} alt="" loading="lazy" draggable={false} style={focusStyle(focus, photoId)} onError={() => setFailed(true)} />
      ) : (
        <span className="alb-cover-empty" aria-hidden="true">
          {icon ?? <Images size={22} />}
        </span>
      )}
    </span>
  );
};

export const AlbumsView: React.FC<AlbumsViewProps> = ({ onLockAlbumToVault, onPhotoClick, onToggleFavorite, onPlayStory, importProgress }) => {
  const showToast = useAppStore((s) => s.showToast);
  const [albums, setAlbums] = useState<AlbumItem[] | null>(null);
  const [favourites, setFavourites] = useState<{ count: number }>({ count: 0 });
  const [stories, setStories] = useState<StoryModel[]>([]);
  const [page, setPage] = useState<AlbumPageTarget | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const [query, setQuery] = useState("");
  const [creating, setCreating] = useState(false);
  const [newName, setNewName] = useState("");

  const load = useCallback(async () => {
    const json = async <T,>(path: string): Promise<T | null> => {
      try {
        const res = await apiFetch(path);
        return res.ok ? ((await res.json()) as T) : null;
      } catch {
        return null;
      }
    };
    const [a, f, s] = await Promise.all([
      json<AlbumItem[]>("/api/albums"),
      json<PhotoItem[]>("/api/photos?favorite_only=true"),
      json<StoryModel[]>("/api/stories?saved_only=true"),
    ]);
    setAlbums(Array.isArray(a) ? a : []);
    if (Array.isArray(f)) setFavourites({ count: f.length });
    if (Array.isArray(s)) setStories(s);
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  useEffect(() => {
    const onStories = () => {
      apiFetch("/api/stories?saved_only=true")
        .then((res) => (res.ok ? res.json() : null))
        .then((data) => Array.isArray(data) && setStories(data))
        .catch(() => {});
    };
    window.addEventListener("stories-changed", onStories);
    return () => window.removeEventListener("stories-changed", onStories);
  }, []);

  // When an import into the library finishes, counts and the open album may have changed.
  const wasImporting = useRef(false);
  useEffect(() => {
    if (wasImporting.current && !importProgress?.is_active) {
      load();
      setRefreshKey((k) => k + 1);
    }
    wasImporting.current = !!importProgress?.is_active;
  }, [importProgress?.is_active, load]);

  // An album opened from Search or the viewer (R9c): show it once the albums have loaded.
  const pendingOpen = useAppStore((st) => st.pendingOpen);
  useEffect(() => {
    if (pendingOpen?.kind !== "album" || albums === null) return;
    useAppStore.getState().clearPendingOpen();
    const album = albums.find((x) => x.id === pendingOpen.id);
    if (album) setPage({ kind: "album", album });
  }, [pendingOpen, albums]);

  const collages = useMemo(() => (albums ?? []).find(isCollagesAlbum), [albums]);
  const own = useMemo(() => (albums ?? []).filter((a) => !isCollagesAlbum(a)), [albums]);
  const shown = useMemo(() => filterAlbums(own, query), [own, query]);

  const createAlbum = async () => {
    const name = newName.trim();
    if (!name) return;
    try {
      const res = await apiFetch("/api/albums", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ name }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || "");
      setCreating(false);
      setNewName("");
      setAlbums((prev) => [data as AlbumItem, ...(prev ?? [])]);
      setPage({ kind: "album", album: data as AlbumItem });
    } catch (err) {
      showToast(err instanceof Error && err.message ? err.message : "The album couldn't be created. Try again.", "warning");
    }
  };

  if (page) {
    return (
      <AlbumPage
        key={page.kind === "album" ? `album-${page.album.id}` : page.kind}
        target={page}
        savedStories={stories}
        refreshKey={refreshKey}
        onBack={() => {
          setPage(null);
          load();
        }}
        onChanged={load}
        onPhotoClick={onPhotoClick}
        onToggleFavorite={onToggleFavorite}
        onPlayStory={onPlayStory}
        onLockAlbumToVault={onLockAlbumToVault}
        importProgress={importProgress}
      />
    );
  }

  return (
    <div className="alb-page">
      <div className="dash-header">
        <h1 className="dash-title">Albums</h1>
        <span className="dash-subtitle">{albums ? plural(own.length, "album") : ""}</span>
        <div style={{ flex: 1 }} />
        {own.length > 0 && <InlineSearch label="Search albums" placeholder="Album name" value={query} onChange={setQuery} />}
        <button type="button" className="dash-btn dash-btn-primary" onClick={() => setCreating(true)}>
          + New album
        </button>
      </div>

      {creating && (
        <form
          className="dash-note dash-note-row alb-new"
          onSubmit={(e) => {
            e.preventDefault();
            createAlbum();
          }}
        >
          <input
            aria-label="New album name"
            placeholder="Name the album, e.g. Goa 2026"
            value={newName}
            autoFocus
            maxLength={120}
            onChange={(e) => setNewName(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Escape") {
                setCreating(false);
                setNewName("");
              }
            }}
          />
          <button type="submit" className="dash-btn dash-btn-primary dash-btn-small" disabled={!newName.trim()}>
            Create
          </button>
          <button
            type="button"
            className="dash-btn dash-btn-small"
            onClick={() => {
              setCreating(false);
              setNewName("");
            }}
          >
            Cancel
          </button>
        </form>
      )}

      <section className="alb-section" aria-labelledby="alb-for-you">
        <h2 id="alb-for-you" className="dash-section-title">
          Made for you
        </h2>
        <div className="alb-made">
          <button type="button" className="alb-cover-card" onClick={() => setPage({ kind: "favourites" })}>
            <SystemCover kind="favourites" icon={<Heart size={13} />} badge="Favourites" />
            <span className="alb-cover-name">Favourites</span>
            <span className="dash-muted">{plural(favourites.count, "photo")}</span>
          </button>
          <button type="button" className="alb-cover-card" onClick={() => setPage({ kind: "stories" })}>
            <SystemCover kind="stories" icon={<Play size={13} />} badge="Stories" />
            <span className="alb-cover-name">Saved stories</span>
            <span className="dash-muted">{plural(stories.length, "story", "stories")}</span>
          </button>
          {collages && (
            <button type="button" className="alb-cover-card" onClick={() => setPage({ kind: "album", album: collages })}>
              <SystemCover kind="collages" icon={<LayoutGrid size={13} />} badge="Collages" />
              <span className="alb-cover-name">Collages</span>
              <span className="dash-muted">{plural(collages.photo_count ?? 0, "collage")}</span>
            </button>
          )}
        </div>
      </section>

      <section className="alb-section" aria-labelledby="alb-yours">
        <h2 id="alb-yours" className="dash-section-title">
          Your albums
        </h2>
        {albums === null ? null : own.length === 0 ? (
          <div className="dash-empty">
            <FolderPlus size={26} aria-hidden="true" />
            <h2>No albums yet</h2>
            <p>Group photos into albums, like a trip or a birthday. Photos stay in your library too.</p>
            <button type="button" className="dash-btn dash-btn-primary" onClick={() => setCreating(true)}>
              + New album
            </button>
          </div>
        ) : shown.length === 0 ? (
          <p className="dash-muted">No album is called "{query.trim()}".</p>
        ) : (
          <div className="alb-covers">
            {shown.map((album) => (
              <button key={album.id} type="button" className="alb-cover-card" onClick={() => setPage({ kind: "album", album })}>
                <Cover photoId={album.photo_count ? album.cover_photo_id : null} className="alb-cover" />
                <span className="alb-cover-name">{album.name}</span>
                <span className="dash-muted">{albumMeta(album)}</span>
              </button>
            ))}
          </div>
        )}
      </section>
    </div>
  );
};
