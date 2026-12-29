import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useExportActions } from "@/components/jobs/use-export-actions";
import { WorkspaceProvider } from "@/components/workspace-context";

const wrapper = ({ children }: { children: ReactNode }) => (
  <WorkspaceProvider>{children}</WorkspaceProvider>
);
const manifest = { export_id: "exp_1", artifacts: [], dpi: 150 } as never;
const artifact = (format: string) => ({ format, page_count: 1, size_bytes: 1 }) as never;

afterEach(() => vi.restoreAllMocks());

describe("useExportActions", () => {
  it("tracks pending downloads per format", async () => {
    const resolvers: Array<() => void> = [];
    vi.spyOn(defaultApiAdapter, "getExportDownload").mockImplementation(
      () => new Promise((resolve) => resolvers.push(() => resolve({ url: "https://r2.test/f" } as never))),
    );
    vi.spyOn(window, "open").mockReturnValue(null);
    const { result } = renderHook(() => useExportActions("job_1", manifest, async () => undefined), {
      wrapper,
    });
    let pdf: Promise<void>;
    let png: Promise<void>;
    act(() => {
      pdf = result.current.download(artifact("pdf"));
      png = result.current.download(artifact("png"));
    });
    expect(result.current.downloading).toEqual(["pdf", "png"]);
    await act(async () => {
      resolvers[0]!();
      await pdf;
    });
    expect(result.current.downloading).toEqual(["png"]);
    await act(async () => {
      resolvers[1]!();
      await png;
    });
    expect(result.current.downloading).toEqual([]);
  });

  it("keeps the signed link when the automatic open is blocked", async () => {
    vi.spyOn(defaultApiAdapter, "getExportDownload").mockResolvedValue({ url: "https://r2.test/f" } as never);
    vi.spyOn(window, "open").mockReturnValue(null);
    const { result } = renderHook(() => useExportActions("job_1", manifest, async () => undefined), {
      wrapper,
    });
    await act(async () => result.current.download(artifact("pdf")));
    expect(result.current.signed).toEqual({ format: "pdf", url: "https://r2.test/f" });
    expect(result.current.notice).toBeNull();
  });

  it("surfaces a signing failure and clears the pending state", async () => {
    vi.spyOn(defaultApiAdapter, "getExportDownload").mockRejectedValue(new Error("boom"));
    const { result } = renderHook(() => useExportActions("job_1", manifest, async () => undefined), {
      wrapper,
    });
    await act(async () => result.current.download(artifact("zip")));
    expect(result.current.notice).toBe("boom");
    expect(result.current.downloading).toEqual([]);
  });
});
