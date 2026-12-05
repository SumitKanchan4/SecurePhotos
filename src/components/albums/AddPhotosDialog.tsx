/**
 * Add photos to an album (redesign R7d): pick from the library, or bring new files in from this
 * computer straight into the album. Choosing files closes the dialog at once (T56, owner
 * 2026-12-05): the album page then shows the import, and the photos appear as they come in.
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Check, Images, Loader2, Play, X } from "lucide-react";
import { invoke } from "@tauri-apps/api/core";
import type { PhotoItem } from "../../types";
import { useAppStore } from "../../store/useAppStore";
import { apiFetch, getThumbnailUrl } from "../../services/api";
import { plural } from "./albumsFormat";

/** Library photos are fetched this many at a time (the whole library, not only the newest). */
export const LIBRARY_PAGE = 500;

interface AddPhotosDialogProps {
  albumId: number;
  albumName: string;
  existingIds: Set<number>;
  onClose: () => void;
  /** Called after photos from the library were added. */
  onAdded: () => void;
  /** Files chosen on this computer: the album page imports them and shows the progress (T56). */
  onImportFiles: (paths: string[]) => void;
}

export const AddPhotosDialog: React.FC<AddPhotosDialogProps> = ({ albumId, albumName, existingIds, onClose, onAdded, onImportFiles }) => {
  const showToast = useAppStore((s) => s.showToast);
  const [library, setLibrary] = useState<PhotoItem[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [hasMore, setHasMore] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [adding, setAdding] = useState(false);
  const [choosingFiles, setChoosingFiles] = useState(false);
  const moreRef = useRef<HTMLButtonElement>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  const loadPage = useCallback(async (offset: number) => {
    try {
      const res = await apiFetch(`/api/photos?limit=${LIBRARY_PAGE}&offset=${offset}`);
      const page: unknown = res.ok ? await res.json() : [];
      const list = Array.isArray(page) ? (page as PhotoItem[]) : [];
      if (!alive.current) return;
      // A photo can move between pages if the library changes meanwhile: list each once.
      setLibrary((prev) => {
        if (offset === 0) return list;
        const seen = new Set(prev.map((p) => p.id));
        return [...prev, ...list.filter((p) => !seen.has(p.id))];
      });
      setHasMore(list.length === LIBRARY_PAGE);
    } catch {
      if (alive.current) setHasMore(false);
    } finally {
      if (alive.current) {
        setLoaded(true);
        setLoadingMore(false);
      }
    }
  }, []);

  useEffect(() => {
    loadPage(0);
  }, [loadPage]);

  const loadMore = useCallback(() => {
    if (loadingMore || !hasMore) return;
    setLoadingMore(true);
    loadPage(library.length);
  }, [loadingMore, hasMore, loadPage, library.length]);

  const photos = useMemo(() => library.filter((p) => !existingIds.has(p.id)), [library, existingIds]);

  // Everything fetched so far is already in the album: look further before saying so.
  useEffect(() => {
    if (loaded && hasMore && !loadingMore && photos.length === 0) loadMore();
  }, [loaded, hasMore, loadingMore, photos.length, loadMore]);

  // Scrolling near the end fetches the next page.
  useEffect(() => {
    const el = moreRef.current;
    if (!el || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver((entries) => entries.some((e) => e.isIntersecting) && loadMore(), { rootMargin: "400px" });
    observer.observe(el);
    return () => observer.disconnect();
  }, [loadMore, hasMore, photos.length]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !adding) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [adding, onClose]);

  const toggle = (id: number) =>
    setPicked((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });

  const addPicked = async () => {
    if (picked.size === 0) return;
    setAdding(true);
    try {
      const res = await apiFetch(`/api/albums/${albumId}/photos`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_ids: Array.from(picked) }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      showToast(`Added ${plural(picked.size, "photo")} to ${albumName}.`, "success");
      onAdded();
    } catch {
      showToast(`Those photos couldn't be added to ${albumName}. Try again.`, "warning");
      setAdding(false);
    }
  };

  const chooseFiles = async () => {
    if (choosingFiles) return;
    setChoosingFiles(true);
    let paths: string[] | null = null;
    try {
      paths = await invoke<string[] | null>("select_import_files");
    } catch {
      showToast("Choosing files isn't available right now.", "warning");
    } finally {
      if (alive.current) setChoosingFiles(false);
    }
    if (paths && paths.length > 0) onImportFiles(paths);
  };

  const searching = !loaded || (photos.length === 0 && hasMore);
  const nothingToPick = !searching && photos.length === 0;
  const libraryEmpty = nothingToPick && library.length === 0;

  return (
    <div className="alb-dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !adding && onClose()}>
      <div className="alb-dialog" role="dialog" aria-modal="true" aria-labelledby="alb-add-title">
        <div className="alb-dialog-head">
          <div>
            <h2 id="alb-add-title">Add photos to {albumName}</h2>
            <p className="dash-muted">{adding ? "Adding…" : picked.size ? `${plural(picked.size, "photo")} chosen` : "Choose photos from your library"}</p>
          </div>
          <div style={{ flex: 1 }} />
          <button type="button" className="dash-btn dash-btn-small" onClick={chooseFiles} disabled={adding || choosingFiles}>
            From this computer…
          </button>
          <button type="button" className="dash-icon-btn" aria-label="Close" onClick={onClose} disabled={adding}>
            <X size={16} />
          </button>
        </div>

        <div className="alb-picker">
          {searching ? (
            <div className="dash-empty">
              <Loader2 size={22} className="spin" />
            </div>
          ) : nothingToPick ? (
            <div className="dash-empty">
              <Images aria-hidden="true" />
              <h2>{libraryEmpty ? "Your library is empty" : "Every photo is already here"}</h2>
              <p>
                {libraryEmpty
                  ? `Choose photos and videos on this computer. They go straight into ${albumName}.`
                  : `Everything in your library is in ${albumName}. Choose files on this computer to bring in new ones.`}
              </p>
              <button type="button" className="dash-btn dash-btn-primary" onClick={chooseFiles} disabled={choosingFiles}>
                Choose files…
              </button>
            </div>
          ) : (
            <>
              {photos.map((p) => {
                const on = picked.has(p.id);
                return (
                  <button
                    key={p.id}
                    type="button"
                    className={on ? "alb-pick is-on" : "alb-pick"}
                    role="checkbox"
                    aria-checked={on}
                    aria-label={p.filename}
                    onClick={() => toggle(p.id)}
                    disabled={adding}
                  >
                    <img src={getThumbnailUrl(p.id)} alt="" loading="lazy" draggable={false} />
                    {p.mime_type?.startsWith("video/") && (
                      <span className="alb-pick-video">
                        <Play size={10} fill="currentColor" />
                      </span>
                    )}
                    <span className="alb-pick-check" aria-hidden="true">
                      {on && <Check size={13} strokeWidth={3} />}
                    </span>
                  </button>
                );
              })}
              {hasMore && (
                <button ref={moreRef} type="button" className="dash-btn dash-btn-small alb-picker-more" onClick={loadMore} disabled={loadingMore}>
                  {loadingMore ? <Loader2 size={13} className="spin" /> : null}
                  {loadingMore ? "Loading…" : "Show more photos"}
                </button>
              )}
            </>
          )}
        </div>

        <div className="alb-dialog-foot">
          <button type="button" className="dash-btn" onClick={onClose} disabled={adding}>
            Cancel
          </button>
          {!nothingToPick && (
            <button type="button" className="dash-btn dash-btn-primary" onClick={addPicked} disabled={adding || picked.size === 0}>
              {adding && <Loader2 size={13} className="spin" />}
              {picked.size ? `Add ${plural(picked.size, "photo")}` : "Add photos"}
            </button>
          )}
        </div>
      </div>
    </div>
  );
};
