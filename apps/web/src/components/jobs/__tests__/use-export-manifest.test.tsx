import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useExportManifest } from "@/components/jobs/use-export-manifest";
import { WorkspaceProvider } from "@/components/workspace-context";

const wrapper = ({ children }: { children: ReactNode }) => (
  <WorkspaceProvider>{children}</WorkspaceProvider>
);
const manifest = { export_id: "exp_1", artifacts: [], dpi: 150 } as never;

afterEach(() => vi.restoreAllMocks());

describe("useExportManifest", () => {
  it("does nothing until Stage 10 is done", () => {
    const spy = vi.spyOn(defaultApiAdapter, "getExport");
    renderHook(() => useExportManifest("job_1", false), { wrapper });
    expect(spy).not.toHaveBeenCalled();
  });

  it("loads the pipeline export when Stage 10 succeeds, retrying 409s", async () => {
    const spy = vi
      .spyOn(defaultApiAdapter, "getExport")
      .mockRejectedValueOnce(new ApiError(409, "not ready"))
      .mockResolvedValue(manifest);
    const { result, rerender } = renderHook(({ ready }) => useExportManifest("job_1", ready), {
      wrapper,
      initialProps: { ready: false },
    });
    rerender({ ready: true });
    await waitFor(() => expect(result.current.manifest).toBe(manifest), { timeout: 5000 });
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("polls the on-demand export by id, not the pipeline export", async () => {
    const byId = vi.spyOn(defaultApiAdapter, "getExportById").mockResolvedValue(manifest);
    const pipeline = vi.spyOn(defaultApiAdapter, "getExport");
    const { result } = renderHook(() => useExportManifest("job_1", false), { wrapper });
    await act(async () => {
      await result.current.trackExport("exp_1");
    });
    expect(byId).toHaveBeenCalledWith("job_1", "exp_1", expect.any(Object));
    expect(pipeline).not.toHaveBeenCalled();
    expect(result.current.manifest).toBe(manifest);
  });

  it("surfaces hard failures", async () => {
    vi.spyOn(defaultApiAdapter, "getExportById").mockRejectedValue(new ApiError(500, "boom"));
    const { result } = renderHook(() => useExportManifest("job_1", false), { wrapper });
    await act(async () => {
      await result.current.trackExport("exp_1");
    });
    expect(result.current.error).toBe("boom");
  });
});
