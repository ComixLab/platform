"use client";

import { UserCheck } from "lucide-react";
import { ComicButton, ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import { SpeakerRow } from "@/components/jobs/speaker-row";
import { useSpeakers } from "@/components/jobs/use-speakers";

interface SpeakerConfirmCardProps {
  jobId: string;
  onConfirmed: () => void;
}

function CardHeader() {
  return (
    <div className="flex flex-wrap items-center justify-between gap-2">
      <div className="flex items-center gap-2">
        <UserCheck className="h-5 w-5 text-[#e63946]" aria-hidden="true" />
        <h2 className="font-comic text-2xl font-bold text-[#111111]">Confirm detected speakers</h2>
      </div>
      <SpeechBadge tone="red">Stage 5 required</SpeechBadge>
    </div>
  );
}

export function SpeakerConfirmCard({ jobId, onConfirmed }: SpeakerConfirmCardProps) {
  const s = useSpeakers(jobId, onConfirmed);
  return (
    <ComicCard className="border-[#e63946] p-6">
      <CardHeader />
      {s.loading ? <p className="mt-4 text-sm text-[#4a4a4a]">Loading detected voices...</p> : null}
      {s.error ? (
        <p
          role="alert"
          className="mt-4 rounded-lg border border-[#e63946] bg-[#fee2e2] px-3.5 py-2.5 text-xs font-semibold text-[#991b1b]"
        >
          {s.error}
        </p>
      ) : null}
      {s.error && !s.data ? (
        <div className="mt-3">
          <ComicButton compact variant="gold" onClick={s.retry}>
            Retry
          </ComicButton>
        </div>
      ) : null}
      {s.data && !s.loading ? (
        <form onSubmit={s.confirm} className="mt-4 space-y-3">
          {s.data.speakers.map((speaker) => (
            <SpeakerRow
              key={speaker.speaker_id}
              speaker={speaker}
              name={s.names[speaker.speaker_id] ?? ""}
              onRename={(value) => s.rename(speaker.speaker_id, value)}
            />
          ))}
          <div className="pt-1">
            <ComicButton type="submit" variant="primary" disabled={s.submitting}>
              {s.submitting ? "Confirming speakers..." : "Confirm cast and resume pipeline"}
            </ComicButton>
          </div>
        </form>
      ) : null}
    </ComicCard>
  );
}
