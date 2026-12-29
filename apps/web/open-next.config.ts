import { defineCloudflareConfig } from "@opennextjs/cloudflare";

// Defaults: in-memory incremental cache. The app has no ISR/static revalidation, so no R2/KV cache is needed.
export default defineCloudflareConfig();
