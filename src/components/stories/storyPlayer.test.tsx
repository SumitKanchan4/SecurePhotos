import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAppStore } from "../../store/useAppStore";
import type { MusicTrackItem, StoryModel } from "../../types";
import { StoryPlayerModal } from "../StoryPlayerModal";

const song = (id: string, title: string): MusicTrackItem => ({
  id,
  filename: `${id}.mp3`,
  title,
  artist: "",
  mood: "auto",
  detected_mood: "acoustic",
  auto_tagged: true,
  duration_seconds: 120,
  duration_formatted: "2:00",
  file_size_bytes: 1,
  file_size_formatted: "1 KB",
  stream_url: `/api/stories/music/${id}/stream`,
});

const STORY: StoryModel = {
  id: 5,
  title: "Kerala road trip",
  story_type: "vacation_adventure",
  vibe_mood: "acoustic",
  music_track_path: "",
  audio_url: "/api/stories/music/frames/stream",
  music_track_id: "frames",
  music_title: "Between the Frames",
  slides: [{ photo_id: 1, filename: "a.jpg", taken_at: "2025-01-03", year_label: "2025", transition_type: "fade" }],
} as StoryModel;

type Call = { url: string; init?: RequestInit };
let calls: Call[];

beforeEach(() => {
  calls = [];
  useAppStore.setState({ apiBaseUrl: "http://127.0.0.1:50123", apiToken: "t", showToast: vi.fn() });
  vi.spyOn(HTMLMediaElement.prototype, "play").mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, "pause").mockImplementation(() => {});
  const routes: Record<string, unknown> = {
    "GET /api/stories/5": STORY,
    "GET /api/stories/music": [song("frames", "Between the Frames"), song("veranda", "Sunday on the Veranda")],
    "PUT /api/stories/5/music": { music_track_id: "veranda", music_title: "Sunday on the Veranda", audio_url: "/api/stories/music/veranda/stream" },
  };
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      const body = routes[`${init?.method ?? "GET"} ${url.replace("http://127.0.0.1:50123", "")}`];
      return new Response(JSON.stringify(body ?? {}), { status: 200 });
    }),
  );
});

afterEach(() => {
  cleanup(); // Unmount while play and pause are still stubbed.
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("StoryPlayerModal music (owner, 2026-12-06)", () => {
  it("plays the story's own song, offers only real songs, and keeps a new pick for the story's video", async () => {
    render(<StoryPlayerModal storyId={5} isOpen onClose={vi.fn()} />);
    const button = await screen.findByTitle("Choose Story Soundtrack");
    await waitFor(() => expect(button).toHaveTextContent("Between the Frames"));

    fireEvent.click(button);
    // The made-up chords are gone: only the music library's songs, the story's one ticked.
    expect(screen.queryByText("Ambient Chords")).not.toBeInTheDocument();
    expect(screen.getAllByRole("menuitemradio").map((o) => o.textContent)).toEqual([
      expect.stringContaining("Between the Frames"),
      expect.stringContaining("Sunday on the Veranda"),
    ]);
    expect(screen.getByRole("menuitemradio", { name: /Between the Frames/ })).toHaveAttribute("aria-checked", "true");

    await act(async () => {
      fireEvent.click(screen.getByRole("menuitemradio", { name: /Sunday on the Veranda/ }));
    });
    const put = calls.filter((c) => c.url.endsWith("/api/stories/5/music") && c.init?.method === "PUT");
    expect(put).toHaveLength(1);
    expect(JSON.parse(String(put[0].init?.body))).toEqual({ track_id: "veranda" });
    expect(button).toHaveTextContent("Sunday on the Veranda");
    expect(useAppStore.getState().showToast).not.toHaveBeenCalled();
  });
});
