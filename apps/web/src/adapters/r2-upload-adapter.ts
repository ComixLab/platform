/**
 * Direct browser-to-R2 presigned multipart upload adapter with Web Crypto SHA-256.
 */
import type { CompletedPartDTO } from "@comixlab/schemas";
import type { UploadProgress, UploadTransportPort } from "@/ports/api-port";

function bytesToHex(buffer: ArrayBuffer): string {
  const bytes = new Uint8Array(buffer);
  let hex = "";
  for (const b of bytes) {
    hex += b.toString(16).padStart(2, "0");
  }
  return hex;
}

export class BrowserR2UploadAdapter implements UploadTransportPort {
  async computeSha256(file: File): Promise&lt;string&gt; {
    const buf = await file.arrayBuffer();
    const digest = await crypto.subtle.digest("SHA-256", buf);
    return bytesToHex(digest);
  }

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
      const end = Math.min(start + partSizeBytes, file.size);
      const chunk = file.slice(start, end);
      const res = await fetch(part.upload_url, {
        method: "PUT",
        body: chunk,
        signal,
      });
      if (!res.ok) {
        throw new Error(`Part ${part.part_number} upload failed (${res.status})`);
      }
      const etag = (res.headers.get("ETag") ?? res.headers.get("etag") ?? "").replaceAll('"', "");
      completed.push({ part_number: part.part_number, etag: etag || `part-${part.part_number}` });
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
