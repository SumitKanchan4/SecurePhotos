/**
 * Lightbox: the photo and video viewer (redesign R3).
 *
 * Dark surround in both themes so colours look true (the root forces the dark tokens);
 * only the details panel follows the app theme. Top bar: back, title with a small
 * quality chip and the date, then Favourite (Pin for documents), Download, Details,
 * and, set apart, Trash and the lime Move to Vault lock. Nothing sits on the photo
 * except the previous/next arrows; a filmstrip shows the neighbours.
 */
import React, { useState, useEffect, useMemo, useRef } from "react";
import {
  Check,
  ChevronLeft,
  ChevronRight,
  Heart,
  Info,
  Loader2,
  Clock,
  Trash2,
  Download,
  Printer,
  Lock,
  Unlock,
  Pin,
  Play,
  RotateCw,
  Volume2,
  Volume1,
  VolumeX,
  Zap,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { PhotoItem, OptimizationProgress, PhotoContext } from "../types";
import type { EnlargeMade } from "./activity/activityFormat";
import { useAppStore } from "../store/useAppStore";
import { apiFetch, getApiUrl, getThumbnailUrl, notePhotoTurned, withTurnMark } from "../services/api";
import {
  filmstripRange,
  formatTakenLine,
  qualityChip,
  viewerTitle,
} from "./viewer/viewerFormat";
import { ViewerDetails } from "./viewer/ViewerDetails";
import { useVolumeBooster } from "./viewer/useVolumeBooster";
import { undoTryAgain, useOldPhoto } from "./viewer/useOldPhoto";
import { tryAgainLabels } from "./viewer/viewerFormat";

/** How long the "Using the new one" message with Undo stays (T14). */
const SWAP_NOTICE_MS = 10000;
import { BeforeAfter, ChoiceBar, ImproveMenu, ModelDialog, OldPhotoPanel, VersionSwitch } from "./viewer/OldPhotoPanel";
import { VideoImproveMenu } from "./viewer/VideoImproveMenu";
import { VIDEO_TARGETS, type SizeChoice } from "./viewer/viewerFormat";
import { FIT_VIEW, layout, maxZoom, panBy, realScale, zoomAt, zoomForReal, zoomLabel, type Size, type ZoomView } from "./viewer/zoomGeometry";

/** T44: the + / - buttons and keys zoom by half again; the wheel by a quarter. */
const ZOOM_STEP = 1.5;
const WHEEL_STEP = 1.25;
/** T40: how strongly the screen sharpens an enlarged photo (the comparison's look "C"). */
const SHARPEN_AMOUNT = 0.55;
import { TouchUpEditor, useMarks } from "./viewer/TouchUp";

interface LightboxProps {
  photos: PhotoItem[];
  currentIndex: number;
  isOpen: boolean;
  optimizationProgress?: OptimizationProgress | null;
  onClose: () => void;
  onNavigate: (index: number) => void;
  onDelete?: (photoId: number) => void;
  onToggleFavorite?: (photoId: number) => void;
  onTogglePin?: (photoId: number) => void;
  onUnlockRequest?: (pendingAction?: () => void) => void;
  onVaultStatusChange?: (photoId: number, isEncrypted: boolean) => void;
  isDocumentView?: boolean;
  /** When `photos` is a window of a longer list: position of photos[0] in it, and its length. */
  indexOffset?: number;
  totalCount?: number;
  /** H10: an improved copy was kept (or an original replaced), so the lists should reload. */
  onLibraryChanged?: () => void;
  /** T47: photos the AI enlarging queue made (they get new addresses and sizes here). */
  enlargeFinished?: EnlargeMade[];
  /** A8: shows another member of this photo's stack (the original behind an improved copy,
   *  which the library doesn't list) in the current photo's place. */
  onShowVersion?: (photoId: number) => void;
}

export const Lightbox: React.FC<LightboxProps> = ({
  photos,
  currentIndex,
  isOpen,
  optimizationProgress,
  onClose,
  onNavigate,
  onDelete,
  onToggleFavorite,
  onTogglePin,
  indexOffset = 0,
  totalCount,
  onUnlockRequest,
  onVaultStatusChange,
  isDocumentView = false,
  onLibraryChanged,
  onShowVersion,
  enlargeFinished,
}) => {
  const showToast = useAppStore((state) => state.showToast);
  const isVaultUnlocked = useAppStore((state) => state.isVaultUnlocked);
  const isVaultConfigured = useAppStore((state) => state.isVaultConfigured);
  // T44 (owner, 2026-11-29): zoom like Windows Photos (see viewer/zoomGeometry): the zoomed photo
  // fills the viewer, zooms towards the mouse, stops at its edges, shows real-pixel percentages.
  const [view, setView] = useState<ZoomView>(FIT_VIEW);
  const zoom = view.z;
  const [isDragging, setIsDragging] = useState(false);
  const dragStartRef = useRef<{ mouseX: number; mouseY: number; view: ZoomView }>({ mouseX: 0, mouseY: 0, view: FIT_VIEW });
  const mediaRef = useRef<HTMLDivElement | null>(null);
  const [stageSize, setStageSize] = useState<Size>({ w: 0, h: 0 });
  const [naturalSize, setNaturalSize] = useState<Size | null>(null);
  const keyHandlerRef = useRef<(e: KeyboardEvent) => void>(() => {});
  const [showInfo, setShowInfo] = useState(false);
  const [isFavorite, setIsFavorite] = useState(false);
  const [isPinned, setIsPinned] = useState(false);
  const [isPreviewLoaded, setIsPreviewLoaded] = useState(false);
  const [previewHasError, setPreviewHasError] = useState(false);
  const [isCopied, setIsCopied] = useState(false);
  const [isDeleting, setIsDeleting] = useState(false);
  const [isEnhancing4K, setIsEnhancing4K] = useState(false);
  const [videoVersion, setVideoVersion] = useState(0);
  // T40: a photo whose size was changed here gets new addresses, so the browser's cache of the
  // old file (kept a day) isn't shown.
  const [sizeVersions, setSizeVersions] = useState<Record<number, number>>({});
  // Its new pixel size (the list the viewer was opened with still has the old one).
  const [sizeDims, setSizeDims] = useState<Record<number, Size>>({});
  const [sizeBusy, setSizeBusy] = useState<SizeChoice | null>(null);
  const appTheme = useAppStore((state) => state.theme);
  const [isDownloadMenuOpen, setIsDownloadMenuOpen] = useState(false);
  const [context, setContext] = useState<PhotoContext | null>(null);
  const contextCache = useRef(new Map<number, PhotoContext>());

  const currentPhoto = photos[currentIndex];
  const isVideo = Boolean(currentPhoto?.mime_type?.startsWith("video/"));

  // VLC-style audio pre-amp (0% - 200%) for videos.
  const { volumeBoost, isMuted, showVolumeHud, volumeBoostRef, isMutedRef, videoElementRef, ensureAudioContext, connectVideoToPreamp, applyVolume, toggleMute } =
    useVolumeBooster();

  const isCompleted = Boolean(currentPhoto?.is_optimized || currentPhoto?.is_enhanced);
  const isOptimizingThis = Boolean(!isVideo && optimizationProgress?.is_active && optimizationProgress.active_photo_id === currentPhoto?.id);
  const isQueued = Boolean(!isVideo && optimizationProgress?.is_active && !currentPhoto?.is_optimized && !isOptimizingThis);

  const isVaultItem = Boolean(currentPhoto?.is_encrypted);
  const vaultStreamUrl = getApiUrl(`/api/vault/stream/${currentPhoto?.id}`);
  const sizeVersion = currentPhoto ? sizeVersions[currentPhoto.id] ?? 0 : 0;
  const previewUrl = isVaultItem
    ? vaultStreamUrl
    : withTurnMark(getApiUrl(`/api/photos/${currentPhoto?.id}/preview${sizeVersion > 0 ? `?rev=${sizeVersion}` : ""}`), currentPhoto?.id ?? 0);
  // (`s` is the session-retry mark, see mediaSession.withRetryMark: a different name here.)
  const originalUrl = isVaultItem
    ? vaultStreamUrl
    : withTurnMark(
        getApiUrl(`/api/photos/${currentPhoto?.id}/original${videoVersion > 0 || sizeVersion > 0 ? `?v=${videoVersion}&rev=${sizeVersion}` : ""}`),
        currentPhoto?.id ?? 0,
      );
  const videoStreamUrl = isVaultItem
    ? vaultStreamUrl
    : getApiUrl(`/api/videos/${currentPhoto?.id}/stream${videoVersion > 0 ? `?v=${videoVersion}` : ""}`);
  const thumbnailUrl = isVaultItem
    ? getApiUrl(`/api/vault/thumbnail/${currentPhoto?.id}`)
    : withTurnMark(getApiUrl(`/api/photos/${currentPhoto?.id}/thumbnail`), currentPhoto?.id ?? 0);

  // T44: the stage (measured; the window as a stand-in before the first measure) and the photo's
  // size (from the library, else from the loaded image, else the stage's shape).
  const stageNow = useMemo<Size>(
    () => (stageSize.w > 0 && stageSize.h > 0 ? stageSize : { w: Math.max(1, window.innerWidth - 28), h: Math.max(1, window.innerHeight - 168) }),
    [stageSize],
  );
  const changedDims = currentPhoto ? sizeDims[currentPhoto.id] : undefined;
  const photoW = changedDims?.w || currentPhoto?.width || naturalSize?.w || stageNow.w;
  const photoH = changedDims?.h || currentPhoto?.height || naturalSize?.h || stageNow.h;
  const photoSize = useMemo<Size>(() => ({ w: photoW, h: photoH }), [photoW, photoH]);
  const dpr = typeof window !== "undefined" ? window.devicePixelRatio || 1 : 1;
  const zoomBy = (factor: number, point?: { x: number; y: number }) =>
    setView((v) => zoomAt(stageNow, photoSize, v, v.z * factor, point ?? { x: stageNow.w / 2, y: stageNow.h / 2 }, dpr));
  const maxZ = maxZoom(stageNow, photoSize, dpr);

  // A8 (smooth loading): a 2560 px preview at "fit" (the engine makes it once; ~7x faster to
  // decode than the 8K photo); the full photo only once the user zooms in. The grid's thumbnail
  // shows at once underneath while either loads.
  // Owner feedback 2026-11-18: the preview stays on screen until the full photo has loaded,
  // so zooming in never blanks the photo while the 8K file decodes.
  const isZoomedIn = zoom > 1.2;
  const [fullLoadedUrl, setFullLoadedUrl] = useState<string | null>(null);
  const primaryImageUrl = isVaultItem ? vaultStreamUrl : isZoomedIn && fullLoadedUrl === originalUrl ? originalUrl : previewUrl;
  useEffect(() => {
    if (!isOpen || !isZoomedIn || isVaultItem || fullLoadedUrl === originalUrl) return;
    let alive = true;
    const img = new Image();
    img.decoding = "async";
    img.onload = () => alive && setFullLoadedUrl(originalUrl);
    img.src = originalUrl;
    return () => {
      alive = false;
    };
  }, [isOpen, isZoomedIn, isVaultItem, originalUrl, fullLoadedUrl]);

  useEffect(() => {
    if (currentPhoto) {
      setIsFavorite(currentPhoto.is_favorite);
      setIsPinned(Boolean(currentPhoto.is_pinned));
      setView(FIT_VIEW);
      setNaturalSize(null);
      setIsDragging(false);
      setIsPreviewLoaded(false);
      setPreviewHasError(false);
      setIsCopied(false);
      setIsDownloadMenuOpen(false);
    }
  }, [currentIndex, currentPhoto?.id, currentPhoto?.is_pinned]);

  // A8: get the photos either side ready, so stepping through is instant.
  useEffect(() => {
    if (!isOpen) return;
    const timer = setTimeout(() => {
      for (const i of [currentIndex + 1, currentIndex - 1]) {
        const next = photos[i];
        if (!next || next.is_encrypted || next.mime_type?.startsWith("video/")) continue;
        const img = new Image();
        img.decoding = "async";
        img.src = withTurnMark(getApiUrl(`/api/photos/${next.id}/preview`), next.id);
      }
    }, 150);
    return () => clearTimeout(timer);
  }, [isOpen, currentIndex, photos]);

  // People, albums and import date for the details panel (library photos only, loaded when shown).
  const contextPhotoId = currentPhoto && !currentPhoto.is_encrypted && !isDocumentView ? currentPhoto.id : null;
  // For answers that arrive after the user has moved on to another photo.
  const contextPhotoIdRef = useRef<number | null>(null);
  contextPhotoIdRef.current = contextPhotoId;
  const currentPhotoIdRef = useRef<number | null>(null);
  currentPhotoIdRef.current = currentPhoto?.id ?? null;
  // Details stay open while stepping through photos, but every new viewing starts with them hidden.
  useEffect(() => {
    if (!isOpen) setShowInfo(false);
  }, [isOpen]);

  useEffect(() => {
    if (!isOpen) contextCache.current.clear();
    if (!isOpen || !showInfo || contextPhotoId === null) {
      setContext(null);
      return;
    }
    const cached = contextCache.current.get(contextPhotoId);
    if (cached) {
      setContext(cached);
      return;
    }
    let alive = true;
    setContext(null);
    apiFetch(`/api/photos/${contextPhotoId}/context`)
      .then(async (res) => {
        if (!res.ok) return;
        const data: PhotoContext = await res.json();
        contextCache.current.set(contextPhotoId, data);
        if (alive) setContext(data);
      })
      .catch(() => {});
    return () => {
      alive = false;
    };
  }, [isOpen, showInfo, contextPhotoId]);

  // A photo got a new size here or in the AI queue: new addresses, its new pixel size, and the
  // details panel's facts.
  const sizeChanged = (photoId: number, facts: Partial<PhotoContext>, dims?: Size) => {
    const known = contextCache.current.get(photoId);
    if (known) {
      const next = { ...known, ...facts };
      contextCache.current.set(photoId, next);
      if (contextPhotoIdRef.current === photoId) setContext(next);
    }
    if (dims) {
      setSizeVersions((v) => ({ ...v, [photoId]: (v[photoId] ?? 0) + 1 }));
      setSizeDims((d) => ({ ...d, [photoId]: dims }));
      if (currentPhotoIdRef.current === photoId) setFullLoadedUrl(null);
    }
  };

  // T47: photos the AI queue made while the viewer is open show their new file at once.
  const lastEnlargedRef = useRef(0);
  useEffect(() => {
    const fresh = (enlargeFinished ?? []).filter((m) => m.n > lastEnlargedRef.current);
    if (!fresh.length) return;
    lastEnlargedRef.current = Math.max(...fresh.map((m) => m.n));
    for (const m of fresh) {
      sizeChanged(m.photo_id, { width: m.width, height: m.height, size_choice: m.size as SizeChoice, size_queued: null, size_ai: m.ai }, { w: m.width, h: m.height });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [enlargeFinished]);

  // T40: Own size / 2K / 4K / 8K for this photo alone. T47: enlarging a small photo is done with
  // AI in a queue ("check back later"); everything else at once.
  const changeSize = async (size: SizeChoice) => {
    if (!currentPhoto || sizeBusy) return;
    const photoId = currentPhoto.id;
    setSizeBusy(size);
    try {
      const res = await apiFetch(`/api/photo-size/${photoId}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ size }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const result: { width: number; height: number; changed: boolean; queued?: boolean; waiting?: number; ai?: boolean } = await res.json();
      if (result.queued) {
        sizeChanged(photoId, { size_queued: size as "2k" | "4k" | "8k" });
        const others = Math.max((result.waiting ?? 1) - 1, 0);
        showToast(
          `Added to the queue: this photo is being enlarged to ${size.toUpperCase()} with AI${others ? ` after ${others} other ${others === 1 ? "photo" : "photos"}` : ""}. Check back later; Activity shows how it's going.`,
          "info",
        );
        return;
      }
      sizeChanged(
        photoId,
        { width: result.width, height: result.height, size_choice: size, size_queued: null, size_ai: Boolean(result.ai) },
        result.changed ? { w: result.width, h: result.height } : undefined,
      );
      if (result.changed) onLibraryChanged?.();
      showToast(size === "auto" ? "This photo is at its own size." : `This photo is now ${size.toUpperCase()}.`, "success");
    } catch {
      showToast("The size couldn't be changed. Please try again.", "warning");
    } finally {
      setSizeBusy(null);
    }
  };

  // T58 (owner, 2026-12-05): turn a sideways photo by hand. The turn is remembered in the library
  // (the file isn't changed); the viewer, the grid and every other screen show it turned.
  const [turnBusy, setTurnBusy] = useState(false);
  const canTurn = Boolean(currentPhoto && !isVideo && !isVaultItem);
  const turnPhoto = async (direction: "left" | "right") => {
    if (!currentPhoto || !canTurn || turnBusy) return;
    const photoId = currentPhoto.id;
    setTurnBusy(true);
    try {
      const res = await apiFetch(`/api/photos/${photoId}/turn`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ direction }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(typeof data?.detail === "string" ? data.detail : "");
      notePhotoTurned(photoId);
      sizeChanged(photoId, { width: data.width, height: data.height }, { w: data.width, h: data.height });
      if (currentPhotoIdRef.current === photoId) setView(FIT_VIEW);
      onLibraryChanged?.();
      window.dispatchEvent(new CustomEvent("photos-changed", { detail: { action: "turned", photoIds: [photoId] } }));
    } catch (err) {
      showToast(err instanceof Error && err.message ? err.message : "The photo couldn't be turned. Please try again.", "warning");
    } finally {
      setTurnBusy(false);
    }
  };

  // Keyboard navigation shortcuts. The listener is added once while the viewer is open and
  // always calls the latest handler: re-adding it on every render meant a key that caused a
  // re-render mid-event (Escape also clears the selection) never reached the viewer.
  keyHandlerRef.current = (e: KeyboardEvent) => {
    // A dialog on top of the viewer (e.g. "Keep the improved photo?") handles its own keys:
    // Escape closes only the dialog, and arrows never switch photos behind it.
    if (document.querySelector(".alb-dialog-backdrop, .danger-dialog-backdrop, .op-touchup")) return;
    // Sliders, checkboxes and text fields keep their own keys (arrows move the strength slider).
    const target = e.target as HTMLElement | null;
    if (target && ["INPUT", "TEXTAREA", "SELECT"].includes(target.tagName) && e.key !== "Escape") return;
    if (e.key === "Escape") {
      if (isDownloadMenuOpen) setIsDownloadMenuOpen(false);
      else onClose();
    } else if ((e.key === "r" || e.key === "R") && (e.ctrlKey || e.metaKey)) {
      // T58: Ctrl+R turns right, like Windows Photos (and never reloads the app); Ctrl+Shift+R left.
      e.preventDefault();
      void turnPhoto(e.shiftKey ? "left" : "right");
    } else if (!isVideo && (e.key === "+" || e.key === "=")) {
      zoomBy(ZOOM_STEP);
    } else if (!isVideo && e.key === "-") {
      zoomBy(1 / ZOOM_STEP);
    } else if (!isVideo && e.key === "0") {
      setView(FIT_VIEW);
    } else if ((e.key === "i" || e.key === "I") && !e.ctrlKey && !e.metaKey) {
      setShowInfo((prev) => !prev);
    } else if (e.key === "ArrowRight" || e.key === "j" || e.key === "J") {
      if (currentIndex < photos.length - 1) onNavigate(currentIndex + 1);
    } else if (e.key === "ArrowLeft" || e.key === "k" || e.key === "K") {
      if (currentIndex > 0) onNavigate(currentIndex - 1);
    } else if (e.key === "f" || e.key === "F" || ((e.key === "p" || e.key === "P") && isDocumentView)) {
      if (currentPhoto) {
        if (isDocumentView) {
          setIsPinned((prev) => !prev);
          onTogglePin?.(currentPhoto.id);
        } else {
          setIsFavorite((prev) => !prev);
          onToggleFavorite?.(currentPhoto.id);
        }
      }
    } else if (e.key === "Delete" || e.key === "Backspace") {
      handleDelete();
    } else if (e.key === "l" || e.key === "L") {
      handleToggleVault();
    } else if (e.key === "i" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      setShowInfo((prev) => !prev);
    } else if (isVideo && (e.key === "ArrowUp" || e.key === "ArrowDown")) {
      e.preventDefault();
      const delta = e.key === "ArrowUp" ? 10 : -10;
      const current = isMutedRef.current ? 0 : volumeBoostRef.current;
      applyVolume(current + delta, false);
    } else if (isVideo && (e.key === "m" || e.key === "M")) {
      e.preventDefault();
      toggleMute();
    }
  };

  useEffect(() => {
    if (!isOpen) return;
    const handleKeyDown = (e: KeyboardEvent) => keyHandlerRef.current(e);
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isOpen]);

  // T44: the stage's size, for the zoom geometry (it changes with the window and the details panel).
  useEffect(() => {
    const el = mediaRef.current;
    if (!isOpen || !el || typeof ResizeObserver === "undefined") return;
    const measure = () => setStageSize({ w: el.clientWidth, h: el.clientHeight });
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, [isOpen, currentPhoto?.id]);

  // Window drag/pan listener when zoomed into photos; panning stops at the photo's edges (T44).
  useEffect(() => {
    if (!isOpen || !isDragging) return;

    const handleMouseMove = (e: MouseEvent) => {
      const start = dragStartRef.current;
      setView(panBy(stageNow, photoSize, start.view, e.clientX - start.mouseX, e.clientY - start.mouseY));
    };

    const handleMouseUp = () => {
      setIsDragging(false);
    };

    window.addEventListener("mousemove", handleMouseMove);
    window.addEventListener("mouseup", handleMouseUp);
    return () => {
      window.removeEventListener("mousemove", handleMouseMove);
      window.removeEventListener("mouseup", handleMouseUp);
    };
  }, [isOpen, isDragging, stageNow, photoSize]);

  // H10: old-photo improvements for the open photo (nothing shows until the user asks).
  const old = useOldPhoto(currentPhoto, isOpen);
  const marks = useMarks(old.maskUrl);
  // T14: after "Use the new one", a message with Undo (for a little while, or until closed).
  const [swap, setSwap] = useState<{ newId: number; oldId: number } | null>(null);
  useEffect(() => {
    if (!swap) return;
    const timer = setTimeout(() => setSwap(null), SWAP_NOTICE_MS);
    return () => clearTimeout(timer);
  }, [swap]);
  useEffect(() => {
    if (!isOpen) setSwap(null);
  }, [isOpen]);
  const undoSwap = async () => {
    if (!swap) return;
    const { newId, oldId } = swap;
    setSwap(null);
    const back = await undoTryAgain(newId, oldId);
    if (back === null) {
      showToast("Couldn't undo. The earlier one is in Trash, where you can restore it.", "warning");
      return;
    }
    onShowVersion?.(back);
    onLibraryChanged?.();
  };

  if (!isOpen || !currentPhoto) return null;

  const handleZoomOut = () => zoomBy(1 / ZOOM_STEP);

  // A point in the stage (CSS px) from a mouse event.
  const stagePoint = (e: React.MouseEvent) => {
    const rect = mediaRef.current?.getBoundingClientRect();
    return rect ? { x: e.clientX - rect.left, y: e.clientY - rect.top } : { x: stageNow.w / 2, y: stageNow.h / 2 };
  };
  // Like Windows: double-click goes between Fit and the photo's real pixels (100%), at the mouse.
  // A small photo already shown bigger than 100% zooms in a little further instead.
  const closeUpZoom = () => {
    const z100 = zoomForReal(stageNow, photoSize, 1, dpr);
    return z100 > 1.2 ? z100 : 2.5;
  };

  const handleImageDoubleClick = (e: React.MouseEvent) => {
    if (zoom > 1.001) setView(FIT_VIEW);
    else setView((v) => zoomAt(stageNow, photoSize, v, closeUpZoom(), stagePoint(e), dpr));
  };

  const handleMouseDown = (e: React.MouseEvent) => {
    if (zoom <= 1.001) return;
    e.preventDefault();
    setIsDragging(true);
    dragStartRef.current = { mouseX: e.clientX, mouseY: e.clientY, view };
  };

  // The wheel zooms, towards the mouse (Windows Photos does the same).
  const handleWheel = (e: React.WheelEvent) => {
    if (isVideo) return;
    e.preventDefault();
    zoomBy(e.deltaY < 0 ? WHEEL_STEP : 1 / WHEEL_STEP, stagePoint(e));
  };

  // Where the photo goes in the stage, and whether the screen sharpens it (T40, T44).
  const box = layout(stageNow, photoSize, view);
  // Whole pixels: at 100% each photo pixel lands on one screen pixel, crisp, never half-way between.
  const photoBox: React.CSSProperties = {
    position: "absolute",
    left: Math.round(box.left),
    top: Math.round(box.top),
    width: Math.round(box.width),
    height: Math.round(box.height),
    maxWidth: "none",
    maxHeight: "none",
  };
  const shownReal = realScale(stageNow, photoSize, view, dpr);
  // Only while it is enlarged (above its own pixels) and not hugely: up close, pixels should look like pixels.
  const sharpenOnScreen = shownReal > 1.05 && shownReal <= 3 && box.width * box.height <= 4 * stageNow.w * stageNow.h;
  const sharpenRadius = Math.min(2.5, Math.max(0.4, 0.45 * (shownReal / dpr)));

  const executeRestore = async (photoId: number) => {
    try {
      const res = await apiFetch("/api/vault/photos/unlock", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_ids: [photoId] }),
      });
      if (res.ok) {
        showToast("Restored photo to public library.", "success");
        if (currentPhoto) currentPhoto.is_encrypted = false;
        onVaultStatusChange?.(photoId, false);
        onClose();
      } else {
        const data = await res.json().catch(() => ({}));
        showToast(data.detail || "Failed to restore photo from vault.", "warning");
      }
    } catch (err) {
      console.error("Restore error:", err);
      showToast("Error updating vault status.", "warning");
    }
  };

  const executeLock = async (photoId: number) => {
    try {
      const res = await apiFetch("/api/vault/photos/lock", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ photo_ids: [photoId] }),
      });
      if (res.ok) {
        showToast("Photo encrypted and moved into Private Vault.", "success");
        if (currentPhoto) currentPhoto.is_encrypted = true;
        onVaultStatusChange?.(photoId, true);
        onClose();
      } else {
        const data = await res.json().catch(() => ({}));
        showToast(data.detail || "Failed to move photo into vault.", "warning");
      }
    } catch (err) {
      console.error("Lock error:", err);
      showToast("Error updating vault status.", "warning");
    }
  };

  const handleToggleVault = async () => {
    if (!currentPhoto) return;
    try {
      if (currentPhoto.is_encrypted) {
        if (!isVaultUnlocked) {
          if (onUnlockRequest) {
            onUnlockRequest(async () => {
              await executeRestore(currentPhoto.id);
            });
          } else {
            showToast("Please unlock your Vault before restoring items.", "warning");
          }
          return;
        }
        await executeRestore(currentPhoto.id);
      } else {
        if (!isVaultConfigured) {
          showToast("Please set up your Private Vault first.", "info");
          return;
        }
        if (!isVaultUnlocked) {
          if (onUnlockRequest) {
            onUnlockRequest(async () => {
              await executeLock(currentPhoto.id);
            });
          } else {
            showToast("Please unlock your Vault before moving items.", "warning");
          }
          return;
        }
        await executeLock(currentPhoto.id);
      }
    } catch (err) {
      console.error("Vault toggle error:", err);
      showToast("Error updating vault status.", "warning");
    }
  };

  const copyStoragePath = () => {
    navigator.clipboard.writeText(currentPhoto.filepath);
    setIsCopied(true);
    setTimeout(() => setIsCopied(false), 2000);
  };

  const handleDelete = async () => {
    if (!currentPhoto || isDeleting) return;
    setIsDeleting(true);
    try {
      const res = await apiFetch(`/api/photos/${currentPhoto.id}`, {
        method: "DELETE",
      });
      if (res.ok) {
        onDelete?.(currentPhoto.id);
      }
    } catch (err) {
      console.error("Failed to delete photo:", err);
    } finally {
      setIsDeleting(false);
    }
  };

  // T29: make the video Full HD, 2K or 4K (only sizes above its current one are offered).
  const handleEnhanceVideo = async (target = 2160) => {
    const name = VIDEO_TARGETS.find((t) => t.target === target)?.name ?? "4K";
    try {
      setIsEnhancing4K(true);
      showToast(`Making this video ${name}. This can take a few minutes; you can keep browsing.`, "info");
      const res = await apiFetch(`/api/videos/${currentPhoto.id}/enhance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ target_height: target }),
      });
      const data = await res.json();
      if (res.ok && data.success) {
        if (data.already_enhanced) {
          showToast(`This video is already ${name} or larger.`, "info");
        } else {
          showToast(`This video is now ${name}.`, "success");
          // Update the open video in place so its tag and the player show the new size.
          if (currentPhoto) {
            currentPhoto.is_enhanced = true;
            currentPhoto.is_optimized = true;
            currentPhoto.height = data.height || currentPhoto.height;
            currentPhoto.width = data.width || currentPhoto.width;
            if (data.file_size) currentPhoto.file_size = data.file_size;
          }
          setIsPreviewLoaded(false);
          setVideoVersion((v) => v + 1);
        }
      } else {
        showToast(data.error || data.detail || "The video couldn't be improved. Try again.", "warning");
      }
    } catch {
      showToast("The video couldn't be improved. Try again.", "warning");
    } finally {
      setIsEnhancing4K(false);
    }
  };

  const handleDownload = (mode: "original" | "studio_print" = "original") => {
    if (!currentPhoto) return;
    const baseName = currentPhoto.filename ? currentPhoto.filename.replace(/\.[^/.]+$/, "") : "media";
    const defaultExt = isVideo ? ".mp4" : ".jpg";
    const filename = mode === "studio_print" ? `${baseName}_print_8k_300dpi.jpg` : (currentPhoto.filename || `media${defaultExt}`);
    const mediaTypeLabel = isVideo ? "video" : "photo";

    if (mode === "studio_print") {
      // T28: made at 8K with Real-ESRGAN, about a minute on a computer without a graphics card.
      showToast("Making your 8K print copy. This takes about a minute; it will appear in your Downloads folder.", "info");
    } else {
      showToast(`Saving the ${mediaTypeLabel} to your Downloads folder…`, "info");
    }

    const downloadUrl = getApiUrl(`/api/photos/${currentPhoto.id}/download?mode=${mode}`);
    const link = document.createElement("a");
    link.href = downloadUrl;
    link.setAttribute("download", filename);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const title = viewerTitle(currentPhoto);
  const chip = qualityChip(currentPhoto);
  const statusText = old.statusText
    ? old.statusText
    : isOptimizingThis
    ? `Enhancing to 8K · ${optimizationProgress?.item_progress ?? 0}%`
    : isQueued
    ? "Waiting to be enhanced"
    : null;
  const [filmStart, filmEnd] = filmstripRange(currentIndex, photos.length);
  const filmIndexes = photos.length > 1 ? Array.from({ length: filmEnd - filmStart + 1 }, (_, i) => filmStart + i) : [];
  // Opens the person's page or the album itself (R9c; it used to set a hidden search filter).
  const openInSection = (tab: "people" | "albums", id: number) => {
    const store = useAppStore.getState();
    if (tab === "people") store.openPerson(id);
    else store.openAlbum(id);
    onClose();
  };

  return (
    <div className="viewer" data-theme="dark" role="dialog" aria-modal="true" aria-label={`Viewing ${title}`}>
      <div className="viewer-main">
        <header className="viewer-bar">
          <button type="button" className="viewer-icon-btn" aria-label="Back" title="Back (Esc)" onClick={onClose}>
            <ChevronLeft size={18} strokeWidth={2.4} />
          </button>
          <div className="viewer-title-block">
            <div className="viewer-title-row">
              <h2 className="viewer-title">{title}</h2>
              {chip && (
                <span className="viewer-chip" title={chip.title}>
                  {chip.label}
                </span>
              )}
            </div>
            <div className="viewer-subline">
              <span>{formatTakenLine(currentPhoto.taken_at)}</span>
              {photos.length > 1 || totalCount ? (
                <span className="viewer-count">
                  {(indexOffset + currentIndex + 1).toLocaleString()} of {(totalCount ?? photos.length).toLocaleString()}
                </span>
              ) : null}
              {statusText && (
                <span className="viewer-status">
                  {isOptimizingThis || old.statusText ? <Loader2 size={11} className="spin" /> : <Clock size={11} />}
                  {statusText}
                </span>
              )}
            </div>
          </div>

          <div style={{ flex: 1 }} />

          <VersionSwitch
            old={old}
            currentId={currentPhoto.id}
            onOpen={(id) => {
              const index = photos.findIndex((p) => p.id === id);
              if (index >= 0) onNavigate(index);
              else if (onShowVersion) onShowVersion(id); // Stacked behind: swap it into this place.
              return index >= 0 || Boolean(onShowVersion);
            }}
          />

          {!isVideo && !isDocumentView && (
            // Owner feedback 2026-11-18: zoom needs visible buttons (wheel, double-click and +/- still work).
            <div className="viewer-zoom" role="group" aria-label="Zoom">
              <button type="button" className="viewer-zoom-btn" aria-label="Zoom out" title="Zoom out (-)" disabled={zoom <= 1.001} onClick={handleZoomOut}>
                <ZoomOut size={15} />
              </button>
              <button
                type="button"
                className="viewer-zoom-pill"
                aria-label={zoom > 1.001 ? "Fit to screen" : "Zoom to actual size"}
                title={zoom > 1.001 ? "Back to fit (0)" : "Actual size (double-click the photo)"}
                onClick={() => (zoom > 1.001 ? setView(FIT_VIEW) : zoomBy(closeUpZoom()))}
              >
                {zoomLabel(stageNow, photoSize, view, dpr)}
              </button>
              <button type="button" className="viewer-zoom-btn" aria-label="Zoom in" title="Zoom in (+)" disabled={zoom >= maxZ - 0.001} onClick={() => zoomBy(ZOOM_STEP)}>
                <ZoomIn size={15} />
              </button>
            </div>
          )}

          {canTurn && (
            <button
              type="button"
              className="viewer-icon-btn"
              aria-label="Turn right"
              title="Turn right (Ctrl+R)"
              disabled={turnBusy}
              onClick={() => void turnPhoto("right")}
            >
              {turnBusy ? <Loader2 size={17} className="spin" /> : <RotateCw size={17} />}
            </button>
          )}

          {isDocumentView ? (
            <button
              type="button"
              className={`viewer-icon-btn${isPinned ? " is-pinned" : ""}`}
              aria-label={isPinned ? "Unpin document" : "Pin document"}
              aria-pressed={isPinned}
              title={isPinned ? "Unpin (P)" : "Pin to the top (P)"}
              onClick={() => {
                setIsPinned(!isPinned);
                onTogglePin?.(currentPhoto.id);
              }}
            >
              <Pin size={17} fill={isPinned ? "currentColor" : "none"} />
            </button>
          ) : (
            <button
              type="button"
              className={`viewer-icon-btn${isFavorite ? " is-favourite" : ""}`}
              aria-label={isFavorite ? "Remove from favourites" : "Add to favourites"}
              aria-pressed={isFavorite}
              title={isFavorite ? "Remove from favourites (F)" : "Add to favourites (F)"}
              onClick={() => {
                setIsFavorite(!isFavorite);
                onToggleFavorite?.(currentPhoto.id);
              }}
            >
              <Heart size={17} fill={isFavorite ? "currentColor" : "none"} />
            </button>
          )}

          {!isDocumentView && !isVideo && <ImproveMenu old={old} onTurn={canTurn ? (direction) => void turnPhoto(direction) : undefined} turnBusy={turnBusy} />}
          {isVideo && !isVaultItem && (
            <VideoImproveMenu width={currentPhoto.width} height={currentPhoto.height} busy={isEnhancing4K} onImprove={(target) => void handleEnhanceVideo(target)} />
          )}

          <div className="viewer-menu-anchor">
            <button
              type="button"
              className={`viewer-icon-btn${isDownloadMenuOpen ? " is-on" : ""}`}
              aria-label="Download"
              aria-haspopup="menu"
              aria-expanded={isDownloadMenuOpen}
              title="Download"
              onClick={() => setIsDownloadMenuOpen((v) => !v)}
            >
              <Download size={17} />
            </button>
            {isDownloadMenuOpen && (
              <>
                <div className="viewer-menu-backdrop" onClick={() => setIsDownloadMenuOpen(false)} />
                <div className="viewer-menu" role="menu" aria-label="Download">
                  <button
                    type="button"
                    role="menuitem"
                    onClick={() => {
                      setIsDownloadMenuOpen(false);
                      handleDownload("original");
                    }}
                  >
                    <Download size={15} />
                    <span>
                      <strong>{isVideo ? "Video" : "Photo"}</strong>
                      <small>The file as it is in your library</small>
                    </span>
                  </button>
                  {!isVideo && !isVaultItem && (
                    <button
                      type="button"
                      role="menuitem"
                      onClick={() => {
                        setIsDownloadMenuOpen(false);
                        handleDownload("studio_print");
                      }}
                    >
                      <Printer size={15} />
                      <span>
                        <strong>Print-ready copy</strong>
                        <small>300 dpi JPEG for prints and posters</small>
                      </span>
                    </button>
                  )}
                </div>
              </>
            )}
          </div>

          <button
            type="button"
            className={`viewer-icon-btn${showInfo ? " is-on" : ""}`}
            aria-label={showInfo ? "Hide details" : "Show details"}
            aria-pressed={showInfo}
            title="Details (I)"
            onClick={() => setShowInfo((v) => !v)}
          >
            <Info size={17} />
          </button>

          <div className="viewer-divider" />

          <button
            type="button"
            className="viewer-icon-btn viewer-trash"
            aria-label="Move to Trash"
            title="Move to Trash (Delete)"
            disabled={isDeleting}
            onClick={handleDelete}
          >
            {isDeleting ? <Loader2 size={17} className="spin" /> : <Trash2 size={17} />}
          </button>
          <button
            type="button"
            className={`viewer-icon-btn${isVaultItem ? "" : " viewer-vault"}`}
            aria-label={isVaultItem ? "Restore to library" : "Move to Vault"}
            title={isVaultItem ? "Restore to your library (L)" : "Move to Private Vault (L)"}
            onClick={handleToggleVault}
          >
            {isVaultItem ? <Unlock size={17} /> : <Lock size={17} strokeWidth={2.4} />}
          </button>
        </header>

        <ChoiceBar
          old={old}
          onChosen={(keepId, choice) => {
            if (keepId === null) {
              showToast("Couldn't save your choice. Please try again.", "warning");
              return;
            }
            showToast(
              choice === "keep_both"
                ? "Both kept. Both are in your library, side by side."
                : choice === "keep_improved"
                ? "Kept the improved photo. The original is in Trash for 30 days."
                : "Kept the original. The improved photo is in Trash for 30 days.",
              "success",
            );
            if (keepId !== currentPhoto.id) onShowVersion?.(keepId);
            onLibraryChanged?.();
          }}
        />

        <div className="viewer-stage" onWheel={isVideo ? undefined : handleWheel}>
          {currentIndex > 0 && (
            <button type="button" className="viewer-nav viewer-nav-prev" aria-label="Previous photo" title="Previous (←)" onClick={() => onNavigate(currentIndex - 1)}>
              <ChevronLeft size={22} strokeWidth={2.4} />
            </button>
          )}
          {currentIndex < photos.length - 1 && (
            <button type="button" className="viewer-nav viewer-nav-next" aria-label="Next photo" title="Next (→)" onClick={() => onNavigate(currentIndex + 1)}>
              <ChevronRight size={22} strokeWidth={2.4} />
            </button>
          )}
          <div className="viewer-media" ref={mediaRef}>
            {/* Instant Thumbnail Low-Res Backdrop while High-Res Loads (Photos only) */}
            {!isVideo && !isVaultItem && !isPreviewLoaded && !previewHasError && (
              <img
                src={thumbnailUrl}
                alt={title}
                style={{
                  maxWidth: "92%",
                  maxHeight: "88%",
                  objectFit: "contain",
                  filter: "blur(8px)",
                  opacity: 0.6,
                  position: "absolute",
                }}
              />
            )}

            {/* If photo is encrypted and Vault is locked (or stream returned 401 error) */}
            {isVaultItem && (!isVaultUnlocked || previewHasError) ? (
              <div
                style={{
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  justifyContent: "center",
                  padding: "44px 36px",
                  borderRadius: "var(--radius-lg)",
                  backgroundColor: "var(--glass-surface)",
                  backdropFilter: "blur(24px)",
                  WebkitBackdropFilter: "blur(24px)",
                  border: "1px solid var(--glass-border)",
                  boxShadow: "var(--glass-shadow)",
                  maxWidth: "460px",
                  textAlign: "center",
                  zIndex: 15,
                  animation: "fadeIn 0.2s ease",
                }}
              >
                <div
                  style={{
                    width: "68px",
                    height: "68px",
                    borderRadius: "var(--radius-full)",
                    backgroundColor: "color-mix(in srgb, var(--accent-ink) 12%, transparent)",
                    border: "1px solid color-mix(in srgb, var(--accent-ink) 30%, transparent)",
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "center",
                    marginBottom: "20px",
                    color: "var(--accent-primary)",
                    boxShadow: "0 0 20px color-mix(in srgb, var(--accent-ink) 20%, transparent)",
                  }}
                >
                  <Lock size={32} />
                </div>
                <h3
                  style={{
                    fontSize: "20px",
                    fontWeight: 800,
                    letterSpacing: "-0.02em",
                    color: "var(--text-primary)",
                    margin: "0 0 8px 0",
                    fontFamily: "var(--font-sans)",
                  }}
                >
                  Encrypted Private Asset
                </h3>
                <p
                  style={{
                    fontSize: "13px",
                    lineHeight: "1.5",
                    color: "var(--text-secondary)",
                    margin: "0 0 24px 0",
                  }}
                >
                  {!isVaultConfigured 
                    ? "This photo is encrypted on-device. Set up your Private Vault to authenticate and view or restore this asset."
                    : "This photo is protected by on-device encryption. Enter your PIN or Master Password to view or restore this photo."}
                </p>
                <div style={{ display: "flex", alignItems: "center", gap: "10px" }}>
                  <button
                    type="button"
                    onClick={() => {
                      if (!isVaultConfigured) {
                        useAppStore.getState().setActiveTab("vault");
                        onClose();
                        return;
                      }
                      if (onUnlockRequest) {
                        onUnlockRequest();
                      } else {
                        showToast("Please open the Vault tab to unlock.", "info");
                      }
                    }}
                    className="clickable"
                    style={{
                      padding: "10px 22px",
                      borderRadius: "var(--radius-full)",
                      backgroundColor: "var(--accent-fill)",
                      border: "none",
                      color: "var(--on-accent)",
                      fontSize: "13px",
                      fontWeight: 700,
                      cursor: "pointer",
                      display: "flex",
                      alignItems: "center",
                      gap: "7px",
                      boxShadow: "0 4px 14px color-mix(in srgb, var(--accent-ink) 40%, transparent)",
                    }}
                  >
                    <Unlock size={15} />
                    <span>{!isVaultConfigured ? "Set Up Vault" : "Unlock Vault"}</span>
                  </button>
                  <button
                    type="button"
                    onClick={handleToggleVault}
                    className="clickable"
                    style={{
                      padding: "10px 20px",
                      borderRadius: "var(--radius-full)",
                      backgroundColor: "var(--glass-pill-bg)",
                      border: "1px solid var(--glass-pill-border)",
                      color: "var(--text-primary)",
                      fontSize: "13px",
                      fontWeight: 600,
                      cursor: "pointer",
                    }}
                  >
                    <span>Restore Photo</span>
                  </button>
                </div>
              </div>
            ) : currentPhoto.mime_type?.startsWith("video/") ? (
              <div
                style={{
                  position: "relative",
                  maxWidth: "94%",
                  maxHeight: "100%",
                  width: "100%",
                  height: "100%",
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  justifyContent: "center",
                  gap: "10px",
                }}
              >
                {/* Temporary Volume HUD Pill Overlay */}
                {showVolumeHud && (
                  <div
                    style={{
                      position: "absolute",
                      top: "16px",
                      zIndex: 30,
                      display: "flex",
                      alignItems: "center",
                      gap: "8px",
                      padding: "7px 16px",
                      borderRadius: "var(--radius-full)",
                      backgroundColor: "var(--glass-surface)",
                      border: "1px solid var(--glass-border)",
                      backdropFilter: "blur(20px)",
                      WebkitBackdropFilter: "blur(20px)",
                      boxShadow: "var(--glass-shadow)",
                      color: "var(--text-primary)",
                      fontSize: "12px",
                      fontWeight: 700,
                      pointerEvents: "none",
                      animation: "fadeIn 0.15s ease",
                    }}
                  >
                    {isMuted || volumeBoost === 0 ? (
                      <VolumeX size={16} style={{ color: "var(--text-muted)" }} />
                    ) : volumeBoost > 100 ? (
                      <Zap size={16} style={{ color: "#fbbf24" }} />
                    ) : volumeBoost > 50 ? (
                      <Volume2 size={16} style={{ color: "var(--accent-primary)" }} />
                    ) : (
                      <Volume1 size={16} style={{ color: "var(--accent-primary)" }} />
                    )}
                    <span>
                      {isMuted ? "Audio Muted" : `Volume: ${volumeBoost}%`}
                    </span>
                    {volumeBoost > 100 && !isMuted && (
                      <span
                        style={{
                          fontSize: "10px",
                          fontWeight: 800,
                          textTransform: "uppercase",
                          letterSpacing: "0.05em",
                          color: "#fbbf24",
                          backgroundColor: "rgba(251, 191, 36, 0.15)",
                          padding: "2px 6px",
                          borderRadius: "var(--radius-full)",
                          border: "1px solid rgba(251, 191, 36, 0.3)",
                        }}
                      >
                        ⚡ Boost Active
                      </span>
                    )}
                  </div>
                )}

                <video
                  key={`${currentPhoto.id}_${videoVersion}`}
                  ref={(el) => {
                    videoElementRef.current = el;
                    if (el) {
                      connectVideoToPreamp(el);
                    }
                  }}
                  src={videoStreamUrl}
                  poster={thumbnailUrl}
                  // CORS-enabled for the Web Audio preamp, *with* the engine's session
                  // cookie: "anonymous" sends no cookie, so the engine answered 403 (H6).
                  crossOrigin="use-credentials"
                  controls
                  playsInline
                  preload="auto"
                  autoPlay={false}
                  onPlay={() => {
                    ensureAudioContext();
                    if (videoElementRef.current) {
                      connectVideoToPreamp(videoElementRef.current);
                    }
                  }}
                  onLoadedMetadata={() => setIsPreviewLoaded(true)}
                  onLoadedData={() => setIsPreviewLoaded(true)}
                  onCanPlay={() => setIsPreviewLoaded(true)}
                  onError={(e) => {
                    const videoEl = e.currentTarget;
                    console.warn("Video stream error for photo", currentPhoto.id, videoEl.error);
                    setPreviewHasError(true);
                    setIsPreviewLoaded(true);
                  }}
                  style={{
                    maxWidth: "100%",
                    maxHeight: "calc(100vh - 240px)",
                    borderRadius: "var(--radius-md)",
                    boxShadow: "var(--shadow-lightbox)",
                    backgroundColor: "#000000",
                    outline: "none",
                  }}
                />

                {/* Floating VLC-Style Audio Pre-Amp Booster Island */}
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    gap: "12px",
                    padding: "6px 14px",
                    borderRadius: "var(--radius-full)",
                    backgroundColor: "var(--glass-surface)",
                    border: "1px solid var(--glass-border)",
                    backdropFilter: "blur(24px)",
                    WebkitBackdropFilter: "blur(24px)",
                    boxShadow: "var(--glass-shadow)",
                    width: "100%",
                    maxWidth: "500px",
                    zIndex: 10,
                  }}
                >
                  {/* Mute / Unmute Button */}
                  <button
                    type="button"
                    onClick={toggleMute}
                    className="clickable"
                    title={isMuted ? "Unmute (M)" : "Mute (M)"}
                    style={{
                      background: "transparent",
                      border: "none",
                      color: isMuted ? "var(--text-muted)" : volumeBoost > 100 ? "#fbbf24" : "var(--accent-primary)",
                      display: "flex",
                      alignItems: "center",
                      cursor: "pointer",
                      padding: "4px",
                      borderRadius: "var(--radius-full)",
                      transition: "color 0.15s ease",
                    }}
                  >
                    {isMuted || volumeBoost === 0 ? (
                      <VolumeX size={17} />
                    ) : volumeBoost > 100 ? (
                      <Zap size={17} />
                    ) : volumeBoost > 50 ? (
                      <Volume2 size={17} />
                    ) : (
                      <Volume1 size={17} />
                    )}
                  </button>

                  {/* Range Slider (0 to 200%) */}
                  <div style={{ flex: 1, display: "flex", alignItems: "center", gap: "8px" }}>
                    <input
                      type="range"
                      min={0}
                      max={200}
                      step={1}
                      value={isMuted ? 0 : volumeBoost}
                      onChange={(e) => {
                        const val = Number(e.target.value);
                        applyVolume(val, false);
                      }}
                      style={{
                        flex: 1,
                        cursor: "pointer",
                        accentColor: volumeBoost > 100 ? "#f59e0b" : "var(--accent-primary)",
                        height: "5px",
                      }}
                      title={`Audio Pre-Amp Gain: ${volumeBoost}% (Up to 200% VLC-style boost)`}
                    />
                    <span
                      style={{
                        fontSize: "11px",
                        fontWeight: 700,
                        fontFamily: "var(--font-mono, monospace)",
                        minWidth: "38px",
                        textAlign: "right",
                        color: isMuted ? "var(--text-muted)" : volumeBoost > 100 ? "#fbbf24" : "var(--text-primary)",
                      }}
                    >
                      {isMuted ? "0%" : `${volumeBoost}%`}
                    </span>
                  </div>

                  {/* Preset Pills */}
                  <div style={{ display: "flex", alignItems: "center", gap: "5px" }}>
                    {[
                      { label: "100%", value: 100 },
                      { label: "150%", value: 150 },
                      { label: "200% ⚡", value: 200 },
                    ].map((preset) => {
                      const isActive = !isMuted && volumeBoost === preset.value;
                      return (
                        <button
                          key={preset.value}
                          type="button"
                          onClick={() => applyVolume(preset.value, false)}
                          className="clickable"
                          title={`Set audio gain to ${preset.value}%`}
                          style={{
                            padding: "3px 8px",
                            borderRadius: "var(--radius-full)",
                            backgroundColor: isActive
                              ? (preset.value > 100 ? "rgba(251, 191, 36, 0.2)" : "color-mix(in srgb, var(--accent-ink) 20%, transparent)")
                              : "var(--glass-pill-bg)",
                            border: isActive
                              ? (preset.value > 100 ? "1px solid rgba(251, 191, 36, 0.5)" : "1px solid color-mix(in srgb, var(--accent-ink) 50%, transparent)")
                              : "1px solid var(--glass-border)",
                            color: isActive
                              ? (preset.value > 100 ? "#fbbf24" : "var(--accent-primary)")
                              : "var(--text-secondary)",
                            fontSize: "10px",
                            fontWeight: 700,
                            cursor: "pointer",
                            transition: "all 0.15s ease",
                          }}
                        >
                          {preset.label}
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            ) : (
              // T44: the photo's layer covers the whole stage, so a zoomed photo fills the viewer.
              <div className="viewer-zoom-layer" onWheel={handleWheel}>
                {sharpenOnScreen && (
                  // T40: a light unsharp mask while the photo is shown bigger than its own pixels
                  // (the screen side of the owner's chosen look); sized to how much it is enlarged.
                  <svg className="viewer-sharpen-defs" aria-hidden="true" focusable="false">
                    <filter id="viewer-sharpen" colorInterpolationFilters="sRGB">
                      <feGaussianBlur in="SourceGraphic" stdDeviation={sharpenRadius} result="soft" />
                      <feComposite in="SourceGraphic" in2="soft" operator="arithmetic" k1={0} k2={1 + SHARPEN_AMOUNT} k3={-SHARPEN_AMOUNT} k4={0} />
                    </filter>
                  </svg>
                )}
                {!isPreviewLoaded && (
                  // The grid's thumbnail (already cached) shows at once while the photo loads.
                  <img
                    src={thumbnailUrl}
                    alt=""
                    aria-hidden="true"
                    data-testid="viewer-placeholder"
                    draggable={false}
                    style={{ ...photoBox, objectFit: "cover", borderRadius: zoom > 1.001 ? 0 : "10px", userSelect: "none" }}
                  />
                )}
                <img
                  src={previewHasError ? thumbnailUrl : primaryImageUrl}
                  alt={title}
                  decoding="async"
                  onLoad={(e) => {
                    const img = e.currentTarget;
                    if (img.naturalWidth && img.naturalHeight) setNaturalSize({ w: img.naturalWidth, h: img.naturalHeight });
                    setIsPreviewLoaded(true);
                  }}
                  onError={() => {
                    setPreviewHasError(true);
                    setIsPreviewLoaded(true);
                  }}
                  onMouseDown={handleMouseDown}
                  onDoubleClick={handleImageDoubleClick}
                  draggable={false}
                  style={{
                    ...photoBox,
                    objectFit: "fill",
                    filter: sharpenOnScreen ? "url(#viewer-sharpen)" : undefined,
                    transition: isDragging ? "opacity 0.25s ease" : "left 0.1s ease-out, top 0.1s ease-out, width 0.1s ease-out, height 0.1s ease-out, opacity 0.25s ease",
                    // Until it has loaded it sits invisibly over the thumbnail, then fades in.
                    opacity: isPreviewLoaded ? 1 : 0,
                    borderRadius: zoom > 1.001 ? 0 : "10px",
                    cursor: zoom > 1.001 ? (isDragging ? "grabbing" : "grab") : "zoom-in",
                    userSelect: "none",
                  }}
                />
              </div>
            )}

            {/* Loading Spinner (videos; a photo shows its thumbnail at once instead) */}
            {!isPreviewLoaded && isVideo && (
              <div 
                style={{
                  position: "absolute",
                  display: "flex",
                  alignItems: "center",
                  gap: "8px",
                  padding: "8px 16px",
                  borderRadius: "var(--radius-full)",
                  backgroundColor: "var(--glass-surface)",
                  border: "1px solid var(--glass-border)",
                  color: "var(--text-primary)",
                  fontSize: "12px",
                  backdropFilter: "blur(16px)",
                  WebkitBackdropFilter: "blur(16px)",
                  boxShadow: "var(--glass-shadow)",
                  pointerEvents: "none",
                }}
              >
                <Loader2 size={16} className="spin" style={{ color: "var(--accent-primary)" }} />
                {isVideo
                  ? (isCompleted ? "Loading High-Definition Video..." : "Loading Video...")
                  : (isCompleted ? "Loading Enhanced Photo..." : "Loading Original Photo...")}
              </div>
            )}

            {/* Video Load Error Overlay with Retry */}
            {isVideo && previewHasError && (
              <div 
                style={{
                  position: "absolute",
                  display: "flex",
                  flexDirection: "column",
                  alignItems: "center",
                  gap: "8px",
                  padding: "20px 28px",
                  borderRadius: "var(--radius-lg)",
                  backgroundColor: "rgba(14, 16, 23, 0.92)",
                  border: "1px solid var(--glass-border)",
                  color: "var(--text-primary)",
                  fontSize: "12px",
                  backdropFilter: "blur(24px)",
                  WebkitBackdropFilter: "blur(24px)",
                  boxShadow: "var(--glass-shadow)",
                  maxWidth: "380px",
                  textAlign: "center",
                }}
              >
                <span style={{ fontWeight: 700, fontSize: "14px", color: "var(--accent-warning, #f59e0b)" }}>
                  Preparing Web Video
                </span>
                <span style={{ fontSize: "12px", color: "var(--text-secondary)", lineHeight: 1.5 }}>
                  This video is being prepared for web streaming. Click below to refresh playback.
                </span>
                <button
                  type="button"
                  onClick={() => {
                    setPreviewHasError(false);
                    setIsPreviewLoaded(false);
                    setVideoVersion((v) => v + 1);
                  }}
                  className="clickable"
                  style={{
                    marginTop: "10px",
                    padding: "7px 18px",
                    borderRadius: "var(--radius-full)",
                    backgroundColor: "var(--accent-fill)",
                    border: "none",
                    color: "var(--on-accent)",
                    fontSize: "12px",
                    fontWeight: 600,
                    cursor: "pointer",
                    boxShadow: "0 2px 10px color-mix(in srgb, var(--accent-ink) 30%, transparent)",
                  }}
                >
                  Retry Playback
                </button>
              </div>
            )}
          </div>
          {old.reviewUrl && (
            <BeforeAfter
              before={primaryImageUrl}
              after={old.reviewUrl}
              intensity={old.intensity}
              faces={old.job?.faces}
              facesOff={old.facesOff}
              onToggleFace={old.toggleFace}
              marks={old.showMarks ? marks : null}
              labels={old.redoOf !== null ? tryAgainLabels(old.options?.again?.style ?? null, old.job?.kind === "colour" ? old.style : null) : undefined}
            />
          )}
        </div>

        {filmIndexes.length > 0 && (
          <nav className="viewer-film" aria-label="Nearby photos">
            {filmIndexes.map((i) => {
              const item = photos[i];
              const isCurrent = i === currentIndex;
              return (
                <button
                  key={item.id}
                  type="button"
                  className={`viewer-film-item${isCurrent ? " is-current" : ""}`}
                  aria-label={`Open ${viewerTitle(item)}, ${i + 1} of ${photos.length}`}
                  aria-current={isCurrent ? "true" : undefined}
                  onClick={() => !isCurrent && onNavigate(i)}
                >
                  <img src={getThumbnailUrl(item.id, item.is_encrypted)} alt="" loading="lazy" draggable={false} />
                  {item.mime_type?.startsWith("video/") && (
                    <span className="viewer-film-play">
                      <Play size={9} fill="currentColor" />
                    </span>
                  )}
                </button>
              );
            })}
          </nav>
        )}
      </div>

      {swap && (
        <div className="viewer-swap" role="status">
          <Check size={18} strokeWidth={2.6} aria-hidden="true" />
          <span>Using the new one. The earlier one is in Trash for 30 days.</span>
          <button type="button" onClick={() => void undoSwap()}>
            Undo
          </button>
        </div>
      )}

      {old.panelOpen && (
        <OldPhotoPanel
          old={old}
          onError={(message) => showToast(message, "warning")}
          onKept={(choice, newId) => {
            if (choice === "discard") return;
            onLibraryChanged?.();
            if (choice === "use_new") {
              // T14: the new copy takes the current one's place; Undo swaps them back.
              if (newId !== null) {
                setSwap({ newId, oldId: currentPhoto.id });
                onShowVersion?.(newId);
              }
            } else if (choice === "replace") {
              showToast("Replaced. The original is in Trash for 30 days.", "success");
              onClose();
            } else {
              showToast("Kept. The improved photo is next to the original.", "success");
            }
          }}
        />
      )}

      {old.touchUpOpen && old.reviewUrl && (
        <TouchUpEditor
          resultUrl={old.reviewUrl}
          marks={marks}
          busy={old.busy}
          onApply={(png) => void old.touchUp(png).catch(() => showToast("Couldn't touch up. Please try again.", "warning"))}
          onCancel={() => old.setTouchUpOpen(false)}
        />
      )}

      {old.modelPrompt && (
        <ModelDialog
          prompt={old.modelPrompt}
          progress={old.download}
          onDownload={() => void old.downloadModels()}
          onCancelDownload={() => void old.cancelDownload()}
          onClose={old.closeModelPrompt}
        />
      )}

      {showInfo && !old.panelOpen && (
        <ViewerDetails
          photo={currentPhoto}
          context={context}
          theme={appTheme}
          isVideo={isVideo}
          isVaultItem={isVaultItem}
          chipLabel={chip?.label}
          isEnhancing4K={isEnhancing4K}
          isCopied={isCopied}
          onClose={() => setShowInfo(false)}
          onDownloadPrint={() => handleDownload("studio_print")}
          onEnhanceVideo={() => void handleEnhanceVideo(2160)}
          onCopyPath={copyStoragePath}
          onOpenPerson={(id) => openInSection("people", id)}
          onOpenAlbum={(id) => openInSection("albums", id)}
          onChangeSize={isDocumentView ? undefined : (size) => void changeSize(size)}
          sizeBusy={sizeBusy}
        />
      )}
    </div>
  );
};
