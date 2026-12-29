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
// Hop-by-hop headers plus cookies; fetch also re-encodes the body, so length/encoding go too.
const DROPPED_RESPONSE_HEADERS = new Set([
  "set-cookie",
  "connection",
  "keep-alive",
  "transfer-encoding",
  "upgrade",
  "content-encoding",
  "content-length",
]);
const SEGMENT_PATTERN = /^[A-Za-z0-9._~-]+$/;

export function readProxyEnv(source: Record<string, string | undefined>): ProxyEnv {
  return {
    apiOrigin: source.COMIXLAB_API_ORIGIN,
    accessClientId: source.CF_ACCESS_CLIENT_ID,
    accessClientSecret: source.CF_ACCESS_CLIENT_SECRET,
  };
}

function jsonError(status: number, detail: string): Response {
  return Response.json({ detail }, { status });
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
  upstream.headers.forEach((value, name) => {
    if (!DROPPED_RESPONSE_HEADERS.has(name.toLowerCase())) headers.set(name, value);
  });
  return headers;
}

function isConfigured(env: ProxyEnv): env is Required<{ [K in keyof ProxyEnv]: string }> {
  return Boolean(env.apiOrigin && env.accessClientId && env.accessClientSecret);
}

export async function proxyApiRequest(
  request: Request,
  segments: string[],
  env: ProxyEnv,
): Promise<Response> {
  if (!ALLOWED_METHODS.has(request.method)) return jsonError(405, "Method not allowed");
  if (!isConfigured(env)) return jsonError(500, "API proxy is not configured");
  const target = buildUpstreamUrl(env.apiOrigin, segments, new URL(request.url).search);
  if (target === null) return jsonError(404, "Not found");
  const hasBody = request.method !== "GET" && request.body !== null;
  try {
    const upstream = await fetch(target, {
      method: request.method,
      headers: buildUpstreamHeaders(request, env),
      body: hasBody ? request.body : undefined,
      // @ts-expect-error duplex is required by the Fetch spec for streamed bodies.
      duplex: hasBody ? "half" : undefined,
      // An Access login redirect means the service token is wrong; never follow it.
      redirect: "manual",
    });
    if (upstream.status >= 300 && upstream.status < 400) {
      return jsonError(502, "Upstream redirected; check the Access service token");
    }
    return new Response(upstream.body, {
      status: upstream.status,
      headers: buildResponseHeaders(upstream),
    });
  } catch {
    return jsonError(502, "Upstream request failed");
  }
}
