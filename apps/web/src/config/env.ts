/**
 * Typed environment configuration for the ComixLab web client.
 * NEXT_PUBLIC_COMIXLAB_* variables are validated once; an invalid value fails loudly.
 */
import { z } from "zod";

const DEV_API_URL = "http://localhost:8000";
/** Production default: the same-origin proxy route (src/app/api), which holds the Access token. */
const PROXY_API_PATH = "/api";
const SAME_ORIGIN_PATH = /^\/[A-Za-z0-9._~/-]*$/;

const ApiBaseSchema = z.union([z.string().url(), z.string().regex(SAME_ORIGIN_PATH)]);

const WebEnvSchema = z.object({
  apiBaseUrl: ApiBaseSchema,
  /** Shows the paste-a-JWT box. Dev stopgap only; always off in production unless opted in. */
  devTokenEnabled: z.boolean(),
});

export type WebEnvConfig = z.infer<typeof WebEnvSchema>;

let cachedEnv: WebEnvConfig | null = null;

export function parseWebEnv(raw: {
  apiUrl?: string;
  devToken?: string;
  nodeEnv?: string;
}): WebEnvConfig {
  const parsed = WebEnvSchema.safeParse({
    apiBaseUrl: raw.apiUrl || (raw.nodeEnv === "production" ? PROXY_API_PATH : DEV_API_URL),
    devTokenEnabled: raw.nodeEnv !== "production" || raw.devToken === "true",
  });
  if (!parsed.success) {
    throw new Error(
      `Invalid NEXT_PUBLIC_COMIXLAB_API_URL (${raw.apiUrl ?? ""}): expected an absolute URL or a same-origin path such as /api`,
    );
  }
  return parsed.data;
}

export function getWebEnv(): WebEnvConfig {
  if (cachedEnv === null) {
    // Literal property access is required so Next.js can inline NEXT_PUBLIC_* values.
    cachedEnv = parseWebEnv({
      apiUrl: process.env.NEXT_PUBLIC_COMIXLAB_API_URL,
      devToken: process.env.NEXT_PUBLIC_COMIXLAB_DEV_TOKEN_UI,
      nodeEnv: process.env.NODE_ENV,
    });
  }
  return cachedEnv;
}
