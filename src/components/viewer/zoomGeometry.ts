/**
 * Zoom and pan in the viewer, like Windows Photos (T44, owner 2026-11-29): a zoomed photo fills
 * the whole viewer, zooming keeps the point under the mouse in place, panning stops at the photo's
 * edges, and the percentage is of the photo's real pixels (100% = one photo pixel per screen pixel).
 * Pure functions on numbers; the viewer measures its stage and applies the result.
 */

export interface Size {
  w: number;
  h: number;
}

/** ``z``: 1 = the whole photo fits. ``cx``/``cy``: the point of the photo (0..1 of its width and
 *  height) shown at the centre of the stage. */
export interface ZoomView {
  z: number;
  cx: number;
  cy: number;
}

export const FIT_VIEW: ZoomView = { z: 1, cx: 0.5, cy: 0.5 };
/** At Fit the photo leaves a little room around it, as before (94% wide, 90% high). */
const FIT_W = 0.94;
const FIT_H = 0.9;
/** Zooming in goes at least to 4x Fit, and further for big photos, up to 200% of their pixels. */
const MIN_MAX_Z = 4;
const MAX_REAL = 2;

/** Screen (CSS) pixels per photo pixel at Fit. Small photos are enlarged to fill the screen too,
 *  as the viewer always did (the viewer sharpens them while it does, T40). */
export function fitScale(stage: Size, photo: Size): number {
  if (stage.w <= 0 || stage.h <= 0 || photo.w <= 0 || photo.h <= 0) return 1;
  return Math.min((stage.w * FIT_W) / photo.w, (stage.h * FIT_H) / photo.h);
}

/** Where the photo goes: its size on screen and its top-left corner in the stage (CSS px). */
export function layout(stage: Size, photo: Size, view: ZoomView): { width: number; height: number; left: number; top: number } {
  const scale = fitScale(stage, photo) * view.z;
  const width = photo.w * scale;
  const height = photo.h * scale;
  return { width, height, left: stage.w / 2 - view.cx * width, top: stage.h / 2 - view.cy * height };
}

/** Keeps the photo covering the stage where it is bigger than it (no empty space past an edge)
 *  and centred where it is smaller. */
export function clampView(stage: Size, photo: Size, view: ZoomView): ZoomView {
  const { width, height } = layout(stage, photo, view);
  const clampAxis = (c: number, shown: number, room: number) => {
    if (shown <= room) return 0.5;
    const half = room / 2 / shown;
    return Math.min(1 - half, Math.max(half, c));
  };
  return { z: view.z, cx: clampAxis(view.cx, width, stage.w), cy: clampAxis(view.cy, height, stage.h) };
}

/** The real-pixel scale (screen pixels per photo pixel; 1 = 100%). */
export function realScale(stage: Size, photo: Size, view: ZoomView, dpr: number): number {
  return fitScale(stage, photo) * view.z * dpr;
}

/** The zoom that shows the photo at ``real`` (1 = 100%). */
export function zoomForReal(stage: Size, photo: Size, real: number, dpr: number): number {
  return real / (fitScale(stage, photo) * dpr);
}

export function maxZoom(stage: Size, photo: Size, dpr: number): number {
  return Math.max(MIN_MAX_Z, zoomForReal(stage, photo, MAX_REAL, dpr));
}

/** Zooms to ``z`` keeping the photo point under ``point`` (stage CSS px) where it is. */
export function zoomAt(stage: Size, photo: Size, view: ZoomView, z: number, point: { x: number; y: number }, dpr = 1): ZoomView {
  const next = Math.min(maxZoom(stage, photo, dpr), Math.max(1, z));
  if (next <= 1) return FIT_VIEW;
  const before = layout(stage, photo, view);
  const px = (point.x - before.left) / before.width;
  const py = (point.y - before.top) / before.height;
  const scale = fitScale(stage, photo) * next;
  const width = photo.w * scale;
  const height = photo.h * scale;
  // Solve left/top so (px, py) stays under the point, then express it as the centre.
  const cx = px - (point.x - stage.w / 2) / width;
  const cy = py - (point.y - stage.h / 2) / height;
  return clampView(stage, photo, { z: next, cx, cy });
}

/** Moves the view by a drag of ``dx``/``dy`` screen pixels. */
export function panBy(stage: Size, photo: Size, view: ZoomView, dx: number, dy: number): ZoomView {
  const { width, height } = layout(stage, photo, view);
  return clampView(stage, photo, { z: view.z, cx: view.cx - dx / width, cy: view.cy - dy / height });
}

/** The zoom label: "Fit", or the percentage of the photo's real pixels. */
export function zoomLabel(stage: Size, photo: Size, view: ZoomView, dpr: number): string {
  if (view.z <= 1.001) return "Fit";
  return `${Math.round(realScale(stage, photo, view, dpr) * 100)}%`;
}
