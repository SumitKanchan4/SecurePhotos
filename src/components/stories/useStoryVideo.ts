/**
 * Download a story as a video with its music (T52, owner 2026-11-29). The engine makes the MP4
 * on this computer (engine/services/story_video_service.py); this asks for it, follows its
 * progress and saves it to the Downloads folder when it is ready. A video already made is
 * saved straight away. Closing the player doesn't stop it: asking again picks it up.
 */
import { useCallback, useEffect, useRef, useState } from "react";
import { apiFetch, getApiUrl } from "../../services/api";
import { useAppStore } from "../../store/useAppStore";

export interface StoryVideoState {
  state: "none" | "waiting" | "making" | "ready" | "failed";
  progress: number;
  error?: string | null;
}

const IDLE: StoryVideoState = { state: "none", progress: 0 };
const POLL_MS = 1000;

/** The words on the button: "Download video", "Getting ready…", "Making video · 40%". */
export function storyVideoLabel(video: StoryVideoState): string {
  if (video.state === "waiting") return "Getting ready…";
  if (video.state === "making") return `Making video · ${Math.round(video.progress * 100)}%`;
  return "Download video";
}

export function useStoryVideo(storyId: number | null | undefined, title: string) {
  const showToast = useAppStore((s) => s.showToast);
  const [video, setVideo] = useState<StoryVideoState>(IDLE);
  const timer = useRef<number | null>(null);
  const alive = useRef(true);

  useEffect(() => {
    alive.current = true;
    setVideo(IDLE);
    return () => {
      alive.current = false;
      if (timer.current) window.clearTimeout(timer.current);
    };
  }, [storyId]);

  const save = useCallback(() => {
    const link = document.createElement("a");
    link.href = getApiUrl(`/api/stories/${storyId}/video/file`);
    link.setAttribute("download", `${title}.mp4`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    showToast(`Saved ${title} as a video to your Downloads folder.`, "success");
  }, [storyId, title, showToast]);

  const follow = useCallback(
    (state: StoryVideoState) => {
      if (!alive.current) return;
      setVideo(state);
      if (state.state === "ready") {
        save();
        setVideo(IDLE);
      } else if (state.state === "failed") {
        showToast(`${title} couldn't be made into a video. Try again.`, "warning");
        setVideo(IDLE);
      } else if (state.state === "waiting" || state.state === "making") {
        timer.current = window.setTimeout(async () => {
          try {
            const res = await apiFetch(`/api/stories/${storyId}/video`);
            follow(res.ok ? await res.json() : { state: "failed", progress: 0 });
          } catch {
            follow({ state: "failed", progress: 0 });
          }
        }, POLL_MS);
      }
    },
    [storyId, title, save, showToast],
  );

  const start = useCallback(async () => {
    if (!storyId || video.state === "waiting" || video.state === "making") return;
    try {
      const res = await apiFetch(`/api/stories/${storyId}/video`, { method: "POST" });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      const state: StoryVideoState = await res.json();
      if (state.state === "waiting" || state.state === "making") {
        showToast(`Making a video of ${title}. It goes to your Downloads folder when it's ready.`, "info");
      }
      follow(state);
    } catch {
      showToast(`${title} couldn't be made into a video. Try again.`, "warning");
    }
  }, [storyId, title, video.state, follow, showToast]);

  return { video, start, busy: video.state === "waiting" || video.state === "making", label: storyVideoLabel(video) };
}
