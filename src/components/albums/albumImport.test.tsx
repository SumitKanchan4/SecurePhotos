/**
 * T56 (owner, 2026-12-05): adding files from this computer to an album. The dialog closes as soon
 * as the files are chosen; the album page shows the count, the time left and Stop while the
 * photos come in, then what happened.
 */
import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { invoke } from "@tauri-apps/api/core";
import { useAppStore } from "../../store/useAppStore";
import type { AlbumItem, ImportProgressState, PhotoItem } from "../../types";
import { AddPhotosDialog, LIBRARY_PAGE } from "./AddPhotosDialog";
import { AlbumPage } from "./AlbumPage";
import { albumImportLine, albumImportSummary } from "./albumsFormat";

vi.mock("@tauri-apps/api/core", () => ({ invoke: vi.fn(async () => null) }));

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

const photo = (id: number): PhotoItem => ({
  id,
  filename: `IMG_${id}.jpg`,
  filepath: `p/${id}.jpg`,
  file_size: 1000,
  mime_type: "image/jpeg",
  width: 4000,
  height: 3000,
  taken_at: "2026-11-10 12:00:00",
  is_favorite: false,
  is_encrypted: false,
  is_optimized: true,
  is_enhanced: true,
});

const ALBUM: AlbumItem = { id: 7, name: "Goa 2026", is_vault: false, is_favorite: false, photo_count: 0 };

type Call = { url: string; init?: RequestInit };
let calls: Call[];
type Route = unknown | (() => Promise<Response>);

function mockEngine(routes: Record<string, Route>) {
  calls = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init });
      const path = url.replace("http://127.0.0.1:50123", "");
      const method = init?.method ?? "GET";
      const route = routes[`${method} ${path}`] ?? routes[`${method} ${path.split("?")[0]}`];
      if (typeof route === "function") return (route as () => Promise<Response>)();
      return new Response(JSON.stringify(route ?? {}), { status: 200 });
    }),
  );
}

const progress = (extra: Partial<ImportProgressState>): ImportProgressState => ({
  is_active: true,
  total_count: 3,
  completed_count: 0,
  current_filename: "",
  album_id: 7,
  album_name: "Goa 2026",
  imported: 0,
  skipped: 0,
  ...extra,
});

beforeEach(() => {
  useAppStore.setState({ apiBaseUrl: "http://127.0.0.1:50123", apiToken: "t", showToast: vi.fn(), selectedPhotoIds: new Set<number>(), gridDensity: "comfortable", pendingOpen: null });
  vi.mocked(invoke).mockReset();
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("album import wording", () => {
  it("says how far the import is and what happened", () => {
    expect(albumImportLine({ completed: 12, total: 43 })).toBe("Adding 12 of 43");
    expect(albumImportLine({ completed: 0, total: 0 })).toBe("Getting ready…");
    expect(albumImportLine({ completed: 3, total: 9, stopping: true })).toBe("Stopping after this file…");
    expect(albumImportLine({ completed: 0, total: 9, waiting: true })).toBe("Waiting for another import to finish…");

    expect(albumImportSummary({ imported: 41, skipped: 2, failed: 0, album_linked_count: 43 }, "Goa")).toEqual({
      headline: "Added 43 items to Goa",
      details: ["2 were already in your library, so they weren't copied again"],
      tone: "success",
    });
    const someUnreadable = albumImportSummary({ imported: 40, skipped: 0, failed: 3, album_linked_count: 40 }, "Goa");
    expect(someUnreadable.details).toEqual(["3 couldn't be read"]); // never left out when something was added
    expect(someUnreadable.tone).toBe("warning");
    expect(albumImportSummary({ imported: 5, skipped: 0, failed: 0, cancelled: true, album_linked_count: 5 }, "Goa").headline).toBe("Stopped. Added 5 items to Goa");
    expect(albumImportSummary({ imported: 0, skipped: 4, failed: 0, album_linked_count: 0 }, "Goa").headline).toBe("Everything you chose is already in Goa");
    expect(albumImportSummary({ imported: 0, skipped: 0, failed: 2, album_linked_count: 0 }, "Goa")).toMatchObject({ headline: "Nothing was added", tone: "warning" });
  });
});

describe("AddPhotosDialog", () => {
  const openDialog = (props: Partial<React.ComponentProps<typeof AddPhotosDialog>> = {}) => {
    const onImportFiles = vi.fn();
    render(<AddPhotosDialog albumId={7} albumName="Goa 2026" existingIds={new Set()} onClose={vi.fn()} onAdded={vi.fn()} onImportFiles={onImportFiles} {...props} />);
    return { onImportFiles };
  };

  it("says the library is empty (not that everything is in the album) and hands chosen files to the album page", async () => {
    mockEngine({ "GET /api/photos": [] });
    vi.mocked(invoke).mockResolvedValue(["C:\\pics\\a.jpg", "C:\\pics\\b.jpg"]);
    const { onImportFiles } = openDialog();
    expect(await screen.findByRole("heading", { name: "Your library is empty" })).toBeInTheDocument();
    expect(screen.queryByText(/already in this album/)).not.toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Choose files…" }));
    });
    expect(invoke).toHaveBeenCalledWith("select_import_files");
    expect(onImportFiles).toHaveBeenCalledWith(["C:\\pics\\a.jpg", "C:\\pics\\b.jpg"]);
    // The dialog doesn't import (and wait) itself any more.
    expect(calls.some((c) => c.url.includes("/api/photos/import"))).toBe(false);
  });

  it("looks past the first page of the library when it is all in the album already", async () => {
    const firstPage = Array.from({ length: LIBRARY_PAGE }, (_, i) => photo(i + 1));
    mockEngine({
      [`GET /api/photos?limit=${LIBRARY_PAGE}&offset=0`]: firstPage,
      [`GET /api/photos?limit=${LIBRARY_PAGE}&offset=${LIBRARY_PAGE}`]: [photo(9001), photo(9002)],
    });
    openDialog({ existingIds: new Set(firstPage.map((p) => p.id)) });
    expect(await screen.findByRole("checkbox", { name: "IMG_9001.jpg" })).toBeInTheDocument();
    expect(screen.getAllByRole("checkbox")).toHaveLength(2);
    expect(calls.map((c) => c.url)).toContain(`http://127.0.0.1:50123/api/photos?limit=${LIBRARY_PAGE}&offset=${LIBRARY_PAGE}`);
  });

  it("says when every photo of the library is already in the album", async () => {
    mockEngine({ "GET /api/photos": [photo(1)] });
    openDialog({ existingIds: new Set([1]) });
    expect(await screen.findByRole("heading", { name: "Every photo is already here" })).toBeInTheDocument();
  });
});

describe("AlbumPage import from this computer", () => {
  it("closes the dialog at once, shows the count and Stop, fills the album, then says what happened", async () => {
    let finishImport: (value: Response) => void = () => {};
    let albumPhotos: PhotoItem[] = [];
    mockEngine({
      "GET /api/albums/7": () => Promise.resolve(new Response(JSON.stringify({ ...ALBUM, photos: albumPhotos }))),
      "GET /api/photos": [],
      "POST /api/photos/import": () => new Promise<Response>((resolve) => (finishImport = resolve)),
      "POST /api/photos/import/cancel": { status: "stopping" },
    });
    vi.mocked(invoke).mockResolvedValue(["C:\\pics\\a.jpg", "C:\\pics\\b.jpg", "C:\\pics\\c.jpg"]);
    const page = (importProgress: ImportProgressState | null) => (
      <AlbumPage target={{ kind: "album", album: ALBUM }} savedStories={[]} onBack={vi.fn()} onChanged={vi.fn()} importProgress={importProgress} />
    );
    const { rerender } = render(page(null));
    expect(await screen.findByText("This album is empty")).toBeInTheDocument();

    fireEvent.click(screen.getAllByRole("button", { name: "+ Add photos" })[0]);
    const chooseFiles = await screen.findByRole("button", { name: "Choose files…" });
    await act(async () => {
      fireEvent.click(chooseFiles);
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const body = JSON.parse(String(calls.find((c) => c.url.endsWith("/api/photos/import"))?.init?.body));
    expect(body).toEqual({ file_paths: ["C:\\pics\\a.jpg", "C:\\pics\\b.jpg", "C:\\pics\\c.jpg"], album_id: 7, mode: "managed" });
    expect(screen.getByRole("status")).toHaveTextContent("Adding 0 of 3");
    expect(screen.getByRole("heading", { name: "Bringing your photos in" })).toBeInTheDocument();

    // The engine reports progress; the album is fetched again and shows the first photo.
    vi.useFakeTimers({ shouldAdvanceTime: true });
    albumPhotos = [photo(1)];
    rerender(page(progress({ completed_count: 1, album_linked: 1, started_at: Date.now() / 1000 - 10 })));
    expect(screen.getByRole("status")).toHaveTextContent("Adding 1 of 3");
    await act(async () => {
      vi.advanceTimersByTime(2600);
    });
    vi.useRealTimers();
    await waitFor(() => expect(document.querySelector('[data-photo-id="1"]')).not.toBeNull());

    await act(async () => {
      fireEvent.click(within(screen.getByRole("status")).getByRole("button", { name: "Stop" }));
    });
    expect(calls.some((c) => c.url.endsWith("/api/photos/import/cancel") && c.init?.method === "POST")).toBe(true);
    expect(screen.getByRole("status")).toHaveTextContent("Stopping after this file…");

    albumPhotos = [photo(1), photo(2)];
    await act(async () => {
      finishImport(new Response(JSON.stringify({ total_found: 3, imported: 2, skipped: 0, failed: 1, imported_photo_ids: [1, 2], album_linked_count: 2, cancelled: false, failed_names: ["c.jpg"] })));
    });
    rerender(page(progress({ is_active: false })));
    const done = await screen.findByRole("status");
    expect(done).toHaveTextContent("Added 2 items to Goa 2026");
    expect(done).toHaveTextContent("1 couldn't be read");
    expect(within(done).getByText("c.jpg")).toBeInTheDocument();
    fireEvent.click(within(done).getByRole("button", { name: "Close" }));
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
  });

  it("follows an import into this album that started before the page was opened", async () => {
    mockEngine({ "GET /api/albums/7": { ...ALBUM, photos: [] } });
    render(
      <AlbumPage
        target={{ kind: "album", album: ALBUM }}
        savedStories={[]}
        onBack={vi.fn()}
        onChanged={vi.fn()}
        importProgress={progress({ completed_count: 2, total_count: 9 })}
      />,
    );
    expect(await screen.findByRole("status")).toHaveTextContent("Adding 2 of 9");
  });
});
