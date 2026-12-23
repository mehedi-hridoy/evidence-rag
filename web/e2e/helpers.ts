import path from "node:path";
import { test as base, expect, type Page } from "@playwright/test";

/** `test` with console-error collection; uncaught page errors always fail the test. */
export const test = base.extend<{ consoleErrors: string[] }>({
  consoleErrors: async ({ page }, use) => {
    const errors: string[] = [];
    const pageErrors: string[] = [];
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("pageerror", (e) => pageErrors.push(e.message));
    await use(errors);
    expect(pageErrors, "uncaught page errors").toEqual([]);
  },
});
export { expect };

export const FIXTURE = path.join(__dirname, "fixtures", "handbook.md");

/** Create a collection, upload the fixture, build the index and wait for it to be ready. */
export async function seedIndexedCollection(page: Page, name: string) {
  await page.goto("/collections");
  await page.getByPlaceholder("New collection").fill(name);
  await page.getByRole("button", { name: "Create collection" }).click();
  await expect(page.getByRole("button", { name: new RegExp(`^${name}`) })).toBeVisible();
  await page.locator('input[type="file"]').setInputFiles(FIXTURE);
  await expect(page.getByText("handbook.md")).toBeVisible();
  await page.getByRole("button", { name: "Build index" }).click();
  await expect(page.getByTestId("index-status")).toHaveText(/ready|Indexed/i, { timeout: 60_000 });
  await expect(page.getByRole("link", { name: "Ask", exact: true })).toBeVisible();
}

export async function ask(page: Page, question: string) {
  const box = page.getByPlaceholder("Ask a question...");
  await box.fill(question);
  await page.getByRole("button", { name: "Send" }).click();
}
