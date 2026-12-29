/**
 * Vendor-neutral hexagonal Port interfaces for API and direct object-storage uploads.
 */
import type {
  CompleteUploadRequest,
  CompleteUploadResponse,
  CompletedPartDTO,
  ConfirmSpeakersRequest,
  CreateProjectRequest,
  ExportDownloadResponse,
  ExportResponse,
  ExportTriggerRequest,
  ExportTriggerResponse,
  InitUploadRequest,
  InitUploadResponse,
  JobResponse,
  ProjectResponse,
  PublicationResponse,
  SpeakersResponse,
} from "@comixlab/schemas";

/** Resolves a fresh bearer token for one request; never cached by adapters. */
export type TokenGetter = () => Promise<string | undefined>;

export interface RequestContext {
  /** Called once per HTTP request (and once more after a 401) so short-lived JWTs stay fresh. */
  getToken?: TokenGetter;
  signal?: AbortSignal;
}

export interface ComixLabApiPort {
  createProject(body: CreateProjectRequest, ctx: RequestContext): Promise<ProjectResponse>;
  initUpload(
    projectId: string,
    body: InitUploadRequest,
    ctx: RequestContext,
  ): Promise<InitUploadResponse>;
  completeUpload(
    projectId: string,
    uploadId: string,
    body: CompleteUploadRequest,
    ctx: RequestContext,
  ): Promise<CompleteUploadResponse>;
  abortUpload(
    projectId: string,
    uploadId: string,
    objectKey: string,
    ctx: RequestContext,
  ): Promise<void>;
  getJob(jobId: string, ctx: RequestContext): Promise<JobResponse>;
  getSpeakers(jobId: string, ctx: RequestContext): Promise<SpeakersResponse>;
  confirmSpeakers(
    jobId: string,
    body: ConfirmSpeakersRequest,
    ctx: RequestContext,
  ): Promise<JobResponse>;
  getPublication(jobId: string, ctx: RequestContext): Promise<PublicationResponse>;
  getExport(jobId: string, ctx: RequestContext): Promise<ExportResponse>;
  /** On-demand export manifest by id; the API answers 409 until the render finishes. */
  getExportById(jobId: string, exportId: string, ctx: RequestContext): Promise<ExportResponse>;
  requestExport(
    jobId: string,
    body: ExportTriggerRequest,
    ctx: RequestContext,
  ): Promise<ExportTriggerResponse>;
  getExportDownload(
    jobId: string,
    exportId: string,
    fmt: "pdf" | "png" | "zip",
    ctx: RequestContext,
  ): Promise<ExportDownloadResponse>;
}

export interface UploadProgress {
  completedParts: number;
  totalParts: number;
  uploadedBytes: number;
  totalBytes: number;
}

export interface UploadTransportPort {
  uploadMultipart(params: {
    file: File;
    partSizeBytes: number;
    parts: ReadonlyArray<{ part_number: number; upload_url: string }>;
    onProgress?: (progress: UploadProgress) => void;
    signal?: AbortSignal;
  }): Promise<CompletedPartDTO[]>;
}
