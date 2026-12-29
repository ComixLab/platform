"use client";

import { useCallback, useEffect, useState } from "react";
import { Download, FileArchive, FileImage, FileText } from "lucide-react";
import type { ExportArtifactDTO, ExportResponse } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { ComicButton, ComicCard, SpeechBadge } from "@/components/ui/comic-primitives";
import { useWorkspace } from "@/components/workspace-context";
import { formatBytes } from "@/domain/pipeline";

interface ExportPanelProps {
  jobId: string;
  canExport: boolean;
}

function FormatIcon({ format }: { format: ExportArtifactDTO["format"] }) {
  if (format === "pdf") return &lt;FileText className=&quot;h-4 w-4 text-[#e63946]&quot; aria-hidden=&quot;true&quot; /&gt;;
  if (format === "png") return &lt;FileImage className=&quot;h-4 w-4 text-[#0096c7]&quot; aria-hidden=&quot;true&quot; /&gt;;
  return &lt;FileArchive className=&quot;h-4 w-4 text-[#16a34a]&quot; aria-hidden=&quot;true&quot; /&gt;;
}

export function ExportPanel({ jobId, canExport }: ExportPanelProps) {
  const { toRequestContext } = useWorkspace();
  const [manifest, setManifest] = useState<ExportResponse | null>(null);
  const [target, setTarget] = useState<"screen" | "print">("screen");
  const [triggering, setTriggering] = useState(false);
  const [downloadingFmt, setDownloadingFmt] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const loadExport = useCallback(
    async (signal?: AbortSignal) => {
      try {
        const res = await defaultApiAdapter.getExport(jobId, toRequestContext(signal));
        setManifest(res);
      } catch {
        // Export manifest is not present until Stage 10 completes.
      }
    },
    [jobId, toRequestContext],
  );

  useEffect(() => {
    if (!canExport) {
      return;
    }
    const controller = new AbortController();
    void loadExport(controller.signal);
    return () => controller.abort();
  }, [canExport, loadExport]);

  async function handleTriggerExport() {
    setTriggering(true);
    setNotice(null);
    try {
      const queued = await defaultApiAdapter.requestExport(
        jobId,
        { target, formats: ["pdf", "png", "zip"] },
        toRequestContext(),
      );
      setNotice(`Export queued (${queued.export_id}). Refreshing manifest shortly.`);
      setTimeout(() => void loadExport(), 2500);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not queue export.");
    } finally {
      setTriggering(false);
    }
  }

  async function handleDownload(artifact: ExportArtifactDTO) {
    if (!manifest) {
      return;
    }
    setDownloadingFmt(artifact.format);
    setNotice(null);
    try {
      const dl = await defaultApiAdapter.getExportDownload(
        jobId,
        manifest.export_id,
        artifact.format,
        toRequestContext(),
      );
      window.open(dl.url, "_blank", "noopener,noreferrer");
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Could not generate download link.");
    } finally {
      setDownloadingFmt(null);
    }
  }

  return (
    &lt;ComicCard className=&quot;p-6&quot;&gt;
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-2">
          <Download className="h-5 w-5 text-[#16a34a]" aria-hidden="true" />
          <h2 className="font-comic text-2xl font-bold text-[#111111]">Exported comic files</h2>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <select
            aria-label="Export DPI target"
            value={target}
            onChange={(e) => setTarget(e.target.value as "screen" | "print")}
            className="min-h-[38px] rounded-lg border border-[#111111]/30 bg-white px-3 text-xs font-semibold text-[#111111]"
          >
            <option value="screen">Screen (150 DPI)</option>
            <option value="print">Print (300 DPI)</option>
          </select>
          <ComicButton
            compact
            variant="gold"
            disabled={!canExport || triggering}
            onClick={handleTriggerExport}
          >
            {triggering ? "Queuing export..." : "Re-export PDF, PNG & ZIP"}
          </ComicButton>
        </div>
      </div>

      {notice ? (
        <p className="mt-3 rounded-lg border border-[#111111]/20 bg-[#f4efe4] px-3.5 py-2 text-xs font-semibold text-[#111111]">
          {notice}
        </p>
      ) : null}

      {manifest ? (
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          {manifest.artifacts.map((art) => (
            <div
              key={art.format}
              className="flex flex-col justify-between rounded-lg border border-[#111111]/20 bg-[#f4efe4] p-4"
            >
              <div>
                <div className="flex items-center justify-between">
                  <div className="flex items-center gap-1.5">
                    <FormatIcon format={art.format} />
                    <SpeechBadge tone="ink">{art.format.toUpperCase()}</SpeechBadge>
                  </div>
                  <span className="font-mono text-xs font-semibold text-[#4a4a4a]">
                    {manifest.dpi} DPI
                  </span>
                </div>
                <p className="mt-2 font-mono text-xs text-[#4a4a4a]">
                  {art.page_count} pages, {formatBytes(art.size_bytes)}
                </p>
              </div>
              <div className="mt-3.5">
                <ComicButton
                  compact
                  variant="dark"
                  className="w-full"
                  disabled={downloadingFmt === art.format}
                  onClick={() => handleDownload(art)}
                >
                  {downloadingFmt === art.format
                    ? "Signing link..."
                    : `Download ${art.format.toUpperCase()}`}
                </ComicButton>
              </div>
            </div>
          ))}
        </div>
      ) : (
        <p className="mt-3 text-xs text-[#4a4a4a]">
          {canExport
            ? "No export manifest cached yet — trigger an export to render PDF, PNG, and ZIP files."
            : "Downloads unlock once Stage 9 finishes composing your comic issue."}
        </p>
      )}
    &lt;/ComicCard&gt;
  );
}
