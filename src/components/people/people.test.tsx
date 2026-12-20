import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { useAppStore } from "../../store/useAppStore";
import type { FaceScanStatus, PersonItem, UnlabeledClusterItem } from "../../types";
import { PeopleView } from "../PeopleView";
import { groupCheckDone } from "./GroupCheck";
import { matchesSearch, PeopleOverview, photoCountLabel } from "./PeopleOverview";
import { PersonPage, personMeta } from "./PersonPage";

vi.mock("../../services/external", () => ({ openExternal: vi.fn() }));

const person = (id: number, name: string, count: number, close = false, relationship_type?: string): PersonItem => ({
  id,
  name,
  affinity_score: 50,
  is_close_one: close,
  confirmed_count: count,
  cover_face_id: id * 10,
  relationship_type,
});

const PEOPLE = [person(1, "Asha", 1204, true, "Family"), person(2, "Rohan", 412, true), person(3, "Kabir", 142)];
const CLUSTERS: UnlabeledClusterItem[] = [
  { cluster_id: "cluster_4", photo_count: 58, face_count: 60, medoid_face_id: 400, anchor_face_ids: [400] },
  { cluster_id: "cluster_5", photo_count: 1, face_count: 1, medoid_face_id: 500, anchor_face_ids: [500] },
];
const IDLE: FaceScanStatus = { is_scanning: false, total_photos: 0, scanned_photos: 0, faces_found: 0 };
const SUGGESTION = {
  person_id: 2, person_name: "Rohan", person_photo_count: 412, person_face_id: 20,
  cluster_id: "cluster_4", cluster_photo_count: 37, cluster_face_id: 400, similarity: 0.52,
};

type Call = { url: string; init?: RequestInit };

function mockEngine(routes: Record<string, unknown | ((call: Call) => unknown)>) {
  const calls: Call[] = [];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string, init?: RequestInit) => {
      const call = { url, init };
      calls.push(call);
      const key = `${init?.method ?? "GET"} ${url.replace("http://127.0.0.1:50123", "").split("?")[0]}`;
      const route = routes[key];
      if (route === undefined) return new Response("{}", { status: 200 });
      const body = typeof route === "function" ? (route as (c: Call) => unknown)(call) : route;
      if (body instanceof Response) return body;
      return new Response(JSON.stringify(body), { status: 200 });
    }),
  );
  return calls;
}

function renderOverview(overrides: Partial<React.ComponentProps<typeof PeopleOverview>> = {}) {
  const props = {
    people: PEOPLE,
    clusters: CLUSTERS,
    scanStatus: IDLE,
    isLoading: false,
    isResetting: false,
    onOpenPerson: vi.fn(),
    onInspectFace: vi.fn(),
    onRefresh: vi.fn(async () => {}),
    onScan: vi.fn(),
    onReset: vi.fn(),
    ...overrides,
  };
  render(<PeopleOverview {...props} />);
  return props;
}

beforeEach(() => {
  useAppStore.setState({ apiBaseUrl: "http://127.0.0.1:50123", apiToken: "t", searchQuery: "", showToast: vi.fn() });
});

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("helpers", () => {
  it("counts photos in plain words and searches names and relationships", () => {
    expect(photoCountLabel(1)).toBe("1 photo");
    expect(photoCountLabel(1204)).toBe("1,204 photos");
    expect(matchesSearch(PEOPLE[0], "fam")).toBe(true);
    expect(matchesSearch(PEOPLE[1], "ROH")).toBe(true);
    expect(matchesSearch(PEOPLE[2], "asha")).toBe(false);
    expect(matchesSearch(PEOPLE[2], "  ")).toBe(true);
  });
});

describe("PeopleOverview", () => {
  it("pins close ones on top, lists everyone else, and opens a person", () => {
    mockEngine({ "GET /api/people/merge-suggestions": [] });
    const { onOpenPerson } = renderOverview();
    expect(screen.getByText("3 named · 2 to name")).toBeInTheDocument();
    const close = screen.getByRole("heading", { name: "Close ones" }).parentElement!;
    expect(close).toHaveTextContent("Asha");
    expect(close).toHaveTextContent("1,204 photos");
    expect(close).not.toHaveTextContent("Kabir");
    const everyone = screen.getByRole("heading", { name: "Everyone" }).parentElement!;
    expect(everyone).toHaveTextContent("Kabir");
    fireEvent.click(screen.getByRole("button", { name: /Kabir/ }));
    expect(onOpenPerson).toHaveBeenCalledWith(PEOPLE[2]);
  });

  it("asks 'Same person?' and merges on yes", async () => {
    let suggestions = [SUGGESTION];
    const calls = mockEngine({
      "GET /api/people/merge-suggestions": () => suggestions,
      "POST /api/people/2/merge-cluster": () => {
        suggestions = [];
        return { status: "merged" };
      },
    });
    const { onRefresh } = renderOverview();
    expect(await screen.findByText("Same person?")).toBeInTheDocument();
    // Side by side, big faces, several per side (round 1, #24).
    const card = screen.getByRole("region", { name: "Same person?" });
    expect(within(card).getByText("Do these faces belong to Rohan?")).toBeInTheDocument();
    expect(within(card).getByText("412 photos")).toBeInTheDocument();
    expect(within(card).getByText("Not named yet")).toBeInTheDocument();
    expect(within(card).getByText("37 photos")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Yes, same person" }));
    });
    const post = calls.find((c) => c.url.endsWith("/api/people/2/merge-cluster"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({ cluster_id: "cluster_4" });
    expect(onRefresh).toHaveBeenCalled();
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("Added 37 photos to Rohan.", "success");
    await waitFor(() => expect(screen.queryByText("Same person?")).not.toBeInTheDocument());
  });

  it("remembers 'Not the same' without merging", async () => {
    let suggestions = [SUGGESTION];
    const calls = mockEngine({
      "GET /api/people/merge-suggestions": () => suggestions,
      "POST /api/people/merge-suggestions/reject": () => {
        suggestions = [];
        return { status: "rejected" };
      },
    });
    const { onRefresh } = renderOverview();
    await screen.findByText("Same person?");
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Not the same" }));
    });
    const post = calls.find((c) => c.url.endsWith("/merge-suggestions/reject"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({ person_id: 2, cluster_id: "cluster_4" });
    expect(calls.some((c) => c.url.includes("merge-cluster"))).toBe(false);
    expect(onRefresh).not.toHaveBeenCalled();
    await waitFor(() => expect(screen.queryByText("Same person?")).not.toBeInTheDocument());
  });

  it("checks faces on the right-hand side of 'Same person?' and refreshes without auto-merging", async () => {
    let suggestionCalls = 0;
    const calls = mockEngine({
      "GET /api/people/merge-suggestions": () => {
        suggestionCalls += 1;
        return [
          suggestionCalls === 1
            ? SUGGESTION
            : { ...SUGGESTION, cluster_photo_count: 35 },
        ];
      },
      "GET /api/people/clusters/cluster_4/check": {
        cluster_id: "cluster_4",
        main_face_id: 400,
        like: [400, 401, 402],
        different: [403, 404],
      },
      "POST /api/people/clusters/cluster_4/check": {
        cluster_id: "cluster_4",
        photo_count: 35,
        apart_cluster_ids: ["cluster_403"],
        apart_photo_count: 2,
      },
    });
    const flagged: UnlabeledClusterItem[] = [
      { ...CLUSTERS[0], may_be_two: true },
      CLUSTERS[1],
    ];
    const { onRefresh } = renderOverview({ clusters: flagged });
    const card = await screen.findByRole("region", { name: "Same person?" });
    fireEvent.click(within(card).getByRole("button", { name: "May be two people: check the faces" }));

    const dialog = await screen.findByRole("dialog", { name: "Who is in this group?" });
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Take out 2 photos" }));
    });
    expect(calls.some((c) => c.init?.method === "POST" && c.url.endsWith("/api/people/clusters/cluster_4/check"))).toBe(true);
    expect(calls.some((c) => c.url.includes("merge-cluster"))).toBe(false);
    expect(onRefresh).toHaveBeenCalled();
    await waitFor(() => expect(within(card).getByText("35 photos")).toBeInTheDocument());
    expect(within(card).getByRole("button", { name: "Yes, same person" })).toBeInTheDocument();
  });

  it("names a group once, says when it adds to someone, and never changes their relationship", async () => {
    const calls = mockEngine({ "GET /api/people/merge-suggestions": [], "POST /api/people/tag-cluster": { photos_tagged: 470 } });
    const { onRefresh } = renderOverview();
    const input = screen.getByLabelText("Name for this face (58 photos)");
    fireEvent.change(input, { target: { value: "rohan" } });
    expect(screen.getByText("58 photos · adds to Rohan")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
    });
    const post = calls.find((c) => c.url.endsWith("/api/people/tag-cluster"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({ cluster_id: "cluster_4", name: "rohan", relationship_type: null });
    expect(onRefresh).toHaveBeenCalled();
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("Tagged rohan in 470 photos.", "success");
  });

  it("asks a new person's relationship while naming them (round 1, #23)", async () => {
    const calls = mockEngine({ "GET /api/people/merge-suggestions": [], "POST /api/people/tag-cluster": { photos_tagged: 58 } });
    renderOverview();
    const input = screen.getByLabelText("Name for this face (58 photos)");
    expect(screen.queryByLabelText(/Relationship to/)).not.toBeInTheDocument();
    fireEvent.change(input, { target: { value: "rohan" } }); // An existing person: no question.
    expect(screen.queryByLabelText(/Relationship to/)).not.toBeInTheDocument();
    fireEvent.change(input, { target: { value: "Meera" } });
    fireEvent.change(screen.getByLabelText("Relationship to Meera"), { target: { value: "Family" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
    });
    const post = calls.find((c) => c.url.endsWith("/api/people/tag-cluster"));
    expect(JSON.parse(String(post?.init?.body))).toEqual({ cluster_id: "cluster_4", name: "Meera", relationship_type: "Family" });
  });

  it("hides a group, asking why: someone not to be named or not a face (T54), and opens a face in its photo", async () => {
    const calls = mockEngine({ "GET /api/people/merge-suggestions": [] });
    const { onInspectFace, onRefresh } = renderOverview();
    fireEvent.click(screen.getAllByRole("button", { name: "Hide this group" })[1]);
    const menu = screen.getByRole("menu", { name: "Hide this group" });
    expect(within(menu).getByText("Their photos stay out of stories and collages")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(within(menu).getByRole("menuitem", { name: /Someone I won't name/ }));
    });
    expect(calls.some((c) => c.url.endsWith("/api/people/clusters/cluster_5/dismiss?reason=not_named") && c.init?.method === "POST")).toBe(true);
    expect(onRefresh).toHaveBeenCalled();
    fireEvent.click(screen.getAllByRole("button", { name: "Hide this group" })[0]);
    await act(async () => {
      fireEvent.click(screen.getByRole("menuitem", { name: /Not a face/ }));
    });
    expect(calls.some((c) => c.url.endsWith("/api/people/clusters/cluster_4/dismiss?reason=not_a_face"))).toBe(true);
    fireEvent.click(screen.getAllByRole("button", { name: "See this face in its photo" })[0]);
    expect(onInspectFace).toHaveBeenCalledWith(400);
  });

  it("moves a group to the back with Name later without dismissing it", async () => {
    const calls = mockEngine({
      "GET /api/people/merge-suggestions": [],
      "POST /api/people/clusters/cluster_5/defer": { status: "deferred", cluster_id: "cluster_5" },
    });
    const { onRefresh } = renderOverview();
    fireEvent.click(screen.getAllByRole("button", { name: "Hide this group" })[1]);
    const menu = screen.getByRole("menu", { name: "Hide this group" });
    expect(within(menu).getByText("Moves this card to the back of the list")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(within(menu).getByRole("menuitem", { name: /Name later/ }));
    });
    expect(calls.some((c) => c.url.endsWith("/api/people/clusters/cluster_5/defer") && c.init?.method === "POST")).toBe(true);
    expect(calls.some((c) => c.url.includes("/dismiss"))).toBe(false);
    expect(onRefresh).toHaveBeenCalled();
  });

  it("loads unnamed cards 10 at a time, with Show all and Show fewer", () => {
    mockEngine({ "GET /api/people/merge-suggestions": [] });
    const many: UnlabeledClusterItem[] = Array.from({ length: 22 }, (_, i) => ({
      cluster_id: `cluster_${i + 1}`,
      photo_count: 25 - i,
      face_count: 25 - i,
      medoid_face_id: 100 + i,
      anchor_face_ids: [100 + i],
    }));
    renderOverview({ clusters: many });

    const forms = () => document.querySelectorAll("form.people-unnamed");
    expect(forms()).toHaveLength(6);
    expect(screen.getByRole("button", { name: "Show 10 more" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show all 22" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Show fewer" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Show 10 more" }));
    expect(forms()).toHaveLength(16);
    expect(screen.getByRole("button", { name: "Show 6 more" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show all 22" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Show fewer" })).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: "Show all 22" }));
    expect(forms()).toHaveLength(22);
    expect(screen.queryByRole("button", { name: /Show \d+ more/ })).toBeNull();
    expect(screen.queryByRole("button", { name: "Show all 22" })).toBeNull();

    fireEvent.click(screen.getByRole("button", { name: "Show fewer" }));
    expect(forms()).toHaveLength(6);
  });

  it("shows more of each unnamed group, so a group of two people shows it before naming (T50)", () => {
    mockEngine({ "GET /api/people/merge-suggestions": [] });
    const mixed: UnlabeledClusterItem = { cluster_id: "cluster_6", photo_count: 50, face_count: 50, medoid_face_id: 600, anchor_face_ids: [600, 601, 602, 603] };
    const { onInspectFace } = renderOverview({ clusters: [mixed] });
    const card = screen.getByLabelText("Name for this face (50 photos)").closest("form")!;
    const faces = within(card).getAllByRole("button", { name: "See this face in its photo" });
    expect(faces).toHaveLength(4);
    fireEvent.click(faces[2]);
    expect(onInspectFace).toHaveBeenCalledWith(602);
  });

  it("offers Check faces on a group of several photos, and says when it may be two people (T63)", () => {
    mockEngine({ "GET /api/people/merge-suggestions": [] });
    const mixed: UnlabeledClusterItem = { cluster_id: "cluster_6", photo_count: 16, face_count: 16, medoid_face_id: 600, anchor_face_ids: [600, 601, 602, 603], may_be_two: true };
    const plain: UnlabeledClusterItem = { cluster_id: "cluster_7", photo_count: 4, face_count: 4, medoid_face_id: 700, anchor_face_ids: [700, 701] };
    renderOverview({ clusters: [mixed, plain, CLUSTERS[1]] });
    const card = (label: string) => screen.getByLabelText(label).closest("form")!;
    expect(within(card("Name for this face (16 photos)")).getByRole("button", { name: "May be two people: check the faces" })).toHaveTextContent("May be two people");
    expect(within(card("Name for this face (4 photos)")).getByRole("button", { name: "Check faces" })).toBeInTheDocument();
    // One photo: nothing to sort.
    expect(within(card("Name for this face (1 photo)")).queryByRole("button", { name: /check/i })).toBeNull();
  });

  it("sorts a group's faces into this person and not, and takes the second row out of the group (T63)", async () => {
    const mixed: UnlabeledClusterItem = { cluster_id: "cluster_6", photo_count: 6, face_count: 6, medoid_face_id: 600, anchor_face_ids: [600, 601, 603, 605], may_be_two: true };
    const calls = mockEngine({
      "GET /api/people/merge-suggestions": [],
      "GET /api/people/clusters/cluster_6/check": { cluster_id: "cluster_6", main_face_id: 600, like: [600, 601, 602], different: [603, 604, 605] },
      "POST /api/people/clusters/cluster_6/check": { cluster_id: "cluster_6", photo_count: 4, apart_cluster_ids: ["cluster_604"], apart_photo_count: 2 },
    });
    const { onRefresh, onInspectFace } = renderOverview({ clusters: [mixed] });
    fireEvent.click(screen.getByRole("button", { name: "May be two people: check the faces" }));
    const dialog = await screen.findByRole("dialog", { name: "Who is in this group?" });
    const like = await within(dialog).findByRole("region", { name: /This person/ });
    const apart = within(dialog).getByRole("region", { name: /Not this person/ });
    expect(like).toHaveTextContent("3 photos");
    expect(apart).toHaveTextContent("3 photos · taken out of this group");
    // The big face stays on the card: it has no move button, only its eye.
    expect(within(like).getAllByRole("button", { name: "Take this face out" })).toHaveLength(2);
    fireEvent.click(within(like).getAllByRole("button", { name: "See this face in its photo" })[0]);
    expect(onInspectFace).toHaveBeenCalledWith(600);

    // One face of the second row is this person after all.
    fireEvent.click(within(apart).getAllByRole("button", { name: "Put this face back" })[0]);
    expect(like).toHaveTextContent("4 photos");
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "Take out 2 photos" }));
    });
    const post = calls.find((c) => c.init?.method === "POST" && c.url.endsWith("/api/people/clusters/cluster_6/check"))!;
    expect(JSON.parse(String(post.init?.body))).toEqual({ apart: [604, 605] });
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("Took 2 photos out of this group. They wait in Who is this? to be named.", "success");
    expect(onRefresh).toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("says a group is all one person, and looks again when the group changed meanwhile (T63)", async () => {
    const group: UnlabeledClusterItem = { cluster_id: "cluster_6", photo_count: 3, face_count: 3, medoid_face_id: 600, anchor_face_ids: [600, 601, 602] };
    let gets = 0;
    let posts = 0;
    const calls = mockEngine({
      "GET /api/people/merge-suggestions": [],
      "GET /api/people/clusters/cluster_6/check": () => {
        gets += 1;
        return { cluster_id: "cluster_6", main_face_id: 600, like: [600, 601, 602], different: [] };
      },
      "POST /api/people/clusters/cluster_6/check": () => {
        posts += 1;
        return posts === 1
          ? new Response(JSON.stringify({ detail: "changed" }), { status: 409 })
          : { cluster_id: "cluster_6", photo_count: 3, apart_cluster_ids: [], apart_photo_count: 0 };
      },
    });
    renderOverview({ clusters: [group] });
    fireEvent.click(screen.getByRole("button", { name: "Check faces" }));
    const dialog = await screen.findByRole("dialog", { name: "Who is in this group?" });
    expect(await within(dialog).findByText("Tap a face above that isn't this person.")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "All one person" }));
    });
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("This group changed. Look at it again.", "warning");
    expect(gets).toBe(2);
    await act(async () => {
      fireEvent.click(within(dialog).getByRole("button", { name: "All one person" }));
    });
    const last = calls.filter((c) => c.init?.method === "POST").pop()!;
    expect(JSON.parse(String(last.init?.body))).toEqual({ apart: [] });
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("Marked as one person.", "success");
    expect(groupCheckDone({ cluster_id: "c", photo_count: 1, apart_cluster_ids: ["d"], apart_photo_count: 1 })).toBe(
      "Took 1 photo out of this group. It waits in Who is this? to be named.",
    );
  });

  it("closes Check faces with Escape or Cancel without saving (T63)", async () => {
    const group: UnlabeledClusterItem = { cluster_id: "cluster_6", photo_count: 3, face_count: 3, medoid_face_id: 600, anchor_face_ids: [600, 601, 602] };
    const calls = mockEngine({
      "GET /api/people/merge-suggestions": [],
      "GET /api/people/clusters/cluster_6/check": { cluster_id: "cluster_6", main_face_id: 600, like: [600, 601, 602], different: [] },
    });
    renderOverview({ clusters: [group] });
    fireEvent.click(screen.getByRole("button", { name: "Check faces" }));
    await screen.findByRole("dialog");
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog")).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Check faces" }));
    const dialog = await screen.findByRole("dialog");
    fireEvent.click(within(dialog).getByRole("button", { name: "Cancel" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(calls.some((c) => c.init?.method === "POST")).toBe(false);
  });

  it("suggests names Family first, then Friends and the rest, A to Z within each, with faces (T51)", async () => {
    const people = [
      person(1, "Zoya", 10, false, "Family"),
      person(2, "Rahul", 900, true, "Friends"),
      person(3, "anil", 5, false, "Family"),
      person(4, "Tara", 40, false, "Colleagues"),
      person(5, "Bela", 2, false), // No relationship: Friends, as on the person page.
      person(6, "Om", 1, false, "Sibling"), // An older word: Family.
    ];
    const calls = mockEngine({ "GET /api/people/merge-suggestions": [], "POST /api/people/tag-cluster": { photos_tagged: 58 } });
    renderOverview({ people, clusters: [CLUSTERS[0]] });
    const input = screen.getByRole("combobox", { name: "Name for this face (58 photos)" });
    fireEvent.focus(input);
    const list = screen.getByRole("listbox", { name: "People already named" });
    const groups = within(list).getAllByRole("group").map((g) => [g.getAttribute("aria-label"), within(g).getAllByRole("option").map((o) => o.textContent)]);
    expect(groups).toEqual([
      ["Family", ["anil", "Om", "Zoya"]],
      ["Friends", ["Bela", "Rahul"]],
      ["Colleagues", ["Tara"]],
    ]);
    expect(within(list).getAllByRole("option")[0].querySelector("img")).not.toBeNull(); // Each name has its face.

    // Typing narrows it: a word starting with the text comes first in its group.
    fireEvent.change(input, { target: { value: "ra" } });
    expect(within(screen.getByRole("listbox")).getAllByRole("option").map((o) => o.textContent)).toEqual(["Rahul", "Tara"]);
    // ↓ and Enter pick a name instead of saving the card.
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(input).toHaveValue("Rahul");
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
    expect(screen.getByText("58 photos · adds to Rahul")).toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/tag-cluster"))).toBe(false);

    // A click picks too; Escape closes the list.
    fireEvent.change(input, { target: { value: "" } });
    fireEvent.click(screen.getByRole("option", { name: /Tara/ }));
    expect(input).toHaveValue("Tara");
    fireEvent.change(input, { target: { value: "z" } });
    fireEvent.keyDown(input, { key: "Escape" });
    expect(screen.queryByRole("listbox")).not.toBeInTheDocument();
  });

  it("doesn't break when ↑ / ↓ went down the name list and typing then shortens it (T64)", () => {
    const people = [
      person(1, "Zoya", 10, false, "Family"),
      person(2, "Rahul", 900, true, "Friends"),
      person(3, "Anil", 5, false, "Family"),
      person(4, "Tara", 40, false, "Colleagues"),
      person(5, "Bela", 2, false),
    ];
    mockEngine({ "GET /api/people/merge-suggestions": [] });
    renderOverview({ people, clusters: [CLUSTERS[0]] });
    const input = screen.getByRole("combobox", { name: "Name for this face (58 photos)" });
    fireEvent.focus(input);
    // Down to the fourth name, up one, down again: as when looking through the list.
    for (let i = 0; i < 4; i += 1) fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "ArrowUp" });
    fireEvent.keyDown(input, { key: "ArrowDown" });
    expect(input).toHaveAttribute("aria-activedescendant");

    // Typing leaves one name: the highlight goes, and the view keeps working.
    fireEvent.change(input, { target: { value: "ta" } });
    expect(within(screen.getByRole("listbox")).getAllByRole("option").map((o) => o.textContent)).toEqual(["Tara"]);
    expect(input).not.toHaveAttribute("aria-activedescendant");
    // ↓ starts again at the top of the shorter list.
    fireEvent.keyDown(input, { key: "ArrowDown" });
    fireEvent.keyDown(input, { key: "Enter" });
    expect(input).toHaveValue("Tara");
  });

  it("filters by its own search field and hides naming while searching", async () => {
    mockEngine({ "GET /api/people/merge-suggestions": [SUGGESTION] });
    // Text typed on the Search page never filters this page (no hidden filters, R9c).
    useAppStore.setState({ searchQuery: "zzz" });
    renderOverview();
    await waitFor(() => expect(screen.getByRole("button", { name: /Asha/ })).toBeInTheDocument());
    fireEvent.click(screen.getByRole("button", { name: "Search people" }));
    fireEvent.change(screen.getByRole("textbox", { name: "Search people" }), { target: { value: "kab" } });
    await waitFor(() => expect(screen.getByRole("button", { name: /Kabir/ })).toBeInTheDocument());
    expect(screen.queryByRole("button", { name: /Asha/ })).not.toBeInTheDocument();
    expect(screen.queryByText("Same person?")).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Who is this?" })).not.toBeInTheDocument();
  });

  it("explains an empty library and keeps Start over behind the menu", () => {
    mockEngine({ "GET /api/people/merge-suggestions": [] });
    const { onScan, onReset } = renderOverview({ people: [], clusters: [] });
    expect(screen.getByRole("heading", { name: "No faces yet" })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Look for faces" }));
    expect(onScan).toHaveBeenCalledOnce();
    expect(screen.queryByText("Start over…")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: /Start over/ }));
    expect(onReset).toHaveBeenCalledOnce();
  });
});

describe("Person page rename", () => {
  it("renames a person by clicking the name, but not to a name someone else already has", async () => {
    const calls = mockEngine({
      "GET /api/people": PEOPLE,
      "GET /api/people/clusters": [],
      "GET /api/people/scan-progress": IDLE,
      "GET /api/people/merge-suggestions": [],
      "GET /api/people/2/photos": [],
      "PATCH /api/people/2": ({ init }: Call) => ({ ...PEOPLE[1], name: JSON.parse(String(init?.body)).name }),
    });
    render(<PeopleView />);
    fireEvent.click(await screen.findByRole("button", { name: /Rohan/ }));
    fireEvent.click(await screen.findByTitle("Click to rename"));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "asha" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("Someone else is already called Asha. Pick a different name.", "warning");
    expect(calls.some((c) => c.init?.method === "PATCH")).toBe(false);

    fireEvent.click(screen.getByTitle("Click to rename"));
    fireEvent.change(screen.getByLabelText("Name"), { target: { value: "Rohan K" } });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Save" }));
    });
    const patch = calls.find((c) => c.init?.method === "PATCH");
    expect(JSON.parse(String(patch?.init?.body))).toEqual({ name: "Rohan K" });
    expect(await screen.findByRole("heading", { level: 1, name: "Rohan K" })).toBeInTheDocument();
  });
});

describe("Person page (R10)", () => {
  // jsdom has no layout: give elements a size so the photo grid lays out its rows.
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
  const ROHAN = person(2, "Rohan", 3, false, "Friends");
  const photosOf = [
    { id: 71, filename: "a.jpg", filepath: "a.jpg", file_size: 1, mime_type: "image/jpeg", width: 4000, height: 3000, taken_at: "2026-11-02 10:00:00", is_favorite: false, is_encrypted: false, is_optimized: true, is_enhanced: false },
    { id: 72, filename: "b.jpg", filepath: "b.jpg", file_size: 1, mime_type: "image/jpeg", width: 4000, height: 3000, taken_at: "2024-05-02 10:00:00", is_favorite: false, is_encrypted: false, is_optimized: true, is_enhanced: false },
    { id: 73, filename: "c.jpg", filepath: "c.jpg", file_size: 1, mime_type: "image/jpeg", width: 4000, height: 3000, taken_at: "2019-01-02 10:00:00", is_favorite: false, is_encrypted: false, is_optimized: true, is_enhanced: false },
  ];

  function renderPage(overrides: Partial<React.ComponentProps<typeof PersonPage>> = {}) {
    const props = {
      person: ROHAN,
      takenNames: ["Asha", "Rohan", "Kabir"],
      onBack: vi.fn(),
      onChanged: vi.fn(),
      onDeleted: vi.fn(),
      onOpenPhotos: vi.fn(),
      ...overrides,
    };
    render(<PersonPage {...props} />);
    return props;
  }

  it("says how many photos and over which years, and offers relationship and Close one", async () => {
    expect(personMeta(photosOf)).toBe("3 photos · 2019 – 2026");
    const calls = mockEngine({
      "GET /api/people/2/photos": photosOf,
      "PATCH /api/people/2": ({ init }: Call) => ({ ...ROHAN, ...JSON.parse(String(init?.body)) }),
    });
    const { onChanged } = renderPage();
    expect(await screen.findByText("3 photos · 2019 – 2026")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Relationship: Friends" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("menuitemradio", { name: "Family" }));
    });
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: /Close one/ }));
    });
    const bodies = calls.filter((c) => c.init?.method === "PATCH").map((c) => JSON.parse(String(c.init?.body)));
    expect(bodies).toEqual([{ relationship_type: "Family" }, { is_close_one: true }]);
    expect(onChanged).toHaveBeenCalledTimes(2);
  });

  it("takes selected photos off the person with \"Not Rohan\"; they stay in the library", async () => {
    const calls = mockEngine({ "GET /api/people/2/photos": photosOf });
    useAppStore.setState({ selectedPhotoIds: new Set<number>() });
    const { onChanged } = renderPage();
    await screen.findByText("3 photos · 2019 – 2026");
    act(() => useAppStore.setState({ selectedPhotoIds: new Set([71, 73]) }));
    const bar = await screen.findByRole("toolbar", { name: "Selected photos" });
    await act(async () => {
      fireEvent.click(within(bar).getByRole("button", { name: /Not Rohan/ }));
    });
    expect(calls.filter((c) => c.url.includes("/unlink-photo/")).map((c) => c.url.split("/").pop())).toEqual(["71", "73"]);
    expect(useAppStore.getState().showToast).toHaveBeenCalledWith("Took 2 photos off Rohan. They stay in your library.", "success");
    expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ confirmed_count: 1 }));
    expect(screen.getByText("1 photo · 2 May 2024")).toBeInTheDocument();
  });

  it("checks photos that look different, one batch at a time, and remembers each answer (T50)", async () => {
    let answers: Record<string, number[]>[] = [];
    const calls = mockEngine({
      "GET /api/people/2/photos": photosOf,
      "GET /api/people/2/check": () =>
        answers.length
          ? { reference_face_ids: [20], batches: [], photo_count: 0 }
          : { reference_face_ids: [20, 21], batches: [{ face_ids: [5, 6, 7], photo_count: 3 }, { face_ids: [8], photo_count: 1 }], photo_count: 4 },
      "POST /api/people/2/check": ({ init }: Call) => {
        const body = JSON.parse(String(init?.body));
        answers = [...answers, body];
        return { kept: body.keep?.length ?? 0, removed: body.remove?.length ?? 0, photo_count: 1, cover_face_id: 20 };
      },
    });
    const onInspectFace = vi.fn();
    const { onChanged } = renderPage({ onInspectFace });
    fireEvent.click(await screen.findByRole("button", { name: "Check them" }));
    expect(screen.queryByText("4 photos look different from Rohan's other photos.")).not.toBeInTheDocument();
    const card = screen.getByRole("region", { name: "Check Rohan's photos" });
    expect(within(card).getByText("Are these Rohan?")).toBeInTheDocument();
    expect(within(card).getByText(/^1 of 2/)).toBeInTheDocument();
    expect(within(card).getByText("3 photos")).toBeInTheDocument();

    // A face can be seen in its photo, and left out of the answer.
    fireEvent.click(within(card).getAllByRole("button", { name: "See this face in its photo" })[0]);
    expect(onInspectFace).toHaveBeenCalledWith(5);
    fireEvent.click(within(card).getAllByRole("button", { name: "Leave this face out" })[0]);
    await act(async () => {
      fireEvent.click(within(card).getByRole("button", { name: "Not Rohan" }));
    });
    // The face left out is the next question on the same card.
    expect(within(card).getByText("Is this Rohan?")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(within(card).getByRole("button", { name: "Yes, Rohan" }));
    });
    expect(within(card).getByText(/^2 of 2/)).toBeInTheDocument();
    fireEvent.click(within(card).getByRole("button", { name: "Skip" }));
    expect(within(card).getByText("All checked")).toBeInTheDocument();
    expect(within(card).getByText(/Took 2 photos off Rohan/)).toBeInTheDocument();
    expect(answers).toEqual([{ remove: [6, 7] }, { keep: [5] }]);
    expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ confirmed_count: 1, cover_face_id: 20 }));
    expect(calls.filter((c) => c.url.includes("/api/people/2/photos")).length).toBeGreaterThan(1); // Reloaded after removing.

    await act(async () => {
      fireEvent.click(within(card).getByRole("button", { name: "Done" }));
    });
    expect(screen.queryByRole("region", { name: "Check Rohan's photos" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Check them" })).not.toBeInTheDocument();
  });

  it("chooses a profile photo by clicking it, and asks before deleting the person", async () => {
    const calls = mockEngine({
      "GET /api/people/2/photos": photosOf,
      "POST /api/people/2/cover": { status: "ok", cover_face_id: 999 },
      "DELETE /api/people/2": { status: "deleted" },
    });
    const { onChanged, onDeleted, onOpenPhotos } = renderPage();
    await screen.findByText("3 photos · 2019 – 2026");
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Choose profile photo" }));
    expect(screen.getByText("Click the photo you want as Rohan's profile photo.")).toBeInTheDocument();
    await act(async () => {
      fireEvent.click(document.querySelector('[data-photo-id="72"]') as HTMLElement);
    });
    expect(onOpenPhotos).not.toHaveBeenCalled();
    expect(JSON.parse(String(calls.find((c) => c.url.endsWith("/cover"))?.init?.body))).toEqual({ photo_id: 72 });
    expect(onChanged).toHaveBeenCalledWith(expect.objectContaining({ cover_face_id: 999 }));

    // Outside "choose" mode a click opens the photo in the viewer.
    fireEvent.click(document.querySelector('[data-photo-id="71"]') as HTMLElement);
    expect(onOpenPhotos).toHaveBeenCalledWith(expect.any(Array), 0);

    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete Rohan…" }));
    expect(screen.getByRole("alertdialog")).toHaveTextContent("every photo stays in your library");
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(calls.some((c) => c.init?.method === "DELETE")).toBe(false);
    fireEvent.click(screen.getByRole("button", { name: "More" }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Delete Rohan…" }));
    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Delete Rohan" }));
    });
    expect(onDeleted).toHaveBeenCalledWith(2);
  });
});
