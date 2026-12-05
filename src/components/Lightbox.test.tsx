import { act, fireEvent, render, screen, within } from "@testing-library/react";
import React, { useEffect, useState } from "react";
import { flushSync } from "react-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { useAppStore } from "../store/useAppStore";
import type { PhotoItem } from "../types";
import { Lightbox } from "./Lightbox";

vi.mock("../services/external", () => ({ openExternal: vi.fn() }));

const photo = (id: number): PhotoItem => ({
  id,
  filename: `photo_${id}.jpg`,
  filepath: `originals/photo_${id}.jpg`,
  file_size: 1000,
  mime_type: "image/jpeg",
  width: 4000,
  height: 3000,
  is_favorite: false,
  is_encrypted: false,
  is_optimized: true,
  is_enhanced: true,
});

/** Like App: a global Escape handler that clears the selection, next to the viewer. */
function Harness({ onClose }: { onClose: () => void }) {
  // Opens after mount, so (as in App) the global Escape listener is registered before the viewer's.
  const [open, setOpen] = useState(false);
  useEffect(() => setOpen(true), []);
  const [index, setIndex] = useState(0);
  const clearSelection = useAppStore((s) => s.clearSelection);
  useAppStore((s) => s.selectedPhotoIds); // re-render when the selection changes, as App does
  useEffect(() => {
    // flushSync: in a real browser React re-renders between two window listeners of one key
    // press (microtasks run in between); jsdom's dispatchEvent doesn't, so force it here.
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && flushSync(() => clearSelection());
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [clearSelection]);
  return (
    <Lightbox
      photos={[photo(1), photo(2), photo(3)]}
      currentIndex={index}
      isOpen={open}
      onClose={() => {
        onClose();
        setOpen(false);
      }}
      onNavigate={setIndex}
      indexOffset={40}
      totalCount={1218}
    />
  );
}

beforeEach(() => {
  useAppStore.setState({ apiBaseUrl: "http://127.0.0.1:50123", apiToken: "t", selectedPhotoIds: new Set<number>(), searchQuery: "", pendingOpen: null });
});

describe("one photo's size (T40)", () => {
  it("brings an enlarged photo back to its own size from the details, and shows the new file", async () => {
    const posts: { url: string; body: unknown }[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          posts.push({ url, body: JSON.parse(String(init.body)) });
          return new Response(JSON.stringify({ width: 720, height: 540, file_size: 58000, changed: true }));
        }
        if (url.includes("/context")) {
          return new Response(
            JSON.stringify({ people: [], albums: [], imported_at: null, copied_into_library: true, width: 3840, height: 2880, original_width: 720, original_height: 540, size_choice: null }),
          );
        }
        return new Response("{}");
      }),
    );
    const onLibraryChanged = vi.fn();
    render(<Lightbox photos={[{ ...photo(1), width: 3840, height: 2880 }]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} onLibraryChanged={onLibraryChanged} />);
    fireEvent.click(screen.getByRole("button", { name: "Show details" }));
    const sizes = await screen.findByRole("group", { name: "Photo size" });
    expect(within(sizes).getByRole("button", { name: "4K" })).toHaveAttribute("aria-pressed", "true");
    // Enlarged by an older version without AI (T47): it says so, and how to redo it with AI.
    expect(screen.getByText("Enlarged to 4K without AI. Choose 4K again to enlarge it with AI.")).toBeInTheDocument();
    fireEvent.click(within(sizes).getByRole("button", { name: "Own size" }));
    await vi.waitFor(() => expect(onLibraryChanged).toHaveBeenCalled());
    expect(posts).toEqual([{ url: "http://127.0.0.1:50123/api/photo-size/1", body: { size: "auto" } }]);
    expect(within(sizes).getByRole("button", { name: "Own size" })).toHaveAttribute("aria-pressed", "true");
    // A new address, so the browser doesn't show its cached copy of the old file.
    const shown = screen.getAllByRole("img", { name: "Photo" }).find((i) => i.getAttribute("decoding") === "async")!;
    expect(shown.getAttribute("src")).toContain("/api/photos/1/preview?rev=1");
    vi.unstubAllGlobals();
  });

  it("T47: enlarging a small photo with AI goes to the queue, says so, and shows the photo when it is made", async () => {
    const posts: unknown[] = [];
    vi.stubGlobal(
      "fetch",
      vi.fn(async (url: string, init?: RequestInit) => {
        if (init?.method === "POST") {
          posts.push(JSON.parse(String(init.body)));
          return new Response(JSON.stringify({ queued: true, waiting: 2, width: 960, height: 1280, file_size: 70000, changed: false }));
        }
        if (url.includes("/context")) {
          return new Response(
            JSON.stringify({ people: [], albums: [], imported_at: null, copied_into_library: true, width: 960, height: 1280, original_width: 960, original_height: 1280, size_choice: null }),
          );
        }
        return new Response("{}");
      }),
    );
    const small = { ...photo(1), width: 960, height: 1280 };
    const onLibraryChanged = vi.fn();
    const { rerender } = render(<Lightbox photos={[small]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} onLibraryChanged={onLibraryChanged} />);
    fireEvent.click(screen.getByRole("button", { name: "Show details" }));
    const sizes = await screen.findByRole("group", { name: "Photo size" });
    fireEvent.click(within(sizes).getByRole("button", { name: "8K" }));
    await screen.findByText("In the queue: being enlarged to 8K with AI. Check back later.");
    expect(posts).toEqual([{ size: "8k" }]);
    expect(useAppStore.getState().toast?.message).toBe(
      "Added to the queue: this photo is being enlarged to 8K with AI after 1 other photo. Check back later; Activity shows how it's going.",
    );
    expect(within(sizes).getByLabelText("In the queue")).toBeInTheDocument();
    expect(within(sizes).getByRole("button", { name: "Own size" })).toHaveAttribute("aria-pressed", "true");  // Not made yet.
    expect(onLibraryChanged).not.toHaveBeenCalled();
    // Pressing 8K again while it waits does nothing.
    fireEvent.click(within(sizes).getByRole("button", { name: /8K/ }));
    expect(posts).toHaveLength(1);

    // The queue made it (App passes what the progress poll reports).
    const made = [{ n: 1, photo_id: 1, size: "8k", width: 5760, height: 7680, ai: true }];
    rerender(<Lightbox photos={[small]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} onLibraryChanged={onLibraryChanged} enlargeFinished={made} />);
    await screen.findByText("Enlarged to 8K with AI: cleaner edges, but no detail the photo never had.");
    expect(within(sizes).getByRole("button", { name: "8K" })).toHaveAttribute("aria-pressed", "true");
    const shown = screen.getAllByRole("img", { name: "Photo" }).find((i) => i.getAttribute("decoding") === "async")!;
    expect(shown.getAttribute("src")).toContain("/api/photos/1/preview?rev=1");
    vi.unstubAllGlobals();
  });
});

describe("Lightbox loading (A8: smooth)", () => {
  it("shows the thumbnail at once, then the screen-sized preview; the full photo only when zoomed in", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200 })));
    const loading: HTMLImageElement[] = [];
    const RealImage = window.Image;
    vi.stubGlobal("Image", function FakeImage() {
      const img = new RealImage();
      loading.push(img);
      return img;
    });
    render(<Lightbox photos={[photo(1), photo(2)]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} />);
    const placeholder = screen.getByTestId("viewer-placeholder");
    expect(placeholder.getAttribute("src")).toContain("/api/photos/1/thumbnail");
    const shown = () => screen.getAllByRole("img", { name: "Photo" }).find((i) => i.getAttribute("decoding") === "async")!;
    const main = shown();
    expect(main.getAttribute("src")).toContain("/api/photos/1/preview");
    expect(main).toHaveStyle({ opacity: "0" });
    expect(screen.queryByText(/Loading Enhanced Photo/)).not.toBeInTheDocument();
    fireEvent.load(main);
    expect(screen.queryByTestId("viewer-placeholder")).not.toBeInTheDocument();
    expect(main).toHaveStyle({ opacity: "1" });
    fireEvent.keyDown(window, { key: "+" });
    fireEvent.keyDown(window, { key: "+" });
    // The preview stays on screen until the full photo has loaded (never a blank viewer).
    expect(shown().getAttribute("src")).toContain("/api/photos/1/preview");
    const full = loading.find((img) => img.src.includes("/api/photos/1/original"))!;
    act(() => full.onload?.(new Event("load")));
    expect(shown().getAttribute("src")).toContain("/api/photos/1/original");
    vi.unstubAllGlobals();
  });

  it("has visible zoom buttons (owner feedback 2026-11-18) that work like Windows Photos (T44)", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200 })));
    render(<Lightbox photos={[photo(1), photo(2)]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} />);
    const zoom = screen.getByRole("group", { name: "Zoom" });
    const label = () => within(zoom).getAllByRole("button")[1].textContent;
    expect(label()).toBe("Fit");
    expect(within(zoom).getByRole("button", { name: "Zoom out" })).toBeDisabled();
    fireEvent.click(within(zoom).getByRole("button", { name: "Zoom in" }));
    const zoomedOnce = label();
    expect(zoomedOnce).toMatch(/^\d+%$/); // The percentage of the photo's real pixels.
    fireEvent.click(within(zoom).getByRole("button", { name: "Zoom in" }));
    fireEvent.click(within(zoom).getByRole("button", { name: "Zoom out" }));
    expect(label()).toBe(zoomedOnce);
    fireEvent.click(within(zoom).getByRole("button", { name: "Fit to screen" }));
    expect(label()).toBe("Fit");
    // From Fit, the middle button shows the photo at its real pixels: 100%, filling the viewer.
    fireEvent.click(within(zoom).getByRole("button", { name: "Zoom to actual size" }));
    expect(label()).toBe("100%");
    const shown = screen.getAllByRole("img", { name: "Photo" }).find((i) => i.getAttribute("decoding") === "async")!;
    expect(shown).toHaveStyle({ width: "4000px", height: "3000px" });
    expect(parseFloat(shown.style.left)).toBeLessThanOrEqual(0); // Bigger than the viewer: no empty space at the edges.
    vi.unstubAllGlobals();
  });

  it("zooms with the wheel towards the mouse and pans only as far as the photo's edges (T44)", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 200 })));
    render(<Lightbox photos={[photo(1)]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} />);
    const shown = () => screen.getAllByRole("img", { name: "Photo" }).find((i) => i.getAttribute("decoding") === "async")!;
    const fitWidth = parseFloat(shown().style.width);
    for (let i = 0; i < 6; i++) fireEvent.wheel(shown(), { deltaY: -100, clientX: 100, clientY: 100 });
    expect(parseFloat(shown().style.width)).toBeGreaterThan(fitWidth * 3);
    // Drag far to the right: the photo's left edge stops at the viewer's left edge.
    fireEvent.mouseDown(shown(), { clientX: 500, clientY: 300 });
    fireEvent.mouseMove(window, { clientX: 50000, clientY: 300 });
    fireEvent.mouseUp(window);
    expect(parseFloat(shown().style.left)).toBeCloseTo(0);
    vi.unstubAllGlobals();
  });
});

describe("Lightbox keyboard", () => {
  it("closes on Escape even when Escape also clears a selection", () => {
    useAppStore.setState({ selectedPhotoIds: new Set([5, 6]) });
    const onClose = vi.fn();
    render(<Harness onClose={onClose} />);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledOnce();
    expect(useAppStore.getState().selectedPhotoIds.size).toBe(0);
  });

  it("counts position in the whole library and steps with the arrow keys", () => {
    render(<Harness onClose={vi.fn()} />);
    expect(screen.getByText("41 of 1,218")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "ArrowRight" });
    expect(screen.getByText("42 of 1,218")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "ArrowLeft" });
    expect(screen.getByText("41 of 1,218")).toBeInTheDocument();
  });
});

describe("Lightbox layout (redesign R3)", () => {
  const rich: PhotoItem = {
    ...photo(7),
    caption: "baga beach, sunset",
    taken_at: "2026-11-08 18:12:00",
    camera_make: "Google",
    camera_model: "Pixel 9 Pro",
    aperture: 1.7,
    iso: 50,
    width: 7680,
    height: 5760,
  };

  function renderViewer(props: Partial<React.ComponentProps<typeof Lightbox>> = {}) {
    const handlers = { onClose: vi.fn(), onNavigate: vi.fn(), onToggleFavorite: vi.fn(), onDelete: vi.fn() };
    render(<Lightbox photos={[photo(6), rich, photo(8)]} currentIndex={1} isOpen {...handlers} {...props} />);
    return handlers;
  }

  it("keeps the surround dark in both themes while the details panel follows the theme", () => {
    useAppStore.setState({ theme: "light" });
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ people: [], albums: [], imported_at: null, copied_into_library: true }))));
    renderViewer();
    expect(screen.getByRole("dialog")).toHaveAttribute("data-theme", "dark");
    expect(screen.queryByRole("complementary", { name: "Details" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show details" }));
    expect(screen.getByRole("complementary", { name: "Details" })).toHaveAttribute("data-theme", "light");
    vi.unstubAllGlobals();
  });

  it("opens with details hidden every time, even if they were open last time", () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ people: [], albums: [], imported_at: null, copied_into_library: true }))));
    const props = { photos: [rich], currentIndex: 0, onClose: vi.fn(), onNavigate: vi.fn() };
    const { rerender } = render(<Lightbox {...props} isOpen />);
    fireEvent.click(screen.getByRole("button", { name: "Show details" }));
    expect(screen.getByRole("complementary", { name: "Details" })).toBeInTheDocument();
    rerender(<Lightbox {...props} isOpen={false} />);
    rerender(<Lightbox {...props} isOpen />);
    expect(screen.queryByRole("complementary", { name: "Details" })).not.toBeInTheDocument();
    vi.unstubAllGlobals();
  });

  it("shows a friendly title, the 8K chip beside it and the date", () => {
    renderViewer();
    expect(screen.getByRole("heading", { name: "Baga beach, sunset" })).toBeInTheDocument();
    expect(screen.getByTitle("Enhanced to 8K")).toHaveTextContent("8K");
    expect(screen.getByText("Sun 8 Nov 2026 · 6:12 pm")).toBeInTheDocument();
  });

  it("keeps Trash and Move to Vault apart from the everyday actions", () => {
    const { onToggleFavorite } = renderViewer();
    const bar = screen.getByRole("banner");
    const order = Array.from(bar.querySelectorAll("button")).map((b) => b.getAttribute("aria-label"));
    // T58: Turn right after the zoom, and the … menu (Turn left / Turn right) for every photo.
    expect(order).toEqual(["Back", "Zoom out", "Zoom to actual size", "Zoom in", "Turn right", "Add to favourites", "More", "Download", "Show details", "Move to Trash", "Move to Vault"]);
    fireEvent.click(screen.getByRole("button", { name: "Add to favourites" }));
    expect(onToggleFavorite).toHaveBeenCalledWith(7);
    expect(screen.getByRole("button", { name: "Remove from favourites" })).toHaveAttribute("aria-pressed", "true");
  });

  it("offers the original or a print-ready copy, and Escape closes the menu before the viewer", () => {
    const { onClose } = renderViewer();
    fireEvent.click(screen.getByRole("button", { name: "Download" }));
    expect(screen.getByRole("menuitem", { name: /Photo/ })).toBeInTheDocument();
    expect(screen.getByRole("menuitem", { name: /Print-ready copy/ })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(onClose).not.toHaveBeenCalled();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(onClose).toHaveBeenCalledOnce();
  });

  it("steps with the arrows and the filmstrip", () => {
    const { onNavigate } = renderViewer();
    fireEvent.click(screen.getByRole("button", { name: "Next photo" }));
    expect(onNavigate).toHaveBeenLastCalledWith(2);
    fireEvent.click(screen.getByRole("button", { name: "Previous photo" }));
    expect(onNavigate).toHaveBeenLastCalledWith(0);
    const strip = screen.getByRole("navigation", { name: "Nearby photos" });
    expect(strip.querySelector("[aria-current=true]")?.getAttribute("aria-label")).toMatch(/^Open Baga beach, sunset, 2 of \d+$/);
    // Device-made names ("photo_8.jpg") are never shown: the button says what it is and where.
    fireEvent.click(screen.getByRole("button", { name: /^Open Photo, 3 of \d+$/ }));
    expect(onNavigate).toHaveBeenLastCalledWith(2);
  });

  it("loads people and albums into the details panel and opens a person's page", async () => {
    const fetchMock = vi.fn(async () =>
      new Response(
        JSON.stringify({
          people: [{ id: 3, name: "Rohan", face_id: 41 }],
          albums: [{ id: 9, name: "Goa 2026" }],
          imported_at: "2026-11-09 10:00:00",
          copied_into_library: true,
        }),
      ),
    );
    vi.stubGlobal("fetch", fetchMock);
    const { onClose } = renderViewer();
    fireEvent.keyDown(window, { key: "i" });
    expect(await screen.findByRole("button", { name: /Rohan/ })).toBeInTheDocument();
    expect((fetchMock.mock.calls as unknown as [string][]).map((c) => c[0])).toContain("http://127.0.0.1:50123/api/photos/7/context");
    expect(screen.getByText("Google Pixel 9 Pro")).toBeInTheDocument();
    expect(screen.getByText("f/1.7 · ISO 50")).toBeInTheDocument();
    expect(screen.getByText("Copied into your library")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Goa 2026" })).toBeInTheDocument();

    // Opens Rohan's page directly (R9c), not a hidden name filter.
    fireEvent.click(screen.getByRole("button", { name: /Rohan/ }));
    expect(useAppStore.getState()).toMatchObject({ activeTab: "people", pendingOpen: { kind: "person", id: 3 }, searchQuery: "" });
    expect(onClose).toHaveBeenCalled();
    vi.unstubAllGlobals();
  });

  it("offers Restore instead of Move to Vault for a vault photo and never asks for its people", () => {
    const fetchMock = vi.fn(async () => new Response("{}"));
    vi.stubGlobal("fetch", fetchMock);
    render(<Lightbox photos={[{ ...rich, is_encrypted: true }]} currentIndex={0} isOpen onClose={vi.fn()} onNavigate={vi.fn()} />);
    expect(screen.getByRole("button", { name: "Restore to library" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Move to Vault" })).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Show details" }));
    expect(fetchMock.mock.calls.some((c) => String((c as unknown[])[0]).includes("/context"))).toBe(false);
    expect(screen.queryByRole("navigation", { name: "Nearby photos" })).not.toBeInTheDocument();
    vi.unstubAllGlobals();
  });
});

describe("clearSelection", () => {
  it("leaves the store untouched when nothing is selected", () => {
    const before = useAppStore.getState().selectedPhotoIds;
    useAppStore.getState().clearSelection();
    expect(useAppStore.getState().selectedPhotoIds).toBe(before);
  });
});
