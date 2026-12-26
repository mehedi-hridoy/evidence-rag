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

  it("are the Caddyfile's, plus what Google's button needs", () => {
    const caddy = readFileSync(new URL("../../deploy/Caddyfile", import.meta.url), "utf8");
    for (const { key, value } of securityHeaders("", false)) {
      if (key === "Cross-Origin-Opener-Policy") continue;
      const plain = value
        .replace("frame-src https://accounts.google.com/gsi/; ", "")
        .replace(/ https:\/\/accounts\.google\.com\/gsi\/(client|style)?/g, "");
      expect(caddy).toContain(`${key} "${plain}"`);
    }
  });

  it("allow exactly what Google documents for its button", () => {
    const gsi = "https://accounts.google.com/gsi/";
    const policy = csp("");
    expect(policy).toContain(`script-src 'self' 'unsafe-inline' ${gsi}client;`);
    expect(policy).toContain(`style-src 'self' 'unsafe-inline' ${gsi}style;`);
    expect(policy).toContain(`frame-src ${gsi};`);
    expect(policy).toContain(`connect-src 'self' ${gsi};`);
    const header = (base: string, key: string) =>
      securityHeaders(base, false).find((h) => h.key === key)!.value;
    expect(header("", "Cross-Origin-Opener-Policy")).toBe("same-origin-allow-popups");
    expect(header("http://localhost:8000", "Referrer-Policy")).toBe("no-referrer-when-downgrade");
    expect(header("https://api.example.com", "Referrer-Policy")).toBe("strict-origin-when-cross-origin");
  });

  it("allow the configured API origin, and eval only in development", () => {
    expect(csp("https://api.example.com/base")).toContain("connect-src 'self' https://api.example.com https://accounts");
    expect(csp("")).not.toContain("unsafe-eval");
    expect(csp("", true)).toContain("'unsafe-eval'");
  });
});
