import type { NextConfig } from "next";

/**
 * The same headers deploy/Caddyfile sets, for hosts without Caddy (ADR-0069). Caddy replaces them
 * with its own. The API may be on another origin, so it is allowed in connect-src.
 */
export function securityHeaders(
  apiBase = process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000",
  dev = process.env.NODE_ENV === "development",
) {
  const api = /^https?:\/\//.test(apiBase) ? ` ${new URL(apiBase).origin}` : "";
  const csp = [
    "default-src 'self'",
    // Next.js needs inline scripts and styles; its development server also needs eval.
    `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""}`,
    "style-src 'self' 'unsafe-inline'",
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src 'self'${api}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
  return [
    { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
    { key: "Content-Security-Policy", value: csp },
  ];
}

const nextConfig: NextConfig = {
  output: "standalone",
  reactCompiler: true,
  headers: async () => [{ source: "/:path*", headers: securityHeaders() }],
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
