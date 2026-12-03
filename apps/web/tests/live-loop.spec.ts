import { expect, test } from "@playwright/test";
import { readFile } from "node:fs/promises";

test("live run exposes runtime loop, writing audit and evolution state", async ({ page }) => {
  await page.addInitScript(() => Object.defineProperty(window, "showSaveFilePicker", { configurable: true, value: undefined }));
  const streamRequests: string[] = [];
  const runPosts: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("/events/stream")) streamRequests.push(request.url());
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/runs") runPosts.push(request.url());
  });

  await page.goto("/?view=advanced");
  await page.getByRole("textbox", { name: "新会话输入" }).fill(
    "/live 钙钛矿界面钝化 湿热稳定性 浏览器 smoke"
  );
  await page.getByRole("button", { name: "开始新会话" }).click();
  await page.getByRole("button", { name: "核对研究说明并选择来源" }).click();
  await page.getByRole("combobox", { name: "选择证据来源" }).selectOption("fixture");
  await page.getByRole("button", { name: "提交本地运行" }).click();

  await expect(page.locator(".task-head")).toContainText(
    /NEEDS HUMAN|COMPLETED|FAILED/,
    { timeout: 60_000 }
  );
  await expect(page.locator(".task-head")).toContainText("runtime ·");
  expect(streamRequests.length).toBeGreaterThan(0);

  const runtimeArtifacts = page.locator(".tool-card").filter({ hasText: "LOCAL API / RUNTIME" });
  const previewButtons = runtimeArtifacts.getByRole("button", { name: "预览", exact: true });
  await expect(previewButtons.first()).toBeVisible();
  const firstPath = (await previewButtons.first().locator("..").getByRole("link").textContent())?.trim() || "";
  await previewButtons.first().click();
  const artifactPreview = page.getByRole("dialog", { name: "本地文件预览", exact: true });
  await expect(artifactPreview.getByLabel("本地文件地址")).toHaveValue(`local://${firstPath}`);
  await artifactPreview.getByRole("button", { name: "关闭预览" }).click();
  const savePending = page.waitForEvent("download");
  await runtimeArtifacts.getByRole("button", { name: "保存到本地", exact: true }).first().click();
  const savedArtifact = await savePending;
  expect(savedArtifact.suggestedFilename()).toBe(firstPath.split("/").pop());
  const failedUrl = await previewButtons.nth(1).locator("..").getByRole("link").getAttribute("href");
  expect(failedUrl).toBeTruthy();
  await page.route(`**${failedUrl}`, (route) => route.fulfill({ status: 503, json: { detail: "preview unavailable" } }));
  await previewButtons.nth(1).click();
  await expect(page.getByText("产物预览失败；可直接打开链接或在本地 job 目录查看", { exact: true })).toBeVisible();
  await runtimeArtifacts.locator(".runtime-history > summary").click();
  const historySummary = await runtimeArtifacts.locator(".runtime-history > summary").textContent();
  const eventCount = Number(historySummary?.match(/(\d+) 事件/)?.[1] || 0);
  if (eventCount > 80) {
    for (const filter of ["门禁", "警告"]) {
      await runtimeArtifacts.locator(".history-filters").getByRole("button", { name: filter, exact: true }).click();
      await expect(runtimeArtifacts.getByRole("button", { name: /显示全部 \d+ 条事件/ })).toHaveCount(0);
    }
  }
  const downloadPending = page.waitForEvent("download");
  await runtimeArtifacts.getByRole("button", { name: "导出 JSON", exact: true }).click();
  const download = await downloadPending;
  const downloadPath = await download.path();
  expect(downloadPath).toBeTruthy();
  const history = JSON.parse(await readFile(downloadPath!, "utf8"));
  expect(history.schema).toBe("research-runtime-history-0.1");
  expect(history.job_id).toBeTruthy();
  expect(history.artifacts.length).toBeGreaterThan(0);
  expect(history.boundary).toContain("prompts and responses are not stored by default");
  await runtimeArtifacts.locator(".history-filters").getByRole("button", { name: "产物", exact: true }).click();
  await expect(runtimeArtifacts.locator(".history-artifacts").first()).toBeVisible();

  await page.getByRole("tab", { name: "证据" }).click();
  await expect(page.getByText("RESEARCH LOOP", { exact: true })).toBeVisible();
  await expect(page.getByText("NEXT ACTIONS", { exact: false })).toBeVisible();
  await expect(page.getByText("写作槽位", { exact: true })).toBeVisible();
  await expect(page.getByText("PROJECT EXPERIMENTS", { exact: true })).toBeVisible();
  await expect(page.getByText("EVIDENCE GRAPH", { exact: true })).toBeVisible({ timeout: 15_000 });
  await expect(page.locator(".evidence-graph-summary")).toBeVisible({ timeout: 15_000 });
  await expect(page.getByRole("button", { name: "下载图" })).toBeEnabled({ timeout: 15_000 });
  const graphPanel = page.getByRole("region", { name: "证据关系图" });
  await graphPanel.locator(".evidence-graph-flow button").first().click();
  await expect(graphPanel.locator(".evidence-graph-inspector")).toBeVisible();
  await graphPanel.getByRole("button", { name: "刷新", exact: true }).click();
  await expect(graphPanel.locator(".evidence-graph-summary")).toBeVisible();
  const graphDownloadPending = page.waitForEvent("download");
  await graphPanel.getByRole("button", { name: "下载图", exact: true }).click();
  const graphDownload = await graphDownloadPending;
  const graphPath = await graphDownload.path();
  expect(graphPath).toBeTruthy();
  const graph = JSON.parse(await readFile(graphPath!, "utf8"));
  expect(graph.nodes.length).toBeGreaterThan(0);
  expect(graph.edges.length).toBeGreaterThan(0);
  await expect(page.getByText("EXP-BREAST-CANCER", { exact: false }).first()).toBeVisible({ timeout: 15_000 });

  await page.getByRole("tab", { name: "项目" }).click();
  await expect(page.getByText("PROJECT EXPERIMENTS", { exact: true })).toBeVisible();
  await expect(page.getByText("EXP-BREAST-CANCER", { exact: false }).first()).toBeVisible({ timeout: 15_000 });

  await page.getByRole("tab", { name: "演化" }).click();
  await expect(page.getByText("本地自进化账本", { exact: true })).toBeVisible();
  await expect(page.getByText(/反馈记录 \d+/)).toBeVisible();
  await page.getByRole("button", { name: "刷新账本", exact: true }).click();
  await expect(page.getByText(/反馈记录 \d+/)).toBeVisible();

  await page.getByRole("tab", { name: "运行", exact: true }).click();
  const postsBeforeRerun = runPosts.length;
  await page.getByRole("button", { name: "运行任务", exact: true }).click();
  const rerun = page.getByRole("alertdialog", { name: "重新运行会替换当前研究状态？" });
  await expect(rerun).toContainText("历史消息保留");
  await rerun.getByRole("button", { name: "取消", exact: true }).click();
  await expect(rerun).toBeHidden();
  expect(runPosts).toHaveLength(postsBeforeRerun);
  await previewButtons.first().click();
  await expect(artifactPreview).toBeVisible();
  await artifactPreview.getByRole("button", { name: "关闭预览" }).click();
  await page.getByRole("button", { name: "删除工作区 毕业设计", exact: true }).click();
  await page.getByRole("button", { name: "确认删除", exact: true }).click();
  await page.getByRole("button", { name: "文件预览", exact: true }).click();
  await expect(page.getByRole("dialog", { name: "本地文件预览", exact: true })).toContainText("选择一个本地文件");
});
