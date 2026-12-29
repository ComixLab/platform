/**
 * Typed environment configuration for the ComixLab web client.
 * All NEXT_PUBLIC_COMIXLAB_* variables are validated once at boundary load.
 */
import { z } from "zod";

const WebEnvSchema = z.object({
  apiBaseUrl: z.string().url().default("http://localhost:8000"),
  defaultWorkspaceId: z.string().min(1).default("ws_local"),
});

export type WebEnvConfig = z.infer&lt;typeof WebEnvSchema&gt;;

let cachedEnv: WebEnvConfig | null = null;

export function getWebEnv(): WebEnvConfig {
  if (cachedEnv !== null) {
    return cachedEnv;
  }
  const parsed = WebEnvSchema.safeParse({
    apiBaseUrl: process.env.NEXT_PUBLIC_COMIXLAB_API_URL || "http://localhost:8000",
    defaultWorkspaceId: process.env.NEXT_PUBLIC_COMIXLAB_WORKSPACE_ID || "ws_local",
  });
  cachedEnv = parsed.success
    ? parsed.data
    : { apiBaseUrl: "http://localhost:8000", defaultWorkspaceId: "ws_local" };
  return cachedEnv;
}
