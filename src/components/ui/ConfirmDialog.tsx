/**
 * ConfirmDialog: an in-app "are you sure?" for actions that can't be undone (redesign R7a).
 * Replaces the browser's plain confirm() box. Escape or Cancel closes it; the confirm button
 * names the action ("Delete 3 items forever").
 *
 * T62: ``tone="safe"`` is for an action that can be undone but still deserves a question (moving
 * files to the Recycle Bin): no red, and the confirm button is the usual lime one. ``children``
 * adds content under the message (a choice, a warning) and ``extraAction`` a third button on the
 * left ("Open Recycle Bin").
 */
import React, { useEffect } from "react";
import { AlertTriangle, Loader2 } from "lucide-react";

export interface ConfirmDialogProps {
  title: string;
  message: React.ReactNode;
  confirmLabel: string;
  busy?: boolean;
  onConfirm: () => void;
  onCancel: () => void;
  tone?: "danger" | "safe";
  /** Replaces the warning sign beside the title. */
  icon?: React.ReactNode;
  children?: React.ReactNode;
  extraAction?: { label: string; onClick: () => void };
}

export const ConfirmDialog: React.FC<ConfirmDialogProps> = ({
  title,
  message,
  confirmLabel,
  busy,
  onConfirm,
  onCancel,
  tone = "danger",
  icon,
  children,
  extraAction,
}) => {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onCancel]);

  const safe = tone === "safe";
  return (
    <div className="danger-dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !busy && onCancel()}>
      <div
        className={`danger-dialog${safe ? " is-safe" : ""}`}
        role="alertdialog"
        aria-modal="true"
        aria-labelledby="confirm-title"
        aria-describedby="confirm-message"
      >
        <div className="danger-dialog-title">
          {icon ?? <AlertTriangle size={22} />}
          <h3 id="confirm-title">{title}</h3>
        </div>
        <p id="confirm-message" className="danger-dialog-text">
          {message}
        </p>
        {children}
        <div className="danger-dialog-actions">
          {extraAction && (
            <button type="button" className="danger-cancel danger-dialog-extra" onClick={extraAction.onClick} disabled={busy}>
              {extraAction.label}
            </button>
          )}
          <button type="button" className="danger-cancel" onClick={onCancel} disabled={busy} autoFocus>
            Cancel
          </button>
          <button type="button" className={`danger-btn ${safe ? "is-safe" : "danger-btn-solid"}`} onClick={onConfirm} disabled={busy}>
            {busy && <Loader2 size={13} className="spin" />}
            {confirmLabel}
          </button>
        </div>
      </div>
    </div>
  );
};
