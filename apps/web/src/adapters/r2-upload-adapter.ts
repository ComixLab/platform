/**
 * Direct browser-to-R2 presigned multipart upload adapter.
 * Streams one part (Blob slice) at a time; the whole file is never read into memory.
 */
import type { CompletedPartDTO } from "@comixlab/schemas";
import type { UploadProgress, UploadTransportPort } from "@/ports/api-port";

/** Transient failures retried per part before the upload gives up. */
export const MAX_PART_ATTEMPTS = 3;
const RETRY_BASE_DELAY_MS = 500;

class RetryablePartError extends Error {}

function sleep(ms: number, signal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(new DOMException("Aborted", "AbortError"));
    const timer = setTimeout(resolve, ms);
    signal?.addEventListener(
      "abort",
      () => {
        clearTimeout(timer);
        reject(new DOMException("Aborted", "AbortError"));
      },
      { once: true },
    );
  });
}

/** One PUT of a part; network errors, 429 and 5xx are retryable, everything else is final. */
async function putPart(url: string, chunk: Blob, partNumber: number, signal?: AbortSignal) {
  let res: Response;
  try {
    res = await fetch(url, { method: "PUT", body: chunk, signal });
  } catch (err) {
    if (signal?.aborted) throw err;
    throw new RetryablePartError(`Part ${partNumber} upload failed (network error)`);
  }
  if (!res.ok) {
    const message = `Part ${partNumber} upload failed (${res.status})`;
    if (res.status === 429 || res.status >= 500) throw new RetryablePartError(message);
    throw new Error(message);
  }
  const etag = (res.headers.get("ETag") ?? "").replaceAll('"', "");
  if (!etag) {
    throw new Error(
      `Part ${partNumber} uploaded but R2 did not expose its ETag header. ` +
        'Add "ETag" to ExposeHeaders in the uploads bucket CORS policy.',
    );
  }
  return etag;
}

async function putPartWithRetry(
  url: string,
  chunk: Blob,
  partNumber: number,
  signal?: AbortSignal,
): Promise<string> {
  for (let attempt = 1; ; attempt++) {
    try {
      return await putPart(url, chunk, partNumber, signal);
    } catch (err) {
      if (!(err instanceof RetryablePartError) || attempt >= MAX_PART_ATTEMPTS) throw err;
      await sleep(RETRY_BASE_DELAY_MS * 2 ** (attempt - 1), signal);
    }
  }
}

export class BrowserR2UploadAdapter implements UploadTransportPort {
  async uploadMultipart(params: {
    file: File;
    partSizeBytes: number;
    parts: ReadonlyArray<{ part_number: number; upload_url: string }>;
    onProgress?: (progress: UploadProgress) => void;
    signal?: AbortSignal;
  }): Promise<CompletedPartDTO[]> {
    const { file, partSizeBytes, parts, onProgress, signal } = params;
    const completed: CompletedPartDTO[] = [];
    let uploadedBytes = 0;

    for (const part of parts) {
      const start = (part.part_number - 1) * partSizeBytes;
      const chunk = file.slice(start, Math.min(start + partSizeBytes, file.size));
      const etag = await putPartWithRetry(part.upload_url, chunk, part.part_number, signal);
      completed.push({ part_number: part.part_number, etag });
      uploadedBytes += chunk.size;
      onProgress?.({
        completedParts: completed.length,
        totalParts: parts.length,
        uploadedBytes,
        totalBytes: file.size,
      });
    }
    return completed;
  }
}

export const defaultUploadAdapter: UploadTransportPort = new BrowserR2UploadAdapter();
