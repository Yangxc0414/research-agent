import { expect, test } from "@playwright/test";

test("command palette ignores Enter while an IME composition is active", async ({ page }) => {
  const runs: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/runs") runs.push(request.url());
  });
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: "打开命令面板" }).click();
  const dialog = page.getByRole("dialog", { name: "命令面板" });
  const input = dialog.getByPlaceholder("搜索动作：检索、实验、自动、证据、回滚…");
  await input.fill("运行真实 pipeline");
  await input.dispatchEvent("keydown", { key: "Enter", code: "Enter", isComposing: true });
  await expect(dialog).toBeVisible();
  expect(runs).toEqual([]);
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});
