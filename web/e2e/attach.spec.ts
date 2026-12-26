import { expect, test, FIXTURE } from "./helpers";

test("attach a file in a new chat: index, ask, cite", async ({ page, consoleErrors }) => {
  await page.goto("/chat/new");
  await page.getByTestId("attach-input").setInputFiles(FIXTURE);
  // The handbook fixture gets a collection of its own; "(n)" if an earlier run left one.
  await expect(page.getByTestId("attach-target")).toHaveText(/new collection, handbook/);

  await page
    .getByRole("textbox", { name: "Ask a question" })
    .fill("How many vacation days do Aurora employees get?");
  await page.getByRole("button", { name: "Send" }).click();

  await expect(page).toHaveURL(/\/chat\/[0-9a-f-]{36}/, { timeout: 60_000 });
  await expect(page.getByTestId("message-user")).toContainText("vacation days");
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible({ timeout: 60_000 });
  await expect(page.getByTestId("attach-target")).toHaveCount(0);

  const answer = page.getByTestId("message-assistant").last();
  await answer.getByRole("button", { name: /^\[?c\d+\]?$/ }).first().click();
  await expect(page.getByRole("complementary", { name: "Source" }).locator("mark").first()).toHaveText(/\S/);

  expect(consoleErrors).toEqual([]);
});
