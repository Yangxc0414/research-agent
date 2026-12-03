import { expect, test } from "@playwright/test";

test("production bundle connects to runtime and keeps the main navigation usable", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/?view=advanced");
  await expect(page.getByRole("heading", { name: "你想研究什么？" })).toBeVisible();
  await expect(page.getByText("LOCAL RUNTIME · 已连接", { exact: true })).toBeVisible();
  await page.getByRole("textbox", { name: "新会话输入" }).fill("生产构建会话检查");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText("生产构建会话检查");
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await expect(settings.getByRole("navigation").getByRole("button")).toHaveCount(17);
  await settings.getByRole("button", { name: "关闭设置" }).click();
  expect(errors).toEqual([]);
});
