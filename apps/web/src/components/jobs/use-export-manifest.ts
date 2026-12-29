"use client";

import { useCallback, useEffect, useRef, useState, type MutableRefObject } from "react";
import type { ExportResponse } from "@comixlab/schemas";
import { ApiError, defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useWorkspace } from "@/components/workspace-context";
import { PollTimeoutError, pollUntilReady, type PollOptions } from "@/domain/polling";

type ManifestFetcher = (signal: AbortSignal) => Promise<ExportResponse>;

/** Consecutive transient failures (network blip, 5xx) tolerated before giving up. */
export const MAX_TRANSIENT_ERRORS = 2;

function isTransient(err: unknown, signal: AbortSignal): boolean {
  if (signal.aborted) return false;
  if (err instanceof ApiError) return err.status >= 500;
  return err instanceof TypeError;
}

/**
 * 409 means "render not finished yet": keep polling instead of surfacing an error.
 * A couple of consecutive transient failures are retried; hard failures surface at once.
 */
export async function fetchWhenReady(
  fetcher: ManifestFetcher,
  signal: AbortSignal,
  pollOptions: Partial<PollOptions> = {},
): Promise<ExportResponse> {
  let transient = 0;
  return pollUntilReady(
    async (attemptSignal) => {
      try {
        const result = await fetcher(attemptSignal);
        transient = 0;
        return result;
      } catch (err) {
        if (err instanceof ApiError && err.isConflict) {
          transient = 0;
          return undefined;
        }
        if (isTransient(err, signal) && ++transient <= MAX_TRANSIENT_ERRORS) return undefined;
        throw err;
      }
    },
    { ...pollOptions, signal },
  );
}

function describeFailure(err: unknown): string {
  if (err instanceof PollTimeoutError) return err.message;
  return err instanceof Error ? err.message : "Could not load the export.";
}

/** Two independently abortable runs (pipeline load, tracked re-export) sharing one view state. */
function useManifestRuns() {
  const [manifest, setManifest] = useState<ExportResponse | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const pipelineRef = useRef<AbortController | null>(null);
  const trackedRef = useRef<AbortController | null>(null);

  const run = useCallback(
    async (ref: MutableRefObject<AbortController | null>, fetcher: ManifestFetcher) => {
      ref.current?.abort();
      const controller = new AbortController();
      ref.current = controller;
      setWaiting(true);
      setError(null);
      try {
        setManifest(await fetchWhenReady(fetcher, controller.signal));
      } catch (err) {
        if (!controller.signal.aborted) setError(describeFailure(err));
      } finally {
        if (!controller.signal.aborted) setWaiting(false);
      }
    },
    [],
  );

  useEffect(() => {
    const pipeline = pipelineRef;
    const tracked = trackedRef;
    return () => {
      pipeline.current?.abort();
      tracked.current?.abort();
    };
  }, []);

  return { manifest, waiting, error, run, pipelineRef, trackedRef };
}

/**
 * Loads the pipeline export once Stage 10 succeeds and tracks on-demand re-exports by id.
 * A tracked re-export is never replaced by the pipeline load; unmounting aborts both.
 */
export function useExportManifest(jobId: string, exportReady: boolean) {
  const { toRequestContext } = useWorkspace();
  const { manifest, waiting, error, run, pipelineRef, trackedRef } = useManifestRuns();

  useEffect(() => {
    // A re-export the user already queued owns the panel; do not replace it.
    if (!exportReady || trackedRef.current) return;
    void run(pipelineRef, (signal) => defaultApiAdapter.getExport(jobId, toRequestContext(signal)));
  }, [exportReady, jobId, run, toRequestContext, pipelineRef, trackedRef]);

  const trackExport = useCallback(
    (exportId: string) => {
      pipelineRef.current?.abort();
      return run(trackedRef, (signal) =>
        defaultApiAdapter.getExportById(jobId, exportId, toRequestContext(signal)),
      );
    },
    [jobId, run, toRequestContext, pipelineRef, trackedRef],
  );

  return { manifest, waiting, error, trackExport };
}
