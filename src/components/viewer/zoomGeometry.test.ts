/** T44: zoom and pan like Windows Photos. */
import { describe, expect, it } from "vitest";
import { FIT_VIEW, clampView, fitScale, layout, maxZoom, panBy, zoomAt, zoomForReal, zoomLabel } from "./zoomGeometry";

const stage = { w: 1600, h: 900 };
const photo = { w: 4000, h: 3000 };

describe("zoom geometry", () => {
  it("fits the whole photo with a little room around it", () => {
    const box = layout(stage, photo, FIT_VIEW);
    expect(box.height).toBeCloseTo(810); // 90% of the height decides for a 4:3 photo here.
    expect(box.left).toBeCloseTo((1600 - box.width) / 2);
    expect(zoomLabel(stage, photo, FIT_VIEW, 1)).toBe("Fit");
  });

  it("zooms towards the mouse: the point under it stays put", () => {
    const point = { x: 400, y: 300 };
    const before = layout(stage, photo, FIT_VIEW);
    const at = { u: (point.x - before.left) / before.width, v: (point.y - before.top) / before.height };
    const view = zoomAt(stage, photo, FIT_VIEW, 3, point);
    const after = layout(stage, photo, view);
    expect(after.left + at.u * after.width).toBeCloseTo(point.x);
    expect(after.top + at.v * after.height).toBeCloseTo(point.y);
  });

  it("fills the whole viewer when zoomed: never empty space past an edge", () => {
    const zoomed = { z: 3, cx: 0.01, cy: 0.99 }; // Dragged far into a corner.
    const box = layout(stage, photo, clampView(stage, photo, zoomed));
    expect(box.left).toBeCloseTo(0);
    expect(box.top + box.height).toBeCloseTo(stage.h);
    // Panning stops at the edges, wherever the photo is dragged.
    const moved = panBy(stage, photo, { z: 3, cx: 0.5, cy: 0.5 }, 100000, 0);
    expect(layout(stage, photo, moved).left).toBeCloseTo(0);
  });

  it("shows the percentage of the photo's real pixels, like Windows", () => {
    const z100 = zoomForReal(stage, photo, 1, 1);
    expect(zoomLabel(stage, photo, { z: z100, cx: 0.5, cy: 0.5 }, 1)).toBe("100%");
    expect(zoomLabel(stage, photo, { z: z100, cx: 0.5, cy: 0.5 }, 1.5)).toBe("150%"); // A high-DPI screen.
    expect(fitScale(stage, photo)).toBeLessThan(1);
  });

  it("zooms far enough on big photos, and not out past Fit", () => {
    expect(maxZoom(stage, photo, 1)).toBeGreaterThanOrEqual(zoomForReal(stage, photo, 2, 1) - 1e-9);
    expect(maxZoom(stage, { w: 720, h: 540 }, 1)).toBe(4);
    expect(zoomAt(stage, photo, { z: 2, cx: 0.3, cy: 0.3 }, 0.5, { x: 10, y: 10 })).toEqual(FIT_VIEW);
  });
});
