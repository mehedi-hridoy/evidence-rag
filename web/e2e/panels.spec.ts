import { expect, test } from "./helpers";

test("the sidebar can be dragged wider, stays that way, and has no handle on a phone", async ({ page, consoleErrors }) => {
  await page.goto("/chat/new");
  const handle = page.getByRole("separator", { name: "Resize sidebar" });
  const sidebar = page.locator("#app-sidebar");
  const width = async () => Math.round((await sidebar.boundingBox())!.width);
  await expect(handle).toBeVisible();
  const before = await width();
  const box = (await handle.boundingBox())!;
  const x = box.x + box.width / 2;
  await page.mouse.move(x, 300);
  await page.mouse.down();
  await page.mouse.move(x + 80, 300, { steps: 5 });
  await page.mouse.up();
  expect(await width()).toBe(before + 80);
  await page.reload();
  await expect.poll(width).toBe(before + 80);
  await page.setViewportSize({ width: 390, height: 800 });
  await expect(handle).toBeHidden();
  expect(consoleErrors).toEqual([]);
});
