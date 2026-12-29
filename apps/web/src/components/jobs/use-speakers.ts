"use client";

import { useCallback, useEffect, useState } from "react";
import type { SpeakersResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import {
  buildConfirmPayload,
  initialNames,
  type SpeakerNames,
} from "@/components/jobs/speaker-payload";
import { useWorkspace } from "@/components/workspace-context";

function messageOf(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

function useLoadSpeakers(jobId: string) {
  const { toRequestContext, tokenActive } = useWorkspace();
  const [attempt, setAttempt] = useState(0);
  const [data, setData] = useState<SpeakersResponse | null>(null);
  const [names, setNames] = useState<SpeakerNames>({});
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  // A newly applied token retries a failed load; a loaded cast is never refetched.
  useEffect(() => {
    if (error && !data) setAttempt((n) => n + 1);
    // Only the token change is a trigger; `error` and `data` are read, not dependencies.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tokenActive]);

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    defaultApiAdapter
      .getSpeakers(jobId, toRequestContext(controller.signal))
      .then((res) => {
        setData(res);
        setNames(initialNames(res));
      })
      .catch((err) => {
        if (!controller.signal.aborted) setError(messageOf(err, "Failed to load detected speakers."));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [jobId, toRequestContext, attempt]);

  return { data, names, setNames, loading, error, setError, retry };
}

export function useSpeakers(jobId: string, onConfirmed: () => void) {
  const { toRequestContext } = useWorkspace();
  const { data, names, setNames, loading, error, setError, retry } = useLoadSpeakers(jobId);
  const [submitting, setSubmitting] = useState(false);

  async function confirm(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!data) return;
    setSubmitting(true);
    setError(null);
    try {
      await defaultApiAdapter.confirmSpeakers(
        jobId,
        buildConfirmPayload(data, names),
        toRequestContext(),
      );
      onConfirmed();
    } catch (err) {
      setError(messageOf(err, "Could not confirm speakers."));
    } finally {
      setSubmitting(false);
    }
  }

  function rename(speakerId: string, value: string) {
    setNames((prev) => ({ ...prev, [speakerId]: value }));
  }

  return { data, names, loading, submitting, error, confirm, rename, retry };
}
