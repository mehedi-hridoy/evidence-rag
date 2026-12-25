import { readFileSync } from "node:fs";
import { describe, expect, it } from "vitest";
import config, { securityHeaders } from "../next.config";

const csp = (base: string, dev = false) =>
  securityHeaders(base, dev).find((h) => h.key === "Content-Security-Policy")!.value;

describe("security headers", () => {
  it("are set on every path", async () => {
    const rules = await config.headers!();
    expect(rules[0].source).toBe("/:path*");
  });

  it("match the Caddyfile when the API is on the same origin", () => {
    const caddy = readFileSync(new URL("../../deploy/Caddyfile", import.meta.url), "utf8");
    for (const { key, value } of securityHeaders("", false)) {
      expect(caddy).toContain(`${key} "${value}"`);
    }
  });

  it("allow the configured API origin, and eval only in development", () => {
    expect(csp("https://api.example.com/base")).toContain("connect-src 'self' https://api.example.com;");
    expect(csp("")).not.toContain("unsafe-eval");
    expect(csp("", true)).toContain("'unsafe-eval'");
  });
});
