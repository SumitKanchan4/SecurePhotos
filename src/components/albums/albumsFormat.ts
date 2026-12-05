/**
 * Albums helpers (redesign R7d). Pure functions, unit-tested.
 */
import type { AlbumItem, PhotoItem } from "../../types";

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export function plural(n: number, one: string, many = `${one}s`): string {
  return `${n.toLocaleString()} ${n === 1 ? one : many}`;
}

/** Reads the date part of a stored timestamp ("2026-11-08 09:00:00" or ISO) without time-zone shifts. */
function parseDay(value?: string | null): { y: number; m: number; d: number } | null {
  const match = value ? /^(\d{4})-(\d{2})-(\d{2})/.exec(value) : null;
  if (!match) return null;
  return { y: Number(match[1]), m: Number(match[2]) - 1, d: Number(match[3]) };
}

/** "Nov 2026", "Oct – Dec 2025" or "Dec 2024 – Jan 2025". */
export function monthSpan(first?: string | null, last?: string | null): string {
  const a = parseDay(first);
  const b = parseDay(last) ?? a;
  if (!a || !b) return "";
  if (a.y === b.y && a.m === b.m) return `${MONTHS[a.m]} ${a.y}`;
  if (a.y === b.y) return `${MONTHS[a.m]} – ${MONTHS[b.m]} ${a.y}`;
  return `${MONTHS[a.m]} ${a.y} – ${MONTHS[b.m]} ${b.y}`;
}

/** "12 Nov 2026", "8–12 Nov 2026", "28 Oct – 3 Nov 2026" or "28 Dec 2024 – 3 Jan 2025". */
export function daySpan(first?: string | null, last?: string | null): string {
  const a = parseDay(first);
  const b = parseDay(last) ?? a;
  if (!a || !b) return "";
  if (a.y === b.y && a.m === b.m && a.d === b.d) return `${a.d} ${MONTHS[a.m]} ${a.y}`;
  if (a.y === b.y && a.m === b.m) return `${a.d}–${b.d} ${MONTHS[a.m]} ${a.y}`;
  if (a.y === b.y) return `${a.d} ${MONTHS[a.m]} – ${b.d} ${MONTHS[b.m]} ${a.y}`;
  return `${a.d} ${MONTHS[a.m]} ${a.y} – ${b.d} ${MONTHS[b.m]} ${b.y}`;
}

/** Under an album cover: "86 photos · Nov 2026", or "Empty". */
export function albumMeta(album: Pick<AlbumItem, "photo_count" | "first_taken_at" | "last_taken_at">): string {
  const count = album.photo_count ?? 0;
  if (count === 0) return "Empty";
  const when = monthSpan(album.first_taken_at, album.last_taken_at);
  return when ? `${plural(count, "photo")} · ${when}` : plural(count, "photo");
}

/** On the album page: "86 photos · 8–12 Nov 2026" from the photos themselves. */
export function albumPageMeta(photos: Pick<PhotoItem, "taken_at">[]): string {
  if (photos.length === 0) return "Empty";
  const days = photos.map((p) => p.taken_at).filter((t): t is string => !!parseDay(t)).sort();
  const when = days.length ? daySpan(days[0], days[days.length - 1]) : "";
  return when ? `${plural(photos.length, "photo")} · ${when}` : plural(photos.length, "photo");
}

/** The automatic "Collages" album is listed under "Made for you", not with your own albums. */
export function isCollagesAlbum(album: Pick<AlbumItem, "name">): boolean {
  return album.name.trim().toLowerCase() === "collages";
}

/** The album import strip while it runs (T56): "Adding 12 of 43". */
export function albumImportLine(p: { completed: number; total: number; stopping?: boolean; waiting?: boolean }): string {
  if (p.waiting) return "Waiting for another import to finish…";
  if (p.stopping) return "Stopping after this file…";
  if (p.total <= 0) return "Getting ready…";
  return `Adding ${Math.min(p.completed, p.total).toLocaleString()} of ${p.total.toLocaleString()}`;
}

export interface AlbumImportSummary {
  headline: string;
  /** Short extra facts, shown after the headline ("2 were already in your library"). */
  details: string[];
  tone: "success" | "info" | "warning";
}

/** What the strip says once an import into an album has ended (T56). */
export function albumImportSummary(
  r: { imported: number; skipped: number; failed: number; cancelled?: boolean; album_linked_count?: number },
  albumName: string,
): AlbumImportSummary {
  const added = r.album_linked_count ?? r.imported;
  const details: string[] = [];
  if (r.skipped) details.push(`${r.skipped.toLocaleString()} ${r.skipped === 1 ? "was" : "were"} already in your library, so ${r.skipped === 1 ? "it wasn't" : "they weren't"} copied again`);
  if (r.failed) details.push(`${r.failed.toLocaleString()} couldn't be read`);
  if (r.cancelled) return { headline: `Stopped. Added ${plural(added, "item")} to ${albumName}`, details, tone: "info" };
  if (added > 0) return { headline: `Added ${plural(added, "item")} to ${albumName}`, details, tone: r.failed ? "warning" : "success" };
  if (r.failed && !r.skipped) return { headline: "Nothing was added", details: [`${plural(r.failed, "file")} couldn't be read. Check that they open on this computer`], tone: "warning" };
  return { headline: `Everything you chose is already in ${albumName}`, details: r.failed ? [`${r.failed.toLocaleString()} couldn't be read`] : [], tone: "info" };
}

/** Albums whose name contains the search text (case-insensitive). */
export function filterAlbums<T extends Pick<AlbumItem, "name">>(albums: T[], query: string): T[] {
  const q = query.trim().toLowerCase();
  return q ? albums.filter((a) => a.name.toLowerCase().includes(q)) : albums;
}
