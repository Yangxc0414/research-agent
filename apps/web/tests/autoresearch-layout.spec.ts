import { expect, test } from "@playwright/test";
import path from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const here = path.dirname(fileURLToPath(import.meta.url));
const demoUrl = pathToFileURL(path.resolve(here, "../../../demo/autoresearch/index.html")).href;

for (const viewport of [{ width: 1280, height: 900 }, { width: 390, height: 844 }]) {
  test(`AutoResearch demo stays readable at ${viewport.width}px`, async ({ page }) => {
    await page.setViewportSize(viewport);
    await page.goto(demoUrl);
    await expect(page.getByRole("heading", { name: "解空间" })).toBeVisible();
    await expect(page.locator(".decision-card.is-keep")).toContainText("保留 · 待 G1");
    await expect(page.locator(".decision-card.is-reject")).toContainText("淘汰 · 近邻已覆盖");
    await expect(page.locator(".decision-card.is-needs")).toContainText("待补 · 近邻查新");
    await expect(page.locator(".rq-map")).toContainText("RQ1");
    await expect(page.locator(".rq-map")).toContainText("缺独立标注");
    const layout = await page.evaluate(() => {
      const nav = document.querySelector(".space-nav");
      return {
        viewport: innerWidth,
        scrollWidth: document.documentElement.scrollWidth,
        navPosition: nav ? getComputedStyle(nav).position : "",
        navTop: nav ? getComputedStyle(nav).top : ""
      };
    });
    expect(layout.scrollWidth).toBeLessThanOrEqual(layout.viewport + 1);
    expect(layout.navPosition).toBe("sticky");
    expect(layout.navTop).not.toBe("auto");
  });
}

test("AutoResearch sample deep link loads the ledger without a manual import", async ({ page }) => {
  await page.goto("/?view=advanced&frontier=sample");
  await expect(page.locator(".frontier-filename")).toContainText("Python 测试演化 · 固定示例");
  await expect(page.getByRole("button", { name: "评估选题" })).toBeEnabled();
});

test("workbench conversation and frontier review stay within a 390px viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?view=advanced");
  await page.getByLabel("新会话输入").fill("今年有哪些代码评审方法可以与测试演化结合？");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await page.getByText("查找与评估前沿资料", { exact: true }).click();
  await page.getByRole("button", { name: "载入示例" }).click();
  await page.getByRole("button", { name: "评估选题" }).click();
  await expect(page.getByRole("heading", { name: "1 条待审候选" })).toBeVisible();
  const layout = await page.evaluate(() => ({
    viewport: innerWidth,
    scrollWidth: document.documentElement.scrollWidth,
    navPosition: getComputedStyle(document.querySelector(".frontier-space-nav")).position
  }));
  expect(layout.scrollWidth).toBeLessThanOrEqual(layout.viewport + 1);
  expect(layout.navPosition).toBe("sticky");
});
