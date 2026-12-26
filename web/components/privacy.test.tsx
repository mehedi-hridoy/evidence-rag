// @vitest-environment jsdom
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { renderToString } from "react-dom/server";
import { expect, it, vi } from "vitest";

vi.mock("next/navigation", () => ({
  usePathname: () => "/privacy",
  useRouter: () => ({ replace: vi.fn(), push: vi.fn() }),
}));

import PrivacyPage from "@/app/privacy/page";
import { DemoGate } from "./demo-gate";

it("the privacy page is there without entering, while the server sleeps and without scripts", () => {
  vi.stubGlobal("fetch", () => new Promise(() => {}));
  const page = (
    <QueryClientProvider client={new QueryClient()}>
      <DemoGate>
        <PrivacyPage />
      </DemoGate>
    </QueryClientProvider>
  );
  expect(renderToString(page)).toContain("What is stored");
  render(page);
  expect(screen.getByRole("heading", { name: "Privacy" })).toBeTruthy();
  vi.unstubAllGlobals();
});
