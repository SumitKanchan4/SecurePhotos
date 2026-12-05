/**
 * The strip on an album page while files from this computer come in, and its summary once they
 * have (T56, owner 2026-12-05). The Add photos dialog closes as soon as the files are chosen;
 * the photos then appear in the album one by one while this strip shows the count, the time
 * left and Stop. The summary stays until it is closed.
 */
import React from "react";
import { AlertTriangle, Check, X } from "lucide-react";
import { timeLeft } from "../import/importFormat";
import { albumImportLine, type AlbumImportSummary } from "./albumsFormat";

export interface AlbumImportRunning {
  completed: number;
  total: number;
  /** Seconds since 1970 when the engine started this import (for the time left). */
  startedAt: number | null;
  stopping: boolean;
  /** This album's import is queued behind another import. */
  waiting: boolean;
}

interface AlbumImportStripProps {
  running: AlbumImportRunning | null;
  summary: AlbumImportSummary | null;
  failedNames?: string[];
  nowSec: number;
  onStop: () => void;
  onDismiss: () => void;
}

export const AlbumImportStrip: React.FC<AlbumImportStripProps> = ({ running, summary, failedNames = [], nowSec, onStop, onDismiss }) => {
  if (running) {
    const percent = running.total > 0 ? Math.round((Math.min(running.completed, running.total) / running.total) * 100) : 0;
    const eta = running.waiting || running.stopping ? null : timeLeft(running.completed, running.total, running.startedAt, nowSec);
    return (
      <div className="alb-import" role="status" aria-live="polite">
        <div className="alb-import-row">
          <div className="alb-import-text">
            <strong>{albumImportLine(running)}</strong>
            <span className="dash-muted">{eta ? `${eta} · ` : ""}New photos show up here as they come in.</span>
          </div>
          <button type="button" className="dash-btn dash-btn-small" onClick={onStop} disabled={running.stopping || running.waiting}>
            Stop
          </button>
        </div>
        <div className="import-bar" aria-hidden="true">
          <div style={{ width: `${percent}%` }} />
        </div>
      </div>
    );
  }
  if (!summary) return null;
  return (
    <div className={`alb-import is-done is-${summary.tone}`} role="status" aria-live="polite">
      <div className="alb-import-row">
        <span className="alb-import-icon" aria-hidden="true">
          {summary.tone === "warning" ? <AlertTriangle size={15} /> : <Check size={15} strokeWidth={3} />}
        </span>
        <div className="alb-import-text">
          <strong>{summary.headline}</strong>
          {summary.details.length > 0 && <span className="dash-muted">{summary.details.join(" · ")}</span>}
          {failedNames.length > 0 && (
            <details className="alb-import-failed">
              <summary>Show which</summary>
              <ul>
                {failedNames.map((name, i) => (
                  <li key={`${name}-${i}`}>{name}</li>
                ))}
              </ul>
            </details>
          )}
        </div>
        <button type="button" className="dash-icon-btn" aria-label="Close" onClick={onDismiss}>
          <X size={15} />
        </button>
      </div>
    </div>
  );
};
