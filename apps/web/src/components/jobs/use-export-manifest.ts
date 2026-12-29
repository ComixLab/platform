"use client";

import { useCallback, useEffect, useRef, useState, type MutableRefObject } from "react";
import type { ExportResponse, ExportStatusResponse } from "@comixlab/schemas";
import { ApiError, defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useWorkspace } from "@/components/workspace-context";
import { pollUntilReady, type PollOptions } from "@/domain/polling";
import type { RequestContext } from "@/ports/api-port";

type StatusFetcher = (signal: AbortSignal) => Promise<ExportStatusResponse>;
type ContextFactory = (signal?: AbortSignal) => RequestContext;
type Publish = (manifest: ExportResponse) => void;
type Load = (signal: AbortSignal, publish: Publish) => Promise<void>;

/** Consecutive transient failures (network blip, 5xx) tolerated before giving up. */
export const MAX_TRANSIENT_ERRORS = 2;

export class ExportFailedError extends Error {
  constructor(errorCode: string | null | undefined) {
    super(`Export failed (${errorCode ?? "unknown error"}). Re-export to try again.`);
    this.name = "ExportFailedError";
  }
}

function isTransient(err: unknown, signal: AbortSignal): boolean {
  if (signal.aborted) return false;
  if (err instanceof ApiError) return err.status >= 500;
  return err instanceof TypeError;
}

/**
 * Polls while the export is queued or running; a failed export stops at once.
 * A couple of consecutive transient request failures are retried.
 */
export async function pollExport(
  fetcher: StatusFetcher,
  signal: AbortSignal,
  pollOptions: Partial<PollOptions> = {},
): Promise<ExportResponse> {
  let transient = 0;
  return pollUntilReady(
    async (attemptSignal) => {
      try {
        const current = await fetcher(attemptSignal);
        transient = 0;
        if (current.status === "failed") throw new ExportFailedError(current.error_code);
        return current.manifest ?? undefined;
      } catch (err) {
        if (isTransient(err, signal) && ++transient <= MAX_TRANSIENT_ERRORS) return undefined;
        throw err;
      }
    },
    { ...pollOptions, signal },
  );
}

function pollById(
  jobId: string,
  exportId: string,
  context: ContextFactory,
  signal: AbortSignal,
): Promise<ExportResponse> {
  return pollExport(
    (attempt) => defaultApiAdapter.getExportStatus(jobId, exportId, context(attempt)),
    signal,
  );
}

/** Shows the newest finished export, then follows the newest one (running or failed). */
function loadExisting(jobId: string, context: ContextFactory): Load {
  return async (signal, publish) => {
    const { exports } = await defaultApiAdapter.listExports(jobId, context(signal));
    const latest = exports[0];
    const done = exports.find((item) => item.status === "succeeded");
    if (done && done !== latest) publish(await pollById(jobId, done.export_id, context, signal));
    if (latest) publish(await pollById(jobId, latest.export_id, context, signal));
  };
}

/** Two independently abortable runs (stored exports, tracked re-export) sharing one view. */
function useManifestRuns() {
  const [manifest, setManifest] = useState<ExportResponse | null>(null);
  const [waiting, setWaiting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const storedRef = useRef<AbortController | null>(null);
  const trackedRef = useRef<AbortController | null>(null);

  const run = useCallback(async (ref: MutableRefObject<AbortController | null>, load: Load) => {
    ref.current?.abort();
    const controller = new AbortController();
    ref.current = controller;
    setWaiting(true);
    setError(null);
    try {
      await load(controller.signal, setManifest);
    } catch (err) {
      const message = err instanceof Error ? err.message : "Could not load the export.";
      if (!controller.signal.aborted) setError(message);
    } finally {
      if (!controller.signal.aborted) setWaiting(false);
    }
  }, []);

  useEffect(() => {
    const stored = storedRef;
    const tracked = trackedRef;
    return () => {
      stored.current?.abort();
      tracked.current?.abort();
    };
  }, []);

  return { manifest, waiting, error, run, storedRef, trackedRef };
}

/**
 * Loads the job's exports once the job is known (and again when Stage 10 succeeds) and tracks
 * re-exports by id. A tracked re-export is never replaced; unmounting aborts both.
 */
export function useExportManifest(
  jobId: string,
  jobLoaded: boolean,
  exportReady: boolean,
  onRendered?: () => void,
) {
  const { toRequestContext } = useWorkspace();
  const { manifest, waiting, error, run, storedRef, trackedRef } = useManifestRuns();
  const onRenderedRef = useRef(onRendered);
  onRenderedRef.current = onRendered;

  useEffect(() => {
    // A re-export the user already queued owns the panel; do not replace it.
    if (!jobLoaded || trackedRef.current) return;
    void run(storedRef, loadExisting(jobId, toRequestContext));
  }, [jobLoaded, exportReady, jobId, run, toRequestContext, storedRef, trackedRef]);

  const trackExport = useCallback(
    (exportId: string) => {
      storedRef.current?.abort();
      return run(trackedRef, async (signal, publish) => {
        publish(await pollById(jobId, exportId, toRequestContext, signal));
        onRenderedRef.current?.();
      });
    },
    [jobId, run, toRequestContext, storedRef, trackedRef],
  );

  return { manifest, waiting, error, trackExport };
}
