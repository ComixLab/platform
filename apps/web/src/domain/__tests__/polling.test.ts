import { describe, expect, it, vi } from "vitest";
import { PollTimeoutError, abortableSleep, pollUntilReady } from "@/domain/polling";

describe("pollUntilReady", () => {
  it("retries with growing delays until a value arrives", async () => {
    const delays: number[] = [];
    let calls = 0;
    const result = await pollUntilReady(
      async () => (++calls < 4 ? undefined : "ready"),
      { initialDelayMs: 100, maxDelayMs: 1000, sleep: async (ms) => void delays.push(ms) },
    );
    expect(result).toBe("ready");
    expect(delays).toEqual([100, 160, 256]);
  });

  it("caps backoff at maxDelayMs", async () => {
    const delays: number[] = [];
    let calls = 0;
    await pollUntilReady(async () => (++calls < 6 ? undefined : 1), {
      initialDelayMs: 500,
      maxDelayMs: 600,
      sleep: async (ms) => void delays.push(ms),
    });
    expect(Math.max(...delays)).toBe(600);
  });

  it("times out when never ready", async () => {
    let clock = 0;
    await expect(
      pollUntilReady(async () => undefined, {
        initialDelayMs: 100,
        timeoutMs: 250,
        now: () => clock,
        sleep: async (ms) => void (clock += ms),
      }),
    ).rejects.toBeInstanceOf(PollTimeoutError);
  });

  it("propagates hard failures immediately", async () => {
    await expect(
      pollUntilReady(async () => {
        throw new Error("boom");
      }),
    ).rejects.toThrow("boom");
  });

  it("aborts while sleeping", async () => {
    vi.useFakeTimers();
    const controller = new AbortController();
    const pending = abortableSleep(10_000, controller.signal);
    controller.abort();
    await expect(pending).rejects.toMatchObject({ name: "AbortError" });
    vi.useRealTimers();
  });

  it("enforces the deadline while an attempt is still pending", async () => {
    let seenSignal: AbortSignal | undefined;
    const run = pollUntilReady(
      (signal) => {
        seenSignal = signal;
        return new Promise<never>(() => undefined);
      },
      { timeoutMs: 20 },
    );
    await expect(run).rejects.toBeInstanceOf(PollTimeoutError);
    expect(seenSignal?.aborted).toBe(true);
  });
});
