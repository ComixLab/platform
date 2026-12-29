"use client";

import { useCallback, useEffect, useState } from "react";
import type { PublicationResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useWorkspace } from "@/components/workspace-context";
import { DEMO_PUBLICATION } from "@/domain/demo-publication";

/**
 * Loads a job's publication. A failed load is retried on demand or when a token is applied;
 * a loaded studio is never refetched, so applying a token cannot discard local edits.
 */
export function usePublication(jobId: string) {
  const { toRequestContext, tokenActive } = useWorkspace();
  const isDemo = jobId === "demo";
  const [publication, setPublication] = useState<PublicationResponse | null>(
    isDemo ? DEMO_PUBLICATION : null,
  );
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(!isDemo);
  const [attempt, setAttempt] = useState(0);

  const retry = useCallback(() => setAttempt((n) => n + 1), []);

  useEffect(() => {
    if (error) setAttempt((n) => n + 1);
    // Only a newly applied token should trigger this; `error` is read, not a trigger.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tokenActive]);

  useEffect(() => {
    if (isDemo) {
      setPublication(DEMO_PUBLICATION);
      setLoading(false);
      return;
    }
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    defaultApiAdapter
      .getPublication(jobId, toRequestContext(controller.signal))
      .then((res) => setPublication(res))
      .catch((err) => {
        if (!controller.signal.aborted) {
          setError(err instanceof Error ? err.message : "Failed to load publication.");
        }
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [isDemo, jobId, toRequestContext, attempt]);

  return { publication, error, loading, isDemo, retry };
}
