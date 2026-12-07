/**
 * Dashboard › Already imported (T62, owner 2026-12-07): the words for the card and its question.
 * Files already imported that are still in their old folders can be moved to the Recycle Bin
 * (or deleted permanently). The engine checks each file first; see engine/services/source_cleanup.py.
 */
import { formatSize as formatBytes, plural } from "./dashFormat";

/** A size that never breaks between the number and its unit ("1.2 MB"). */
function formatSize(bytes: number): string {
  return formatBytes(bytes).replace(" ", " ");
}

export interface ImportedDrive {
  /** "C:" */
  drive: string;
  root: string;
  count: number;
  bytes: number;
  /** Files deleted on this drive go to the Recycle Bin (memory cards and USB sticks have none). */
  bin: boolean;
  /** Room left in its Recycle Bin; null without one. */
  room_bytes: number | null;
  fits: boolean;
}

export interface ImportedCheck {
  count: number;
  bytes: number;
  /** Changed since they were imported: left alone. */
  changed: number;
  gone: number;
  /** In OneDrive or another cloud folder: left alone. */
  cloud: number;
  /** Couldn't be checked (unreadable, being changed, or the library's copy is missing). */
  skipped: number;
  folders: { folder: string; count: number }[];
  more_folders: number;
  drives: ImportedDrive[];
}

export interface ImportedFinished {
  recycled: number;
  recycled_bytes: number;
  deleted: number;
  deleted_bytes: number;
  failed: number;
}

export interface ImportedFilesState {
  phase: "idle" | "checking" | "checked" | "removing" | "done";
  done: number;
  total: number;
  result: ImportedCheck | null;
  finished: ImportedFinished | null;
  error: string | null;
}

/** /api/imported-files: the card's numbers and the check or removal as it goes. */
export interface ImportedFilesSummary extends ImportedFilesState {
  count: number;
  bytes: number;
  cloud: number;
}

/** The card's line, in plain words. */
export function importedLine(s: ImportedFilesSummary | null | undefined): string {
  if (s === undefined) return "Checking…";
  if (!s) return "Couldn't check right now";
  if (s.phase === "checking") return s.total ? `Checking… ${s.done.toLocaleString()} of ${s.total.toLocaleString()}` : "Checking…";
  if (s.phase === "removing") return `Removing… ${s.done.toLocaleString()} of ${s.total.toLocaleString()}`;
  if (s.phase === "done" && s.finished)
    return s.error === "remove_failed" ? `${finishedText(s.finished)} It stopped before the end; the other files are where they were.` : finishedText(s.finished);
  if (s.error === "check_failed") return "Couldn't check the files. Try again.";
  if (s.count > 0) return `${plural(s.count, "file")} still in ${s.count === 1 ? "its old folder" : "their old folders"}`;
  return "Nothing left in the old folders";
}

/** What removing did. */
export function finishedText(f: ImportedFinished): string {
  const failed = f.failed ? ` ${plural(f.failed, "file")} couldn't be removed.` : "";
  if (f.recycled && f.deleted)
    return `Freed ${formatSize(f.deleted_bytes)} and moved ${formatSize(f.recycled_bytes)} to the Recycle Bin. Empty it to free the rest.${failed}`;
  if (f.recycled) return `Moved ${formatSize(f.recycled_bytes)} to the Recycle Bin. Empty it to free the space.${failed}`;
  if (f.deleted) return `Freed ${formatSize(f.deleted_bytes)}.${failed}`;
  return `Nothing was removed: the files had changed or were gone.${failed}`;
}

/** "C:\Users\Asha\Pictures\Trip" → "C:\…\Pictures\Trip". */
export function shortFolder(folder: string): string {
  const parts = folder.split("\\").filter(Boolean);
  return parts.length > 3 ? `${parts[0]}\\…\\${parts.slice(-2).join("\\")}` : folder;
}

function joinDrives(drives: string[]): string {
  return drives.length > 1 ? `${drives.slice(0, -1).join(", ")} and ${drives[drives.length - 1]}` : drives[0];
}

export interface RemoveQuestion {
  /** normal: Recycle Bin, with "Delete permanently instead". no_room: a Recycle Bin is too full, so
   *  only "Delete permanently" (or empty it first). no_bin: none of the drives has a Recycle Bin. */
  kind: "normal" | "no_room" | "no_bin";
  title: string;
  message: string;
  /** In red: files that will be deleted permanently whatever is chosen (normal only). */
  warning: string | null;
  /** Files that are left alone, and why. */
  leftAlone: string | null;
}

/** The question after the check (owner, 2026-12-07). ``permanent``: "Delete permanently instead"
 *  is ticked, so the question says so (and can't promise the Recycle Bin). */
export function removeQuestion(r: ImportedCheck, permanent = false): RemoveQuestion {
  const files = plural(r.count, "file");
  const these = r.count === 1 ? "This file" : `These ${files}`;
  const keeps = "Your library keeps its own copies.";
  const take = r.count === 1 ? "takes" : "take";
  const left = [
    r.changed && `${r.changed.toLocaleString()} changed since you imported ${r.changed === 1 ? "it" : "them"}`,
    r.cloud && `${r.cloud.toLocaleString()} in OneDrive or another cloud folder, where removing ${r.cloud === 1 ? "it" : "them"} would remove ${r.cloud === 1 ? "it" : "them"} from the cloud too`,
    r.skipped && `${r.skipped.toLocaleString()} that couldn't be checked`,
  ].filter(Boolean);
  const leftAlone = left.length ? `Left alone: ${left.join("; ")}.` : null;
  const exactly = `${these} ${r.count === 1 ? "is" : "are"} exactly as you imported ${r.count === 1 ? "it" : "them"} and ${take} ${formatSize(r.bytes)}. ${keeps}`;

  const short = r.drives.filter((d) => d.bin && !d.fits);
  if (short.length) {
    const room =
      r.drives.length === 1
        ? `${these} ${take} ${formatSize(r.bytes)}, but the Recycle Bin on ${short[0].drive} has room for only ${formatSize(short[0].room_bytes ?? 0)}.`
        : short.map((d) => `The files on ${d.drive} take ${formatSize(d.bytes)}, but its Recycle Bin has room for only ${formatSize(d.room_bytes ?? 0)}.`).join(" ");
    return {
      kind: "no_room",
      title: "Not enough room in the Recycle Bin",
      message: `${room} If they go in, Windows deletes its oldest items for good to make room. ${keeps} Delete ${r.count === 1 ? "it" : "them"} permanently instead? This can't be undone.`,
      warning: null,
      leftAlone,
    };
  }
  const noBin = r.drives.filter((d) => !d.bin);
  if (noBin.length === r.drives.length) {
    return {
      kind: "no_bin",
      title: `Delete ${files} permanently?`,
      message: exactly,
      warning: `${joinDrives(noBin.map((d) => d.drive))} ${noBin.length === 1 ? "has" : "have"} no Recycle Bin, so ${r.count === 1 ? "it" : "they"} will be deleted permanently. This can't be undone.`,
      leftAlone,
    };
  }
  if (permanent) {
    return { kind: "normal", title: `Delete ${files} permanently?`, message: `${exactly} This can't be undone.`, warning: null, leftAlone };
  }
  const forGood = noBin.reduce((n, d) => n + d.count, 0);
  return {
    kind: "normal",
    title: `Move ${files} to the Recycle Bin?`,
    message: `${exactly} You can put ${r.count === 1 ? "it" : "them"} back from the Recycle Bin until you empty it.`,
    warning: forGood
      ? `${plural(forGood, "file")} on ${joinDrives(noBin.map((d) => d.drive))} will be deleted permanently: ${noBin.length === 1 ? "that drive has" : "those drives have"} no Recycle Bin.`
      : null,
    leftAlone,
  };
}
