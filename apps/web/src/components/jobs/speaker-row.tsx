import type { SpeakersResponse } from "@comixlab/schemas";
import { SpeechBadge } from "@/components/ui/comic-primitives";

type Speaker = SpeakersResponse["speakers"][number];

export function SpeakerRow({
  speaker,
  name,
  onRename,
}: {
  speaker: Speaker;
  name: string;
  onRename: (value: string) => void;
}) {
  return (
    <div className="grid gap-3 rounded-lg border border-[#111111]/20 bg-[#f4efe4] p-3.5 sm:grid-cols-12 sm:items-center">
      <div className="sm:col-span-7">
        <div className="flex items-center gap-2">
          <SpeechBadge tone="ink">{speaker.speaker_id}</SpeechBadge>
          <span className="font-mono text-xs text-[#4a4a4a]">
            {speaker.segment_count} lines, {(speaker.total_duration_ms / 1000).toFixed(1)}s
          </span>
        </div>
        <p className="font-comic mt-1.5 text-sm font-bold text-[#111111]">“{speaker.sample_text}”</p>
      </div>
      <label className="block text-xs font-semibold text-[#111111] sm:col-span-5">
        Character name
        <input
          type="text"
          required
          value={name}
          onChange={(e) => onRename(e.target.value)}
          className="mt-1 w-full rounded-lg border border-[#111111]/30 bg-white px-3 py-2 text-sm font-semibold text-[#111111]"
        />
      </label>
    </div>
  );
}
