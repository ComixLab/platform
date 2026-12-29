import { act, renderHook, waitFor } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, defaultApiAdapter } from "@/adapters/http-api-adapter";
import { MAX_TRANSIENT_ERRORS, pollExport, useExportManifest } from "@/components/jobs/use-export-manifest";
import { WorkspaceProvider } from "@/components/workspace-context";

const wrapper = ({ children }: { children: ReactNode }) => (
  <WorkspaceProvider>{children}</WorkspaceProvider>
);
const manifest = { export_id: "exp_1", artifacts: [], dpi: 150 } as never;
const done = { status: "succeeded", manifest } as never;
const pending = { status: "running", manifest: null } as never;
const failed = { status: "failed", error_code: "PermanentStageError", manifest: null } as never;
const list = (...items: Array<[string, string]>) =>
  ({ exports: items.map(([export_id, status]) => ({ export_id, status })) }) as never;

afterEach(() => vi.restoreAllMocks());

describe("useExportManifest", () => {
  it("does nothing until the job is loaded", () => {
    const spy = vi.spyOn(defaultApiAdapter, "listExports");
    renderHook(() => useExportManifest("job_1", false, false), { wrapper });
    expect(spy).not.toHaveBeenCalled();
  });

  it("restores a stored export after a reload", async () => {
    vi.spyOn(defaultApiAdapter, "listExports").mockResolvedValue(list(["exp_1", "succeeded"]));
    vi.spyOn(defaultApiAdapter, "getExportStatus").mockResolvedValue(done);
    const { result } = renderHook(() => useExportManifest("job_1", true, true), { wrapper });
    await waitFor(() => expect(result.current.manifest).toBe(manifest));
  });

  it("keeps the older files when the newest export failed", async () => {
    vi.spyOn(defaultApiAdapter, "listExports").mockResolvedValue(
      list(["exp_2", "failed"], ["exp_1", "succeeded"]),
    );
    vi.spyOn(defaultApiAdapter, "getExportStatus").mockImplementation(async (_job, id) =>
      id === "exp_1" ? done : failed,
    );
    const { result } = renderHook(() => useExportManifest("job_1", true, false), { wrapper });
    await waitFor(() => expect(result.current.error).toContain("PermanentStageError"));
    expect(result.current.manifest).toBe(manifest);
    expect(result.current.waiting).toBe(false);
  });

  it("tracks a re-export by status and reports when it is rendered", async () => {
    const status = vi
      .spyOn(defaultApiAdapter, "getExportStatus")
      .mockResolvedValueOnce(pending)
      .mockResolvedValue(done);
    const onRendered = vi.fn();
    const { result } = renderHook(() => useExportManifest("job_1", false, false, onRendered), {
      wrapper,
    });
    await act(async () => {
      await result.current.trackExport("exp_1");
    });
    expect(status).toHaveBeenCalledTimes(2);
    expect(onRendered).toHaveBeenCalledTimes(1);
    expect(result.current.manifest).toBe(manifest);
  });

  it("does not replace a queued re-export when Stage 10 finishes later", async () => {
    vi.spyOn(defaultApiAdapter, "getExportStatus")
      .mockResolvedValueOnce(pending)
      .mockResolvedValue(done);
    const stored = vi.spyOn(defaultApiAdapter, "listExports");
    const { result, rerender } = renderHook(
      ({ ready }) => useExportManifest("job_1", ready, ready),
      { wrapper, initialProps: { ready: false } },
    );
    let tracking: Promise<void> = Promise.resolve();
    act(() => {
      tracking = result.current.trackExport("exp_mine");
    });
    rerender({ ready: true });
    await act(async () => {
      await tracking;
    });
    expect(stored).not.toHaveBeenCalled();
  });

  it("stops polling when the component unmounts", async () => {
    const status = vi.spyOn(defaultApiAdapter, "getExportStatus").mockResolvedValue(pending);
    const { result, unmount } = renderHook(() => useExportManifest("job_1", false, false), {
      wrapper,
    });
    act(() => {
      void result.current.trackExport("exp_1");
    });
    await waitFor(() => expect(status).toHaveBeenCalledTimes(1));
    unmount();
    await new Promise((resolve) => setTimeout(resolve, 2000));
    expect(status).toHaveBeenCalledTimes(1);
  });
});

describe("pollExport", () => {
  const fast = { initialDelayMs: 1, maxDelayMs: 1, sleep: async () => undefined };
  const signal = () => new AbortController().signal;

  it("stops on a failed export without polling again", async () => {
    const fetcher = vi.fn().mockResolvedValue(failed);
    await expect(pollExport(fetcher, signal(), fast)).rejects.toThrow("Export failed");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it("retries up to the transient limit then succeeds", async () => {
    const fetcher = vi
      .fn()
      .mockRejectedValueOnce(new TypeError("network"))
      .mockRejectedValueOnce(new ApiError(503, "unavailable"))
      .mockResolvedValue(done);
    await expect(pollExport(fetcher, signal(), fast)).resolves.toBe(manifest);
    expect(fetcher).toHaveBeenCalledTimes(MAX_TRANSIENT_ERRORS + 1);
  });

  it("gives up after too many consecutive transient errors", async () => {
    const fetcher = vi.fn().mockRejectedValue(new ApiError(502, "bad gateway"));
    await expect(pollExport(fetcher, signal(), fast)).rejects.toThrow("bad gateway");
    expect(fetcher).toHaveBeenCalledTimes(MAX_TRANSIENT_ERRORS + 1);
  });

  it("does not retry hard client errors", async () => {
    const fetcher = vi.fn().mockRejectedValue(new ApiError(404, "missing"));
    await expect(pollExport(fetcher, signal(), fast)).rejects.toThrow("missing");
    expect(fetcher).toHaveBeenCalledTimes(1);
  });
});
