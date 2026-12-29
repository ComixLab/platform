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

export interface RequestContext {
  workspaceId: string;
  bearerToken?: string;
  signal?: AbortSignal;
}

export interface ComixLabApiPort {
  createProject(body: CreateProjectRequest, ctx: RequestContext): Promise&lt;ProjectResponse&gt;;
  initUpload(
    projectId: string,
    body: InitUploadRequest,
    ctx: RequestContext,
  ): Promise&lt;InitUploadResponse&gt;;
  completeUpload(
    projectId: string,
    uploadId: string,
    body: CompleteUploadRequest,
    ctx: RequestContext,
  ): Promise&lt;CompleteUploadResponse&gt;;
  abortUpload(
    projectId: string,
    uploadId: string,
    objectKey: string,
    ctx: RequestContext,
  ): Promise&lt;void&gt;;
  getJob(jobId: string, ctx: RequestContext): Promise&lt;JobResponse&gt;;
  getSpeakers(jobId: string, ctx: RequestContext): Promise&lt;SpeakersResponse&gt;;
  confirmSpeakers(
    jobId: string,
    body: ConfirmSpeakersRequest,
    ctx: RequestContext,
  ): Promise&lt;JobResponse&gt;;
  getPublication(jobId: string, ctx: RequestContext): Promise&lt;PublicationResponse&gt;;
  getExport(jobId: string, ctx: RequestContext): Promise&lt;ExportResponse&gt;;
  requestExport(
    jobId: string,
    body: ExportTriggerRequest,
    ctx: RequestContext,
  ): Promise&lt;ExportTriggerResponse&gt;;
  getExportDownload(
    jobId: string,
    exportId: string,
    fmt: "pdf" | "png" | "zip",
    ctx: RequestContext,
  ): Promise&lt;ExportDownloadResponse&gt;;
}

export interface UploadProgress {
  completedParts: number;
  totalParts: number;
  uploadedBytes: number;
  totalBytes: number;
}

export interface UploadTransportPort {
  computeSha256(file: File): Promise&lt;string&gt;;
  uploadMultipart(params: {
    file: File;
    partSizeBytes: number;
    parts: ReadonlyArray<{ part_number: number; upload_url: string }>;
    onProgress?: (progress: UploadProgress) => void;
    signal?: AbortSignal;
  }): Promise<CompletedPartDTO[]>;
}
