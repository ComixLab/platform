"use client";

import { useCallback, useEffect, useState } from "react";
import type { JobResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useWorkspace } from "@/components/workspace-context";
import { isTerminalJobState } from "@/domain/pipeline";

const POLL_INTERVAL_MS = 3000;

/** Loads a job and re-polls it until it reaches a terminal state. */
export function useJobPolling(jobId: string) {
  const { toRequestContext } = useWorkspace();
  const [job, setJob] = useState<JobResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const fetchJob = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const res = await defaultApiAdapter.getJob(jobId, toRequestContext(signal));
        setJob(res);
        setError(null);
      } catch (err) {
        if (!signal?.aborted) {
          setError(err instanceof Error ? err.message : "Could not load job status.");
        }
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [jobId, toRequestContext],
  );

  useEffect(() => {
    const controller = new AbortController();
    void fetchJob(controller.signal);
    return () => controller.abort();
  }, [fetchJob]);

  useEffect(() => {
    if (!job || isTerminalJobState(job.state)) return;
    const controller = new AbortController();
    const timer = window.setInterval(() => void fetchJob(controller.signal), POLL_INTERVAL_MS);
    return () => {
      window.clearInterval(timer);
      controller.abort();
    };
  }, [job, fetchJob]);

  return { job, error, loading, refresh: () => void fetchJob() };
}
