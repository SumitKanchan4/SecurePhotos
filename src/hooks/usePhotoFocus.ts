/**
 * Where to aim when a photo is cropped (T59, owner 2026-12-05): album covers, story covers,
 * collage ideas and Dashboard tiles fill boxes of another shape than the photo, and cropping
 * from the centre cut heads off tall photos. The engine works out a focus point for every photo
 * with faces (GET /api/photos/focus); a cropped <img> uses it as its `object-position`, which keeps
 * that point inside the crop at the same relative place.
 *
 * The points are loaded once and kept for every screen; they are loaded again when they are older
 * than half a minute (faces are found in the background after an import) and when photos change
 * (a turn moves the faces).
 */
import { useEffect } from "react";
import { create } from "zustand";
import { apiFetch } from "../services/api";
import type { FocusPoints } from "../utils/photoFocus";

interface FocusState {
  points: FocusPoints;
  loadedAt: number;
  loading: boolean;
}

const useFocusStore = create<FocusState>(() => ({ points: {}, loadedAt: 0, loading: false }));

const STALE_MS = 30_000;

/** Loads the focus points from the engine (one request at a time). */
export async function refreshPhotoFocus(): Promise<void> {
  if (useFocusStore.getState().loading) return;
  useFocusStore.setState({ loading: true });
  try {
    const res = await apiFetch("/api/photos/focus");
    if (res.ok) {
      const data: { points?: [number, number, number][] } = await res.json();
      const points: FocusPoints = {};
      for (const [id, x, y] of data.points ?? []) points[id] = [x, y];
      useFocusStore.setState({ points, loadedAt: Date.now() });
    }
  } catch {
    /* Keep the points we have; crops lean to the top meanwhile. */
  } finally {
    useFocusStore.setState({ loading: false });
  }
}

/** The focus points, loaded when stale and again whenever photos change. */
export function usePhotoFocus(): FocusPoints {
  const points = useFocusStore((s) => s.points);
  useEffect(() => {
    if (Date.now() - useFocusStore.getState().loadedAt > STALE_MS) void refreshPhotoFocus();
    const onChange = () => void refreshPhotoFocus();
    window.addEventListener("photos-changed", onChange);
    return () => window.removeEventListener("photos-changed", onChange);
  }, []);
  return points;
}

/** Tests only: forget the loaded points. */
export function resetPhotoFocus(): void {
  useFocusStore.setState({ points: {}, loadedAt: 0, loading: false });
}
