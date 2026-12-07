/**
 * The viewer's before/after line (owner, 2026-12-06): clicking or dragging it must put the line
 * where the pointer is, as on the Dashboard. It jumped and shook: a 44 px input on the line took
 * the clicks too, and the pointer was measured against the stage, which is wider than the photo.
 */
import { act, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { BeforeAfter } from "./OldPhotoPanel";

/** jsdom has no PointerEvent: a mouse event with the pointer event's name reaches React the same way. */
function pointer(target: Element, type: "pointerdown" | "pointermove" | "pointerup", clientX: number, pointerId: number) {
  const event = new MouseEvent(type, { bubbles: true, cancelable: true, clientX });
  Object.defineProperty(event, "pointerId", { value: pointerId });
  act(() => {
    target.dispatchEvent(event);
  });
}

function setUp() {
  const { container } = render(<BeforeAfter before="b.jpg" after="a.jpg" intensity={1} />);
  const stage = container.querySelector(".ba-stage") as HTMLElement;
  const frame = container.querySelector(".ba-frame") as HTMLElement;
  // As in the viewer: a 1200 px stage with the 1000 px photo in its middle.
  const box = (left: number, width: number) => () => ({ left, width, top: 0, height: 600, right: left + width, bottom: 600, x: left, y: 0, toJSON: () => ({}) });
  stage.getBoundingClientRect = box(0, 1200);
  frame.getBoundingClientRect = box(100, 1000);
  const capture = vi.fn();
  stage.setPointerCapture = capture;
  const line = () => (container.querySelector(".ba-divider") as HTMLElement).style.left;
  return { stage, capture, line };
}

describe("BeforeAfter line", () => {
  it("goes where the photo is clicked and follows a drag, measured on the photo", () => {
    const { stage, line } = setUp();
    pointer(stage, "pointerdown", 350, 1);
    expect(line()).toBe("25%");
    pointer(stage, "pointermove", 1000, 1);
    expect(line()).toBe("90%");
    pointer(stage, "pointerup", 0, 1);
    pointer(stage, "pointermove", 600, 1);
    expect(line()).toBe("90%"); // Not dragging any more.
    pointer(stage, "pointerdown", 20, 2); // Beside the photo: its edge.
    expect(line()).toBe("0%");
  });

  it("keeps following the pointer when the line itself is grabbed", () => {
    const { capture, line } = setUp();
    const range = screen.getByRole("slider", { name: "Compare before and after" });
    pointer(range, "pointerdown", 608, 3);
    expect(line()).toBe("50.8%");
    // The stage keeps the pointer, so the drag goes on even off the 44 px input.
    expect(capture).toHaveBeenCalledWith(3);
  });
});
