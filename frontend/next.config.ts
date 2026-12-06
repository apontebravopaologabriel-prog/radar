import { resolve } from "node:path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  reactStrictMode: true,
  // Use the compiler API available in the project's TypeScript 5 dependency.
  experimental: { useTypeScriptCli: false },
  turbopack: { root: resolve(process.cwd(), "..") },
  output: "export",
  distDir: process.env.NODE_ENV === "development" ? ".next-dev" : "out",
};

export default nextConfig;
