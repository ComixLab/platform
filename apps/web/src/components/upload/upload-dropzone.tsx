"use client";

import { CheckCircle2, UploadCloud } from "lucide-react";
import { formatBytes } from "@/domain/pipeline";
import type { UploadProgress } from "@/ports/api-port";

export type UploadPhase = "idle" | "uploading" | "completing" | "error";

function phaseLabel(phase: UploadPhase, progress: UploadProgress | null): string {
  if (phase === "completing") return "Finalizing upload and queuing validation";
  const done = progress?.completedParts ?? 0;
  const total = progress?.totalParts ?? 1;
  return `Uploading part ${done} of ${total} directly to R2`;
}

function SelectedFile({ file }: { file: File }) {
  return (
    <div className="flex flex-col items-center gap-1">
      <CheckCircle2 className="h-6 w-6 text-[#16a34a]" aria-hidden="true" />
      <p className="text-sm font-bold text-[#111111]">{file.name}</p>
      <p className="font-mono text-xs text-[#4a4a4a]">{formatBytes(file.size)}</p>
    </div>
  );
}

function EmptyPrompt() {
  return (
    <div className="flex flex-col items-center gap-1.5">
      <UploadCloud className="h-7 w-7 text-[#111111]" aria-hidden="true" />
      <span className="text-sm font-bold text-[#111111]">
        Drop a video file here or click to browse
      </span>
      <span className="text-xs text-[#4a4a4a]">
        MP4, MOV, WebM, or MKV with English, Hindi, or Hinglish audio
      </span>
    </div>
  );
}

export function UploadDropzone({
  file,
  disabled,
  onSelect,
}: {
  file: File | null;
  disabled: boolean;
  onSelect: (selected: File | null) => void;
}) {
  return (
    <label
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        if (!disabled) onSelect(e.dataTransfer.files[0] ?? null);
      }}
      className="comic-halftone-subtle focus-within:outline focus-within:outline-2 focus-within:outline-offset-2 focus-within:outline-[#0096c7] flex min-h-[132px] cursor-pointer flex-col items-center justify-center rounded-xl border-2 border-dashed border-[#111111]/45 bg-[#f4efe4]/60 p-5 text-center transition-colors hover:border-[#111111] hover:bg-[#f4efe4]"
    >
      <input
        type="file"
        accept="video/mp4,video/quicktime,video/webm,video/x-matroska,.mp4,.mov,.webm,.mkv"
        disabled={disabled}
        onChange={(e) => onSelect(e.target.files?.[0] ?? null)}
        className="sr-only"
      />
      {file ? <SelectedFile file={file} /> : <EmptyPrompt />}
    </label>
  );
}

export function UploadProgressBar({
  phase,
  progress,
}: {
  phase: UploadPhase;
  progress: UploadProgress | null;
}) {
  const pct =
    progress && progress.totalBytes > 0
      ? Math.round((progress.uploadedBytes / progress.totalBytes) * 100)
      : 0;
  return (
    <div className="space-y-2 rounded-lg border-2 border-[#111111] bg-[#f4efe4] p-3.5">
      <div className="flex items-center justify-between text-xs font-semibold text-[#111111]">
        <span>{phaseLabel(phase, progress)}</span>
        <span className="font-mono tabular-nums">{pct}%</span>
      </div>
      <div className="h-2.5 overflow-hidden rounded-full border border-[#111111] bg-[#fffdf7]">
        <div
          className="h-full bg-[#ffb703] transition-[width] duration-150"
          style={{ width: `${Math.max(pct, 6)}%` }}
        />
      </div>
    </div>
  );
}
