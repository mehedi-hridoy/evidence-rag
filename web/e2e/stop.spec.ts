import { expect, test, ask, seedIndexedCollection } from "./helpers";

test.fixme(
  "stop keeps the partial answer and marks it stopped",
  async ({ page }) => {
    // FIXME: the fake LLM streams the whole answer in a few ms, so the Stop button
    // is gone before Playwright can click it. Needs a slow-stream LLM setting to be reliable.
    await seedIndexedCollection(page, `e2e-stop-${Date.now()}`);
    await page.getByRole("link", { name: "Ask", exact: true }).click();
    await ask(page, "Summarise the whole handbook in detail.");
    await page.getByRole("button", { name: "Stop" }).click();
    const answer = page.getByTestId("message-assistant").last();
    await expect(answer.getByText("Stopped")).toBeVisible();
    await expect(answer).toHaveText(/\S/);
  },
);
