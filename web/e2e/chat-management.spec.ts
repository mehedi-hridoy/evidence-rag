import { expect, test, ask, seedIndexedCollection } from "./helpers";

test("greet, rename, search and delete a chat", async ({ page, consoleErrors }) => {
  const stamp = Date.now();
  const name = `Renamed ${stamp}`;
  await seedIndexedCollection(page, `e2e-manage-${stamp}`);
  await page.getByRole("link", { name: "Ask", exact: true }).click();

  await ask(page, "hi");
  const answer = page.getByTestId("message-assistant").last();
  await expect(answer).toContainText("Hello! I answer questions from your documents");
  await expect(page.getByRole("button", { name: "Send" })).toBeVisible();
  await expect(answer.getByRole("button", { name: "Regenerate" })).toHaveCount(0);
  await expect(page.getByTestId("unsupported")).toHaveCount(0);
  await expect(page).toHaveURL(/\/chat\/[0-9a-f-]{36}/);

  const chats = page.getByRole("navigation", { name: "Conversations" });
  const open = chats.locator("li").filter({ has: page.locator('[aria-current="page"]') });
  // A greeting does not title the chat.
  await expect(open.getByRole("link", { name: "New chat" })).toBeVisible();

  await open.getByRole("button", { name: "Chat options" }).click();
  await page.getByRole("menuitem", { name: "Rename" }).click();
  await page.getByRole("textbox", { name: "Chat title" }).fill(name);
  await page.keyboard.press("Enter");
  await expect(chats.getByRole("link", { name })).toBeVisible();

  await page.getByRole("link", { name: "New chat" }).first().click();
  await page.keyboard.press("Control+k");
  await page.getByRole("combobox", { name: "Search chats" }).fill(String(stamp));
  await expect(page.getByRole("option", { name })).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(page.getByTestId("message-user")).toContainText("hi");

  await open.getByRole("button", { name: "Chat options" }).click();
  await page.getByRole("menuitem", { name: "Delete" }).click();
  await expect(page.getByRole("alertdialog")).toContainText("removed from your chats");
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete" }).click();
  await expect(page).toHaveURL(/\/chat\/new/);
  await expect(chats.getByRole("link", { name })).toHaveCount(0);

  expect(consoleErrors).toEqual([]);
});
