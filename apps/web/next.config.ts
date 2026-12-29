import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  poweredByHeader: false,
  transpilePackages: ["@comixlab/schemas"],
  images: {
    unoptimized: true,
  },
};

export default nextConfig;
