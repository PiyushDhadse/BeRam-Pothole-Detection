/** @type {import('next').NextConfig} */
const isStandaloneBuild = process.env.NEXT_STANDALONE === "1";

const nextConfig = {
  /* config options here */
  // Standalone output is only for Docker/self-hosted builds.
  // Vercel's native Next.js builder handles tracing itself and can fail
  // at "Deploying outputs..." if output: "standalone" is enabled.
  ...(isStandaloneBuild ? { output: "standalone" } : {}),
  experimental: {
    agentFeedback: true,
  },
  cacheComponents: true,
  partialPrefetching: true,
  reactCompiler: true,
  turbopack: {
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
