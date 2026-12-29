import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, HttpComixLabApiAdapter } from "@/adapters/http-api-adapter";

function json(status: number, body: unknown = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("HttpComixLabApiAdapter", () => {
  it("asks for a fresh token on every request and sends only Authorization", async () => {
    const fetchMock = vi.fn(async () => json(200, { id: "job_1" }));
    vi.stubGlobal("fetch", fetchMock);
    let n = 0;
    const getToken = async () => `tok-${++n}`;
    const api = new HttpComixLabApiAdapter("https://api.test/");

    await api.getJob("job_1", { getToken });
    await api.getJob("job_1", { getToken });

    const calls = fetchMock.mock.calls as unknown as Array<[string, RequestInit]>;
    const headers = calls.map(([, init]) => init.headers as Record<string, string>);
    expect(calls.map(([url]) => url)).toEqual([
      "https://api.test/v1/jobs/job_1",
      "https://api.test/v1/jobs/job_1",
    ]);
    expect(headers.map((h) => h.Authorization)).toEqual(["Bearer tok-1", "Bearer tok-2"]);
    expect(headers.map((h) => Object.keys(h))).toEqual([["Authorization"], ["Authorization"]]);
  });

  it("retries once with a fresh token after a 401", async () => {
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(json(401, { detail: "expired" }))
      .mockResolvedValueOnce(json(200, { id: "job_1" }));
    vi.stubGlobal("fetch", fetchMock);
    let n = 0;
    const api = new HttpComixLabApiAdapter("https://api.test");

    await expect(api.getJob("job_1", { getToken: async () => `tok-${++n}` })).resolves.toEqual({
      id: "job_1",
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
    expect(n).toBe(2);
  });

  it("surfaces a second 401 without looping", async () => {
    const fetchMock = vi.fn(async () => json(401, { detail: "nope" }));
    vi.stubGlobal("fetch", fetchMock);
    const api = new HttpComixLabApiAdapter("https://api.test");

    await expect(api.getJob("j", { getToken: async () => "t" })).rejects.toMatchObject({
      status: 401,
    });
    expect(fetchMock).toHaveBeenCalledTimes(2);
  });

  it("signs a download by export id and reports 409 as a conflict", async () => {
    const fetchMock = vi.fn(async () => json(409, { detail: "not ready" }));
    vi.stubGlobal("fetch", fetchMock);
    const api = new HttpComixLabApiAdapter("https://api.test");

    const err = await api.getExportDownload("job_1", "exp_abc", "pdf", {}).catch((e: unknown) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect((err as ApiError).isConflict).toBe(true);
    expect((fetchMock.mock.calls[0] as unknown as [string])[0]).toBe(
      "https://api.test/v1/jobs/job_1/exports/exp_abc/files/pdf",
    );
  });
});
