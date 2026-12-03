import { expect, test } from "@playwright/test";
import { mkdtemp, mkdir, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

test("a revoked directory permission never falls back to a stale file index", async ({ page }) => {
  await page.goto("/?view=advanced");
  const outcome = await page.evaluate(async () => {
    const modulePath = "/src/adapters/workspaceFiles.ts";
    const { workspaceFiles } = await import(modulePath);
    await workspaceFiles.fromFiles("permission-test", [new File(["cached"], "cached.txt")]);
    const originalOpen = indexedDB.open;
    Object.defineProperty(indexedDB, "open", { configurable: true, value: () => {
      const request: Record<string, any> = {};
      request.result = {
        close() {},
        transaction() {
          return { objectStore() {
            return { get() {
              const read: Record<string, any> = {};
              queueMicrotask(() => {
                read.result = {
                  name: "revoked-folder",
                  queryPermission: async () => "denied",
                  requestPermission: async () => "denied"
                };
                read.onsuccess?.();
              });
              return read;
            } };
          } };
        }
      };
      queueMicrotask(() => request.onsuccess?.());
      return request;
    } });
    try {
      const restored = await workspaceFiles.restore("permission-test");
      return { restored: Boolean(restored), error: "" };
    } catch (error) {
      return { restored: false, error: error instanceof Error ? error.message : String(error) };
    } finally {
      Object.defineProperty(indexedDB, "open", { configurable: true, value: originalOpen });
    }
  });
  expect(outcome.restored).toBe(false);
  expect(outcome.error).toContain("未获得文件夹读取权限");
});

test("deleting a workspace clears its temporary file index", async ({ page }) => {
  const directory = await mkdtemp(join(tmpdir(), "research-delete-"));
  const project = join(directory, "deleted-project");
  await mkdir(project, { recursive: true });
  await writeFile(join(project, "README.md"), "# Temporary\n", "utf8");
  try {
    await page.goto("/?view=advanced");
    await page.locator("input.folder-input:not(.preview-input)").setInputFiles(project);
    let workspaceId = "";
    await expect.poll(() => page.evaluate(() => {
      const snapshot = JSON.parse(localStorage.getItem("researchAgent.web.v1") || "{}");
      return snapshot.workspaces?.find((workspace: { name: string }) => workspace.name === "deleted-project")?.id || "";
    })).not.toBe("");
    workspaceId = await page.evaluate(() => {
      const snapshot = JSON.parse(localStorage.getItem("researchAgent.web.v1") || "{}");
      return snapshot.workspaces.find((workspace: { name: string }) => workspace.name === "deleted-project").id as string;
    });
    expect(await page.evaluate(async (id) => {
      const modulePath = "/src/adapters/workspaceFiles.ts";
      const { workspaceFiles } = await import(modulePath);
      return Boolean(workspaceFiles.fallback(id));
    }, workspaceId)).toBe(true);
    const importedPreview = page.getByRole("dialog", { name: "本地文件预览", exact: true });
    if (await importedPreview.isVisible()) await importedPreview.getByRole("button", { name: "关闭预览" }).click();
    await page.getByRole("button", { name: "删除工作区 deleted-project", exact: true }).click();
    await page.getByRole("button", { name: "确认删除", exact: true }).click();
    await expect(page.getByRole("button", { name: "浏览 deleted-project 文件", exact: true })).toHaveCount(0);
    await expect.poll(() => page.evaluate(async (id) => {
      const modulePath = "/src/adapters/workspaceFiles.ts";
      const { workspaceFiles } = await import(modulePath);
      return await workspaceFiles.restore(id);
    }, workspaceId)).toBeNull();
    await page.getByRole("button", { name: "文件预览", exact: true }).click();
    const remainingPreview = page.getByRole("dialog", { name: "本地文件预览", exact: true });
    await expect(remainingPreview).toContainText("选择一个本地文件");
    await expect(remainingPreview).not.toContainText("Temporary");
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

test("workspace files and preview remain usable at 390px", async ({ page }) => {
  const directory = await mkdtemp(join(tmpdir(), "research-mobile-"));
  const project = join(directory, "mobile-project");
  await mkdir(project, { recursive: true });
  await writeFile(join(project, "README.md"), "# Mobile preview\n", "utf8");
  try {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto("/?view=advanced");
    await page.locator("input.folder-input:not(.preview-input)").setInputFiles(project);
    const preview = page.getByRole("dialog", { name: "本地文件预览", exact: true });
    if (await preview.isVisible()) await preview.getByRole("button", { name: "关闭预览" }).click();
    await page.getByRole("button", { name: "打开会话列表" }).click();
    await page.getByRole("button", { name: "浏览 mobile-project 文件", exact: true }).click();
    const files = page.getByRole("dialog", { name: "工作区文件", exact: true });
    await expect(files.getByRole("listitem")).toHaveCount(1);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
    await files.getByTitle("预览 mobile-project/README.md").click();
    await expect(preview.getByLabel("本地文件地址")).toHaveValue("local://mobile-project/README.md");
    const bounds = await preview.boundingBox();
    expect(bounds?.width).toBeLessThanOrEqual(390);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1)).toBe(true);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

test("a sidebar folder import can be browsed and previewed without becoming runtime evidence", async ({ page }) => {
  const directory = await mkdtemp(join(tmpdir(), "research-workspace-"));
  const project = join(directory, "local-project");
  await mkdir(join(project, "notes"), { recursive: true });
  await writeFile(join(project, "README.md"), "# Local project\n\nOnly a browser preview.\n", "utf8");
  await writeFile(join(project, "notes", "question.txt"), "Which mechanism is testable?\n", "utf8");
  const runs: string[] = [];
  const writes: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/runs") runs.push(request.url());
    if (!["GET", "HEAD", "OPTIONS"].includes(request.method())) writes.push(`${request.method()} ${new URL(request.url()).pathname}`);
  });
  try {
    await page.goto("/?view=advanced");
    await page.locator("input.folder-input:not(.preview-input)").setInputFiles(project);
    const workspace = page.getByRole("button", { name: /local-project/ }).first();
    await expect(workspace).toContainText("临时");
    await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText("本次会话只读预览");

    await page.getByRole("button", { name: "浏览 local-project 文件", exact: true }).click();
    const files = page.getByRole("dialog", { name: "工作区文件", exact: true });
    await expect(files.getByRole("listitem")).toHaveCount(2);
    await expect(files).toContainText("页面刷新后需重选文件夹");
    await files.getByTitle("预览 local-project/README.md").click();
    const preview = page.getByRole("dialog", { name: "本地文件预览", exact: true });
    await expect(preview.getByLabel("本地文件地址")).toHaveValue("local://local-project/README.md");
    await expect(preview).toContainText("Only a browser preview.");
    expect(runs).toEqual([]);
    expect(writes).toEqual([]);
    await preview.getByRole("button", { name: "关闭预览" }).click();
    await page.getByRole("tab", { name: "运行", exact: true }).click();
    await expect(page.getByRole("option", { name: /本地全文（服务端语料）/ })).toBeAttached();

    await page.reload();
    await page.getByRole("button", { name: "浏览 local-project 文件", exact: true }).click();
    await expect(page.getByRole("dialog", { name: "工作区文件", exact: true })).toContainText("还没有关联本地文件夹");
    expect(runs).toEqual([]);
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});

test("a failed folder index is reported after the workspace is created", async ({ page }) => {
  const directory = await mkdtemp(join(tmpdir(), "research-index-error-"));
  const project = join(directory, "index-error");
  await mkdir(project, { recursive: true });
  await writeFile(join(project, "README.md"), "# Index error\n", "utf8");
  try {
    await page.goto("/?view=advanced");
    await page.evaluate(async () => {
      const modulePath = "/src/adapters/workspaceFiles.ts";
      const { workspaceFiles } = await import(modulePath);
      workspaceFiles.fromFiles = async () => { throw new Error("index unavailable"); };
    });
    await page.locator("input.folder-input:not(.preview-input)").setInputFiles(project);
    await expect(page.getByText("工作区已创建，但文件索引失败；请在文件面板重新选择文件夹", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "浏览 index-error 文件", exact: true })).toBeVisible();
  } finally {
    await rm(directory, { recursive: true, force: true });
  }
});
