/**
 * The Dashboard tiles (T32, owner-approved mock-up 2026-11-22): On this day, Just added, Brought
 * back, People, Your year and Worth doing. Each tile is left out when it has nothing to show;
 * the words come from dashFormat.
 */
import React, { useEffect, useState } from "react";
import { CalendarDays, Check, ChevronRight, ChevronsLeftRight, Copy, Film, ImagePlus, Info, Loader2, Minimize2, Play, Sparkles, Trash2, UserRound, Users } from "lucide-react";
import { apiFetch, getApiUrl, getThumbnailUrl } from "../../services/api";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import {
  broughtBackText,
  formatSize,
  monthBars,
  onThisDayText,
  optimizeLine,
  plural,
  type Highlights,
  type OptimizeSummary,
  type WorthJob,
} from "./dashFormat";
import { usePhotoFocus } from "../../hooks/usePhotoFocus";
import { focusStyle } from "../../utils/photoFocus";

/** A cropped photo, aimed at its faces (T59); `focusId` takes another photo's focus (an overlay). */
const Thumb: React.FC<{ id: number; className?: string; focusId?: number }> = ({ id, className, focusId }) => {
  const focus = usePhotoFocus();
  return <img className={className} src={getThumbnailUrl(id)} alt="" loading="lazy" draggable={false} style={focusStyle(focus, focusId ?? id)} />;
};

export const OnThisDayTile: React.FC<{
  memory: NonNullable<Highlights["on_this_day"]>;
  now: Date;
  onPlay?: (storyId: number) => void;
  onOpenPhoto?: (photoId: number) => void;
}> = ({ memory, now, onPlay, onOpenPhoto }) => {
  const { title, line } = onThisDayText(memory, now);
  const [first, ...rest] = memory.photo_ids;
  return (
    <article className={`dash-tile dash-memory${rest.length ? "" : " is-single"}`} aria-labelledby="dash-memory-title">
      <button type="button" className="dash-memory-photo dash-memory-main" onClick={() => onOpenPhoto?.(first)} aria-label="Open the first photo">
        <Thumb id={first} />
      </button>
      {rest.slice(0, 2).map((id) => (
        <button key={id} type="button" className="dash-memory-photo" onClick={() => onOpenPhoto?.(id)} aria-label="Open this photo">
          <Thumb id={id} />
        </button>
      ))}
      <div className="dash-memory-caption">
        <div className="dash-memory-text">
          <p className="dash-kicker">On this day</p>
          <h2 id="dash-memory-title">{title}</h2>
          <p>{line}</p>
        </div>
        {memory.story_id != null && onPlay && (
          <button type="button" className="dash-btn dash-btn-primary dash-memory-play" onClick={() => onPlay(memory.story_id!)}>
            <Play size={16} fill="currentColor" aria-hidden="true" />
            Play as a story
          </button>
        )}
      </div>
    </article>
  );
};

/** A tile with nothing to show yet invites you to start (owner, 2026-11-22): what it will show,
 *  and one button to get there. */
const InviteTile: React.FC<{ id: string; title: string; icon: React.ReactNode; text: string; action?: { label: string; onClick: () => void } }> = ({
  id,
  title,
  icon,
  text,
  action,
}) => (
  <article className="dash-tile dash-card" aria-labelledby={id}>
    <div className="dash-tile-head">
      <h2 id={id}>{title}</h2>
    </div>
    <div className="dash-invite" aria-hidden="true">
      {icon}
    </div>
    <p className="dash-invite-text">{text}</p>
    {action && (
      <button type="button" className="dash-btn dash-btn-primary dash-invite-btn" onClick={action.onClick}>
        {action.label}
      </button>
    )}
  </article>
);

/** Brought back (owner, 2026-11-22): before/after while an original exists, the improved photo
 *  alone once no original is left, and an invitation before the first one. */
export const BroughtBackTile: React.FC<{
  back: Highlights["brought_back"];
  onOpenPhoto?: (photoId: number) => void;
  onImport?: () => void;
}> = ({ back, onOpenPhoto, onImport }) => {
  const [split, setSplit] = useState(52);
  const focusPoints = usePhotoFocus();
  if (!back) {
    return (
      <InviteTile
        id="dash-back-title"
        title="Bring back old photos"
        icon={<ImagePlus size={30} />}
        text="Old prints? Add a scan or a photo of one. SecurePhotos brings back faded colours, adds colour to black and white, and removes scratches."
        action={onImport ? { label: "Add photos", onClick: onImport } : undefined}
      />
    );
  }
  return (
    <article className="dash-tile dash-card" aria-labelledby="dash-back-title">
      <div className="dash-tile-head">
        <h2 id="dash-back-title">Brought back</h2>
        {back.total > 1 && <span className="dash-muted">{plural(back.total, "old photo")}</span>}
      </div>
      {back.before_id != null ? (
        <div className="dash-compare">
          {/* Both layers are cropped the same way, so the line compares the same spot. */}
          <Thumb id={back.before_id} className="dash-compare-img" focusId={back.after_id} />
          <img
            className="dash-compare-img"
            src={getThumbnailUrl(back.after_id)}
            alt=""
            draggable={false}
            style={{ ...focusStyle(focusPoints, back.after_id), clipPath: `inset(0 0 0 ${split}%)` }}
          />
          <span className="dash-compare-line" style={{ left: `${split}%` }} aria-hidden="true">
            <span className="dash-compare-knob">
              <ChevronsLeftRight size={16} />
            </span>
          </span>
          <span className="dash-compare-tag is-before" aria-hidden="true">Before</span>
          <span className="dash-compare-tag is-after" aria-hidden="true">After</span>
          <input
            type="range"
            min={0}
            max={100}
            value={split}
            onChange={(e) => setSplit(Number(e.target.value))}
            className="dash-compare-range"
            aria-label="Compare before and after"
          />
        </div>
      ) : (
        <button type="button" className="dash-compare dash-compare-alone" onClick={() => onOpenPhoto?.(back.after_id)} aria-label="Open this photo">
          <Thumb id={back.after_id} className="dash-compare-img" />
        </button>
      )}
      <div className="dash-tile-foot">
        <span className="dash-muted">{broughtBackText(back.kinds)}</span>
        <span className="dash-spacer" />
        <button type="button" className="dash-link" onClick={() => onOpenPhoto?.(back.after_id)}>
          Open <ChevronRight size={14} aria-hidden="true" />
        </button>
      </div>
    </article>
  );
};

export const PeopleTile: React.FC<{
  people: Highlights["people"];
  total: number;
  onOpenPerson: (id: number) => void;
  onOpenPeople: () => void;
}> = ({ people, total, onOpenPerson, onOpenPeople }) =>
  people.top.length === 0 && people.to_name === 0 ? (
    <InviteTile
      id="dash-people-title"
      title="People"
      icon={<Users size={30} />}
      text="SecurePhotos finds the faces in your photos, on this computer only. Name someone once and all their photos come together here."
      action={{ label: "Open People", onClick: onOpenPeople }}
    />
  ) : (
    <article className="dash-tile dash-card" aria-labelledby="dash-people-title">
      <div className="dash-tile-head">
        <h2 id="dash-people-title">People</h2>
        <span className="dash-spacer" />
        <button type="button" className="dash-link" onClick={onOpenPeople}>
          {total > people.top.length ? `All ${total.toLocaleString()}` : "People"} <ChevronRight size={14} aria-hidden="true" />
        </button>
      </div>
      {people.top.length > 0 && (
        <ul className="dash-people">
          {people.top.map((p) => (
            <li key={p.id}>
              <button type="button" className={`dash-person${p.close ? " is-close" : ""}`} onClick={() => onOpenPerson(p.id)}>
                {p.face_id ? (
                  <img src={getApiUrl(`/api/people/faces/${p.face_id}/crop`)} alt="" loading="lazy" draggable={false} />
                ) : (
                  <span className="dash-person-blank" aria-hidden="true">
                    {p.name.slice(0, 1).toUpperCase()}
                  </span>
                )}
                <span className="dash-person-name">{p.name}</span>
                <span className="dash-muted">{plural(p.photo_count, "photo")}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {people.to_name > 0 && (
        <button type="button" className="dash-callout" onClick={onOpenPeople}>
          <UserRound size={16} aria-hidden="true" />
          {people.to_name === 1 ? "1 new face waiting for a name" : `${people.to_name.toLocaleString()} new faces waiting for a name`}
          <span className="dash-spacer" />
          <ChevronRight size={14} aria-hidden="true" />
        </button>
      )}
    </article>
  );

export const YearTile: React.FC<{ year: number; months: number[]; now: Date; onOpenMonth: (key: string) => void; onImport?: () => void }> = ({
  year,
  months,
  now,
  onOpenMonth,
  onImport,
}) => {
  const { bars, total, busiest } = monthBars(year, months, now);
  if (total === 0) {
    return (
      <InviteTile
        id="dash-year-title"
        title={`Your ${year}`}
        icon={<CalendarDays size={30} />}
        text={`No photos from ${year} yet. Add this year's photos and see your year here, month by month.`}
        action={onImport ? { label: "Add photos", onClick: onImport } : undefined}
      />
    );
  }
  return (
    <article className="dash-tile dash-card" aria-labelledby="dash-year-title">
      <div className="dash-tile-head">
        <h2 id="dash-year-title">Your {year}</h2>
        <span className="dash-muted">{plural(total, "photo")}</span>
      </div>
      <div className="dash-months">
        {bars.map((b) => (
          <button
            key={b.key}
            type="button"
            className={`dash-month${b.current ? " is-current" : ""}${b.busiest ? " is-busiest" : ""}`}
            onClick={() => onOpenMonth(b.key)}
            disabled={b.count === 0}
            aria-label={`${b.name}: ${plural(b.count, "photo")}`}
            title={`${b.name}: ${plural(b.count, "photo")}`}
          >
            <span className="dash-month-track">
              <span className="dash-month-bar" style={{ height: `${b.height}%` }} />
            </span>
            <span className="dash-month-letter" aria-hidden="true">
              {b.letter}
            </span>
          </button>
        ))}
      </div>
      <p className="dash-muted">{busiest ? `${busiest} · click a month to open it` : "No photos taken this year yet."}</p>
    </article>
  );
};

const JOB_ICON: Record<WorthJob["key"], React.ReactNode> = {
  duplicates: <Copy size={18} />,
  keep: <Sparkles size={18} />,
  videos: <Film size={18} />,
  trash: <Trash2 size={18} />,
};

const OPTIMIZE_POLL_MS = 1500;

/** T40 (owner, 2026-11-29): photos an older version enlarged go back to their own size. A card of
 *  its own in Worth doing: the count, what it frees, an info button saying what it does, and the
 *  button (after a question; it can't be undone, though no real detail is lost). */
export const OptimizePhotosCard: React.FC<{ summary: OptimizeSummary | null | undefined; onChanged?: () => void }> = ({ summary, onChanged }) => {
  const [live, setLive] = useState<OptimizeSummary | null | undefined>(summary);
  const [about, setAbout] = useState(false);
  const [asking, setAsking] = useState(false);
  const [starting, setStarting] = useState(false);
  useEffect(() => setLive(summary), [summary]);

  // While it runs, follow it; when it ends, the Dashboard reloads (storage, the saved pill).
  const running = Boolean(live?.running);
  useEffect(() => {
    if (!running) return;
    let alive = true;
    const timer = setInterval(async () => {
      try {
        const res = await apiFetch("/api/photo-size/optimize");
        if (!res.ok || !alive) return;
        const next: OptimizeSummary = await res.json();
        setLive(next);
        if (!next.running) onChanged?.();
      } catch {
        /* Tried again on the next tick. */
      }
    }, OPTIMIZE_POLL_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [running, onChanged]);

  const start = async () => {
    setStarting(true);
    try {
      const res = await apiFetch("/api/photo-size/optimize", { method: "POST" });
      if (res.ok) setLive(await res.json());
    } catch {
      /* The card still shows the button; pressing again tries again. */
    } finally {
      setStarting(false);
      setAsking(false);
    }
  };

  const todo = live && !live.running && live.count > 0 && live.frees_bytes > 0;
  // Not known (still checking, or the engine didn't answer): neither a number nor "All good".
  const state = live === undefined ? "checking" : live === null ? "off" : running || todo ? "free" : "good";
  return (
    <article className={`dash-job is-card is-${state}`} aria-labelledby="dash-optimize-title">
      <span className="dash-job-top">
        <span className="dash-job-icon" aria-hidden="true">
          <Minimize2 size={18} />
        </span>
        <span className="dash-job-title" id="dash-optimize-title">
          Optimize photos
        </span>
        <span className="dash-spacer" />
        <button
          type="button"
          className="dash-job-info"
          aria-label="What does Optimize photos do?"
          aria-expanded={about}
          onClick={() => setAbout((v) => !v)}
        >
          <Info size={16} />
        </button>
      </span>
      {about && (
        <p className="dash-job-about">
          Older versions of SecurePhotos enlarged photos to 4K or 8K. That made the files bigger but added no real detail.
          Optimizing brings each one back to the size it was imported at. Photos you sized yourself, in their details, stay as they are.
        </p>
      )}
      <span className="dash-muted">{optimizeLine(live)}</span>
      <span className="dash-job-foot">
        {running ? (
          <span className="dash-job-gain">{formatSize(live?.freed_bytes ?? 0)}</span>
        ) : todo ? (
          <span className="dash-job-gain">{formatSize(live.frees_bytes)}</span>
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
        {(todo || running) && (
          <button type="button" className="dash-btn dash-btn-small dash-btn-primary" disabled={running || starting} onClick={() => setAsking(true)}>
            {(running || starting) && <Loader2 size={13} className="spin" />}
            {running ? "Optimizing" : "Optimize…"}
          </button>
        )}
      </span>
      {asking && live && (
        <ConfirmDialog
          title={`Optimize ${plural(live.count, "photo")}?`}
          message={`Each one goes back to the size it was imported at, which frees about ${formatSize(live.frees_bytes)}. Enlarging them added no real detail, so nothing real is lost. This can't be undone.`}
          confirmLabel="Optimize"
          busy={starting}
          onConfirm={() => void start()}
          onCancel={() => setAsking(false)}
        />
      )}
    </article>
  );
};

export const WorthDoing: React.FC<{ jobs: WorthJob[]; onOpen: (key: WorthJob["key"]) => void; extra?: React.ReactNode; extraBytes?: number }> = ({
  jobs,
  onOpen,
  extra,
  extraBytes = 0,
}) => {
  const total = jobs.reduce((sum, j) => sum + j.bytes, 0) + extraBytes;
  const known = jobs.every((j) => j.state !== "checking");
  return (
    <section className="dash-worth" aria-labelledby="dash-worth">
      <div className="dash-tile-head">
        <h2 id="dash-worth" className="dash-section-title">
          Worth doing
        </h2>
        {total > 0 ? (
          <span className="dash-muted">About {formatSize(total)} to free</span>
        ) : (
          known && <span className="dash-muted">All good, nothing to free right now</span>
        )}
      </div>
      <div className="dash-jobs">
        {jobs.map((j) => (
          <button
            key={j.key}
            type="button"
            className={`dash-job is-${j.state}`}
            onClick={() => onOpen(j.key)}
            disabled={j.state === "off"}
          >
            <span className="dash-job-top">
              <span className="dash-job-icon" aria-hidden="true">
                {JOB_ICON[j.key]}
              </span>
              <span className="dash-job-title">{j.title}</span>
              <span className="dash-spacer" />
              <ChevronRight size={16} className="dash-job-chev" aria-hidden="true" />
            </span>
            <span className="dash-muted">{j.line}</span>
            {j.state === "free" ? (
              <span className="dash-job-gain">{formatSize(j.bytes)}</span>
            ) : j.state === "good" ? (
              <span className="dash-job-gain is-good">
                <Check size={22} strokeWidth={3} aria-hidden="true" />
                All good
              </span>
            ) : (
              <span className="dash-job-gain is-quiet" aria-hidden="true">
                –
              </span>
            )}
          </button>
        ))}
        {extra}
      </div>
    </section>
  );
};
