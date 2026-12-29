/**
 * Direct browser-to-R2 presigned multipart upload adapter.
 * Streams one part (Blob slice) at a time; the whole file is never read into memory.
 */
import type { CompletedPartDTO } from "@comixlab/schemas";
import type { UploadProgress, UploadTransportPort } from "@/ports/api-port";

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
      const etag = (res.headers.get("ETag") ?? "").replaceAll('"', "");
      if (!etag) {
        throw new Error(
          `Part ${part.part_number} uploaded but R2 did not expose its ETag header. ` +
            'Add "ETag" to ExposeHeaders in the uploads bucket CORS policy.',
        );
      }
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
