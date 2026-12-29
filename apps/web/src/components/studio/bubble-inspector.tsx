"use client";

import { useTransition } from "react";
import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Cloud,
  MessageCircle,
  Square,
  Zap,
} from "lucide-react";
import type { PublicationBubbleDTO } from "@comixlab/schemas";
import { ComicButton, ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import type { BubblePatch } from "@/domain/editor-state";

interface BubbleInspectorProps {
  panelId: string | null;
  bubble: PublicationBubbleDTO | null;
  onUpdate: (panelId: string, bubbleId: string, patch: BubblePatch) => void;
  onNudge: (panelId: string, bubbleId: string, dx: number, dy: number) => void;
}

const BUBBLE_KINDS: ReadonlyArray<{
  value: PublicationBubbleDTO["kind"];
  label: string;
  Icon: typeof MessageCircle;
}> = [
  { value: "speech", label: "Speech", Icon: MessageCircle },
  { value: "thought", label: "Thought", Icon: Cloud },
  { value: "caption", label: "Caption", Icon: Square },
  { value: "sfx", label: "SFX", Icon: Zap },
];

const TAIL_DIRECTIONS: ReadonlyArray<{
  value: PublicationBubbleDTO["tail_direction"];
  label: string;
}> = [
  { value: "bottom_left", label: "Bottom left" },
  { value: "bottom_right", label: "Bottom right" },
  { value: "top_left", label: "Top left" },
  { value: "top_right", label: "Top right" },
  { value: "none", label: "No tail" },
];

const NUDGE_STEP = 0.02;

export function BubbleInspector({
  panelId,
  bubble,
  onUpdate,
  onNudge,
}: BubbleInspectorProps) {
  const [, startTransition] = useTransition();

  if (!panelId || !bubble) {
    return (
      <ComicCard className="p-5">
        <h2 className="text-sm font-bold text-[#111111]">Bubble inspector</h2>
        <p className="mt-2 text-xs leading-relaxed text-[#4a4a4a]">
          Select any speech bubble, thought cloud, caption box, or SFX callout on the page to edit
          its lettering, shape, or placement.
        </p>
      </ComicCard>
    );
  }

  const activePanelId = panelId;
  const activeBubbleId = bubble.id;

  return (
    &lt;ComicCard className=&quot;space-y-4 p-5&quot;&gt;
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-[#111111]">Bubble inspector</h2>
        <SpeechBadge tone="muted">{bubble.id}</SpeechBadge>
      </div>

      <div className="flex flex-wrap items-center justify-between gap-1 rounded-lg border border-[#111111]/15 bg-[#f4efe4] px-3 py-2 text-xs">
        <span className="font-semibold text-[#111111]">{bubble.speaker ?? "Narrator / SFX"}</span>
        <span className="font-mono text-[11px] text-[#4a4a4a]">
          {bubble.language} ({bubble.script})
        </span>
      </div>

      <label className="block text-xs font-semibold text-[#111111]">
        Lettering text
        <textarea
          rows={3}
          value={bubble.text}
          onChange={(e) => {
            const nextText = e.target.value;
            startTransition(() => onUpdate(activePanelId, activeBubbleId, { text: nextText }));
          }}
          className="font-comic mt-1.5 w-full rounded-lg border border-[#111111]/30 bg-white p-2.5 text-sm font-bold text-[#111111]"
        />
      </label>

      <div>
        <span className="block text-xs font-semibold text-[#111111]">Bubble style</span>
        <div className="mt-1.5 grid grid-cols-2 gap-1.5">
          {BUBBLE_KINDS.map(({ value, label, Icon }) => {
            const active = bubble.kind === value;
            return (
              <button
                key={value}
                type="button"
                aria-pressed={active}
                onClick={() => onUpdate(activePanelId, activeBubbleId, { kind: value })}
                className={`inline-flex min-h-[38px] cursor-pointer items-center justify-center gap-1.5 rounded-lg border text-xs font-semibold transition-colors ${
                  active
                    ? "border-[#111111] bg-[#111111] text-[#fffdf7]"
                    : "border-[#111111]/20 bg-white text-[#111111] hover:bg-[#f4efe4]"
                }`}
              >
                <Icon className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{label}</span>
              </button>
            );
          })}
        </div>
      </div>

      <label className="block text-xs font-semibold text-[#111111]">
        Tail direction
        <select
          value={bubble.tail_direction}
          onChange={(e) =>
            onUpdate(activePanelId, activeBubbleId, {
              tail_direction: e.target.value as PublicationBubbleDTO["tail_direction"],
            })
          }
          className="mt-1.5 min-h-[40px] w-full rounded-lg border border-[#111111]/30 bg-white px-2.5 text-xs font-semibold text-[#111111]"
        >
          {TAIL_DIRECTIONS.map((dir) => (
            <option key={dir.value} value={dir.value}>
              {dir.label}
            </option>
          ))}
        </select>
      </label>

      <div>
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-[#111111]">Position</span>
          <span className="font-mono text-[11px] tabular-nums text-[#4a4a4a]">
            x {bubble.box.x.toFixed(2)} · y {bubble.box.y.toFixed(2)}
          </span>
        </div>
        <div className="mt-1.5 grid grid-cols-4 gap-1.5">
          <ComicButton
            compact
            aria-label="Nudge bubble left"
            onClick={() => onNudge(activePanelId, activeBubbleId, -NUDGE_STEP, 0)}
          >
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
          </ComicButton>
          <ComicButton
            compact
            aria-label="Nudge bubble up"
            onClick={() => onNudge(activePanelId, activeBubbleId, 0, -NUDGE_STEP)}
          >
            <ArrowUp className="h-3.5 w-3.5" aria-hidden="true" />
          </ComicButton>
          <ComicButton
            compact
            aria-label="Nudge bubble down"
            onClick={() => onNudge(activePanelId, activeBubbleId, 0, NUDGE_STEP)}
          >
            <ArrowDown className="h-3.5 w-3.5" aria-hidden="true" />
          </ComicButton>
          <ComicButton
            compact
            aria-label="Nudge bubble right"
            onClick={() => onNudge(activePanelId, activeBubbleId, NUDGE_STEP, 0)}
          >
            <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
          </ComicButton>
        </div>
      </div>
    &lt;/ComicCard&gt;
  );
}
