import { afterEach, describe, expect, it, vi } from "vitest";
import { BrowserR2UploadAdapter } from "@/adapters/r2-upload-adapter";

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
});
