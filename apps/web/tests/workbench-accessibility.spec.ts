import { expect, test } from "@playwright/test";

test("workbench navigation and context tabs expose named controls", async ({ page }) => {
  await page.goto("/?view=advanced");
  await page.getByRole("textbox", { name: "新会话输入" }).fill("检查工作台控件的可访问名称");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();

  const inspect = async () => {
    const unnamed = await page.locator("body button:visible, body input:visible, body select:visible, body textarea:visible, body [contenteditable='true']:visible").evaluateAll((controls) => controls.filter((control) => {
      const element = control as HTMLElement;
      const labelledBy = element.getAttribute("aria-labelledby")?.split(/\s+/).map((id) => document.getElementById(id)?.textContent?.trim()).filter(Boolean).join(" ");
      const name = element.getAttribute("aria-label")?.trim() || element.getAttribute("title")?.trim()
        || labelledBy || element.innerText.trim() || element.closest("label")?.innerText.trim()
        || (element.id && Array.from(document.querySelectorAll("label[for]")).find((label) => label.getAttribute("for") === element.id)?.textContent?.trim());
      return !name;
    }).map((control) => control.outerHTML.slice(0, 260)));
    expect(unnamed).toEqual([]);
  };

  await inspect();
  for (const name of ["任务简报", "运行"]) {
    await page.getByRole("tab", { name, exact: true }).click();
    await inspect();
  }
  await page.getByRole("button", { name: /^ESE：缺陷修复更常触碰测试？/ }).click();
  for (const name of ["任务简报", "运行", "证据", "项目", "演化", "评估", "ESE 运行", "本地"]) {
    await page.getByRole("tab", { name, exact: true }).click();
    await inspect();
  }
});

test("context tabs and command palette stay within a 390px viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: "打开会话列表" }).click();
  await page.getByRole("button", { name: /^ESE：缺陷修复更常触碰测试？/ }).click();
  const openContext = page.getByRole("button", { name: "打开运行上下文" });
  if (await openContext.isVisible()) await openContext.click();
  for (const name of ["任务简报", "运行", "证据", "项目", "演化", "评估", "ESE 运行", "本地"]) {
    await page.getByRole("tab", { name, exact: true }).click();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  }
  await page.getByRole("complementary", { name: "运行上下文" }).getByRole("button", { name: "关闭运行上下文" }).click();
  await page.getByRole("button", { name: "打开命令面板" }).click();
  const palette = page.getByRole("dialog", { name: "命令面板" });
  await expect(palette).toBeVisible();
  const bounds = await palette.boundingBox();
  expect(bounds?.width).toBeLessThanOrEqual(390);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
});
