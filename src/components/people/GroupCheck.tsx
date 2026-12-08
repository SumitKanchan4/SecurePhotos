/**
 * Check faces on a "Who is this?" card (owner report 2026-12-08, T63).
 *
 * A group can reach other people through faces in between, and naming it would name them all.
 * This shows all of the group's faces in two rows: the faces like the card's big face, and the
 * ones that aren't this person, as the engine sorted them. Each face shows an × (or, taken out,
 * an undo arrow) so it is plain that a tap moves it (owner, 2026-12-08); the big face always
 * stays. "Take out N photos" takes the second row out of the group. The faces taken out aren't
 * assumed to be one person: a set the engine sorted out shares a card, and a face picked by hand
 * gets its own. The engine remembers it, so later regrouping never joins them back.
 * With nobody in the second row, "All one person" says so, and the "May be two people" hint goes.
 */
import React, { useCallback, useEffect, useRef, useState } from "react";
import { Eye, Loader2, Undo2, X } from "lucide-react";
import type { GroupCheck, UnlabeledClusterItem } from "../../types";
import { apiFetch } from "../../services/api";
import { useAppStore } from "../../store/useAppStore";
import { Face, photoCountLabel } from "./PeopleOverview";

/** The engine's reply to an answer. */
export interface GroupCheckResult {
  /** The card's group (its id changes when its oldest face was taken out). */
  cluster_id: string;
  photo_count: number;
  /** The groups the faces taken out went to (alike faces share one); empty after "All one person". */
  apart_cluster_ids: string[];
  apart_photo_count: number;
}

/** The message after an answer. */
export function groupCheckDone(result: GroupCheckResult): string {
  if (result.apart_cluster_ids.length === 0) return "Marked as one person.";
  const n = result.apart_photo_count;
  return `Took ${photoCountLabel(n)} out of this group. ${n === 1 ? "It waits" : "They wait"} in Who is this? to be named.`;
}

interface GroupCheckDialogProps {
  cluster: UnlabeledClusterItem;
  onClose: () => void;
  onSaved: (result: GroupCheckResult) => void;
  /** Opens a face in its photo (shown above this dialog). */
  onInspectFace: (faceId: number) => void;
}

export const GroupCheckDialog: React.FC<GroupCheckDialogProps> = ({ cluster, onClose, onSaved, onInspectFace }) => {
  const showToast = useAppStore((s) => s.showToast);
  const [check, setCheck] = useState<GroupCheck | null>(null);
  const [failed, setFailed] = useState(false);
  const [apart, setApart] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const dialogRef = useRef<HTMLDivElement>(null);
  const loaded = useRef(false);

  const load = useCallback(async () => {
    try {
      const res = await apiFetch(`/api/people/clusters/${encodeURIComponent(cluster.cluster_id)}/check`);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const data: GroupCheck = await res.json();
      const faces = new Set([...data.like, ...data.different]);
      // The first time, the engine's sorting; after a reload (a face removed with "Not a face"),
      // the owner's own moves for the faces still there. Read before the update runs.
      const first = !loaded.current;
      loaded.current = true;
      setCheck(data);
      setFailed(false);
      setApart((prev) => (first ? new Set(data.different) : new Set([...prev].filter((id) => faces.has(id)))));
    } catch {
      setFailed(true);
    }
  }, [cluster.cluster_id]);

  useEffect(() => {
    load();
  }, [load, cluster.face_count]);

  useEffect(() => {
    dialogRef.current?.focus();
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [busy, onClose]);

  const all = check ? [...check.like, ...check.different] : [];
  const likeIds = all.filter((id) => !apart.has(id));
  const apartIds = all.filter((id) => apart.has(id));

  const move = (faceId: number) =>
    setApart((prev) => {
      const next = new Set(prev);
      if (next.has(faceId)) next.delete(faceId);
      else next.add(faceId);
      return next;
    });

  const save = async () => {
    setBusy(true);
    try {
      const res = await apiFetch(`/api/people/clusters/${encodeURIComponent(cluster.cluster_id)}/check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ apart: apartIds }),
      });
      if (res.status === 409) {
        showToast("This group changed. Look at it again.", "warning");
        loaded.current = false;
        await load();
        return;
      }
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      onSaved(await res.json());
    } catch {
      showToast("That answer couldn't be saved. Try again.", "warning");
    } finally {
      setBusy(false);
    }
  };

  const tile = (faceId: number, toApart: boolean) => {
    const main = faceId === check?.main_face_id;
    const label = toApart ? "Take this face out" : "Put this face back";
    return (
      <div key={faceId} className={main ? "pcheck-face gcheck-main" : "pcheck-face"}>
        {main ? (
          <span className="gcheck-main-face" title="The face on the card. It stays on the card.">
            <Face faceId={faceId} size={64} className="people-ring" />
          </span>
        ) : (
          <button type="button" className="pcheck-face-btn gcheck-face-btn" aria-label={label} title={label} onClick={() => move(faceId)}>
            <Face faceId={faceId} size={64} />
            <span className={toApart ? "gcheck-badge" : "gcheck-badge is-undo"} aria-hidden="true">
              {toApart ? <X size={13} strokeWidth={2.5} /> : <Undo2 size={13} strokeWidth={2.5} />}
            </span>
          </button>
        )}
        <button type="button" className="pcheck-eye" aria-label="See this face in its photo" title="See this face in its photo" onClick={() => onInspectFace(faceId)}>
          <Eye size={12} />
        </button>
      </div>
    );
  };

  const sorted = (check?.different.length ?? 0) > 0;
  return (
    <div className="alb-dialog-backdrop" onMouseDown={(e) => e.target === e.currentTarget && !busy && onClose()}>
      <div className="alb-dialog gcheck" role="dialog" aria-modal="true" aria-labelledby="gcheck-title" ref={dialogRef} tabIndex={-1}>
        <div className="alb-dialog-head">
          <div>
            <h2 id="gcheck-title">Who is in this group?</h2>
            <p className="gcheck-sub">
              {sorted
                ? "The faces in the second row don't look like this person. Tap a face to move it to the other row."
                : "Tap × on the faces that aren't this person to take them out of this group."}
            </p>
          </div>
        </div>
        <div className="gcheck-body">
          {failed ? (
            <p className="gcheck-empty">This group couldn't be loaded. Close and try again.</p>
          ) : !check ? (
            <Loader2 size={20} className="spin" aria-label="Loading the faces" />
          ) : (
            <>
              <section className="gcheck-row" aria-labelledby="gcheck-like">
                <h3 id="gcheck-like">
                  This person <span>{photoCountLabel(likeIds.length)}</span>
                </h3>
                <div className="gcheck-faces">{likeIds.map((id) => tile(id, true))}</div>
              </section>
              <section className="gcheck-row is-apart" aria-labelledby="gcheck-apart">
                <h3 id="gcheck-apart">
                  Not this person <span>{apartIds.length > 0 ? `${photoCountLabel(apartIds.length)} · taken out of this group` : "nobody yet"}</span>
                </h3>
                <div className="gcheck-faces">
                  {apartIds.length > 0 ? apartIds.map((id) => tile(id, false)) : <p className="gcheck-empty">Tap a face above that isn't this person.</p>}
                </div>
              </section>
            </>
          )}
        </div>
        <div className="alb-dialog-foot">
          {busy && <Loader2 size={16} className="spin gcheck-busy" aria-label="Saving" />}
          <button type="button" className="people-secondary-btn" disabled={busy} onClick={onClose}>
            Cancel
          </button>
          <button type="button" className="people-primary-btn" disabled={busy || !check} onClick={save}>
            {apartIds.length > 0 ? `Take out ${photoCountLabel(apartIds.length)}` : "All one person"}
          </button>
        </div>
      </div>
    </div>
  );
};
