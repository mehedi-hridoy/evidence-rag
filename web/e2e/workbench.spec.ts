import { expect, test } from "./helpers";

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
