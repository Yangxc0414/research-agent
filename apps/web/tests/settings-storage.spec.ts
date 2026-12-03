import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

const TEST_FOLDER = "isolated-workspace-backup";

function settings(page: Page) {
  return page.getByRole("dialog", { name: "设置", exact: true });
}

async function openSettings(page: Page, section: string) {
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  await settings(page).getByRole("navigation").getByRole("button", { name: section, exact: true }).click();
}

async function startConversation(page: Page, question: string) {
  const input = page.getByRole("textbox", { name: "新会话输入" });
  if (!(await input.isVisible())) await page.getByRole("button", { name: "新会话", exact: true }).click();
  await input.fill(question);
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
}

async function stubDirectoryPicker(page: Page) {
  await page.addInitScript((name) => {
    Object.defineProperty(window, "showDirectoryPicker", {
      configurable: true,
      value: async () => (await navigator.storage.getDirectory()).getDirectoryHandle(name, { create: true })
    });
  }, TEST_FOLDER);
}

async function backupFile(page: Page, text?: string) {
  return page.evaluate(async ({ name, text }) => {
    const directory = await (await navigator.storage.getDirectory()).getDirectoryHandle(name, { create: true });
    const file = await directory.getFileHandle("workspace.json", { create: text !== undefined });
    if (text !== undefined) {
      const writer = await file.createWritable();
      await writer.write(text);
      await writer.close();
    }
    return (await file.getFile()).text();
  }, { name: TEST_FOLDER, text });
}

async function exportWorkspace(page: Page): Promise<string> {
  const event = page.waitForEvent("download");
  await settings(page).getByRole("button", { name: "导出工作区 JSON" }).click();
  const stream = await (await event).createReadStream();
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(Buffer.from(chunk));
  return Buffer.concat(chunks).toString("utf8");
}

test("an unreadable existing directory backup is kept intact", async ({ page }) => {
  await stubDirectoryPicker(page);
  await page.goto("/?view=advanced");
  await startConversation(page, "当前会话应保留");
  const original = "Existing backup before a possible recovery";
  await backupFile(page, original);
  await openSettings(page, "数据与备份");
  await settings(page).getByRole("button", { name: "选择本地文件夹", exact: true }).click();
  await expect(settings(page).getByText(/自动写入已暂停/)).toBeVisible();
  await expect(settings(page).getByRole("button", { name: "立即保存到文件夹" })).toHaveCount(0);
  await settings(page).getByRole("button", { name: "读取文件夹备份" }).click();
  await expect(page.getByText("无法解析文件夹内的 workspace.json", { exact: true })).toBeVisible();
  expect(await backupFile(page)).toBe(original);
  await page.reload();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText("当前会话应保留");
  await openSettings(page, "数据与备份");
  await expect(settings(page).getByText(/无法读取所选文件夹中的 workspace.json/)).toBeVisible();
  expect(await backupFile(page)).toBe(original);
});

test("restoring a directory backup needs confirmation and preserves the backup on cancel", async ({ page }) => {
  await stubDirectoryPicker(page);
  await page.goto("/?view=advanced");
  await startConversation(page, "备份里的研究问题");
  await openSettings(page, "数据与备份");
  const original = await exportWorkspace(page);
  await backupFile(page, original);
  await settings(page).getByRole("button", { name: "关闭设置" }).click();
  await startConversation(page, "当前工作区的不同问题");
  await openSettings(page, "数据与备份");
  await settings(page).getByRole("button", { name: "选择本地文件夹", exact: true }).click();
  await expect(settings(page).getByText(/自动写入已暂停/)).toBeVisible();
  await settings(page).getByRole("button", { name: "读取文件夹备份" }).click();
  const confirm = page.getByRole("alertdialog", { name: "替换浏览器工作区？" });
  await expect(confirm.getByRole("button", { name: "取消", exact: true })).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(confirm).toBeHidden();
  await expect(settings(page)).toBeVisible();
  expect(await backupFile(page)).toBe(original);
  await settings(page).getByRole("button", { name: "读取文件夹备份" }).click();
  await confirm.getByRole("button", { name: "恢复并启用备份" }).click();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText("备份里的研究问题");
  await openSettings(page, "数据与备份");
  await expect(settings(page).getByRole("button", { name: "立即保存到文件夹" })).toBeEnabled();
  expect(await backupFile(page)).toBe(original);

  const invalid = JSON.parse(original);
  invalid.tasks.push(null);
  await settings(page).locator('input[type="file"]').setInputFiles({
    name: "invalid-workspace.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(invalid))
  });
  await expect(page.getByText("工作区文件格式不兼容，未恢复", { exact: true })).toBeVisible();
  await expect(confirm).toBeHidden();
  expect(await backupFile(page)).toBe(original);

  await settings(page).locator('input[type="file"]').setInputFiles({
    name: "backup-workspace.json",
    mimeType: "application/json",
    buffer: Buffer.from(original)
  });
  await confirm.getByRole("button", { name: "恢复工作区", exact: true }).click();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText("备份里的研究问题");
  await openSettings(page, "数据与备份");
  await expect(settings(page).getByRole("button", { name: "立即保存到文件夹" })).toHaveCount(0);
  expect(await backupFile(page)).toBe(original);
});

test("local archiving stays in settings while server snapshot deletion needs confirmation", async ({ page }) => {
  const removeRequests: string[] = [];
  let archived = true;
  await page.route("**/api/workspace/archive", (route) => route.fulfill({
    json: { count: archived ? 1 : 0, items: archived ? [{
      id: "archive-interface-check", title: "隔离测试归档", task_id: "task-test", bytes: 120, created_at: "2026-11-27T01:00:00Z"
    }] : [] }
  }));
  await page.route("**/api/workspace/archive/archive-interface-check", (route) => {
    removeRequests.push(route.request().method());
    archived = false;
    return route.fulfill({ json: { deleted: true } });
  });
  await page.goto("/?view=advanced");
  await startConversation(page, "待归档的会话");
  await openSettings(page, "归档管理");
  const row = settings(page).locator(".archive-row").filter({ hasText: "待归档的会话" });
  await row.getByRole("button", { name: "归档", exact: true }).click();
  await expect(row.getByRole("button", { name: "恢复", exact: true })).toBeVisible();
  await row.getByRole("button", { name: "恢复", exact: true }).click();
  await expect(row.getByRole("button", { name: "归档", exact: true })).toBeVisible();

  const remove = settings(page).getByRole("button", { name: "删除运行服务归档 隔离测试归档" });
  await remove.click();
  const confirm = page.getByRole("alertdialog", { name: "删除运行服务中的归档？" });
  await confirm.getByRole("button", { name: "取消", exact: true }).click();
  expect(removeRequests).toEqual([]);
  await remove.click();
  await confirm.getByRole("button", { name: "删除快照" }).click();
  await expect(settings(page).getByText("运行服务还没有归档快照。")).toBeVisible();
  expect(removeRequests).toEqual(["DELETE"]);
  await expect(row.getByRole("button", { name: "归档", exact: true })).toBeVisible();
});

test("an empty folder takes backups and a browser reset preserves its last saved snapshot", async ({ page }) => {
  await stubDirectoryPicker(page);
  await page.goto("/?view=advanced");
  await startConversation(page, "应保留在磁盘备份的课题");
  await openSettings(page, "数据与备份");
  await settings(page).getByRole("button", { name: "选择本地文件夹", exact: true }).click();
  const save = settings(page).getByRole("button", { name: "立即保存到文件夹" });
  await expect(save).toBeEnabled();
  await settings(page).getByRole("button", { name: "关闭设置" }).click();
  const composer = page.getByRole("textbox", { name: "给 Research Agent 发消息" });
  await composer.fill("把这条证据线索写入备份。");
  await composer.press("Enter");
  await openSettings(page, "数据与备份");
  await save.click();
  await expect(save).toBeEnabled();
  const saved = await backupFile(page);
  expect(saved).toContain("把这条证据线索写入备份。");
  await page.reload();
  await page.locator("input.preview-input").setInputFiles({
    name: "old-preview.json", mimeType: "application/json", buffer: Buffer.from('{"old":true}')
  });
  await expect(page.getByRole("dialog", { name: "本地文件预览", exact: true }).getByLabel("本地文件地址")).toHaveValue("local://old-preview.json");
  await page.getByRole("dialog", { name: "本地文件预览", exact: true }).getByRole("button", { name: "关闭预览" }).click();
  await openSettings(page, "数据与备份");
  await expect(save).toBeEnabled();
  await settings(page).getByRole("button", { name: "重置为示例", exact: true }).click();
  const confirm = page.getByRole("alertdialog", { name: "重置为示例？" });
  await confirm.getByRole("button", { name: "重置", exact: true }).click();
  await expect(settings(page)).toBeHidden();
  await expect(page.getByText("应保留在磁盘备份的课题", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "文件预览", exact: true }).click();
  const preview = page.getByRole("dialog", { name: "本地文件预览", exact: true });
  await expect(preview).toContainText("选择一个本地文件");
  await expect(preview.getByLabel("本地文件地址")).toHaveValue("local://no-file-selected");
  await preview.getByRole("button", { name: "关闭预览" }).click();
  await openSettings(page, "数据与备份");
  await expect(save).toHaveCount(0);
  expect(await backupFile(page)).toBe(saved);
});
