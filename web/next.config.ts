import type { NextConfig } from "next";

/**
 * What Google's sign-in button needs, as documented at
 * https://developers.google.com/identity/gsi/web/guides/get-google-api-clientid
 */
const GSI = "https://accounts.google.com/gsi/";

/**
 * The headers deploy/Caddyfile sets, for hosts without Caddy (ADR-0069), plus those of Google's
 * button. Caddy replaces them with its own. The API may be on another origin, so it is allowed in
 * connect-src.
 */
export function securityHeaders(
  apiBase = process.env.NEXT_PUBLIC_API_BASE ?? "http://127.0.0.1:8000",
  dev = process.env.NODE_ENV === "development",
) {
  const api = /^https?:\/\//.test(apiBase) ? ` ${new URL(apiBase).origin}` : "";
  // Google's button needs the fuller referrer on http://localhost.
  const local = dev || /^http:\/\/(localhost|127\.0\.0\.1)([:/]|$)/.test(apiBase);
  const csp = [
    "default-src 'self'",
    // Next.js needs inline scripts and styles; its development server also needs eval.
    `script-src 'self' 'unsafe-inline'${dev ? " 'unsafe-eval'" : ""} ${GSI}client`,
    `style-src 'self' 'unsafe-inline' ${GSI}style`,
    `frame-src ${GSI}`,
    "img-src 'self' data: blob:",
    "font-src 'self' data:",
    `connect-src 'self'${api} ${GSI}`,
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
  ].join("; ");
  return [
    { key: "Strict-Transport-Security", value: "max-age=31536000; includeSubDomains" },
    { key: "X-Content-Type-Options", value: "nosniff" },
    {
      key: "Referrer-Policy",
      value: local ? "no-referrer-when-downgrade" : "strict-origin-when-cross-origin",
    },
    { key: "Cross-Origin-Opener-Policy", value: "same-origin-allow-popups" },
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
