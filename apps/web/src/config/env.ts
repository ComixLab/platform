/**
 * Typed environment configuration for the ComixLab web client.
 * NEXT_PUBLIC_COMIXLAB_* variables are validated once; an invalid value fails loudly.
 */
import { z } from "zod";

const DEFAULT_API_URL = "http://localhost:8000";

const WebEnvSchema = z.object({
  apiBaseUrl: z.string().url(),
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
    apiBaseUrl: raw.apiUrl || DEFAULT_API_URL,
    devTokenEnabled: raw.nodeEnv !== "production" || raw.devToken === "true",
  });
  if (!parsed.success) {
    throw new Error(
      `Invalid NEXT_PUBLIC_COMIXLAB_API_URL (${raw.apiUrl ?? ""}): expected an absolute URL such as https://api-dev.comixlab.dpdns.org`,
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
