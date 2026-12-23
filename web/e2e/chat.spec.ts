import { expect, test, ask, seedIndexedCollection } from "./helpers";

test("create collection, upload, index, ask, cite, reload", async ({ page, consoleErrors }) => {
  const name = `e2e-chat-${Date.now()}`;
  await seedIndexedCollection(page, name);
  await page.getByRole("link", { name: "Ask", exact: true }).click();

  await ask(page, "How many vacation days do Aurora employees get?");
  await expect(page.getByTestId("message-user")).toContainText("vacation days");
  const answer = page.getByTestId("message-assistant").last();
  await expect(answer).toBeVisible();
  // Wait for the stream to finish: Stop turns back into Send once the thread is no longer busy.
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 60_000 });
  // Only now, so the waiting indicator cannot pass for the answer.
  await expect(answer).toHaveText(/\S{3,}/);
  const finalText = (await answer.innerText()).trim();

  const marker = answer.getByRole("button", { name: /^\[?c\d+\]?$/ }).first();
  await expect(marker).toBeVisible();
  await marker.click();
  const pane = page.getByRole("complementary", { name: "Source" });
  await expect(pane).toBeVisible();
  await expect(pane.locator("mark")).toHaveText(/\S/);

  await expect(page).toHaveURL(/\/chat\/[0-9a-f-]{36}/);
  await page.reload();
  await expect(page.getByTestId("message-user")).toContainText("vacation days");
  await expect(page.getByTestId("message-assistant").last()).toContainText(finalText.slice(0, 20));
  await expect(page.getByRole("navigation", { name: "Conversations" })).toBeVisible();

  expect(consoleErrors).toEqual([]);
});
