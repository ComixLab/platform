import type { InitUploadRequest } from "@comixlab/schemas";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { defaultUploadAdapter } from "@/adapters/r2-upload-adapter";
import type { RequestContext, UploadProgress } from "@/ports/api-port";

export const PART_SIZE_BYTES = 10 * 1024 * 1024;
type ContentType = InitUploadRequest["content_type"];
const ALLOWED_MIME: ReadonlySet<ContentType> = new Set([
  "video/mp4",
  "video/quicktime",
  "video/webm",
  "video/x-matroska",
]);
const EXTENSION_MIME: ReadonlyArray<readonly [string, ContentType]> = [
  [".mp4", "video/mp4"],
  [".mov", "video/quicktime"],
  [".webm", "video/webm"],
  [".mkv", "video/x-matroska"],
];

export function resolveVideoMime(file: File): ContentType | null {
  const mime = file.type as ContentType;
  if (ALLOWED_MIME.has(mime)) {
    return mime;
  }
  const lower = file.name.toLowerCase();
  return EXTENSION_MIME.find(([ext]) => lower.endsWith(ext))?.[1] ?? null;
}

export interface ActiveUpload {
  projectId: string;
  uploadId: string;
  objectKey: string;
}

export interface UploadFlowInput {
  file: File;
  contentType: ContentType;
  title: string;
  styleNotes: string;
  ctx: RequestContext;
  signal: AbortSignal;
  onProgress: (progress: UploadProgress) => void;
  onActive: (active: ActiveUpload | null) => void;
  onCompleting: () => void;
}

/** Creates the project, uploads all parts to R2, then completes; resolves with the job id. */
export async function runUploadFlow(input: UploadFlowInput): Promise<string> {
  const { file, ctx } = input;
  const project = await defaultApiAdapter.createProject(
    {
      title: input.title.trim(),
      style_notes: input.styleNotes.trim() || null,
      rights_attested: true,
      rights_attestation_version: "v1",
    },
    ctx,
  );
  const init = await defaultApiAdapter.initUpload(
    project.id,
    {
      filename: file.name,
      content_type: input.contentType,
      size_bytes: file.size,
      part_size_bytes: PART_SIZE_BYTES,
    },
    ctx,
  );
  input.onActive({ projectId: project.id, uploadId: init.upload_id, objectKey: init.object_key });
  const parts = await defaultUploadAdapter.uploadMultipart({
    file,
    partSizeBytes: PART_SIZE_BYTES,
    parts: init.parts,
    onProgress: input.onProgress,
    signal: input.signal,
  });
  input.onCompleting();
  const done = await defaultApiAdapter.completeUpload(
    project.id,
    init.upload_id,
    { object_key: init.object_key, parts },
    ctx,
  );
  input.onActive(null);
  return done.job_id;
}
