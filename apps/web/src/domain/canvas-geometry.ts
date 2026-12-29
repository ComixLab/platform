/**
 * Pure SVG comic bubble geometry matching packages/adapters/publication_exporter/html_renderer.py.
 * Coordinates operate in a 0..100 SVG viewBox derived from normalized 0..1 boxes.
 */
import type { PublicationBubbleDTO, PublicationRectDTO } from "@comixlab/schemas";

const SVG_VIEW = 100;
const MIN_RADIUS = 0.5;
const TAIL_HALF_BASE = 1.4;
const TAIL_X_FACTOR = 0.7;
const TAIL_Y_FACTOR = 1.45;

export interface BubbleEllipseGeometry {
  cx: number;
  cy: number;
  rx: number;
  ry: number;
  fill: string;
  dashArray?: string;
  tailPoints: string | null;
}

export interface BubbleCaptionGeometry {
  x: number;
  y: number;
  width: number;
  height: number;
  fill: string;
}

export function toPercent(value: number): string {
  return `${(value * SVG_VIEW).toFixed(4)}%`;
}

export function clampRect(rect: PublicationRectDTO): PublicationRectDTO {
  const w = Math.max(0.05, Math.min(1, rect.w));
  const h = Math.max(0.05, Math.min(1, rect.h));
  const x = Math.max(0, Math.min(1 - w, rect.x));
  const y = Math.max(0, Math.min(1 - h, rect.y));
  return { x: round4(x), y: round4(y), w: round4(w), h: round4(h) };
}

function round4(n: number): number {
  return Math.round(n * 10000) / 10000;
}

export function computeTailPoints(
  cx: number,
  cy: number,
  rx: number,
  ry: number,
  direction: PublicationBubbleDTO["tail_direction"],
): string | null {
  if (direction === "none") {
    return null;
  }
  const dx = direction.includes("left") ? -rx * TAIL_X_FACTOR : rx * TAIL_X_FACTOR;
  const dy = direction.includes("bottom") ? ry * TAIL_Y_FACTOR : -ry * TAIL_Y_FACTOR;
  const tx = Math.max(0, Math.min(SVG_VIEW, cx + dx));
  const ty = Math.max(0, Math.min(SVG_VIEW, cy + dy));
  return `${(cx - TAIL_HALF_BASE).toFixed(3)},${cy.toFixed(3)} ${(cx + TAIL_HALF_BASE).toFixed(3)},${cy.toFixed(3)} ${tx.toFixed(3)},${ty.toFixed(3)}`;
}

export function computeBubbleCaptionGeometry(box: PublicationRectDTO): BubbleCaptionGeometry {
  return {
    x: box.x * SVG_VIEW,
    y: box.y * SVG_VIEW,
    width: box.w * SVG_VIEW,
    height: box.h * SVG_VIEW,
    fill: "#fff8dc",
  };
}

export function computeBubbleEllipseGeometry(bubble: PublicationBubbleDTO): BubbleEllipseGeometry {
  const { box, kind, tail_direction } = bubble;
  const cx = (box.x + box.w / 2) * SVG_VIEW;
  const cy = (box.y + box.h / 2) * SVG_VIEW;
  const rx = Math.max((box.w * SVG_VIEW) / 2, MIN_RADIUS);
  const ry = Math.max((box.h * SVG_VIEW) / 2, MIN_RADIUS);
  return {
    cx,
    cy,
    rx,
    ry,
    fill: kind === "sfx" ? "#fff3b0" : "#ffffff",
    dashArray: kind === "thought" ? "1.2 0.8" : undefined,
    tailPoints: computeTailPoints(cx, cy, rx, ry, tail_direction),
  };
}
