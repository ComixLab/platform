"use client";

import { useState } from "react";
import type { ExportArtifactDTO, ExportResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useWorkspace } from "@/components/workspace-context";
import type { RequestContext } from "@/ports/api-port";

export type ExportTarget = "screen" | "print";

function errorText(err: unknown, fallback: string): string {
  return err instanceof Error ? err.message : fallback;
}

/** Queues an on-demand export and returns the user notice. */
async function queueExport(
  jobId: string,
  target: ExportTarget,
  ctx: RequestContext,
  trackExport: (exportId: string) => Promise<void>,
  onSettled: (notice: string) => void,
): Promise<string> {
  try {
    const queued = await defaultApiAdapter.requestExport(
      jobId,
      { target, formats: ["pdf", "png", "zip"] },
      ctx,
    );
    const notice = `Export queued (${queued.export_id}). Rendering — this can take a minute.`;
    void trackExport(queued.export_id).then(() => onSettled(notice));
    return notice;
  } catch (err) {
    return errorText(err, "Could not queue export.");
  }
}

/** Opens a presigned download in a new tab; returns an error notice or null. */
async function openDownload(
  jobId: string,
  exportId: string,
  artifact: ExportArtifactDTO,
  ctx: RequestContext,
): Promise<string | null> {
  try {
    const dl = await defaultApiAdapter.getExportDownload(jobId, exportId, artifact.format, ctx);
    window.open(dl.url, "_blank", "noopener,noreferrer");
    return null;
  } catch (err) {
    return errorText(err, "Could not generate download link.");
  }
}

/** Export trigger and download handlers plus their transient UI state. */
export function useExportActions(
  jobId: string,
  manifest: ExportResponse | null,
  trackExport: (exportId: string) => Promise<void>,
) {
  const { toRequestContext } = useWorkspace();
  const [target, setTarget] = useState<ExportTarget>("screen");
  const [triggering, setTriggering] = useState(false);
  const [downloadingFmt, setDownloadingFmt] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function triggerExport() {
    setTriggering(true);
    setNotice(null);
    // Clear the "queued" notice once tracking ends, unless a newer message replaced it.
    const clearIfCurrent = (queued: string) => setNotice((now) => (now === queued ? null : now));
    setNotice(await queueExport(jobId, target, toRequestContext(), trackExport, clearIfCurrent));
    setTriggering(false);
  }

  async function download(artifact: ExportArtifactDTO) {
    if (!manifest) return;
    setDownloadingFmt(artifact.format);
    setNotice(await openDownload(jobId, manifest.export_id, artifact, toRequestContext()));
    setDownloadingFmt(null);
  }

  return { target, setTarget, triggering, downloadingFmt, notice, triggerExport, download };
}
