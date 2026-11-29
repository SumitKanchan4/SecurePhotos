import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { useAppStore } from "../store/useAppStore";
import { CollageModal } from "./CollageModal";

const posts: { url: string; body: unknown }[] = [];

beforeEach(() => {
  posts.length = 0;
  useAppStore.setState({ apiBaseUrl: "http://127.0.0.1:50123", apiToken: "t" });
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      if (init?.method === "POST") posts.push({ url: url.replace("http://127.0.0.1:50123", ""), body: JSON.parse(String(init.body)) });
      return new Response(JSON.stringify({ status: "ok", photo_id: 9, album_id: 1, filename: "c.webp" }), { status: 200 });
    }),
  );
  Object.assign(URL, { createObjectURL: vi.fn(() => "blob:collage"), revokeObjectURL: vi.fn() });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("Create collage (owner, 2026-11-29: see it before it is saved)", () => {
  it("previews the chosen layout full screen, and Escape goes back to the window", async () => {
    render(<CollageModal isOpen onClose={vi.fn()} selectedPhotoIds={[1, 2, 3]} />);
    fireEvent.click(screen.getByRole("button", { name: /Geometric Treemap/ }));
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    const shown = await screen.findByRole("dialog", { name: "Collage: Collage" });
    expect(await within(shown).findByRole("img", { name: "Collage: Collage" })).toHaveAttribute("src", "blob:collage");
    expect(posts).toEqual([{ url: "/api/creatives/preview", body: { photo_ids: [1, 2, 3], layout: "treemap" } }]);
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByText("Create 4K Photo Collage")).toBeInTheDocument();
  });

  it("saves from the preview", async () => {
    render(<CollageModal isOpen onClose={vi.fn()} selectedPhotoIds={[1, 2]} />);
    fireEvent.click(screen.getByRole("button", { name: "Preview" }));
    const shown = await screen.findByRole("dialog");
    await within(shown).findByRole("img");
    await act(async () => {
      fireEvent.click(within(shown).getByRole("button", { name: "Save" }));
    });
    expect(posts.map((p) => p.url)).toEqual(["/api/creatives/preview", "/api/creatives/collage"]);
    expect(within(shown).getByText("Saved in Albums → Collages")).toBeInTheDocument();
  });
});
