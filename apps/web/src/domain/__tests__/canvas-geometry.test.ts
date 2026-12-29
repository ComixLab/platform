import { describe, expect, it } from "vitest";
import {
  clampRect,
  computeBubbleCaptionGeometry,
  computeBubbleEllipseGeometry,
  computeTailPoints,
  toPercent,
} from "@/domain/canvas-geometry";
import { DEMO_PUBLICATION } from "@/domain/demo-publication";

describe("canvas geometry helpers", () => {
  it("clamps normalized rectangles within 0..1 bounds", () => {
    const rect = clampRect({ x: 0.9, y: -0.2, w: 0.3, h: 0.2 });
    expect(rect).toEqual({ x: 0.7, y: 0, w: 0.3, h: 0.2 });
  });

  it("computes SVG ellipse and tail geometry matching Stage 10 renderer", () => {
    const speech = DEMO_PUBLICATION.pages[0]!.panels[0]!.bubbles[1]!;
    const geo = computeBubbleEllipseGeometry(speech);
    expect(geo.fill).toBe("#ffffff");
    expect(geo.dashArray).toBeUndefined();
    expect(geo.tailPoints).not.toBeNull();

    const thought = DEMO_PUBLICATION.pages[0]!.panels[2]!.bubbles[1]!;
    expect(computeBubbleEllipseGeometry(thought).dashArray).toBe("1.2 0.8");
  });

  it("omits tail for none direction and computes caption rects", () => {
    expect(computeTailPoints(50, 50, 20, 10, "none")).toBeNull();
    const caption = computeBubbleCaptionGeometry({ x: 0.1, y: 0.2, w: 0.5, h: 0.15 });
    expect(caption).toEqual({ x: 10, y: 20, width: 50, height: 15, fill: "#fff8dc" });
    expect(toPercent(0.25)).toBe("25.0000%");
  });
});
