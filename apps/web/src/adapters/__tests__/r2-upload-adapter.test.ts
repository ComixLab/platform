import { afterEach, describe, expect, it, vi } from "vitest";
import { BrowserR2UploadAdapter, MAX_PART_ATTEMPTS } from "@/adapters/r2-upload-adapter";

afterEach(() => vi.unstubAllGlobals());

const file = new File([new Uint8Array(10)], "clip.mp4", { type: "video/mp4" });
const parts = [{ part_number: 1, upload_url: "https://r2.test/part1" }];

describe("BrowserR2UploadAdapter", () => {
  it("returns the exposed ETag without quotes", async () => {
    vi.stubGlobal(
      "fetch",
      async () => new Response(null, { status: 200, headers: { ETag: '"abc"' } }),
    );
    const out = await new BrowserR2UploadAdapter().uploadMultipart({
      file,
      partSizeBytes: 10,
      parts,
    });
    expect(out).toEqual([{ part_number: 1, etag: "abc" }]);
  });

  it("fails clearly when R2 does not expose the ETag header", async () => {
    vi.stubGlobal("fetch", async () => new Response(null, { status: 200 }));
    await expect(
      new BrowserR2UploadAdapter().uploadMultipart({ file, partSizeBytes: 10, parts }),
    ).rejects.toThrow(/ExposeHeaders/);
  });

  it("retries a transient 503 on the same part, then succeeds", async () => {
    vi.useFakeTimers();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(new Response(null, { status: 503 }))
      .mockResolvedValue(new Response(null, { status: 200, headers: { ETag: '"ok"' } }));
    vi.stubGlobal("fetch", fetchMock);
    const run = new BrowserR2UploadAdapter().uploadMultipart({ file, partSizeBytes: 10, parts });
    await vi.runAllTimersAsync();
    await expect(run).resolves.toEqual([{ part_number: 1, etag: "ok" }]);
    expect(fetchMock).toHaveBeenCalledTimes(2);
    vi.useRealTimers();
  });

  it("gives up after the bounded number of attempts", async () => {
    vi.useFakeTimers();
    const fetchMock = vi.fn().mockImplementation(async () => new Response(null, { status: 503 }));
    vi.stubGlobal("fetch", fetchMock);
    const run = new BrowserR2UploadAdapter().uploadMultipart({ file, partSizeBytes: 10, parts });
    const assertion = expect(run).rejects.toThrow(/503/);
    await vi.runAllTimersAsync();
    await assertion;
    expect(fetchMock).toHaveBeenCalledTimes(MAX_PART_ATTEMPTS);
    vi.useRealTimers();
  });

  it("does not retry permanent 4xx failures", async () => {
    const fetchMock = vi.fn().mockImplementation(async () => new Response(null, { status: 403 }));
    vi.stubGlobal("fetch", fetchMock);
    await expect(
      new BrowserR2UploadAdapter().uploadMultipart({ file, partSizeBytes: 10, parts }),
    ).rejects.toThrow(/403/);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});
