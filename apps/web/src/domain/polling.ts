/**
 * Pure polling helper: retries while the caller reports "still pending",
 * with exponential backoff, a hard timeout and AbortSignal support.
 */
export interface PollOptions {
  signal?: AbortSignal;
  initialDelayMs?: number;
  maxDelayMs?: number;
  timeoutMs?: number;
  /** Injectable for tests. */
  sleep?: (ms: number, signal?: AbortSignal) => Promise<void>;
  now?: () => number;
}

export const POLL_DEFAULTS = {
  initialDelayMs: 1_500,
  maxDelayMs: 10_000,
  // Queue wait plus a few render attempts can take several minutes.
  timeoutMs: 20 * 60_000,
} as const;

const BACKOFF_FACTOR = 1.6;

export class PollTimeoutError extends Error {
  constructor() {
    super("Still waiting for the export. Reload the page to check again.");
    this.name = "PollTimeoutError";
  }
}

export function abortableSleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) {
      reject(new DOMException("Aborted", "AbortError"));
      return;
    }
    const timer = setTimeout(() => {
      signal?.removeEventListener("abort", onAbort);
      resolve();
    }, ms);
    function onAbort() {
      clearTimeout(timer);
      reject(new DOMException("Aborted", "AbortError"));
    }
    signal?.addEventListener("abort", onAbort, { once: true });
  });
}

/** Races one attempt against the remaining deadline and propagates cancellation to it. */
async function runAttempt<T>(
  attempt: (signal: AbortSignal) => Promise<T | undefined>,
  remainingMs: number,
  parent?: AbortSignal,
): Promise<T | undefined> {
  const controller = new AbortController();
  const onParentAbort = () => controller.abort();
  parent?.addEventListener("abort", onParentAbort, { once: true });
  let timer: ReturnType<typeof setTimeout> | undefined;
  const deadline = new Promise<never>((_, reject) => {
    timer = setTimeout(
      () => {
        controller.abort();
        reject(new PollTimeoutError());
      },
      Math.max(0, remainingMs),
    );
  });
  try {
    return await Promise.race([attempt(controller.signal), deadline]);
  } finally {
    clearTimeout(timer);
    parent?.removeEventListener("abort", onParentAbort);
  }
}

/**
 * Calls `attempt` until it returns a value. `attempt` returns `undefined` for "not ready yet"
 * and throws for hard failures; the helper itself throws PollTimeoutError or AbortError.
 */
export async function pollUntilReady<T>(
  attempt: (signal: AbortSignal) => Promise<T | undefined>,
  options: PollOptions = {},
): Promise<T> {
  const sleep = options.sleep ?? abortableSleep;
  const now = options.now ?? Date.now;
  const timeoutMs = options.timeoutMs ?? POLL_DEFAULTS.timeoutMs;
  const maxDelayMs = options.maxDelayMs ?? POLL_DEFAULTS.maxDelayMs;
  const startedAt = now();
  let delay = options.initialDelayMs ?? POLL_DEFAULTS.initialDelayMs;

  for (;;) {
    const result = await runAttempt(attempt, timeoutMs - (now() - startedAt), options.signal);
    if (result !== undefined) {
      return result;
    }
    if (now() - startedAt + delay > timeoutMs) {
      throw new PollTimeoutError();
    }
    await sleep(delay, options.signal);
    delay = Math.min(Math.round(delay * BACKOFF_FACTOR), maxDelayMs);
  }
}
