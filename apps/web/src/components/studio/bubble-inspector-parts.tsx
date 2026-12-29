import {
  ArrowDown,
  ArrowLeft,
  ArrowRight,
  ArrowUp,
  Cloud,
  Megaphone,
  MessageCircle,
  Square,
  Volume1,
  Zap,
} from "lucide-react";
import type { PublicationBubbleDTO } from "@comixlab/schemas";
import { ComicButton } from "@/components/ui/comic-primitives";
import type { BubblePatch } from "@/domain/editor-state";

type Kind = PublicationBubbleDTO["kind"];
type TailDirection = PublicationBubbleDTO["tail_direction"];

const BUBBLE_KINDS: ReadonlyArray<{ value: Kind; label: string; Icon: typeof MessageCircle }> = [
  { value: "speech", label: "Speech", Icon: MessageCircle },
  { value: "thought", label: "Thought", Icon: Cloud },
  { value: "shout", label: "Shout", Icon: Megaphone },
  { value: "whisper", label: "Whisper", Icon: Volume1 },
  { value: "caption", label: "Caption", Icon: Square },
  { value: "sfx", label: "SFX", Icon: Zap },
];

const TAIL_DIRECTIONS: ReadonlyArray<{ value: TailDirection; label: string }> = [
  { value: "bottom_left", label: "Bottom left" },
  { value: "bottom_right", label: "Bottom right" },
  { value: "top_left", label: "Top left" },
  { value: "top_right", label: "Top right" },
  { value: "none", label: "No tail" },
];

const NUDGE_STEP = 0.02;

const NUDGES: ReadonlyArray<{
  label: string;
  dx: number;
  dy: number;
  Icon: typeof ArrowLeft;
}> = [
  { label: "Nudge bubble left", dx: -NUDGE_STEP, dy: 0, Icon: ArrowLeft },
  { label: "Nudge bubble up", dx: 0, dy: -NUDGE_STEP, Icon: ArrowUp },
  { label: "Nudge bubble down", dx: 0, dy: NUDGE_STEP, Icon: ArrowDown },
  { label: "Nudge bubble right", dx: NUDGE_STEP, dy: 0, Icon: ArrowRight },
];

interface PatchProps {
  bubble: PublicationBubbleDTO;
  onPatch: (patch: BubblePatch) => void;
}

export function BubbleSummary({ bubble }: { bubble: PublicationBubbleDTO }) {
  return (
    <div className="flex flex-wrap items-center justify-between gap-1 rounded-lg border border-[#111111]/15 bg-[#f4efe4] px-3 py-2 text-xs">
      <span className="font-semibold text-[#111111]">{bubble.speaker ?? "Narrator / SFX"}</span>
      <span className="font-mono text-[11px] text-[#4a4a4a]">
        {bubble.language} ({bubble.script})
      </span>
    </div>
  );
}

export function TextField({ bubble, onPatch }: PatchProps) {
  return (
    <label className="block text-xs font-semibold text-[#111111]">
      Lettering text
      <textarea
        rows={3}
        value={bubble.text}
        onChange={(e) => onPatch({ text: e.target.value })}
        className="font-comic mt-1.5 w-full rounded-lg border border-[#111111]/30 bg-white p-2.5 text-sm font-bold text-[#111111]"
      />
    </label>
  );
}

function kindClass(active: boolean): string {
  const base =
    "inline-flex min-h-[44px] min-w-[44px] cursor-pointer items-center justify-center gap-1.5 rounded-lg border text-xs font-semibold transition-colors";
  return active
    ? `${base} border-[#111111] bg-[#111111] text-[#fffdf7]`
    : `${base} border-[#111111]/20 bg-white text-[#111111] hover:bg-[#f4efe4]`;
}

export function KindPicker({ bubble, onPatch }: PatchProps) {
  return (
    <div>
      <span className="block text-xs font-semibold text-[#111111]">Bubble style</span>
      <div className="mt-1.5 grid grid-cols-2 gap-1.5">
        {BUBBLE_KINDS.map(({ value, label, Icon }) => (
          <button
            key={value}
            type="button"
            aria-pressed={bubble.kind === value}
            onClick={() => onPatch({ kind: value })}
            className={kindClass(bubble.kind === value)}
          >
            <Icon className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{label}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

export function TailSelect({ bubble, onPatch }: PatchProps) {
  return (
    <label className="block text-xs font-semibold text-[#111111]">
      Tail direction
      <select
        value={bubble.tail_direction}
        onChange={(e) => onPatch({ tail_direction: e.target.value as TailDirection })}
        className="mt-1.5 min-h-[44px] min-w-[44px] w-full rounded-lg border border-[#111111]/30 bg-white px-2.5 text-xs font-semibold text-[#111111]"
      >
        {TAIL_DIRECTIONS.map((dir) => (
          <option key={dir.value} value={dir.value}>
            {dir.label}
          </option>
        ))}
      </select>
    </label>
  );
}

export function NudgePad({
  bubble,
  onNudge,
}: {
  bubble: PublicationBubbleDTO;
  onNudge: (dx: number, dy: number) => void;
}) {
  return (
    <div>
      <div className="flex items-center justify-between">
        <span className="text-xs font-semibold text-[#111111]">Position</span>
        <span className="font-mono text-[11px] tabular-nums text-[#4a4a4a]">
          x {bubble.box.x.toFixed(2)} · y {bubble.box.y.toFixed(2)}
        </span>
      </div>
      <div className="mt-1.5 grid grid-cols-4 gap-1.5">
        {NUDGES.map(({ label, dx, dy, Icon }) => (
          <ComicButton key={label} compact aria-label={label} onClick={() => onNudge(dx, dy)}>
            <Icon className="h-3.5 w-3.5" aria-hidden="true" />
          </ComicButton>
        ))}
      </div>
    </div>
  );
}
