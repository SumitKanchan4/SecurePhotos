/**
 * T58 / T59 (owner, 2026-12-05): turning a photo by hand, remembered in the library, and crops
 * (album covers, collage ideas) that aim at the faces instead of the centre.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { useAppStore } from "../../store/useAppStore";
import type { AlbumItem, PhotoItem } from "../../types";
import { Lightbox } from "../Lightbox";
import { AlbumsView } from "../AlbumsView";
import { AlbumPage } from "../albums/AlbumPage";
import { turnMessage } from "../photos/turnPhotos";
import { getThumbnailUrl, notePhotoTurned, withTurnMark } from "../../services/api";
import { focusPosition } from "../../utils/photoFocus";
import { resetPhotoFocus } from "../../hooks/usePhotoFocus";

vi.mock("../../services/external", () => ({ openExternal: vi.fn() }));

const sizeProps = ["clientWidth", "clientHeight"] as const;
const originals = sizeProps.map((prop) => Object.getOwnPropertyDescriptor(HTMLElement.prototype, prop));
beforeAll(() => {
  Object.defineProperty(HTMLElement.prototype, "clientWidth", { configurable: true, get: () => 1100 });
  Object.defineProperty(HTMLElement.prototype, "clientHeight", { configurable: true, get: () => 800 });
});
afterAll(() => {
  sizeProps.forEach((prop, i) => {
    if (originals[i]) Object.defineProperty(HTMLElement.prototype, prop, originals[i]!);
  });
});

const photo = (id: number, extra: Partial<PhotoItem> = {}): PhotoItem => ({
  id,
  filename: `photo_${id}.jpg`,
  filepath: `originals/photo_${id}.jpg`,
  file_size: 1000,
  mime_type: "image/jpeg",
  width: 1600,
  height: 900,
  taken_at: "2015-10-01 00:00:00",
  is_favorite: false,
  is_encrypted: false,
  is_optimized: true,
  is_enhanced: true,
  ...extra,
});

type Call = { url: string; init?: RequestInit };
let calls: Call[];

function mockEngine(routes: Record<string, unknown | ((init?: RequestInit) => Response)>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      const path = url.replace("http://127.0.0.1:50123", "").split("?")[0];
      const route = routes[`${init?.method ?? "GET"} ${path}`];
      if (typeof route === "function") return (route as (init?: RequestInit) => Response)(init);
      return new Response(JSON.stringify(route ?? {}), { status: 200 });
    }),
  );
}

const posted = (suffix: string) => calls.filter((c) => c.url.split("?")[0].endsWith(suffix) && c.init?.method === "POST");

beforeEach(() => {
  useAppStore.setState({ apiBaseUrl: "http://127.0.0.1:50123", apiToken: "t", showToast: vi.fn(), selectedPhotoIds: new Set<number>(), searchQuery: "", pendingOpen: null, gridDensity: "comfortable" });
  resetPhotoFocus();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("turn wording and addresses", () => {
  it("says what was turned, and what couldn't be", () => {
    expect(turnMessage({ turned: 3, skipped: 0 }, "right")).toEqual({ text: "Turned 3 photos to the right.", tone: "success" });
    expect(turnMessage({ turned: 1, skipped: 2 }, "left").text).toBe("Turned 1 photo to the left. 2 weren't turned: videos and vault items can't be.");
    expect(turnMessage({ turned: 0, skipped: 1 }, "left")).toEqual({ text: "Nothing was turned. 1 item wasn't turned: videos and vault items can't be.", tone: "warning" });
  });

  it("gives a turned photo new picture addresses, so no screen shows the old picture", () => {
    mockEngine({});
    const before = getThumbnailUrl(77);
    expect(before).toBe("http://127.0.0.1:50123/api/photos/77/thumbnail?v=3");
    notePhotoTurned(77);
    const after = getThumbnailUrl(77);
    expect(after).toMatch(/thumbnail\?v=3&t=\d+$/);
    notePhotoTurned(77);
    expect(getThumbnailUrl(77)).not.toBe(after); // turning again (or back) is new again
    expect(withTurnMark("http://x/api/photos/77/preview", 77)).toMatch(/preview\?t=\d+$/);
    expect(withTurnMark("http://x/api/photos/78/preview", 78)).toBe("http://x/api/photos/78/preview");
    // The browser's copy under the plain address is refreshed too.
    expect(calls.some((c) => c.url === before && c.init?.cache === "reload")).toBe(true);
  });

  it("aims a crop at the faces, or a little above the middle without faces", () => {
    expect(focusPosition({ 5: [0.56, 0.2] }, 5)).toBe("56.0% 20.0%");
    expect(focusPosition({ 5: [0.56, 0.2] }, 6)).toBe("50.0% 40.0%");
    expect(focusPosition({ 5: [1.4, -0.2] }, 5)).toBe("100.0% 0.0%");
  });
});

describe("turning in the viewer", () => {
  const turned = { id: 1, rotation: 90, width: 900, height: 1600 };

  it("turns with the button or Ctrl+R, and shows the turned picture at once", async () => {
    mockEngine({ "POST /api/photos/1/turn": turned });
    const onLibraryChanged = vi.fn();
    render(<Lightbox photos={[photo(1)]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} onLibraryChanged={onLibraryChanged} />);
    const previewBefore = Array.from(document.querySelectorAll("img")).map((i) => i.getAttribute("src")).find((s) => s?.includes("/preview"));

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Turn right" }));
    });
    expect(JSON.parse(String(posted("/api/photos/1/turn")[0].init?.body))).toEqual({ direction: "right" });
    expect(onLibraryChanged).toHaveBeenCalled();
    const previewAfter = Array.from(document.querySelectorAll("img")).map((i) => i.getAttribute("src")).find((s) => s?.includes("/preview"));
    expect(previewAfter).not.toBe(previewBefore);
    expect(previewAfter).toMatch(/t=\d+/);

    const right = new KeyboardEvent("keydown", { key: "r", ctrlKey: true, bubbles: true, cancelable: true });
    await act(async () => {
      window.dispatchEvent(right);
    });
    expect(right.defaultPrevented).toBe(true); // Ctrl+R turns the photo, it never reloads the app
    const left = new KeyboardEvent("keydown", { key: "R", ctrlKey: true, shiftKey: true, bubbles: true, cancelable: true });
    await act(async () => {
      window.dispatchEvent(left);
    });
    expect(posted("/api/photos/1/turn").map((c) => JSON.parse(String(c.init?.body)).direction)).toEqual(["right", "right", "left"]);
  });

  it("offers Turn left and Turn right in the … menu, even when there is nothing to improve", async () => {
    mockEngine({ "POST /api/photos/1/turn": turned });
    render(<Lightbox photos={[photo(1)]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} />);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    const menu = screen.getByRole("menu", { name: "More" });
    expect(within(menu).getAllByRole("menuitem").map((b) => b.querySelector("strong")?.textContent)).toEqual(["Turn left", "Turn right"]);
    await act(async () => {
      fireEvent.click(within(menu).getByRole("menuitem", { name: /Turn left/ }));
    });
    expect(JSON.parse(String(posted("/api/photos/1/turn")[0].init?.body))).toEqual({ direction: "left" });
  });

  it("doesn't offer turning for videos or vault items, and says why a turn failed", async () => {
    mockEngine({
      "POST /api/photos/1/turn": () => new Response(JSON.stringify({ detail: "This photo's file isn't on this computer." }), { status: 404 }),
    });
    const { rerender } = render(<Lightbox photos={[photo(2, { mime_type: "video/mp4" })]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Turn right" })).not.toBeInTheDocument();
    rerender(<Lightbox photos={[photo(3, { is_encrypted: true })]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} />);
    expect(screen.queryByRole("button", { name: "Turn right" })).not.toBeInTheDocument();
    rerender(<Lightbox photos={[photo(1)]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} />);
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Turn right" }));
    });
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("This photo's file isn't on this computer.", "warning");
  });
});

describe("turning several photos and cropping around faces", () => {
  const ALBUM: AlbumItem = { id: 7, name: "Goa 2026", is_vault: false, is_favorite: false, photo_count: 2, cover_photo_id: 1, first_taken_at: "2015-10-01", last_taken_at: "2015-10-01" };

  it("turns the selected photos of an album and keeps them selected", async () => {
    mockEngine({
      "GET /api/albums/7": { ...ALBUM, photos: [photo(1), photo(2)] },
      "POST /api/photos/batch-turn": { turned: [{ id: 1 }, { id: 2 }], skipped: 0 },
    });
    render(<AlbumPage target={{ kind: "album", album: ALBUM }} savedStories={[]} onBack={vi.fn()} onChanged={vi.fn()} />);
    await screen.findByText(/2 photos/);
    act(() => useAppStore.setState({ selectedPhotoIds: new Set([1, 2]) }));
    await act(async () => {
      fireEvent.click(within(screen.getByRole("toolbar")).getByRole("button", { name: "Turn left" }));
    });
    expect(JSON.parse(String(posted("/api/photos/batch-turn")[0].init?.body))).toEqual({ photo_ids: [2, 1], direction: "left" }); // newest first, as listed
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("Turned 2 photos to the left.", "success");
    expect(useAppStore.getState().selectedPhotoIds.size).toBe(2);
  });

  it("lays the album out again when one of its photos was turned in the viewer", async () => {
    mockEngine({ "GET /api/albums/7": { ...ALBUM, photos: [photo(1), photo(2)] } });
    render(<AlbumPage target={{ kind: "album", album: ALBUM }} savedStories={[]} onBack={vi.fn()} onChanged={vi.fn()} />);
    await screen.findByText(/2 photos/);
    const loads = () => calls.filter((c) => c.url.endsWith("/api/albums/7") && !c.init?.method).length;
    const before = loads();
    await act(async () => {
      window.dispatchEvent(new CustomEvent("photos-changed", { detail: { action: "turned", photoIds: [1] } }));
    });
    expect(loads()).toBe(before + 1);
  });

  it("aims an album cover at the faces of its photo", async () => {
    mockEngine({
      "GET /api/albums": [ALBUM],
      "GET /api/photos": [],
      "GET /api/stories": [],
      "GET /api/photos/focus": { points: [[1, 0.56, 0.2]] },
    });
    render(<AlbumsView />);
    await screen.findByText("Goa 2026");
    await waitFor(() => {
      const cover = screen.getByRole("region", { name: "Your albums" }).querySelector("img");
      expect(cover?.style.objectPosition).toBe("56.0% 20.0%");
    });
  });
});
