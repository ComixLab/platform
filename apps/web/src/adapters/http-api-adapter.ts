/**
 * HTTP adapter implementing ComixLabApiPort over typed fetch with AbortSignal support.
 * Sends Authorization Bearer JWT only (never X-Workspace-Id, per CORS & multi-tenant law).
 */
import type {
  CompleteUploadRequest,
  CompleteUploadResponse,
  ConfirmSpeakersRequest,
  CreateProjectRequest,
  ExportDownloadResponse,
  ExportListResponse,
  ExportResponse,
  ExportStatusResponse,
  ExportTriggerRequest,
  ExportTriggerResponse,
  InitUploadRequest,
  InitUploadResponse,
  JobResponse,
  ProjectResponse,
  PublicationResponse,
  SpeakersResponse,
} from "@comixlab/schemas";
import { getWebEnv } from "@/config/env";
import type { ComixLabApiPort, RequestContext } from "@/ports/api-port";

export class ApiError extends Error {
  readonly status: number;
  readonly detail: string;

  constructor(status: number, detail: string) {
    super(detail);
    this.name = "ApiError";
    this.status = status;
    this.detail = detail;
  }

  get isConflict(): boolean {
    return this.status === 409;
  }
}

function buildHeaders(token: string | undefined, hasBody: boolean): Record<string, string> {
  const headers: Record<string, string> = {};
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }
  if (hasBody) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

async function parseErrorDetail(res: Response): Promise<string> {
  try {
    const data = (await res.json()) as { detail?: unknown };
    if (typeof data.detail === "string" && data.detail.length > 0) {
      return data.detail;
    }
  } catch {
    // Fall back to HTTP status text when response body is not JSON.
  }
  return res.statusText || `Request failed (${res.status})`;
}

export class HttpComixLabApiAdapter implements ComixLabApiPort {
  private readonly baseUrl: string;

  constructor(baseUrl?: string) {
    this.baseUrl = (baseUrl ?? getWebEnv().apiBaseUrl).replace(/\/+$/, "");
  }

  private async send(
    path: string,
    ctx: RequestContext,
    init?: { method?: string; body?: unknown },
  ): Promise<Response> {
    const hasBody = init?.body !== undefined;
    const token = await ctx.getToken?.();
    return fetch(`${this.baseUrl}${path}`, {
      method: init?.method ?? "GET",
      headers: buildHeaders(token, hasBody),
      body: hasBody ? JSON.stringify(init.body) : undefined,
      signal: ctx.signal,
    });
  }

  private async request<T>(
    path: string,
    ctx: RequestContext,
    init?: { method?: string; body?: unknown },
  ): Promise<T> {
    let res = await this.send(path, ctx, init);
    if (res.status === 401 && ctx.getToken) {
      // Short-lived JWTs can lapse mid-session; ask the provider for a fresh one exactly once.
      res = await this.send(path, ctx, init);
    }
    if (!res.ok) {
      throw new ApiError(res.status, await parseErrorDetail(res));
    }
    if (res.status === 204) {
      return undefined as T;
    }
    return (await res.json()) as T;
  }

  createProject(body: CreateProjectRequest, ctx: RequestContext): Promise<ProjectResponse> {
    return this.request("/v1/projects", ctx, { method: "POST", body });
  }

  initUpload(
    projectId: string,
    body: InitUploadRequest,
    ctx: RequestContext,
  ): Promise<InitUploadResponse> {
    return this.request(`/v1/projects/${encodeURIComponent(projectId)}/uploads/init`, ctx, {
      method: "POST",
      body,
    });
  }

  completeUpload(
    projectId: string,
    uploadId: string,
    body: CompleteUploadRequest,
    ctx: RequestContext,
  ): Promise<CompleteUploadResponse> {
    const p = encodeURIComponent(projectId);
    const u = encodeURIComponent(uploadId);
    return this.request(`/v1/projects/${p}/uploads/${u}/complete`, ctx, { method: "POST", body });
  }

  abortUpload(
    projectId: string,
    uploadId: string,
    objectKey: string,
    ctx: RequestContext,
  ): Promise<void> {
    const p = encodeURIComponent(projectId);
    const u = encodeURIComponent(uploadId);
    const q = new URLSearchParams({ object_key: objectKey }).toString();
    return this.request(`/v1/projects/${p}/uploads/${u}?${q}`, ctx, { method: "DELETE" });
  }

  getJob(jobId: string, ctx: RequestContext): Promise<JobResponse> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}`, ctx);
  }

  getSpeakers(jobId: string, ctx: RequestContext): Promise<SpeakersResponse> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/speakers`, ctx);
  }

  confirmSpeakers(
    jobId: string,
    body: ConfirmSpeakersRequest,
    ctx: RequestContext,
  ): Promise<JobResponse> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/confirm-speakers`, ctx, {
      method: "POST",
      body,
    });
  }

  getPublication(jobId: string, ctx: RequestContext): Promise<PublicationResponse> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/publication`, ctx);
  }

  getExport(jobId: string, ctx: RequestContext): Promise<ExportResponse> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/export`, ctx);
  }

  listExports(jobId: string, ctx: RequestContext): Promise<ExportListResponse> {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/exports`, ctx);
  }

  getExportStatus(
    jobId: string,
    exportId: string,
    ctx: RequestContext,
  ): Promise<ExportStatusResponse> {
    const j = encodeURIComponent(jobId);
    const e = encodeURIComponent(exportId);
    return this.request(`/v1/jobs/${j}/exports/${e}`, ctx);
  }

  requestExport(
    jobId: string,
    body: ExportTriggerRequest,
    ctx: RequestContext,
  ): Promise<ExportTriggerResponse> {
    return this.request(`/v1/publications/${encodeURIComponent(jobId)}/exports`, ctx, {
      method: "POST",
      body,
    });
  }

  getExportDownload(
    jobId: string,
    exportId: string,
    fmt: "pdf" | "png" | "zip",
    ctx: RequestContext,
  ): Promise<ExportDownloadResponse> {
    const j = encodeURIComponent(jobId);
    const e = encodeURIComponent(exportId);
    return this.request(`/v1/jobs/${j}/exports/${e}/files/${fmt}`, ctx);
  }
}

export const defaultApiAdapter: ComixLabApiPort = new HttpComixLabApiAdapter();
