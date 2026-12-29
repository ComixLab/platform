"use client";

import { ComicCard } from "@/components/ui/comic-primitives";
import {
  ArtifactCard,
  emptyManifestHint,
  ExportStatusLines,
  ExportToolbar,
} from "@/components/jobs/export-parts";
import { useExportActions } from "@/components/jobs/use-export-actions";
import { useExportManifest } from "@/components/jobs/use-export-manifest";

interface ExportPanelProps {
  jobId: string;
  canExport: boolean;
  /** True once the job has been fetched, so listing its exports can succeed. */
  jobLoaded: boolean;
  /** True once Stage 10 (export) has succeeded, so its export is listed. */
  exportReady: boolean;
  /** Called after a re-export finishes, which can heal a failed Stage 10. */
  onRendered: () => void;
}

export function ExportPanel(props: ExportPanelProps) {
  const { jobId, canExport, jobLoaded, exportReady, onRendered } = props;
  const { manifest, waiting, error, trackExport } = useExportManifest(
    jobId,
    jobLoaded,
    exportReady,
    onRendered,
  );
  const actions = useExportActions(jobId, manifest, trackExport);
  return (
    <ComicCard className="p-6">
      <ExportToolbar
        target={actions.target}
        onTarget={actions.setTarget}
        disabled={!canExport}
        triggering={actions.triggering}
        onTrigger={actions.triggerExport}
      />
      <ExportStatusLines waiting={waiting} error={error} notice={actions.notice} signed={actions.signed} />
      {manifest ? (
        <div className="mt-4 grid gap-3 sm:grid-cols-3">
          {manifest.artifacts.map((art) => (
            <ArtifactCard
              key={art.format}
              artifact={art}
              dpi={manifest.dpi}
              busy={actions.downloading.includes(art.format)}
              onDownload={() => actions.download(art)}
            />
          ))}
        </div>
      ) : (
        <p className="mt-3 text-xs text-[#4a4a4a]">{emptyManifestHint(exportReady, canExport)}</p>
      )}
    </ComicCard>
  );
}
