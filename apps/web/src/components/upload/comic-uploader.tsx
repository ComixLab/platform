"use client";

import { useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Film, XCircle } from "lucide-react";
import type { InitUploadRequest } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { defaultUploadAdapter } from "@/adapters/r2-upload-adapter";
import { ComicButton, ComicCard } from "@/components/ui/comic-primitives";
import {
  UploadDropzone,
  UploadProgressBar,
  type UploadPhase,
} from "@/components/upload/upload-dropzone";
import { useWorkspace } from "@/components/workspace-context";
import type { UploadProgress } from "@/ports/api-port";

const PART_SIZE_BYTES = 10 * 1024 * 1024;
const ALLOWED_MIME: ReadonlySet<InitUploadRequest["content_type"]> = new Set([
  "video/mp4",
  "video/quicktime",
  "video/webm",
  "video/x-matroska",
]);

function resolveVideoMime(file: File): InitUploadRequest["content_type"] | null {
  const mime = file.type as InitUploadRequest["content_type"];
  if (ALLOWED_MIME.has(mime)) {
    return mime;
  }
  const lower = file.name.toLowerCase();
  if (lower.endsWith(".mp4")) return "video/mp4";
  if (lower.endsWith(".mov")) return "video/quicktime";
  if (lower.endsWith(".webm")) return "video/webm";
  if (lower.endsWith(".mkv")) return "video/x-matroska";
  return null;
}

export function ComicUploader() {
  const router = useRouter();
  const { toRequestContext } = useWorkspace();
  const abortRef = useRef<AbortController | null>(null);
  const activeUploadRef = useRef<{ projectId: string; uploadId: string; objectKey: string } | null>(
    null,
  );

  const [title, setTitle] = useState("");
  const [styleNotes, setStyleNotes] = useState("Clean ink linework, warm halftone shadows");
  const [rightsChecked, setRightsChecked] = useState(false);
  const [file, setFile] = useState<File | null>(null);
  const [phase, setPhase] = useState&lt;UploadPhase&gt;("idle");
  const [progress, setProgress] = useState<UploadProgress | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const isBusy = phase === "hashing" || phase === "uploading" || phase === "completing";

  function handleFileChange(selected: File | null) {
    setErrorMessage(null);
    if (!selected) {
      setFile(null);
      return;
    }
    if (!resolveVideoMime(selected)) {
      setErrorMessage("Choose an MP4, MOV, WebM, or MKV video file.");
      return;
    }
    setFile(selected);
    if (!title.trim()) {
      setTitle(selected.name.replace(/\.[^.]+$/, "").slice(0, 80));
    }
  }

  async function handleCancel() {
    abortRef.current?.abort();
    const active = activeUploadRef.current;
    if (active) {
      activeUploadRef.current = null;
      await defaultApiAdapter
        .abortUpload(active.projectId, active.uploadId, active.objectKey, toRequestContext())
        .catch(() => undefined);
    }
    setPhase("idle");
    setProgress(null);
  }

  async function runUpload(selectedFile: File, contentType: InitUploadRequest["content_type"]) {
    const controller = new AbortController();
    abortRef.current = controller;
    setErrorMessage(null);

    try {
      setPhase("hashing");
      const sha256 = await defaultUploadAdapter.computeSha256(selectedFile);
      const ctx = toRequestContext(controller.signal);

      const project = await defaultApiAdapter.createProject(
        {
          title: title.trim(),
          style_notes: styleNotes.trim() || null,
          rights_attested: true,
          rights_attestation_version: "v1",
        },
        ctx,
      );

      setPhase("uploading");
      const initRes = await defaultApiAdapter.initUpload(
        project.id,
        {
          filename: selectedFile.name,
          content_type: contentType,
          size_bytes: selectedFile.size,
          part_size_bytes: PART_SIZE_BYTES,
          sha256,
        },
        ctx,
      );
      activeUploadRef.current = {
        projectId: project.id,
        uploadId: initRes.upload_id,
        objectKey: initRes.object_key,
      };

      const parts = await defaultUploadAdapter.uploadMultipart({
        file: selectedFile,
        partSizeBytes: PART_SIZE_BYTES,
        parts: initRes.parts,
        onProgress: setProgress,
        signal: controller.signal,
      });

      setPhase("completing");
      const done = await defaultApiAdapter.completeUpload(
        project.id,
        initRes.upload_id,
        { object_key: initRes.object_key, parts },
        ctx,
      );
      activeUploadRef.current = null;
      router.push(`/jobs/${encodeURIComponent(done.job_id)}`);
    } catch (err) {
      if (!controller.signal.aborted) {
        setPhase("error");
        setErrorMessage(err instanceof Error ? err.message : "Upload failed. Try again.");
      }
    }
  }

  function handleSubmit(event: React.FormEvent&lt;HTMLFormElement&gt;) {
    event.preventDefault();
    const contentType = file ? resolveVideoMime(file) : null;
    if (!file || !contentType || !rightsChecked || !title.trim()) {
      setErrorMessage("Add an issue title, select a supported video, and confirm rights.");
      return;
    }
    void runUpload(file, contentType);
  }

  return (
    &lt;ComicCard className=&quot;p-6&quot;&gt;
      <div className="flex items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Film className="h-5 w-5 text-[#e63946]" aria-hidden="true" />
          <h2 className="font-comic text-2xl font-bold text-[#111111]">Create a new comic issue</h2>
        </div>
        <span className="text-xs font-medium text-[#4a4a4a]">Direct R2 multipart</span>
      </div>

      <form onSubmit={handleSubmit} className="mt-5 space-y-4">
        <div className="grid gap-4 sm:grid-cols-2">
          <label className="block text-xs font-semibold text-[#111111]">
            Issue title
            <input
              type="text"
              required
              disabled={isBusy}
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="Monsoon Chai Chronicles"
              className="mt-1.5 w-full rounded-lg border border-[#111111]/30 bg-white px-3 py-2.5 text-sm text-[#111111]"
            />
          </label>
          <label className="block text-xs font-semibold text-[#111111]">
            Art direction
            <input
              type="text"
              disabled={isBusy}
              value={styleNotes}
              onChange={(e) => setStyleNotes(e.target.value)}
              placeholder="Bold ink linework, halftone shadows"
              className="mt-1.5 w-full rounded-lg border border-[#111111]/30 bg-white px-3 py-2.5 text-sm text-[#111111]"
            />
          </label>
        </div>

        <UploadDropzone file={file} disabled={isBusy} onSelect={handleFileChange} />

        <label className="flex cursor-pointer items-start gap-3 rounded-lg border border-[#111111]/20 bg-[#f4efe4]/80 p-3.5 text-xs leading-relaxed text-[#111111]">
          <input
            type="checkbox"
            checked={rightsChecked}
            disabled={isBusy}
            onChange={(e) => setRightsChecked(e.target.checked)}
            className="mt-0.5 h-4 w-4 accent-[#e63946]"
          />
          <span>
            I confirm that I own or hold permission to upload and convert this video into a comic
            publication (Rights Attestation v1).
          </span>
        </label>

        {isBusy ? <UploadProgressBar phase={phase} progress={progress} /> : null}

        {errorMessage ? (
          <p
            role="alert"
            className="flex items-center gap-2 rounded-lg border border-[#e63946] bg-[#fee2e2] px-3.5 py-2.5 text-xs font-semibold text-[#991b1b]"
          >
            <XCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            <span>{errorMessage}</span>
          </p>
        ) : null}

        <div className="flex flex-wrap items-center gap-3 pt-1">
          <ComicButton
            type="submit"
            variant="primary"
            disabled={isBusy || !file || !rightsChecked || !title.trim()}
          >
            {isBusy ? "Uploading video..." : "Upload and start pipeline"}
          </ComicButton>
          {isBusy ? (
            <ComicButton variant="secondary" onClick={handleCancel}>
              Cancel upload
            </ComicButton>
          ) : null}
        </div>
      </form>
    &lt;/ComicCard&gt;
  );
}
