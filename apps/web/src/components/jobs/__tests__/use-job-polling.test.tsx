import { act, renderHook } from "@testing-library/react";
import type { ReactNode } from "react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { defaultApiAdapter } from "@/adapters/http-api-adapter";
import { useJobPolling } from "@/components/jobs/use-job-polling";
import { WorkspaceProvider } from "@/components/workspace-context";

const wrapper = ({ children }: { children: ReactNode }) => (
  <WorkspaceProvider>{children}</WorkspaceProvider>
);

afterEach(() => {
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("useJobPolling", () => {
  it("retries a failed first load until it succeeds", async () => {
    vi.useFakeTimers();
    const spy = vi
      .spyOn(defaultApiAdapter, "getJob")
      .mockRejectedValueOnce(new Error("offline"))
      .mockResolvedValue({ id: "job_1", state: "succeeded" } as never);
    const { result } = renderHook(() => useJobPolling("job_1"), { wrapper });
    await act(async () => void (await vi.advanceTimersByTimeAsync(0)));
    expect(result.current.error).toBe("offline");
    await act(async () => void (await vi.advanceTimersByTimeAsync(3100)));
    expect(result.current.job?.state).toBe("succeeded");
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it("does not start another request while one is pending", async () => {
    vi.useFakeTimers();
    const spy = vi.spyOn(defaultApiAdapter, "getJob").mockImplementation(() => new Promise(() => undefined));
    renderHook(() => useJobPolling("job_1"), { wrapper });
    await act(async () => void (await vi.advanceTimersByTimeAsync(10_000)));
    expect(spy).toHaveBeenCalledTimes(1);
  });
});
