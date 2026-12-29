"use client";

import { useEffect, useState } from "react";
import { UserCheck } from "lucide-react";
import type { ConfirmCharacterDTO, SpeakerMappingDTO, SpeakersResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { ComicButton, ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import { useWorkspace } from "@/components/workspace-context";

interface SpeakerConfirmCardProps {
  jobId: string;
  onConfirmed: () => void;
}

export function SpeakerConfirmCard({ jobId, onConfirmed }: SpeakerConfirmCardProps) {
  const { toRequestContext } = useWorkspace();
  const [data, setData] = useState<SpeakersResponse | null>(null);
  const [names, setNames] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    defaultApiAdapter
      .getSpeakers(jobId, toRequestContext(controller.signal))
      .then((res) => {
        setData(res);
        const initial: Record<string, string> = {};
        for (const sp of res.speakers) {
          initial[sp.speaker_id] = sp.suggested_name || sp.speaker_id;
        }
        setNames(initial);
      })
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load detected speakers.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      });
    return () => controller.abort();
  }, [jobId, toRequestContext]);

  async function handleConfirm(event: React.FormEvent&lt;HTMLFormElement&gt;) {
    event.preventDefault();
    if (!data) {
      return;
    }
    setSubmitting(true);
    setError(null);
    const characters: ConfirmCharacterDTO[] = data.speakers.map((sp, idx) => ({
      id: `char_${idx + 1}`,
      name: (names[sp.speaker_id] ?? sp.suggested_name).trim() || `Speaker ${idx + 1}`,
      aliases: [],
    }));
    const mappings: SpeakerMappingDTO[] = data.speakers.map((sp, idx) => ({
      speaker_id: sp.speaker_id,
      character_id: `char_${idx + 1}`,
    }));

    try {
      await defaultApiAdapter.confirmSpeakers(jobId, { characters, mappings }, toRequestContext());
      onConfirmed();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not confirm speakers.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    &lt;ComicCard className=&quot;border-[#e63946] p-6&quot;&gt;
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <UserCheck className="h-5 w-5 text-[#e63946]" aria-hidden="true" />
          <h2 className="font-comic text-2xl font-bold text-[#111111]">Confirm detected speakers</h2>
        </div>
        <SpeechBadge tone="red">Stage 5 required</SpeechBadge>
      </div>

      {loading ? (
        <p className="mt-4 text-sm text-[#4a4a4a]">Loading detected voices...</p>
      ) : null}

      {error ? (
        <p
          role="alert"
          className="mt-4 rounded-lg border border-[#e63946] bg-[#fee2e2] px-3.5 py-2.5 text-xs font-semibold text-[#991b1b]"
        >
          {error}
        </p>
      ) : null}

      {data && !loading ? (
        <form onSubmit={handleConfirm} className="mt-4 space-y-3">
          {data.speakers.map((speaker) => (
            <div
              key={speaker.speaker_id}
              className="grid gap-3 rounded-lg border border-[#111111]/20 bg-[#f4efe4] p-3.5 sm:grid-cols-12 sm:items-center"
            >
              <div className="sm:col-span-7">
                <div className="flex items-center gap-2">
                  <SpeechBadge tone="ink">{speaker.speaker_id}</SpeechBadge>
                  <span className="font-mono text-xs text-[#4a4a4a]">
                    {speaker.segment_count} lines, {(speaker.total_duration_ms / 1000).toFixed(1)}s
                  </span>
                </div>
                <p className="font-comic mt-1.5 text-sm font-bold text-[#111111]">
                  “{speaker.sample_text}”
                </p>
              </div>
              <label className="block text-xs font-semibold text-[#111111] sm:col-span-5">
                Character name
                <input
                  type="text"
                  required
                  value={names[speaker.speaker_id] ?? ""}
                  onChange={(e) =>
                    setNames((prev) => ({ ...prev, [speaker.speaker_id]: e.target.value }))
                  }
                  className="mt-1 w-full rounded-lg border border-[#111111]/30 bg-white px-3 py-2 text-sm font-semibold text-[#111111]"
                />
              </label>
            </div>
          ))}

          <div className="pt-1">
            <ComicButton type="submit" variant="primary" disabled={submitting}>
              {submitting ? "Confirming speakers..." : "Confirm cast and resume pipeline"}
            </ComicButton>
          </div>
        </form>
      ) : null}
    &lt;/ComicCard&gt;
  );
}
