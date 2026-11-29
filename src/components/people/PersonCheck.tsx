/**
 * Check photos on a person's page (owner report 2026-11-29, T50).
 *
 * Naming a group named every face in it, and a group could hold more than one person, so a
 * name could end up on someone else's photos. This shows the person's faces that don't look
 * like the rest, one batch at a time, laid out like "Same person?": who the person is on the
 * left, the batch on the right. "Yes, {name}" keeps the batch (never asked again), "Not {name}"
 * takes it off (remembered; the photos stay in the library) and Skip leaves it for later.
 * Tapping a face leaves it out of the answer: it stays on the card for the next one, so a mixed
 * batch takes two answers instead of one tap per photo.
 */
import React, { useState } from "react";
import { Eye, Loader2 } from "lucide-react";
import type { PersonCheck, PersonItem } from "../../types";
import { apiFetch } from "../../services/api";
import { useAppStore } from "../../store/useAppStore";
import { Face, photoCountLabel } from "./PeopleOverview";

/** The engine's reply to one answer. */
export interface CheckResult {
  kept: number;
  removed: number;
  photo_count: number;
  cover_face_id: number | null;
}

/** "3 photos look different from Asha's other photos." */
export function checkNote(name: string, photos: number): string {
  return `${photoCountLabel(photos)} ${photos === 1 ? "looks" : "look"} different from ${name}'s other photos.`;
}

interface PersonCheckViewProps {
  person: PersonItem;
  check: PersonCheck;
  /** One answer was saved (the page updates the count, profile face and photos). */
  onAnswered: (result: CheckResult) => void;
  onDone: () => void;
  /** Opens a face in its photo. */
  onInspectFace?: (faceId: number) => void;
}

export const PersonCheckView: React.FC<PersonCheckViewProps> = ({ person, check, onAnswered, onDone, onInspectFace }) => {
  const showToast = useAppStore((s) => s.showToast);
  // Faces still to answer in each batch: a batch shrinks when part of it is answered.
  const [batches, setBatches] = useState(() => check.batches.map((b) => b.face_ids));
  const [index, setIndex] = useState(0);
  const [leftOut, setLeftOut] = useState<Set<number>>(new Set());
  const [busy, setBusy] = useState(false);
  const [removed, setRemoved] = useState(0);

  const current = batches[index] ?? null;
  const answering = current ? current.filter((id) => !leftOut.has(id)) : [];
  const untouched = current !== null && current.length === check.batches[index]?.face_ids.length;
  const photoCount = untouched ? check.batches[index].photo_count : current?.length ?? 0;
  const name = person.name;

  const next = () => {
    setLeftOut(new Set());
    setIndex((i) => i + 1);
  };

  const toggle = (faceId: number) =>
    setLeftOut((prev) => {
      const out = new Set(prev);
      if (out.has(faceId)) out.delete(faceId);
      else out.add(faceId);
      return out;
    });

  const answer = async (keep: boolean) => {
    if (!current || answering.length === 0) return;
    setBusy(true);
    try {
      const res = await apiFetch(`/api/people/${person.id}/check`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(keep ? { keep: answering } : { remove: answering }),
      });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const result: CheckResult = await res.json();
      onAnswered(result);
      if (!keep) setRemoved((n) => n + result.removed);
      const rest = current.filter((id) => leftOut.has(id));
      if (rest.length > 0) {
        // The faces left out are the next question on the same card.
        setBatches((prev) => prev.map((b, i) => (i === index ? rest : b)));
        setLeftOut(new Set());
      } else {
        next();
      }
    } catch {
      showToast("That answer couldn't be saved. Try again.", "warning");
    } finally {
      setBusy(false);
    }
  };

  if (!current) {
    return (
      <section className="people-suggestion pcheck" aria-label={`Check ${name}'s photos`}>
        <div className="pcheck-head">
          <div className="people-suggestion-head">
            <strong>All checked</strong>
            <span>
              {removed > 0
                ? `Took ${photoCountLabel(removed)} off ${name}. They stay in your library and wait in People to be named.`
                : `Nothing else to check for ${name}.`}
            </span>
          </div>
          <button type="button" className="people-primary-btn" onClick={onDone}>
            Done
          </button>
        </div>
      </section>
    );
  }

  const [firstRef, ...moreRefs] = check.reference_face_ids;
  return (
    <section className="people-suggestion pcheck" aria-label={`Check ${name}'s photos`}>
      <div className="pcheck-head">
        <div className="people-suggestion-head">
          <strong>{current.length === 1 ? `Is this ${name}?` : `Are these ${name}?`}</strong>
          <span>
            {index + 1} of {batches.length} · These look different from {name}'s other photos.
          </span>
        </div>
        <button type="button" className="people-secondary-btn" onClick={onDone}>
          Done
        </button>
      </div>
      <div className="people-compare">
        <figure className="people-compare-side pcheck-ref">
          <div className="people-compare-faces">
            <Face faceId={firstRef ?? person.cover_face_id} name={name} size={104} />
            {moreRefs.length > 0 && (
              <div className="people-compare-more">
                {moreRefs.slice(0, 3).map((id) => (
                  <Face key={id} faceId={id} name={name} size={50} />
                ))}
              </div>
            )}
          </div>
          <figcaption>
            <strong>{name}</strong>
          </figcaption>
        </figure>
        <span className="people-compare-vs" aria-hidden="true">
          ?
        </span>
        <figure className="people-compare-side pcheck-batch">
          <div className="pcheck-faces">
            {current.map((id) => {
              const included = !leftOut.has(id);
              return (
                <div key={id} className={included ? "pcheck-face" : "pcheck-face is-out"}>
                  <button
                    type="button"
                    className="pcheck-face-btn"
                    aria-pressed={included}
                    aria-label={included ? "Leave this face out" : "Put this face back"}
                    title={included ? "Leave this face out of this answer" : "Put this face back"}
                    onClick={() => toggle(id)}
                  >
                    <Face faceId={id} size={64} />
                  </button>
                  {onInspectFace && (
                    <button type="button" className="pcheck-eye" aria-label="See this face in its photo" title="See this face in its photo" onClick={() => onInspectFace(id)}>
                      <Eye size={12} />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
          <figcaption>
            <strong>{photoCountLabel(photoCount)}</strong>
            {current.length > 1 && <span>Tap a face to leave it out of this answer.</span>}
          </figcaption>
        </figure>
      </div>
      <div className="people-suggestion-actions">
        <button type="button" className="people-primary-btn" disabled={busy || answering.length === 0} onClick={() => answer(true)}>
          Yes, {name}
        </button>
        <button type="button" className="people-secondary-btn" disabled={busy || answering.length === 0} onClick={() => answer(false)}>
          Not {name}
        </button>
        <button type="button" className="people-secondary-btn pcheck-skip" disabled={busy} onClick={next}>
          Skip
        </button>
        {busy && <Loader2 size={16} className="spin" aria-label="Saving" />}
      </div>
    </section>
  );
};
