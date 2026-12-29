import { afterEach, describe, expect, it, vi } from "vitest";
import {
  MAX_REQUEST_BODY_BYTES,
  buildUpstreamUrl,
  proxyApiRequest,
  readProxyEnv,
} from "@/server/api-proxy";

const ORIGIN = "https://api.example.test";
const ENV = { apiOrigin: ORIGIN, accessClientId: "id-123", accessClientSecret: "secret-456" };

function stubFetch(response: Response = Response.json({ ok: true })) {
  const spy = vi.fn().mockResolvedValue(response);
  vi.stubGlobal("fetch", spy);
  return spy;
}

function lastCall(spy: ReturnType<typeof vi.fn>): { url: URL; init: RequestInit } {
  const [url, init] = spy.mock.calls[0] as [URL, RequestInit];
  return { url, init };
}

afterEach(() => vi.unstubAllGlobals());

describe("buildUpstreamUrl", () => {
  it("keeps the fixed origin and the query string", () => {
    expect(buildUpstreamUrl(ORIGIN, ["v1", "jobs", "job_1"], "?a=1")?.href).toBe(
      `${ORIGIN}/v1/jobs/job_1?a=1`,
    );
  });

  it.each([
    [[]],
    [["admin"]],
    [["v1", ".."]],
    [["v1", "."]],
    [["v1", "a/b"]],
    [["v1", "%2e%2e"]],
    [["v1", "evil.com:443"]],
    [["v1", "jobs\\x"]],
    [["v1", ""]],
  ])("rejects %j", (segments: string[]) => {
    expect(buildUpstreamUrl(ORIGIN, segments, "")).toBeNull();
  });
});

describe("proxyApiRequest", () => {
  it("injects the Access service token and drops cookies", async () => {
    const spy = stubFetch();
    const request = new Request("https://app.test/api/v1/jobs/j1", {
      headers: { authorization: "Bearer t", cookie: "CF_Authorization=abc", "x-evil": "1" },
    });
    const res = await proxyApiRequest(request, ["v1", "jobs", "j1"], ENV);
    const { url, init } = lastCall(spy);
    const headers = init.headers as Headers;
    expect(res.status).toBe(200);
    expect(url.href).toBe(`${ORIGIN}/v1/jobs/j1`);
    expect(headers.get("CF-Access-Client-Id")).toBe("id-123");
    expect(headers.get("CF-Access-Client-Secret")).toBe("secret-456");
    expect(headers.get("authorization")).toBe("Bearer t");
    expect(headers.get("cookie")).toBeNull();
    expect(headers.get("x-evil")).toBeNull();
    expect(init.redirect).toBe("manual");
  });

  it("does not let the client override the Access headers", async () => {
    const spy = stubFetch();
    const request = new Request("https://app.test/api/v1/x", {
      headers: { "cf-access-client-secret": "attacker" },
    });
    await proxyApiRequest(request, ["v1", "x"], ENV);
    expect((lastCall(spy).init.headers as Headers).get("CF-Access-Client-Secret")).toBe("secret-456");
  });

  it("streams POST bodies with the content type", async () => {
    const spy = stubFetch();
    const request = new Request("https://app.test/api/v1/projects", {
      method: "POST",
      headers: { "content-type": "application/json", "idempotency-key": "k1" },
      body: JSON.stringify({ name: "x" }),
    });
    await proxyApiRequest(request, ["v1", "projects"], ENV);
    const { init } = lastCall(spy);
    expect(init.method).toBe("POST");
    expect(init.body).not.toBeNull();
    expect((init.headers as Headers).get("idempotency-key")).toBe("k1");
  });

  it("rejects other methods and paths without calling upstream", async () => {
    const spy = stubFetch();
    const put = new Request("https://app.test/api/v1/x", { method: "PUT", body: "{}" });
    expect((await proxyApiRequest(put, ["v1", "x"], ENV)).status).toBe(405);
    const get = new Request("https://app.test/api/docs");
    expect((await proxyApiRequest(get, ["docs"], ENV)).status).toBe(404);
    expect(spy).not.toHaveBeenCalled();
  });

  it("strips set-cookie and hop-by-hop headers from the response", async () => {
    stubFetch(
      new Response("{}", {
        headers: { "set-cookie": "a=b", "content-type": "application/json", "content-encoding": "gzip" },
      }),
    );
    const res = await proxyApiRequest(new Request("https://app.test/api/v1/x"), ["v1", "x"], ENV);
    expect(res.headers.get("set-cookie")).toBeNull();
    expect(res.headers.get("content-encoding")).toBeNull();
    expect(res.headers.get("content-type")).toBe("application/json");
  });

  it("maps an Access login redirect to 502 without echoing secrets", async () => {
    stubFetch(new Response(null, { status: 302, headers: { location: "https://team.cloudflareaccess.com/login" } }));
    const res = await proxyApiRequest(new Request("https://app.test/api/v1/x"), ["v1", "x"], ENV);
    const text = await res.text();
    expect(res.status).toBe(502);
    expect(text).not.toContain("secret-456");
    expect(text).not.toContain("cloudflareaccess");
  });

  it("returns 502 on a network failure and 500 when unconfigured", async () => {
    vi.stubGlobal("fetch", vi.fn().mockRejectedValue(new Error("boom id-123 secret-456")));
    const failed = await proxyApiRequest(new Request("https://app.test/api/v1/x"), ["v1", "x"], ENV);
    expect(failed.status).toBe(502);
    expect(await failed.text()).not.toContain("secret-456");
    const unconfigured = await proxyApiRequest(
      new Request("https://app.test/api/v1/x"),
      ["v1", "x"],
      { ...ENV, accessClientSecret: undefined },
    );
    expect(unconfigured.status).toBe(500);
  });
});

describe("proxyApiRequest hardening", () => {
  const get = () => new Request("https://app.test/api/v1/x");

  it("returns only allowlisted response headers", async () => {
    stubFetch(
      new Response("{}", {
        headers: {
          "content-type": "application/json",
          "x-request-id": "req_1",
          server: "cloudflare",
          "access-control-allow-origin": "*",
          "content-security-policy": "default-src 'none'",
          trailer: "x",
          "cf-access-client-secret": "leak",
        },
      }),
    );
    const res = await proxyApiRequest(get(), ["v1", "x"], ENV);
    expect(res.headers.get("x-request-id")).toBe("req_1");
    for (const name of ["server", "access-control-allow-origin", "content-security-policy", "trailer"]) {
      expect(res.headers.get(name)).toBeNull();
    }
    expect(res.headers.get("cf-access-client-secret")).toBeNull();
  });

  it("marks success and error responses private, no-store", async () => {
    stubFetch();
    const ok = await proxyApiRequest(get(), ["v1", "x"], ENV);
    expect(ok.headers.get("cache-control")).toBe("private, no-store");
    const missing = await proxyApiRequest(get(), ["admin"], ENV);
    expect(missing.headers.get("cache-control")).toBe("private, no-store");
    const method = await proxyApiRequest(new Request("https://app.test/x", { method: "PUT" }), ["v1"], ENV);
    expect(method.headers.get("cache-control")).toBe("private, no-store");
  });

  it("returns a JSON 500 for a malformed API origin", async () => {
    const spy = stubFetch();
    const res = await proxyApiRequest(get(), ["v1", "x"], { ...ENV, apiOrigin: "not a url" });
    expect(res.status).toBe(500);
    expect(await res.json()).toEqual({ detail: "API proxy is not configured" });
    expect(spy).not.toHaveBeenCalled();
  });

  it("maps an Access HTML 403 page to the service-token 502", async () => {
    stubFetch(new Response("<html>Access denied</html>", { status: 403, headers: { "content-type": "text/html" } }));
    const res = await proxyApiRequest(get(), ["v1", "x"], ENV);
    expect(res.status).toBe(502);
    expect(await res.text()).not.toContain("<html>");
  });

  it("passes an API JSON 403 through", async () => {
    stubFetch(Response.json({ detail: "forbidden" }, { status: 403 }));
    const res = await proxyApiRequest(get(), ["v1", "x"], ENV);
    expect(res.status).toBe(403);
  });

  it("rejects oversized request bodies with 413 before calling upstream", async () => {
    const spy = stubFetch();
    const big = "x".repeat(MAX_REQUEST_BODY_BYTES + 1);
    const request = new Request("https://app.test/api/v1/projects", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: big,
    });
    const res = await proxyApiRequest(request, ["v1", "projects"], ENV);
    expect(res.status).toBe(413);
    expect(spy).not.toHaveBeenCalled();
  });

  it("forwards a body at the size cap", async () => {
    const spy = stubFetch();
    const request = new Request("https://app.test/api/v1/projects", {
      method: "POST",
      body: "y".repeat(MAX_REQUEST_BODY_BYTES),
    });
    const res = await proxyApiRequest(request, ["v1", "projects"], ENV);
    expect(res.status).toBe(200);
    expect((lastCall(spy).init.body as ArrayBuffer).byteLength).toBe(MAX_REQUEST_BODY_BYTES);
  });
});

describe("readProxyEnv", () => {
  it("maps the Worker variable names", () => {
    expect(
      readProxyEnv({ COMIXLAB_API_ORIGIN: ORIGIN, CF_ACCESS_CLIENT_ID: "a", CF_ACCESS_CLIENT_SECRET: "b" }),
    ).toEqual({ apiOrigin: ORIGIN, accessClientId: "a", accessClientSecret: "b" });
  });
});
