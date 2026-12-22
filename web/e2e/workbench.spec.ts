import { expect, test } from "./helpers";
import type { GoldenDraft, TraceView } from "../lib/workbench-api";

const PAGES: [string, string, RegExp][] = [
  ["/workbench/runs", "Runs", /No runs yet|Created/],
  ["/workbench/compare", "Compare", /Choose run A and run B/],
  ["/workbench/configs", "Configs", /No configs yet|Hash/],
];

for (const [path, title, body] of PAGES) {
  test(`workbench ${path} renders without console errors`, async ({ page, consoleErrors }) => {
    await page.goto(path);
    await expect(page.getByRole("heading", { level: 1, name: title })).toBeVisible();
    await expect(page.getByRole("main")).toContainText(body);
    await expect(page.getByRole("status")).toHaveCount(0);
    expect(consoleErrors).toEqual([]);
  });
}

test("/workbench redirects to runs", async ({ page }) => {
  await page.goto("/workbench");
  await expect(page).toHaveURL(/\/workbench\/runs$/);
});

test("empty states render when the api has no runs", async ({ page, request }) => {
  const runs = await request.get("http://127.0.0.1:8000/api/v1/runs");
  test.skip((await runs.json()).items.length > 0, "stack already has runs");
  await page.goto("/workbench/runs");
  await expect(page.getByText("No runs yet.")).toBeVisible();
  await page.goto("/workbench/compare");
  await expect(page.getByText("Choose run A and run B to compare.")).toBeVisible();
});

test("unknown run and trace show an error notice, not a crash", async ({ page }) => {
  const id = "00000000-0000-0000-0000-000000000000";
  for (const path of [`/workbench/runs/${id}`, `/workbench/traces/${id}`]) {
    const errors: string[] = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(path);
    await expect(page.getByRole("alert").filter({ hasText: /\S/ })).toBeVisible();
    expect(errors).toEqual([]);
  }
});

test("promote button on a chat trace shows created (201) then already-promoted (200)", async ({ page }) => {
  const id = "00000000-0000-0000-0000-0000000000aa";
  const trace: TraceView = {
    id, origin: "chat", query: "q", rewritten_query: null, config_hash: "abcdef123456", schema_version: 1,
    draft_id: null, stages: {}, chunks: {}, llm_calls: [], links: { run: null, chat: null },
    created_at: "2026-12-19T00:00:00Z", build_id: "b1",
  };
  const draft: GoldenDraft = { id: "d1", source_trace_id: id, question: "q", original_query: "q", answer: null, status: "draft", created_at: "2026-12-19T00:00:00Z" };
  await page.route(`**/api/v1/traces/${id}`, (r) => r.fulfill({ json: trace }));
  let calls = 0;
  await page.route(`**/api/v1/traces/${id}/promote`, (r) => r.fulfill({ status: calls++ === 0 ? 201 : 200, json: draft }));
  await page.goto(`/workbench/traces/${id}`);
  const button = page.getByRole("button", { name: "Promote to golden draft" });
  await button.click();
  await expect(page.getByRole("status")).toHaveText("Golden draft created.");
  // Reload: the mocked trace still has no draft_id, so the button is live again and the second call returns 200.
  await page.reload();
  await page.getByRole("button", { name: "Promote to golden draft" }).click();
  await expect(page.getByRole("status")).toContainText("Already promoted");
});
