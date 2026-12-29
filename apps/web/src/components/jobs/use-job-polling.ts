"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { JobResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useWorkspace } from "@/components/workspace-context";
import { isTerminalJobState } from "@/domain/pipeline";

const POLL_INTERVAL_MS = 3000;

/**
 * Chained timeouts: the next poll is scheduled only after the previous one settled, and an
 * initial failure keeps retrying until the first success or a terminal state.
 */
function usePollLoop(fetchJob: (signal?: AbortSignal) => Promise<JobResponse | undefined>) {
  useEffect(() => {
    const controller = new AbortController();
    let timer: number | undefined;
    async function tick() {
      const res = await fetchJob(controller.signal);
      if (controller.signal.aborted || (res && isTerminalJobState(res.state))) return;
      timer = window.setTimeout(() => void tick(), POLL_INTERVAL_MS);
    }
    void tick();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [fetchJob]);
}

/** Loads a job and re-polls it until it reaches a terminal state. */
export function useJobPolling(jobId: string) {
  const { toRequestContext } = useWorkspace();
  const [job, setJob] = useState<JobResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const inFlightRef = useRef(false);

  const fetchJob = useCallback(
    async (signal?: AbortSignal): Promise<JobResponse | undefined> => {
      if (inFlightRef.current) return undefined;
      inFlightRef.current = true;
      try {
        const res = await defaultApiAdapter.getJob(jobId, toRequestContext(signal));
        setJob(res);
        setError(null);
        return res;
      } catch (err) {
        if (!signal?.aborted) {
          setError(err instanceof Error ? err.message : "Could not load job status.");
        }
      } finally {
        inFlightRef.current = false;
        if (!signal?.aborted) setLoading(false);
      }
      return undefined;
    },
    [jobId, toRequestContext],
  );

  usePollLoop(fetchJob);

  return { job, error, loading, refresh: () => void fetchJob() };
}
