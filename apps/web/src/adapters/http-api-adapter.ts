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

function buildHeaders(ctx: RequestContext, hasBody: boolean): Record<string, string> {
  const headers: Record<string, string> = {};
  if (ctx.bearerToken) {
    headers.Authorization = `Bearer ${ctx.bearerToken}`;
  }
  if (hasBody) {
    headers["Content-Type"] = "application/json";
  }
  return headers;
}

async function parseErrorDetail(res: Response): Promise&lt;string&gt; {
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

  private async request&lt;T&gt;(
    path: string,
    ctx: RequestContext,
    init?: { method?: string; body?: unknown },
  ): Promise&lt;T&gt; {
    const hasBody = init?.body !== undefined;
    const res = await fetch(`${this.baseUrl}${path}`, {
      method: init?.method ?? "GET",
      headers: buildHeaders(ctx, hasBody),
      body: hasBody ? JSON.stringify(init.body) : undefined,
      signal: ctx.signal,
    });
    if (!res.ok) {
      throw new ApiError(res.status, await parseErrorDetail(res));
    }
    if (res.status === 204) {
      return undefined as T;
    }
    return (await res.json()) as T;
  }

  createProject(body: CreateProjectRequest, ctx: RequestContext): Promise&lt;ProjectResponse&gt; {
    return this.request("/v1/projects", ctx, { method: "POST", body });
  }

  initUpload(
    projectId: string,
    body: InitUploadRequest,
    ctx: RequestContext,
  ): Promise&lt;InitUploadResponse&gt; {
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
  ): Promise&lt;CompleteUploadResponse&gt; {
    const p = encodeURIComponent(projectId);
    const u = encodeURIComponent(uploadId);
    return this.request(`/v1/projects/${p}/uploads/${u}/complete`, ctx, { method: "POST", body });
  }

  abortUpload(
    projectId: string,
    uploadId: string,
    objectKey: string,
    ctx: RequestContext,
  ): Promise&lt;void&gt; {
    const p = encodeURIComponent(projectId);
    const u = encodeURIComponent(uploadId);
    const q = new URLSearchParams({ object_key: objectKey }).toString();
    return this.request(`/v1/projects/${p}/uploads/${u}?${q}`, ctx, { method: "DELETE" });
  }

  getJob(jobId: string, ctx: RequestContext): Promise&lt;JobResponse&gt; {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}`, ctx);
  }

  getSpeakers(jobId: string, ctx: RequestContext): Promise&lt;SpeakersResponse&gt; {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/speakers`, ctx);
  }

  confirmSpeakers(
    jobId: string,
    body: ConfirmSpeakersRequest,
    ctx: RequestContext,
  ): Promise&lt;JobResponse&gt; {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/confirm-speakers`, ctx, {
      method: "POST",
      body,
    });
  }

  getPublication(jobId: string, ctx: RequestContext): Promise&lt;PublicationResponse&gt; {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/publication`, ctx);
  }

  getExport(jobId: string, ctx: RequestContext): Promise&lt;ExportResponse&gt; {
    return this.request(`/v1/jobs/${encodeURIComponent(jobId)}/export`, ctx);
  }

  requestExport(
    jobId: string,
    body: ExportTriggerRequest,
    ctx: RequestContext,
  ): Promise&lt;ExportTriggerResponse&gt; {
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
  ): Promise&lt;ExportDownloadResponse&gt; {
    const j = encodeURIComponent(jobId);
    const e = encodeURIComponent(exportId);
    return this.request(`/v1/jobs/${j}/exports/${e}/files/${fmt}`, ctx);
  }
}

export const defaultApiAdapter: ComixLabApiPort = new HttpComixLabApiAdapter();
