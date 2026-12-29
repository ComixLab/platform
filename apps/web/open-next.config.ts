import { defineCloudflareConfig } from "@opennextjs/cloudflare";

// Defaults (OpenNext 1.21): the "dummy" incremental cache, i.e. no cache. The app has no ISR/static
// revalidation, so no R2/KV cache is needed.
export default defineCloudflareConfig();
