import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAppStore } from "../../store/useAppStore";
import { ImportedFilesCard } from "./ImportedFilesCard";
import {
  finishedText,
  importedLine,
  removeQuestion,
  shortFolder,
  type ImportedCheck,
  type ImportedDrive,
  type ImportedFilesSummary,
} from "./importedFilesFormat";

const GB = 1024 ** 3;
const MB = 1024 ** 2;
/** Sizes keep their number and unit together with a no-break space; compared as plain text. */
const plain = (text: string | null) => text?.replace(/ /g, " ") ?? null;

const drive = (letter: string, more: Partial<ImportedDrive> = {}): ImportedDrive => ({
  drive: `${letter}:`,
  root: `${letter}:\\`,
  count: 3,
  bytes: 3 * MB,
  bin: true,
  room_bytes: 20 * GB,
  fits: true,
  ...more,
});

const CHECK: ImportedCheck = {
  count: 3,
  bytes: 3 * MB,
  changed: 0,
  gone: 0,
  cloud: 0,
  skipped: 0,
  folders: [{ folder: "C:\\Users\\Asha\\Pictures\\Trip", count: 3 }],
  more_folders: 0,
  drives: [drive("C")],
};

const IDLE: ImportedFilesSummary = {
  count: 3,
  bytes: 3 * MB,
  cloud: 0,
  phase: "idle",
  done: 0,
  total: 0,
  result: null,
  finished: null,
  error: null,
};

describe("Already imported words (T62)", () => {
  it("asks to move to the Recycle Bin and says in red what goes for good", () => {
    const q = removeQuestion({ ...CHECK, count: 5, bytes: 5 * MB, drives: [drive("C"), drive("E", { count: 2, bin: false, room_bytes: null, fits: false })] });
    expect(q.kind).toBe("normal");
    expect(q.title).toBe("Move 5 files to the Recycle Bin?");
    expect(plain(q.message)).toBe(
      "These 5 files are exactly as you imported them and take 5.0 MB. Your library keeps its own copies. You can put them back from the Recycle Bin until you empty it.",
    );
    expect(q.message).toContain("5.0 MB");
    expect(q.warning).toBe("2 files on E: will be deleted permanently: that drive has no Recycle Bin.");
    expect(q.leftAlone).toBeNull();
  });

  it("says it can't be undone once Delete permanently instead is ticked", () => {
    const q = removeQuestion({ ...CHECK, count: 5, bytes: 5 * MB, drives: [drive("C"), drive("E", { count: 2, bin: false, room_bytes: null, fits: false })] }, true);
    expect(q.kind).toBe("normal");
    expect(q.title).toBe("Delete 5 files permanently?");
    expect(plain(q.message)).toBe("These 5 files are exactly as you imported them and take 5.0 MB. Your library keeps its own copies. This can't be undone.");
    expect(q.warning).toBeNull();
  });

  it("says when the Recycle Bin hasn't room and asks about deleting permanently", () => {
    const q = removeQuestion({ ...CHECK, count: 2310, bytes: 30.2 * GB, drives: [drive("C", { count: 2310, bytes: 30.2 * GB, room_bytes: 9.8 * GB, fits: false })] });
    expect(q.kind).toBe("no_room");
    expect(q.title).toBe("Not enough room in the Recycle Bin");
    expect(plain(q.message)).toBe(
      "These 2,310 files take 30.2 GB, but the Recycle Bin on C: has room for only 9.8 GB. If they go in, Windows deletes its oldest items for good to make room. Your library keeps its own copies. Delete them permanently instead? This can't be undone.",
    );
  });

  it("names each drive whose Recycle Bin is too small", () => {
    const q = removeQuestion({
      ...CHECK,
      drives: [drive("C", { bytes: 12 * GB, room_bytes: 2 * GB, fits: false }), drive("D", { bytes: 1 * GB })],
    });
    expect(plain(q.message)).toContain("The files on C: take 12.0 GB, but its Recycle Bin has room for only 2.0 GB.");
  });

  it("asks to delete permanently when no drive has a Recycle Bin", () => {
    const q = removeQuestion({ ...CHECK, count: 1, bytes: 2 * MB, drives: [drive("E", { count: 1, bin: false, room_bytes: null, fits: false })] });
    expect(q.kind).toBe("no_bin");
    expect(q.title).toBe("Delete 1 file permanently?");
    expect(plain(q.message)).toBe("This file is exactly as you imported it and takes 2.0 MB. Your library keeps its own copies.");
    expect(q.warning).toBe("E: has no Recycle Bin, so it will be deleted permanently. This can't be undone.");
  });

  it("says which files are left alone and why", () => {
    const q = removeQuestion({ ...CHECK, changed: 1, cloud: 12, skipped: 2 });
    expect(q.leftAlone).toBe(
      "Left alone: 1 changed since you imported it; 12 in OneDrive or another cloud folder, where removing them would remove them from the cloud too; 2 that couldn't be checked.",
    );
  });

  it("says what removing did", () => {
    expect(plain(finishedText({ recycled: 3, recycled_bytes: 11.9 * GB, deleted: 0, deleted_bytes: 0, failed: 0 }))).toBe(
      "Moved 11.9 GB to the Recycle Bin. Empty it to free the space.",
    );
    expect(plain(finishedText({ recycled: 0, recycled_bytes: 0, deleted: 4, deleted_bytes: 30.2 * GB, failed: 1 }))).toBe("Freed 30.2 GB. 1 file couldn't be removed.");
    expect(plain(finishedText({ recycled: 2, recycled_bytes: GB, deleted: 1, deleted_bytes: 2 * GB, failed: 0 }))).toBe(
      "Freed 2.0 GB and moved 1.0 GB to the Recycle Bin. Empty it to free the rest.",
    );
    expect(finishedText({ recycled: 0, recycled_bytes: 0, deleted: 0, deleted_bytes: 0, failed: 0 })).toBe(
      "Nothing was removed: the files had changed or were gone.",
    );
  });

  it("words the card and shortens long folders", () => {
    expect(importedLine(undefined)).toBe("Checking…");
    expect(importedLine(null)).toBe("Couldn't check right now");
    expect(importedLine({ ...IDLE, count: 1240 })).toBe("1,240 files still in their old folders");
    expect(importedLine({ ...IDLE, count: 1 })).toBe("1 file still in its old folder");
    expect(importedLine({ ...IDLE, count: 0, bytes: 0 })).toBe("Nothing left in the old folders");
    expect(importedLine({ ...IDLE, phase: "checking", done: 340, total: 1240 })).toBe("Checking… 340 of 1,240");
    expect(importedLine({ ...IDLE, error: "check_failed" })).toBe("Couldn't check the files. Try again.");
    const stopped = { recycled: 40, recycled_bytes: 400 * MB, deleted: 0, deleted_bytes: 0, failed: 0 };
    expect(plain(importedLine({ ...IDLE, phase: "done", finished: stopped, error: "remove_failed" }))).toBe(
      "Moved 400 MB to the Recycle Bin. Empty it to free the space. It stopped before the end; the other files are where they were.",
    );
    expect(shortFolder("C:\\Users\\Asha\\Pictures\\Trip")).toBe("C:\\…\\Pictures\\Trip");
    expect(shortFolder("E:\\DCIM\\100")).toBe("E:\\DCIM\\100");
  });
});

type Reply = { status?: number; body: unknown };
type Route = Reply | Reply[];
let posts: { path: string; body: unknown }[];

/** A stand-in engine; a list of replies is used in turn, its last one repeating. */
function mockEngine(routes: Record<string, Route>) {
  posts = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const path = url.replace("http://127.0.0.1:50123", "");
      const method = init?.method ?? "GET";
      if (method === "POST") posts.push({ path, body: init?.body ? JSON.parse(String(init.body)) : undefined });
      const route = routes[`${method} ${path}`];
      const reply = Array.isArray(route) ? (route.length > 1 ? route.shift()! : route[0]) : route ?? { body: {} };
      return new Response(JSON.stringify(reply.body), { status: reply.status ?? 200 });
    }),
  );
}

beforeEach(() => {
  useAppStore.setState({ apiBaseUrl: "http://127.0.0.1:50123", apiToken: "t", showToast: vi.fn() });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Already imported card (T62)", () => {
  it("checks, asks, moves the files to the Recycle Bin and says what it did", async () => {
    const withE: ImportedCheck = { ...CHECK, count: 4, bytes: 4 * MB, drives: [drive("C"), drive("E", { count: 1, bytes: MB, bin: false, room_bytes: null, fits: false })] };
    mockEngine({
      "GET /api/imported-files": [
        { body: IDLE },
        { body: { ...IDLE, count: 4, bytes: 4 * MB, phase: "checked", result: withE } },
        { body: { ...IDLE, count: 0, bytes: 0, phase: "done", finished: { recycled: 3, recycled_bytes: 3 * MB, deleted: 1, deleted_bytes: MB, failed: 0 } } },
        { body: { ...IDLE, count: 0, bytes: 0 } },
      ],
      "POST /api/imported-files/check": { status: 202, body: { ...IDLE, phase: "checking", total: 4 } },
      "GET /api/imported-files/progress": [
        { body: { ...IDLE, phase: "checked", done: 4, total: 4, result: withE } },
        { body: { ...IDLE, phase: "done", done: 4, total: 4 } },
      ],
      "POST /api/imported-files/remove": { status: 202, body: { ...IDLE, phase: "removing", total: 4 } },
    });
    const onChanged = vi.fn();
    render(<ImportedFilesCard onChanged={onChanged} />);
    const card = screen.getByRole("article", { name: "Already imported" });
    expect(await within(card).findByText("3 files still in their old folders")).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "What does Already imported do?" }));
    expect(card).toHaveTextContent("Files in OneDrive or other cloud folders are left alone");

    fireEvent.click(within(card).getByRole("button", { name: "Remove…" }));
    expect(await within(card).findByText("Checking… 0 of 4")).toBeInTheDocument();
    const dialog = await screen.findByRole("alertdialog", { name: "Move 4 files to the Recycle Bin?" }, { timeout: 4000 });
    expect(dialog).toHaveTextContent("C:\\…\\Pictures\\Trip");
    expect(within(dialog).getByText("1 file on E: will be deleted permanently: that drive has no Recycle Bin.")).toBeInTheDocument();
    // Ticking "Delete permanently instead" turns the button into the red one, and back.
    const forGood = within(dialog).getByRole("checkbox", { name: "Delete permanently instead" });
    fireEvent.click(forGood);
    expect(dialog).toHaveAccessibleName("Delete 4 files permanently?");
    expect(dialog).toHaveTextContent("This can't be undone.");
    expect(within(dialog).getByRole("button", { name: "Delete permanently" })).toBeInTheDocument();
    fireEvent.click(forGood);
    expect(dialog).toHaveAccessibleName("Move 4 files to the Recycle Bin?");
    expect(posts.some((p) => p.path.endsWith("/remove"))).toBe(false);
    fireEvent.click(within(dialog).getByRole("button", { name: "Move to Recycle Bin" }));
    await waitFor(() => expect(posts).toContainEqual({ path: "/api/imported-files/remove", body: { permanent: false } }));

    expect(await within(card).findByText("Freed 1.0 MB and moved 3.0 MB to the Recycle Bin. Empty it to free the rest.", {}, { timeout: 4000 })).toBeInTheDocument();
    expect(onChanged).toHaveBeenCalled();
    fireEvent.click(within(card).getByRole("button", { name: "Open Recycle Bin" }));
    await waitFor(() => expect(posts.map((p) => p.path)).toContain("/api/imported-files/open-recycle-bin"));
    fireEvent.click(within(card).getByRole("button", { name: "OK" }));
    expect(await within(card).findByText("Nothing left in the old folders")).toBeInTheDocument();
    expect(within(card).getByText("All good")).toBeInTheDocument();
  }, 10000);

  it("without room in the Recycle Bin, asks about deleting permanently and lets you make room first", async () => {
    const full: ImportedCheck = { ...CHECK, count: 2310, bytes: 30.2 * GB, drives: [drive("C", { count: 2310, bytes: 30.2 * GB, room_bytes: 9.8 * GB, fits: false })] };
    const stillFull: ImportedCheck = { ...full, drives: [{ ...full.drives[0], room_bytes: 20 * GB }] };
    mockEngine({
      // Checked earlier: the question is waiting when the Dashboard opens.
      "GET /api/imported-files": { body: { ...IDLE, count: 2310, bytes: 30.2 * GB, phase: "checked", result: full } },
      "POST /api/imported-files/remove": [
        { status: 409, body: { detail: { reason: "no_room", result: stillFull } } },
        { status: 202, body: { ...IDLE, phase: "removing", total: 2310 } },
      ],
    });
    render(<ImportedFilesCard />);
    const dialog = await screen.findByRole("alertdialog", { name: "Not enough room in the Recycle Bin" });
    expect(dialog).toHaveTextContent("has room for only 9.8 GB");
    expect(within(dialog).queryByRole("checkbox")).not.toBeInTheDocument();

    fireEvent.click(within(dialog).getByRole("button", { name: "Open Recycle Bin" }));
    // Once it's open, the same button tries the Recycle Bin again.
    fireEvent.click(await within(dialog).findByRole("button", { name: "Move to Recycle Bin" }));
    expect(await within(dialog).findByText(/has room for only 20\.0 GB/)).toBeInTheDocument();
    expect(posts.filter((p) => p.path.endsWith("/remove"))).toEqual([{ path: "/api/imported-files/remove", body: { permanent: false } }]);

    fireEvent.click(within(dialog).getByRole("button", { name: "Delete permanently" }));
    await waitFor(() => expect(posts).toContainEqual({ path: "/api/imported-files/remove", body: { permanent: true } }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
  });

  it("says no to the question without touching anything", async () => {
    mockEngine({
      "GET /api/imported-files": [
        { body: { ...IDLE, phase: "checked", result: CHECK } },
        { body: IDLE },
      ],
    });
    render(<ImportedFilesCard />);
    const dialog = await screen.findByRole("alertdialog", { name: "Move 3 files to the Recycle Bin?" });
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    await waitFor(() => expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument());
    expect(posts.map((p) => p.path)).toEqual(["/api/imported-files/cancel"]);
  });

  it("makes no claim when the engine doesn't answer", async () => {
    mockEngine({ "GET /api/imported-files": { status: 500, body: {} } });
    render(<ImportedFilesCard />);
    const card = screen.getByRole("article", { name: "Already imported" });
    expect(await within(card).findByText("Couldn't check right now")).toBeInTheDocument();
    expect(within(card).queryByText("All good")).not.toBeInTheDocument();
  });
});
