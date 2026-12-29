import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, defaultApiAdapter } from "@/adapters/http-api-adapter";
import { fetchWhenReady, MAX_TRANSIENT_ERRORS, useExportManifest } from "@/components/jobs/use-export-manifest";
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

  it("does not replace a queued re-export when Stage 10 finishes later", async () => {
    const mine = { export_id: "exp_mine", artifacts: [], dpi: 300 } as never;
    const byId = vi
      .spyOn(defaultApiAdapter, "getExportById")
      .mockRejectedValueOnce(new ApiError(409, "pending"))
      .mockResolvedValue(mine);
    const pipeline = vi.spyOn(defaultApiAdapter, "getExport").mockResolvedValue(manifest);
    const { result, rerender } = renderHook(({ ready }) => useExportManifest("job_1", ready), {
      wrapper,
      initialProps: { ready: false },
    });
    let tracking: Promise<void> = Promise.resolve();
    act(() => {
      tracking = result.current.trackExport("exp_mine");
    });
    rerender({ ready: true });
    await act(async () => {
      await tracking;
    });
    expect(result.current.manifest).toBe(mine);
    expect(byId).toHaveBeenCalledTimes(2);
    expect(pipeline).not.toHaveBeenCalled();
  });

  it("stops polling when the component unmounts", async () => {
    const byId = vi
      .spyOn(defaultApiAdapter, "getExportById")
      .mockRejectedValue(new ApiError(409, "pending"));
    const { result, unmount } = renderHook(() => useExportManifest("job_1", false), { wrapper });
    act(() => {
      void result.current.trackExport("exp_1");
    });
    await waitFor(() => expect(byId).toHaveBeenCalledTimes(1));
    unmount();
    await new Promise((resolve) => setTimeout(resolve, 2000));
    expect(byId).toHaveBeenCalledTimes(1);
  });
});

describe("fetchWhenReady transient errors", () => {
  const fast = { initialDelayMs: 1, maxDelayMs: 1, sleep: async () => undefined };

  it("retries up to the transient limit then succeeds", async () => {
    const fetcher = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("network"))
      .mockRejectedValueOnce(new ApiError(503, "unavailable"))
      .mockResolvedValue(manifest);
    const result = await fetchWhenReady(fetcher, new AbortController().signal, fast);
    expect(result).toBe(manifest);
    expect(fetcher).toHaveBeenCalledTimes(MAX_TRANSIENT_ERRORS + 1);
  });

  it("gives up after too many consecutive transient errors", async () => {
    const fetcher = vi.fn().mockRejectedValue(new ApiError(502, "bad gateway"));
    await expect(fetchWhenReady(fetcher, new AbortController().signal, fast)).rejects.toThrow(
      "bad gateway",
    );
    expect(fetcher).toHaveBeenCalledTimes(MAX_TRANSIENT_ERRORS + 1);
  });

  it("does not retry hard client errors", async () => {
    const fetcher = vi.fn().mockRejectedValue(new ApiError(404, "missing"));
    await expect(fetchWhenReady(fetcher, new AbortController().signal, fast)).rejects.toThrow(
      "missing",
    );
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
