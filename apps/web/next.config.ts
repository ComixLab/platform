import type { NextConfig } from "next";

const isDev = process.env.NODE_ENV !== "production";

// Production defaults to the same-origin /api proxy, which 'self' already covers.
const configuredApi = process.env.NEXT_PUBLIC_COMIXLAB_API_URL || (isDev ? "http://localhost:8000" : "/api");
const apiOrigin = (() => {
  if (configuredApi.startsWith("/")) return "";
  try {
    return new URL(configuredApi).origin;
  } catch {
    throw new Error("Invalid NEXT_PUBLIC_COMIXLAB_API_URL: expected an absolute URL or a /path");
  }
})();

// R2 presigned PUTs go straight from the browser to the S3-compatible endpoint.
const R2_ORIGIN = "https://*.r2.cloudflarestorage.com";

const csp = [
  "default-src 'self'",
  // Next.js inlines hydration scripts; dev additionally needs eval for React refresh.
  `script-src 'self' 'unsafe-inline'${isDev ? " 'unsafe-eval'" : ""}`,
  "style-src 'self' 'unsafe-inline'",
  "img-src 'self' data: blob: https:",
  "font-src 'self' data:",
  `connect-src 'self' ${apiOrigin} ${R2_ORIGIN}${isDev ? " ws://localhost:*" : ""}`.replace("  ", " "),
  "frame-ancestors 'none'",
  "base-uri 'self'",
  "form-action 'self'",
  "object-src 'none'",
].join("; ");

const securityHeaders = [
  { key: "Content-Security-Policy", value: csp },
  { key: "X-Content-Type-Options", value: "nosniff" },
  { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
  { key: "X-Frame-Options", value: "DENY" },
  { key: "Permissions-Policy", value: "camera=(), microphone=(), geolocation=()" },
];

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  transpilePackages: ["@comixlab/schemas"],
  images: {
    unoptimized: true,
  },
  async headers() {
    return [{ source: "/:path*", headers: securityHeaders }];
  },
};

export default nextConfig;
