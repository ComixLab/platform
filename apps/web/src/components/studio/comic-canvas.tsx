"use client";

import type { PublicationBubbleDTO, PublicationPageDTO, PublicationPanelDTO } from "@comixlab/schemas";
import {
  computeBubbleCaptionGeometry,
  computeBubbleEllipseGeometry,
  toPercent,
} from "@/domain/canvas-geometry";

interface ComicCanvasProps {
  page: PublicationPageDTO;
  zoom: number;
  selectedPanelId: string | null;
  selectedBubbleId: string | null;
  onSelectPanel: (panelId: string) => void;
  onSelectBubble: (panelId: string, bubbleId: string) => void;
}

function BubbleSvgShape({ bubble }: { bubble: PublicationBubbleDTO }) {
  if (bubble.kind === "caption") {
    const cap = computeBubbleCaptionGeometry(bubble.box);
    return (
      <rect
        x={cap.x}
        y={cap.y}
        width={cap.width}
        height={cap.height}
        fill={cap.fill}
        stroke="#111111"
        strokeWidth={0.35}
        rx={0.6}
      />
    );
  }
  const geo = computeBubbleEllipseGeometry(bubble);
  return (
    <g>
      {geo.tailPoints ? (
        <polygon points={geo.tailPoints} fill="#ffffff" stroke="#111111" strokeWidth={0.35} />
      ) : null}
      <ellipse
        cx={geo.cx}
        cy={geo.cy}
        rx={geo.rx}
        ry={geo.ry}
        fill={geo.fill}
        stroke="#111111"
        strokeWidth={0.35}
        strokeDasharray={geo.dashArray}
      />
    </g>
  );
}

function PanelPlaceholderBackdrop({ panel }: { panel: PublicationPanelDTO }) {
  const palette =
    panel.reading_order % 3 === 1
      ? "from-[#fde68a] via-[#fffbeb] to-[#fed7aa]"
      : panel.reading_order % 3 === 2
        ? "from-[#bae6fd] via-[#f0f9ff] to-[#fef9c3]"
        : "from-[#fecdd3] via-[#fff1f2] to-[#fef08a]";
  return (
    <div
      className={`comic-halftone-subtle flex h-full w-full flex-col items-end justify-end bg-gradient-to-br p-2 ${palette}`}
    >
      <span className="rounded-sm border border-[#111111]/70 bg-[#fffdf7]/90 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#111111]">
        Panel {panel.reading_order}
      </span>
    </div>
  );
}

function bubbleFontClass(bubble: PublicationBubbleDTO): string {
  if (bubble.script === "devanagari") return "font-devanagari";
  return bubble.kind === "caption" ? "font-sans tracking-wide" : "font-comic";
}

function BubbleButton({
  bubble,
  selected,
  onSelect,
}: {
  bubble: PublicationBubbleDTO;
  selected: boolean;
  onSelect: () => void;
}) {
  const size = bubble.kind === "sfx" ? "text-sm tracking-wider sm:text-base" : "text-[11px] sm:text-xs";
  const ring = selected ? "ring-2 ring-[#0096c7] ring-offset-1" : "hover:ring-2 hover:ring-[#e63946]";
  return (
    <button
      type="button"
      onClick={(e) => {
        e.stopPropagation();
        onSelect();
      }}
      style={{
        left: toPercent(bubble.box.x),
        top: toPercent(bubble.box.y),
        width: toPercent(bubble.box.w),
        height: toPercent(bubble.box.h),
      }}
      aria-label={`Edit ${bubble.kind} bubble: ${bubble.text}`}
      className={`absolute flex cursor-pointer items-center justify-center overflow-hidden p-1.5 text-center leading-tight font-bold text-[#111111] ${bubbleFontClass(bubble)} ${size} ${ring}`}
    >
      <span lang={bubble.language} className="line-clamp-4 break-words">{bubble.text}</span>
    </button>
  );
}

function panelFrameStyle(panel: PublicationPanelDTO, selected: boolean): React.CSSProperties {
  return {
    left: toPercent(panel.box.x),
    top: toPercent(panel.box.y),
    width: toPercent(panel.box.w),
    height: toPercent(panel.box.h),
    borderWidth: `${Math.max(2, Math.round(panel.border_width_px * 0.75))}px`,
    borderColor: selected ? "#0096c7" : panel.border_color,
    borderRadius: `${panel.corner_radius_px}px`,
  };
}

function PanelItem({
  panel,
  selectedPanelId,
  selectedBubbleId,
  onSelectPanel,
  onSelectBubble,
}: {
  panel: PublicationPanelDTO;
  selectedPanelId: string | null;
  selectedBubbleId: string | null;
  onSelectPanel: (panelId: string) => void;
  onSelectBubble: (panelId: string, bubbleId: string) => void;
}) {
  const isPanelSelected = selectedPanelId === panel.panel_id;
  return (
    <div
      onClick={() => onSelectPanel(panel.panel_id)}
      style={panelFrameStyle(panel, isPanelSelected)}
      className="absolute overflow-hidden border-solid bg-[#fffdf7] select-none"
    >
      <PanelPlaceholderBackdrop panel={panel} />

      <svg
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 h-full w-full"
      >
        {panel.bubbles.map((bubble) => (
          <BubbleSvgShape key={bubble.id} bubble={bubble} />
        ))}
      </svg>

      {panel.bubbles.map((bubble) => (
        <BubbleButton
          key={bubble.id}
          bubble={bubble}
          selected={isPanelSelected && selectedBubbleId === bubble.id}
          onSelect={() => onSelectBubble(panel.panel_id, bubble.id)}
        />
      ))}
    </div>
  );
}

export function ComicCanvas({
  page,
  zoom,
  selectedPanelId,
  selectedBubbleId,
  onSelectPanel,
  onSelectBubble,
}: ComicCanvasProps) {
  const aspectRatio = `${page.width_px} / ${page.height_px}`;
  return (
    <div className="studio-drafting-table flex min-h-[520px] items-start justify-center overflow-auto rounded-xl border-2 border-[#111111] p-5 sm:p-8">
      <div
        style={{
          aspectRatio,
          width: `${Math.round(540 * zoom)}px`,
          maxWidth: "100%",
          backgroundColor: page.background_color,
        }}
        className="relative shrink-0 overflow-hidden border-2 border-[#111111] shadow-[0_18px_40px_rgba(0,0,0,0.45)]"
        aria-label={`Comic Page ${page.page_number}`}
      >
        {page.panels.map((panel) => (
          <PanelItem
            key={panel.panel_id}
            panel={panel}
            selectedPanelId={selectedPanelId}
            selectedBubbleId={selectedBubbleId}
            onSelectPanel={onSelectPanel}
            onSelectBubble={onSelectBubble}
          />
        ))}
      </div>
    </div>
  );
}
