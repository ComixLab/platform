"use client";

import type { PublicationBubbleDTO } from "@comixlab/schemas";
import { ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import {
  BubbleSummary,
  KindPicker,
  NudgePad,
  TailSelect,
  TextField,
} from "@/components/studio/bubble-inspector-parts";
import type { BubblePatch } from "@/domain/editor-state";

interface BubbleInspectorProps {
  panelId: string | null;
  bubble: PublicationBubbleDTO | null;
  onUpdate: (panelId: string, bubbleId: string, patch: BubblePatch) => void;
  onNudge: (panelId: string, bubbleId: string, dx: number, dy: number) => void;
}

function EmptyInspector() {
  return (
    <ComicCard className="p-5">
      <h2 className="text-sm font-bold text-[#111111]">Bubble inspector</h2>
      <p className="mt-2 text-xs leading-relaxed text-[#4a4a4a]">
        Select any speech bubble, thought cloud, caption box, or SFX callout on the page to edit its
        lettering, shape, or placement.
      </p>
    </ComicCard>
  );
}

export function BubbleInspector({ panelId, bubble, onUpdate, onNudge }: BubbleInspectorProps) {
  if (!panelId || !bubble) return <EmptyInspector />;
  const onPatch = (patch: BubblePatch) => onUpdate(panelId, bubble.id, patch);
  return (
    <ComicCard className="space-y-4 p-5">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-sm font-bold text-[#111111]">Bubble inspector</h2>
        <SpeechBadge tone="muted">{bubble.id}</SpeechBadge>
      </div>
      <BubbleSummary bubble={bubble} />
      <TextField bubble={bubble} onPatch={onPatch} />
      <KindPicker bubble={bubble} onPatch={onPatch} />
      <TailSelect bubble={bubble} onPatch={onPatch} />
      <NudgePad bubble={bubble} onNudge={(dx, dy) => onNudge(panelId, bubble.id, dx, dy)} />
    </ComicCard>
  );
}
