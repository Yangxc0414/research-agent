import { expect, test } from "@playwright/test";

test("model validation and security profiles are visible in local settings", async ({ page }) => {
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: "设置", exact: true }).first().click();
  await page.getByRole("button", { name: "模型设置", exact: true }).click();
  await expect(page.getByRole("button", { name: /验证.*模型连接/ }).first()).toBeVisible();
  await page.getByRole("button", { name: "方法模型", exact: true }).click();
  await expect(page.getByText("安全测评领域 profile", { exact: true })).toBeVisible();
  await expect(page.getByText("WAF 安全测评", { exact: true })).toBeVisible();
  await expect(page.getByText("AI 安全测评", { exact: true })).toBeVisible();
  await expect(page.getByText("软件安全测评", { exact: true })).toBeVisible();
});

test("security assessment inputs are available in the run panel", async ({ page }) => {
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: /^ESE：缺陷修复更常触碰测试？/ }).click();
  await page.getByRole("tab", { name: "运行", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "选择安全测评领域" })).toBeVisible();
  await page.getByRole("combobox", { name: "选择安全测评领域" }).selectOption("waf");
  await expect(page.getByText("授权评测数据", { exact: true })).toBeVisible();
  await expect(page.getByText("授权 JSON", { exact: true })).toBeVisible();
});

test("local runtime project inventory is visible in the workbench", async ({ page, request }) => {
  const created = await request.post("/api/research/tools/research_project_init", {
    data: { project_dir: "runtime_data/ui-project-smoke", name: "UI 本地验收" },
  });
  expect(created.ok()).toBeTruthy();

  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: /^ESE：缺陷修复更常触碰测试？/ }).click();
  await page.getByRole("tab", { name: "项目", exact: true }).click();
  await expect(page.getByRole("button", { name: /^UI 本地验收/ })).toBeVisible();
});
