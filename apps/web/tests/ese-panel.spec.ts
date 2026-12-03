import { expect, test } from "@playwright/test";

test("ESE panel labels runtime failure and keeps history keyboard accessible", async ({ page }) => {
  await page.route("**/api/ese/runs", (route) => route.fulfill({ status: 500, json: { detail: "ESE runtime unavailable" } }));
  await page.route("**/ese-runs.json", (route) => route.fulfill({ json: { runs: [] } }));
  await page.route("**/ese-history.json*", (route) => route.fulfill({ json: { entries: [{
    id: "ESE-MISSING", title: "无详情历史", date: "2026-11-28", stage: "S5"
  }] } }));
  await page.route("**/ese-studies.json*", (route) => route.fulfill({ json: { studies: [] } }));
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: /^ESE：缺陷修复更常触碰测试？/ }).click();
  await page.getByRole("tab", { name: "ESE 运行", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("runtime 读取失败，当前显示静态快照");
  await expect(page.getByRole("alert")).toContainText("ESE runtime unavailable");
  const history = page.getByRole("button", { name: /无详情历史/ });
  await history.focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("status")).toContainText("ESE-MISSING 没有对应 study 详情");
});
