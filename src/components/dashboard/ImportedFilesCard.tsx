/**
 * Dashboard › Worth doing › Already imported (T62, owner 2026-12-07).
 *
 * Photos and videos already imported whose files are still in the folders they came from, on
 * the disks connected now. "Remove…" checks each file is exactly as imported (with progress),
 * then asks: to the Recycle Bin, or permanently. A drive with no Recycle Bin says in red that its
 * files go for good; when a Recycle Bin hasn't room the question becomes "Delete permanently?",
 * with Open Recycle Bin to make room first. Its space isn't added to Worth doing's total: it is
 * freed where the files are, not in the library.
 */
import React, { useCallback, useEffect, useState } from "react";
import { Check, FolderCheck, Info, Loader2, Trash2 } from "lucide-react";
import { apiFetch } from "../../services/api";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { formatSize, plural } from "./dashFormat";
import {
  importedLine,
  removeQuestion,
  shortFolder,
  type ImportedCheck,
  type ImportedFilesState,
  type ImportedFilesSummary,
} from "./importedFilesFormat";

const POLL_MS = 1000;

export const ImportedFilesCard: React.FC<{ onChanged?: () => void }> = ({ onChanged }) => {
  const [s, setS] = useState<ImportedFilesSummary | null | undefined>(undefined);
  const [about, setAbout] = useState(false);
  const [asking, setAsking] = useState<ImportedCheck | null>(null);
  const [permanent, setPermanent] = useState(false);
  const [binOpened, setBinOpened] = useState(false);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch("/api/imported-files");
      const data = res.ok ? ((await res.json()) as ImportedFilesSummary) : null;
      setS(data && typeof data.count === "number" ? data : null);
    } catch {
      setS(null);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const merge = useCallback((next: ImportedFilesState) => setS((cur) => (cur ? { ...cur, ...next } : cur)), []);

  // While it checks or removes, follow it; when it ends, read the card again.
  const phase = s?.phase;
  useEffect(() => {
    if (phase !== "checking" && phase !== "removing") return;
    let alive = true;
    const timer = setInterval(async () => {
      try {
        const res = await apiFetch("/api/imported-files/progress");
        if (!res.ok || !alive) return;
        const next: ImportedFilesState = await res.json();
        if (next.phase === "checking" || next.phase === "removing") merge(next);
        else {
          await load();
          if (next.phase === "done") onChanged?.();
        }
      } catch {
        /* Tried again on the next tick. */
      }
    }, POLL_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [phase, load, merge, onChanged]);

  // A checked result waits for the answer, also when the Dashboard is opened again.
  const waiting = s?.phase === "checked" && s.result && s.result.count > 0 ? s.result : null;
  useEffect(() => {
    if (waiting) setAsking((cur) => cur ?? waiting);
  }, [waiting]);

  const post = (path: string, body?: unknown) =>
    apiFetch(`/api/imported-files/${path}`, {
      method: "POST",
      ...(body === undefined ? {} : { headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }),
    });

  const check = async () => {
    setBusy(true);
    try {
      const res = await post("check");
      if (res.ok) merge(await res.json());
    } catch {
      /* The button is still there; pressing again tries again. */
    } finally {
      setBusy(false);
    }
  };

  /** No to the question, Stop while checking, or OK after reading the result. */
  const dismiss = async () => {
    setAsking(null);
    setPermanent(false);
    setBinOpened(false);
    try {
      await post("cancel");
    } catch {
      /* The engine forgets it at its next start anyway. */
    }
    await load();
  };

  const remove = async (forGood: boolean) => {
    setBusy(true);
    try {
      const res = await post("remove", { permanent: forGood });
      if (res.ok) {
        setAsking(null);
        setPermanent(false);
        setBinOpened(false);
        merge(await res.json());
      } else if (res.status === 409) {
        const detail = (await res.json()).detail;
        // Still not enough room: the question says so, with the numbers as they are now.
        if (detail?.reason === "no_room" && detail.result) setAsking(detail.result as ImportedCheck);
        else {
          setAsking(null);
          await load();
        }
      }
    } catch {
      /* The question stays open; pressing again tries again. */
    } finally {
      setBusy(false);
    }
  };

  const openBin = async () => {
    try {
      await post("open-recycle-bin");
      setBinOpened(true);
    } catch {
      /* Nothing opened; the person can open it from the desktop. */
    }
  };

  const working = phase === "checking" || phase === "removing";
  const left = Boolean(s && s.count > 0 && s.bytes > 0);
  const finished = phase === "done" ? s?.finished ?? null : null;
  const nothingFound = phase === "checked" && s?.result?.count === 0;
  const todo = left && !working && !finished && !nothingFound && phase !== "checked";
  // Not known (still looking, or the engine didn't answer): neither a number nor "All good".
  const state = s === undefined ? "checking" : s === null ? "off" : working || left ? "free" : "good";
  const line = nothingFound ? "Nothing to remove: none of the files is still exactly as you imported it." : importedLine(s);

  const q = asking ? removeQuestion(asking, permanent) : null;
  const toBin = q?.kind === "normal" && !permanent;

  return (
    <article className={`dash-job is-card is-${state}`} aria-labelledby="dash-imported-title">
      <span className="dash-job-top">
        <span className="dash-job-icon" aria-hidden="true">
          <FolderCheck size={18} />
        </span>
        <span className="dash-job-title" id="dash-imported-title">
          Already imported
        </span>
        <span className="dash-spacer" />
        <button
          type="button"
          className="dash-job-info"
          aria-label="What does Already imported do?"
          aria-expanded={about}
          onClick={() => setAbout((v) => !v)}
        >
          <Info size={16} />
        </button>
      </span>
      {about && (
        <p className="dash-job-about">
          These photos and videos are in your library, but the files you imported them from are still in their old folders. Removing
          those files frees their space; your library keeps its own copies. Only files still exactly as you imported them are removed.
          Files in OneDrive or other cloud folders are left alone, and files imported on another computer show only there.
        </p>
      )}
      <span className="dash-muted" aria-live="polite">
        {line}
      </span>
      <span className="dash-job-foot">
        {(working || left) && s ? (
          <span className="dash-job-gain">{formatSize(s.bytes)}</span>
        ) : state === "good" ? (
          <span className="dash-job-gain is-good">
            <Check size={22} strokeWidth={3} aria-hidden="true" />
            All good
          </span>
        ) : (
          <span className="dash-job-gain is-quiet" aria-hidden="true">
            –
          </span>
        )}
        {todo && (
          <button type="button" className="dash-btn dash-btn-small dash-btn-primary" disabled={busy} onClick={() => void check()}>
            {busy && <Loader2 size={13} className="spin" />}
            Remove…
          </button>
        )}
        {working && (
          <span className="imported-working">
            <button type="button" className="dash-btn dash-btn-small" disabled>
              <Loader2 size={13} className="spin" />
              {phase === "checking" ? "Checking" : "Removing"}
            </button>
            {phase === "checking" && (
              <button type="button" className="dash-link" onClick={() => void dismiss()}>
                Stop
              </button>
            )}
          </span>
        )}
        {(finished || nothingFound) && (
          <span className="imported-working">
            {finished && finished.recycled > 0 && (
              <button type="button" className="dash-btn dash-btn-small" onClick={() => void openBin()}>
                Open Recycle Bin
              </button>
            )}
            <button type="button" className="dash-btn dash-btn-small" onClick={() => void dismiss()}>
              OK
            </button>
          </span>
        )}
      </span>
      {asking && q && (
        <ConfirmDialog
          title={q.title}
          message={q.message}
          tone={toBin ? "safe" : "danger"}
          icon={toBin ? <Trash2 size={22} /> : undefined}
          confirmLabel={toBin ? "Move to Recycle Bin" : "Delete permanently"}
          busy={busy}
          onConfirm={() => void remove(!toBin)}
          onCancel={() => void dismiss()}
          extraAction={
            q.kind === "no_room"
              ? binOpened
                ? { label: "Move to Recycle Bin", onClick: () => void remove(false) }
                : { label: "Open Recycle Bin", onClick: () => void openBin() }
              : undefined
          }
        >
          <div className="imported-ask">
            {asking.folders.length > 0 && (
              <ul className="imported-folders" aria-label="Where they are">
                {asking.folders.map((f) => (
                  <li key={f.folder} title={f.folder}>
                    <span className="imported-folder">{shortFolder(f.folder)}</span>
                    <span className="imported-count">{f.count.toLocaleString()}</span>
                  </li>
                ))}
                {asking.more_folders > 0 && <li className="imported-more">and {plural(asking.more_folders, "more folder")}</li>}
              </ul>
            )}
            {q.kind === "normal" && (
              <label className="imported-permanent">
                <input type="checkbox" checked={permanent} disabled={busy} onChange={(e) => setPermanent(e.target.checked)} />
                Delete permanently instead
              </label>
            )}
            {q.warning && <p className="imported-warning">{q.warning}</p>}
            {q.leftAlone && <p className="imported-left">{q.leftAlone}</p>}
          </div>
        </ConfirmDialog>
      )}
    </article>
  );
};
