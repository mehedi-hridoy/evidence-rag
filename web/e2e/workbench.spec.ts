import { ask, expect, seedIndexedCollection, test } from "./helpers";
import type { GoldenDraft, TraceView } from "../lib/workbench-api";

test("old workbench addresses lead to the results dashboard", async ({ page }) => {
  await page.goto("/workbench/runs");
  await expect(page).toHaveURL(/\/workbench\/results$/);
});

test("results dashboard renders without console errors", async ({ page, consoleErrors }) => {
  await page.goto("/workbench/results");
  await expect(page.getByRole("heading", { level: 1, name: "Test results" })).toBeVisible();
  await expect(page.getByRole("main")).toContainText(/No tests have been run yet|Which search finds the right text/);
  await expect(page.getByRole("status")).toHaveCount(0);
  expect(consoleErrors).toEqual([]);
});

test("the system diagram explains both paths and can be paused", async ({ page, consoleErrors }) => {
  await page.goto("/workbench");
  await expect(page.getByRole("heading", { name: "When you ask a question" })).toBeVisible();
  await expect(page.getByRole("listitem").filter({ hasText: "Check every sentence" })).toBeVisible();
  await expect(page.getByRole("button", { name: /^Collection:/ })).toHaveCount(0);
  await page.getByRole("button", { name: "Pause" }).click();
  await page.getByRole("button", { name: /Write the answer/ }).click();
  await expect(page.locator('[aria-current="step"]')).toContainText("Write the answer");
  await page.getByRole("button", { name: "Play" }).click();
  expect(consoleErrors).toEqual([]);
});

test("an answer in a chat can be replayed from its trace", async ({ page, consoleErrors }) => {
  const name = `replay-${Date.now()}`;
  await seedIndexedCollection(page, name);
  await page.goto("/chat/new");
  await page.getByRole("button", { name: /^Collection:/ }).click();
  await page.getByRole("dialog").getByRole("button", { name }).click();
  await ask(page, "What is the refund window?");
  await page.getByRole("link", { name: "Trace" }).click({ timeout: 30_000 });
  await expect(page).toHaveURL(/\/workbench\/traces\//);
  await expect(page.getByRole("button", { name: "Replay" })).toBeEnabled({ timeout: 15_000 });
  await expect(page.locator('li[data-state="done"]')).toHaveCount(4);
  await expect(page.getByRole("img", { name: /were given to the model/ })).toBeVisible();
  expect(consoleErrors).toEqual([]);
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
