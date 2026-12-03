import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

async function openGuide(page: Page) {
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await settings.getByRole("navigation").getByRole("button", { name: "快速引导", exact: true }).click();
  return settings;
}

test("the guide preserves the current question and opens frontier and run controls without submitting", async ({ page }) => {
  const runStarts: string[] = [];
  await page.route("**/api/runs", (route) => {
    if (route.request().method() === "POST") runStarts.push(route.request().url());
    return route.fulfill({ status: 418, json: { detail: "No job should be submitted by the guide" } });
  });
  await page.goto("/?view=advanced");
  const home = await openGuide(page);
  await expect(home.getByRole("button", { name: "核对运行设置" })).toHaveCount(0);
  await expect(home.getByRole("button", { name: "查看当前证据" })).toHaveCount(0);
  await home.getByRole("button", { name: "打开前沿资料评估" }).click();
  const disclosure = page.locator("#frontier-workbench-disclosure");
  await expect(disclosure).toHaveAttribute("open", "");
  await expect(disclosure.locator("summary")).toBeFocused();

  const newChat = await openGuide(page);
  await newChat.getByRole("button", { name: "打开欢迎页" }).click();
  const input = page.getByRole("textbox", { name: "新会话输入" });
  await expect(input).toBeFocused();
  const question = "今年的代码评审方法还缺哪些跨仓库证据？";
  await input.fill(question);
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  const guide = await openGuide(page);
  await expect(guide.getByRole("button", { name: "查看当前证据" })).toHaveCount(0);
  await guide.getByRole("button", { name: "打开前沿资料评估" }).click();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText(question);
  await expect(disclosure).toHaveAttribute("open", "");
  const beforeRun = await openGuide(page);
  await beforeRun.getByRole("button", { name: "核对运行设置" }).click();
  const brief = page.getByRole("textbox", { name: "准备提交的研究说明" });
  await expect(brief).toBeFocused();
  await expect(brief).toHaveValue(question);
  await expect(page.getByRole("button", { name: "提交本地运行" })).toBeDisabled();
  expect(runStarts).toEqual([]);
});

test("the guide opens the teaching replay, its evidence, and the support tools", async ({ page }) => {
  await page.goto("/?view=advanced");
  const home = await openGuide(page);
  await home.getByRole("button", { name: "切换并播放教学回放" }).click();
  await expect(page.getByRole("tab", { name: "演示流程", exact: true })).toHaveAttribute("aria-selected", "true");
  const inDemo = await openGuide(page);
  await inDemo.getByRole("button", { name: "查看当前证据" }).click();
  await expect(page.getByRole("tab", { name: "证据", exact: true })).toHaveAttribute("aria-selected", "true");
  const tools = await openGuide(page);
  await tools.getByRole("button", { name: "打开快捷键" }).click();
  await expect(tools.getByRole("heading", { name: "快捷键", exact: true })).toBeVisible();
  await tools.getByRole("navigation").getByRole("button", { name: "快速引导", exact: true }).click();
  await tools.getByRole("button", { name: "打开 Skills" }).click();
  await expect(page.getByRole("dialog", { name: "Skills 技能面板" })).toBeVisible();
});
