/**
 * A collage shown full screen before it is saved (owner, 2026-11-29: a collage couldn't be seen in
 * the viewer until it was saved). The engine makes it exactly as Save would
 * (POST /api/creatives/preview) and keeps nothing; Save here is the caller's own Save.
 * Click the collage to see it at its real size, click again to fit it to the screen.
 */
import React, { useEffect, useState } from "react";
import { ArrowLeft, Check, Loader2, Save } from "lucide-react";
import { apiFetch } from "../services/api";

interface CollagePreviewProps {
  title: string;
  photoIds: number[];
  layout: string;
  /** Saves the collage to the library (absent: nothing to save from here). */
  onSave?: () => void;
  saving?: boolean;
  saved?: boolean;
  onClose: () => void;
}

export const CollagePreview: React.FC<CollagePreviewProps> = ({ title, photoIds, layout, onSave, saving = false, saved = false, onClose }) => {
  const [url, setUrl] = useState<string | null>(null);
  const [failed, setFailed] = useState(false);
  const [actualSize, setActualSize] = useState(false);
  const which = `${layout}:${photoIds.join(",")}`;

  useEffect(() => {
    let alive = true;
    let made: string | null = null;
    setUrl(null);
    setFailed(false);
    apiFetch("/api/creatives/preview", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ photo_ids: photoIds, layout }),
    })
      .then(async (res) => {
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const blob = await res.blob();
        if (!alive) return;
        made = URL.createObjectURL(blob);
        setUrl(made);
      })
      .catch(() => {
        if (alive) setFailed(true);
      });
    return () => {
      alive = false;
      if (made) URL.revokeObjectURL(made);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [which]);

  // Escape closes only the preview: not the window under it, and the selection stays.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      e.stopPropagation();
      onClose();
    };
    window.addEventListener("keydown", onKey, true);
    return () => window.removeEventListener("keydown", onKey, true);
  }, [onClose]);

  return (
    <div className="viewer collage-preview" data-theme="dark" role="dialog" aria-modal="true" aria-label={`Collage: ${title}`}>
      <div className="viewer-main">
        <header className="viewer-bar">
          <button type="button" className="viewer-icon-btn" aria-label="Back" title="Back (Esc)" onClick={onClose}>
            <ArrowLeft size={18} />
          </button>
          <div className="viewer-title-block">
            <div className="viewer-title-row">
              <h2 className="viewer-title">{title}</h2>
              <span className="viewer-chip">4K</span>
            </div>
            <div className="viewer-subline">{saved ? "Saved in Albums → Collages" : "Not saved yet"}</div>
          </div>
          <div className="collage-preview-actions">
            {saved ? (
              <span className="viewer-status">
                <Check size={14} /> Saved
              </span>
            ) : (
              onSave && (
                <button type="button" className="dash-btn dash-btn-primary dash-btn-small" disabled={saving || !url} onClick={onSave}>
                  {saving ? <Loader2 size={14} className="spin" /> : <Save size={14} />}
                  {saving ? "Saving…" : "Save"}
                </button>
              )
            )}
          </div>
        </header>
        <div className={`collage-preview-stage${actualSize ? " is-actual" : ""}`}>
          {url ? (
            <img
              src={url}
              alt={`Collage: ${title}`}
              draggable={false}
              title={actualSize ? "Fit to the screen" : "See it at its real size"}
              onClick={() => setActualSize((a) => !a)}
            />
          ) : failed ? (
            <p className="collage-preview-wait">This collage couldn't be made: some of its photos may not be on this computer.</p>
          ) : (
            <span className="collage-preview-wait">
              <Loader2 size={16} className="spin" /> Making the collage…
            </span>
          )}
        </div>
      </div>
    </div>
  );
};
