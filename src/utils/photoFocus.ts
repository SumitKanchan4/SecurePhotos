/**
 * Cropping around faces (T59). Pure helpers, unit-tested; the points come from `usePhotoFocus`.
 */

/** Photo id -> [x, y], each 0 to 1, for photos with faces. */
export type FocusPoints = Record<number, [number, number]>;

/** A photo without faces leans a little to its upper part, where heads usually are. */
export const DEFAULT_FOCUS: [number, number] = [0.5, 0.4];

/** The CSS `object-position` for a cropped photo: its faces, or a little above the middle. */
export function focusPosition(points: FocusPoints, photoId: number | null | undefined): string {
  const [x, y] = (photoId != null && points[photoId]) || DEFAULT_FOCUS;
  const pct = (v: number) => `${(Math.min(1, Math.max(0, v)) * 100).toFixed(1)}%`;
  return `${pct(x)} ${pct(y)}`;
}

/** The inline style for a cropped <img>. */
export function focusStyle(points: FocusPoints, photoId: number | null | undefined): { objectPosition: string } {
  return { objectPosition: focusPosition(points, photoId) };
}
