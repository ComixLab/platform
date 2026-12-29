/**
 * Same-origin proxy from the browser to the Access-protected ComixLab API.
 *
 * The browser calls `/api/v1/...`; this module forwards the request to the fixed API origin,
 * adding the Cloudflare Access service token (a Worker secret, never sent to the browser).
 * Only a small allowlist of methods, paths and headers crosses the boundary.
 */

export interface ProxyEnv {
  /** Fixed API origin, e.g. https://api-dev.comixlab.dpdns.org (server-side only). */
  apiOrigin: string | undefined;
  accessClientId: string | undefined;
  accessClientSecret: string | undefined;
}

const ALLOWED_METHODS = new Set(["GET", "POST", "DELETE"]);
const ALLOWED_ROOT = "v1";
const FORWARDED_REQUEST_HEADERS = [
  "authorization",
  "content-type",
  "accept",
  "idempotency-key",
  "x-request-id",
];
// Allowlist: only what the web app needs crosses back. Everything else (server, CORS, CSP,
// cookies, trailers, anything Access adds) is dropped, so a new upstream header cannot leak.
const RETURNED_RESPONSE_HEADERS = [
  "content-type",
  "content-disposition",
  "x-request-id",
  "www-authenticate",
  "retry-after",
];
/** API JSON bodies are small; uploads go straight to R2, never through this proxy. */
export const MAX_REQUEST_BODY_BYTES = 1024 * 1024;
const NO_STORE = "private, no-store";
const SEGMENT_PATTERN = /^[A-Za-z0-9._~-]+$/;

export function readProxyEnv(source: Record<string, string | undefined>): ProxyEnv {
  return {
    apiOrigin: source.COMIXLAB_API_ORIGIN,
    accessClientId: source.CF_ACCESS_CLIENT_ID,
    accessClientSecret: source.CF_ACCESS_CLIENT_SECRET,
  };
}

function jsonError(status: number, detail: string): Response {
  return Response.json({ detail }, { status, headers: { "Cache-Control": NO_STORE } });
}

/** Builds the upstream URL from fixed origin + validated segments; null when not allowed. */
export function buildUpstreamUrl(origin: string, segments: string[], search: string): URL | null {
  if (segments.length === 0 || segments[0] !== ALLOWED_ROOT) return null;
  if (!segments.every((s) => s !== "." && s !== ".." && SEGMENT_PATTERN.test(s))) return null;
  const url = new URL(`/${segments.join("/")}${search}`, origin);
  return url.origin === new URL(origin).origin ? url : null;
}

function buildUpstreamHeaders(request: Request, env: ProxyEnv): Headers {
  const headers = new Headers();
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  headers.set("CF-Access-Client-Id", env.accessClientId ?? "");
  headers.set("CF-Access-Client-Secret", env.accessClientSecret ?? "");
  return headers;
}

function buildResponseHeaders(upstream: Response): Headers {
  const headers = new Headers();
  for (const name of RETURNED_RESPONSE_HEADERS) {
    const value = upstream.headers.get(name);
    if (value) headers.set(name, value);
  }
  // Responses are per user (bearer token), so no shared cache may keep them.
  headers.set("Cache-Control", NO_STORE);
  return headers;
}

/** Access answers a bad service token with a redirect or an HTML 403 page, never API JSON. */
function isAccessRejection(upstream: Response): boolean {
  if (upstream.status >= 300 && upstream.status < 400) return true;
  const type = upstream.headers.get("content-type") ?? "";
  return upstream.status === 403 && type.includes("text/html");
}

/** Reads the request body up to the cap; null when it is larger. */
async function readCappedBody(request: Request): Promise<ArrayBuffer | null | undefined> {
  if (request.method === "GET" || request.body === null) return undefined;
  const declared = Number(request.headers.get("content-length") ?? 0);
  if (declared > MAX_REQUEST_BODY_BYTES) return null;
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > MAX_REQUEST_BODY_BYTES) {
      await reader.cancel();
      return null;
    }
    chunks.push(value);
  }
  const joined = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    joined.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return joined.buffer;
}

function isConfigured(env: ProxyEnv): env is Required<{ [K in keyof ProxyEnv]: string }> {
  const set = Boolean(env.apiOrigin && env.accessClientId && env.accessClientSecret);
  return set && URL.canParse(env.apiOrigin as string);
}

export async function proxyApiRequest(
  request: Request,
  segments: string[],
  env: ProxyEnv,
): Promise<Response> {
  if (!ALLOWED_METHODS.has(request.method)) return jsonError(405, "Method not allowed");
  if (!isConfigured(env)) return jsonError(500, "API proxy is not configured");
  try {
    const target = buildUpstreamUrl(env.apiOrigin, segments, new URL(request.url).search);
    if (target === null) return jsonError(404, "Not found");
    const body = await readCappedBody(request);
    if (body === null) return jsonError(413, "Request body too large");
    const upstream = await fetch(target, {
      method: request.method,
      headers: buildUpstreamHeaders(request, env),
      body,
      // An Access login redirect means the service token is wrong; never follow it.
      redirect: "manual",
    });
    if (isAccessRejection(upstream)) {
      return jsonError(502, "Upstream rejected the request; check the Access service token");
    }
    return new Response(upstream.body, {
      status: upstream.status,
      headers: buildResponseHeaders(upstream),
    });
  } catch {
    // Includes a malformed COMIXLAB_API_ORIGIN; never echo the cause (it may carry secrets).
    return jsonError(502, "Upstream request failed");
  }
}
