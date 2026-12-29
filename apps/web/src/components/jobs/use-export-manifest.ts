"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { ExportResponse } from "@comixlab/schemas";
import { ApiError, defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useWorkspace } from "@/components/workspace-context";
import { PollTimeoutError, pollUntilReady } from "@/domain/polling";

type ManifestFetcher = (signal: AbortSignal) => Promise<ExportResponse>;

/** 409 means "render not finished yet": keep polling instead of surfacing an error. */
async function fetchWhenReady(
  fetcher: ManifestFetcher,
  signal: AbortSignal,
): Promise<ExportResponse> {
  return pollUntilReady(
    async () => {
      try {
        return await fetcher(signal);
      } catch (err) {
        if (err instanceof ApiError && err.isConflict) {
          return undefined;
        }
        throw err;
      }
    },
    { signal },
  );
}

function describeFailure(err: unknown): string {
  if (err instanceof PollTimeoutError) return err.message;
  return err instanceof Error ? err.message : "Could not load the export.";
}

/**
 * Loads the pipeline export once Stage 10 succeeds and tracks on-demand re-exports by id.
 * All polling is abortable and backs off; a new run cancels the previous one.
 */
export function useExportManifest(jobId: string, exportReady: boolean) {
  const { toRequestContext } = useWorkspace();
  const [manifest, setManifest] = useState<ExportResponse | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const controllerRef = useRef<AbortController | null>(null);

  const run = useCallback(async (fetcher: ManifestFetcher) => {
    controllerRef.current?.abort();
    const controller = new AbortController();
    controllerRef.current = controller;
    setWaiting(true);
    setError(null);
    try {
      setManifest(await fetchWhenReady(fetcher, controller.signal));
    } catch (err) {
      if (!controller.signal.aborted) setError(describeFailure(err));
    } finally {
      if (!controller.signal.aborted) setWaiting(false);
    }
  }, []);

  useEffect(() => {
    if (!exportReady) return;
    void run((signal) => defaultApiAdapter.getExport(jobId, toRequestContext(signal)));
    return () => controllerRef.current?.abort();
  }, [exportReady, jobId, run, toRequestContext]);

  const trackExport = useCallback(
    (exportId: string) =>
      run((signal) => defaultApiAdapter.getExportById(jobId, exportId, toRequestContext(signal))),
    [jobId, run, toRequestContext],
  );

  return { manifest, waiting, error, trackExport };
}
