import { expect, test } from "./helpers";

test("unknown conversation id shows the not-found state", async ({ page }) => {
  await page.goto("/chat/00000000-0000-0000-0000-000000000000");
  const alert = page.getByRole("alert").filter({ hasText: /\S/ });
  await expect(alert).toBeVisible();
  await expect(alert).toContainText(/not found/i);
  await expect(page.getByRole("button", { name: "Retry" })).toBeVisible();
  // The shell is still usable.
  await expect(page.getByRole("link", { name: "Collections" })).toBeVisible();
});
