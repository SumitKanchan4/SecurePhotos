/**
 * Turning several photos at once from a selection bar (T58, owner 2026-12-05). The turn is
 * remembered in the library; the files aren't changed. Videos and vault items aren't turned.
 */
import { apiFetch, notePhotoTurned } from "../../services/api";

export type TurnDirection = "left" | "right";

export interface TurnOutcome {
  turned: number;
  skipped: number;
}

/** Turns the photos a quarter and marks their pictures as changed; throws if the engine refuses. */
export async function turnPhotos(photoIds: number[], direction: TurnDirection): Promise<TurnOutcome> {
  const res = await apiFetch("/api/photos/batch-turn", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ photo_ids: photoIds, direction }),
  });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data: { turned?: { id: number }[]; skipped?: number } = await res.json();
  const turned = data.turned ?? [];
  turned.forEach((t) => notePhotoTurned(t.id));
  if (turned.length) window.dispatchEvent(new CustomEvent("photos-changed", { detail: { action: "turned", photoIds: turned.map((t) => t.id) } }));
  return { turned: turned.length, skipped: data.skipped ?? 0 };
}

/** "Turned 3 photos to the right." plus what couldn't be turned. */
export function turnMessage(outcome: TurnOutcome, direction: TurnDirection): { text: string; tone: "success" | "info" | "warning" } {
  const side = direction === "left" ? "left" : "right";
  const skippedNote = outcome.skipped
    ? ` ${outcome.skipped} ${outcome.skipped === 1 ? "item wasn't" : "weren't"} turned: videos and vault items can't be.`
    : "";
  if (!outcome.turned) return { text: `Nothing was turned.${skippedNote}`, tone: "warning" };
  const what = outcome.turned === 1 ? "1 photo" : `${outcome.turned.toLocaleString()} photos`;
  return { text: `Turned ${what} to the ${side}.${skippedNote}`, tone: outcome.skipped ? "info" : "success" };
}
