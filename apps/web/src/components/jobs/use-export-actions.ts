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
    const reused = queued.status === "succeeded";
    const notice = reused
      ? "These files are already rendered — no new render needed."
      : `Export queued (${queued.export_id}). Rendering — this can take a few minutes.`;
    void trackExport(queued.export_id).then(() => {
      if (!reused) onSettled(notice);
    });
    return notice;
  } catch (err) {
    return errorText(err, "Could not queue export.");
  }
}

export interface SignedDownload {
  format: string;
  url: string;
}

interface DownloadResult {
  notice: string | null;
  /** Kept so a fresh click can open the file if the automatic open was blocked. */
  signed: SignedDownload | null;
}

/** Signs a download and opens it in a new tab; keeps the link for a manual click. */
async function openDownload(
  jobId: string,
  exportId: string,
  artifact: ExportArtifactDTO,
  ctx: RequestContext,
): Promise<DownloadResult> {
  try {
    const dl = await defaultApiAdapter.getExportDownload(jobId, exportId, artifact.format, ctx);
    // `noopener` makes a successful open return null too, so the link is always kept.
    window.open(dl.url, "_blank", "noopener,noreferrer");
    return { notice: null, signed: { format: artifact.format, url: dl.url } };
  } catch (err) {
    return { notice: errorText(err, "Could not generate download link."), signed: null };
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
  const [downloading, setDownloading] = useState<readonly string[]>([]);
  const [signed, setSigned] = useState<SignedDownload | null>(null);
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
    setDownloading((now) => [...now, artifact.format]);
    const result = await openDownload(jobId, manifest.export_id, artifact, toRequestContext());
    setNotice(result.notice);
    setSigned(result.signed);
    setDownloading((now) => now.filter((format) => format !== artifact.format));
  }

  return { target, setTarget, triggering, downloading, signed, notice, triggerExport, download };
}
