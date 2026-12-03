import { expect, test } from "@playwright/test";

test("settings inspect persisted runs and return to the same conversation without creating a job", async ({ page }) => {
  const started: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/runs") {
      started.push(request.url());
    }
  });
  await page.route("**/api/runs?limit=8", (route) => route.fulfill({ json: { jobs: [{
    job_id: "job-readonly-check",
    status: "completed",
    request: { topic: "测试已有停点" },
    result: { stopped_at: "G1", fixture_mode: true },
  }] } }));
  await page.route("**/api/runs/job-readonly-check/artifacts", (route) => route.fulfill({ json: { artifacts: [] } }));

  await page.goto("/?view=advanced");
  await page.getByRole("textbox", { name: "新会话输入" }).fill("测试证据如何回到当前研究会话");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await settings.getByRole("button", { name: "执行环境", exact: true }).click();
  await expect(settings.getByRole("status")).toHaveText("运行服务已连接");
  await expect(settings.getByRole("button", { name: /ChemLab/ })).toHaveCount(0);
  await settings.getByRole("button", { name: "查看详情" }).click();
  const detail = settings.getByRole("region", { name: "运行详情" });
  await expect(detail).toContainText("测试已有停点");
  await expect(detail).toContainText("G1");
  await settings.getByRole("button", { name: "返回当前任务的运行面板" }).click();
  await expect(settings).toBeHidden();
  await expect(page.getByRole("tab", { name: "运行", exact: true })).toHaveAttribute("aria-selected", "true");
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText("测试证据如何回到当前研究会话");
  expect(started).toHaveLength(0);
});

test("settings navigation exposes the 17 sections in a conversation", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.goto("/?view=advanced");
  await page.getByRole("textbox", { name: "新会话输入" }).fill("检查设置与科研流程的衔接");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  const opener = page.getByRole("button", { name: "打开设置", exact: true });
  await opener.click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await expect(settings.getByRole("button", { name: "关闭设置" })).toBeFocused();
  await settings.getByRole("button", { name: /返回任务/ }).first().focus();
  await page.keyboard.press("Shift+Tab");
  expect(await settings.evaluate((settingsPanel) => settingsPanel.contains(document.activeElement))).toBe(true);
  const nav = settings.getByRole("navigation");
  await expect(nav.getByRole("button")).toHaveCount(17);
  const labels = await nav.getByRole("button").allTextContents();
  expect(labels).toHaveLength(17);
  for (const label of labels) {
    const button = nav.getByRole("button", { name: label.trim(), exact: true });
    await button.click();
    await expect(button).toHaveAttribute("aria-current", "page");
    await expect(settings.locator(".settings-breadcrumb")).toContainText(label.trim());
    await expect(settings.locator(".settings-section-body").first()).toBeVisible();
    const unnamedControls = await settings.locator(".settings-section-body button:visible, .settings-section-body input:visible, .settings-section-body select:visible, .settings-section-body textarea:visible").evaluateAll((controls) => controls.filter((control) => {
      const element = control as HTMLElement;
      const labelled = element.getAttribute("aria-label")?.trim() || element.getAttribute("title")?.trim()
        || element.innerText.trim() || element.closest("label")?.innerText.trim()
        || (element.id && settingsIdLabel(element.id));
      return !labelled;
    }).map((control) => control.outerHTML.slice(0, 240)));
    function settingsIdLabel(id: string) {
      const label = Array.from(document.querySelectorAll("label[for]")).find((item) => item.getAttribute("for") === id);
      return label?.textContent?.trim() || "";
    }
    expect(unnamedControls).toEqual([]);
  }
  expect(errors).toEqual([]);
  await page.keyboard.press("Escape");
  await expect(opener).toBeFocused();
});

test("command search matches its safety labels and retains the filter after reload", async ({ page }) => {
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await settings.getByRole("navigation").getByRole("button", { name: "命令", exact: true }).click();
  const search = settings.getByRole("textbox", { name: "搜索命令、语法或安全级别" });
  const networkCommands = settings.locator('[data-state="network_opt_in"]');
  await search.fill("显式联网");
  await expect(networkCommands.first()).toBeVisible();
  await search.fill("network_opt_in");
  await expect(networkCommands.first()).toBeVisible();
  await expect(settings.locator(".command-group .settings-state:not([data-state='network_opt_in'])")).toHaveCount(0);
  await settings.getByRole("button", { name: "重新读取", exact: true }).click();
  await expect(search).toHaveValue("network_opt_in");
  await expect(networkCommands.first()).toBeVisible();
  await search.fill("no-command-matches-this-query");
  await expect(settings.getByText("没有匹配的命令。", { exact: true })).toBeVisible();
});

test("memory pins refer to the originating task and sync retries only unconfirmed entries", async ({ page }) => {
  const sent: string[] = [];
  const entries: unknown[] = [];
  await page.route("**/api/workspace/memory", (route) => {
    if (route.request().method() === "GET") return route.fulfill({ json: { count: entries.length, entries } });
    const entry = route.request().postDataJSON();
    sent.push(entry.text);
    if (sent.length === 2) return route.fulfill({ status: 503, json: { detail: "测试拒绝" } });
    const receipt = { ...entry, id: `MEM-${sent.length}`, created_at: "2026-11-28T00:00:00Z" };
    entries.unshift(receipt);
    return route.fulfill({ json: receipt });
  });

  await page.goto("/?view=advanced");
  await page.locator(".task-row").filter({ hasText: "E2E 闭环" }).click();
  const thread = page.getByRole("log", { name: "Agent 会话" });
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await settings.getByRole("navigation").getByRole("button", { name: "记忆", exact: true }).click();
  const candidates = settings.locator(".memory-candidates");
  const pinButton = candidates.getByRole("button", { name: "固定为记忆", exact: true }).first();
  await expect(pinButton).toBeVisible();
  for (const origin of await candidates.locator(".memory-candidate small").allTextContents()) {
    expect(origin).toContain("E2E 闭环");
  }
  await pinButton.click();
  await expect(candidates.getByRole("button", { name: "已记录", exact: true })).toBeDisabled();
  await expect(settings.locator(".memory-row").first()).toContainText("演示记忆 · 浏览器");
  await settings.getByRole("textbox", { name: "记忆内容" }).fill("待补一条可定位的来源");
  await settings.getByRole("button", { name: "记入本地" }).click();
  await settings.getByRole("textbox", { name: "记忆内容" }).fill("下一轮需要核对基线设定");
  await settings.getByRole("button", { name: "记入本地" }).click();
  const sync = settings.getByRole("button", { name: "同步待处理记忆", exact: true });
  await sync.click();
  await expect(settings.getByText(/已确认 1 条，剩余 1 条待同步/)).toBeVisible();
  await expect(settings.getByText("1 条待同步", { exact: true })).toBeVisible();
  await sync.click();
  await expect(settings.getByText("0 条待同步", { exact: true })).toBeVisible();
  expect(sent).toEqual(["下一轮需要核对基线设定", "待补一条可定位的来源", "待补一条可定位的来源"]);
  await expect(settings.getByRole("heading", { name: "运行服务记忆 · 2", exact: true })).toBeVisible();
  await settings.getByRole("button", { name: "关闭设置", exact: true }).click();
  await expect(thread).toBeVisible();
  await expect(page.getByRole("heading", { name: /E2E 闭环/ })).toBeVisible();
});

test("about links open the site pages and return to the same conversation", async ({ page }) => {
  await page.goto("/?view=advanced");
  const topic = "检查模型、运行控制台和演示能否返回同一课题";
  await page.getByRole("textbox", { name: "新会话输入" }).fill(topic);
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await settings.getByRole("button", { name: "关于与边界", exact: true }).click();
  await expect(settings.getByRole("status")).toHaveText("已连接本地运行服务");

  for (const destination of [
    { label: /模型接入/, path: "models", heading: "模型接入", asset: "models.js" },
    { label: /运行控制台/, path: "live", heading: "等待一次真实运行", asset: "live.js" },
    { label: /研究运行回放/, path: "demo", heading: "研究运行回放：输入 → 产物" }
  ]) {
    const opened = page.waitForEvent("popup");
    await settings.getByRole("link", { name: destination.label }).click();
    const site = await opened;
    await expect(site).toHaveURL(new RegExp(`/_site/${destination.path}/$`));
    await expect(site.getByRole("heading", { name: destination.heading, exact: true })).toBeVisible();
    if (destination.asset) {
      const asset = await site.request.get(`/_site/${destination.path}/${destination.asset}`);
      expect(asset.ok()).toBe(true);
      expect(asset.headers()["content-type"]).toContain("text/javascript");
      await expect(site.locator("#api-base")).toHaveValue(new URL(page.url()).origin);
      await expect(site.locator("#conn-chip")).toHaveText(/LIVE LOCAL/);
    }
    await site.getByRole("navigation").getByRole("link", { name: "工作台", exact: true }).first().click();
    await expect(site.getByRole("log", { name: "Agent 会话" })).toContainText(topic);
    await site.close();
  }
  expect((await page.request.get("/_site/demo/page-that-does-not-exist/")).status()).toBe(404);
  await expect(settings.getByRole("heading", { name: "关于与边界" })).toBeVisible();
});

test("changing the homepage model default leaves the previous conversation profile intact", async ({ page }) => {
  await page.goto("/?view=advanced");
  await page.getByRole("textbox", { name: "新会话输入" }).fill("保留旧会话的模型");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  const openModelSettings = async () => {
    await page.getByRole("button", { name: "打开设置", exact: true }).click();
    await settings.getByRole("button", { name: "模型设置", exact: true }).click();
  };
  const activeModel = settings.locator('.settings-profile-card[aria-pressed="true"] .settings-profile-name b');
  await openModelSettings();
  await expect(settings.getByText("当前会话的模型配置", { exact: true })).toBeVisible();
  const previousModel = await activeModel.innerText();
  await settings.getByRole("button", { name: "关闭设置" }).click();
  await page.getByRole("button", { name: "新会话", exact: true }).click();

  await openModelSettings();
  await expect(settings.getByText("新会话的默认模型", { exact: true })).toBeVisible();
  const next = settings.locator('.settings-profile-card[aria-pressed="false"]').first();
  const nextModel = await next.locator(".settings-profile-name b").innerText();
  expect(nextModel).not.toEqual(previousModel);
  await next.click();
  await expect(activeModel).toHaveText(nextModel);
  await settings.getByRole("button", { name: "关闭设置" }).click();
  await page.getByRole("button", { name: "返回最近任务" }).click();

  await openModelSettings();
  await expect(activeModel).toHaveText(previousModel);
});

test("connector registration and the live ledger are available from home without demo actions", async ({ page }) => {
  const observed: string[] = [];
  let failObservations = false;
  await page.route("**/api/evolution/observations?*", (route) => {
    observed.push(route.request().method());
    return failObservations
      ? route.fulfill({ status: 503, json: { detail: "账本暂不可读" } })
      : route.fulfill({ json: {
          summary: { count: 1, fixture_count: 0 },
          observations: [{
            observation_id: "OBS-REVIEW-01", run_id: "RUN-REVIEW-01",
            topic: "跨仓库选题的来源覆盖", status: "completed", fixture_mode: false
          }]
        } });
  });
  await page.route("**/api/evolution/active", (route) => {
    observed.push(route.request().method());
    return route.fulfill({ json: { active: null } });
  });
  const externalRequests: string[] = [];
  page.on("request", (request) => {
    if (!["127.0.0.1", "localhost"].includes(new URL(request.url()).hostname)) externalRequests.push(request.url());
  });
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await settings.getByRole("button", { name: "插件与 MCP", exact: true }).click();
  await expect(settings.getByRole("switch")).toHaveCount(0);
  await settings.getByRole("button", { name: "管理连接描述" }).click();
  const drawer = page.getByRole("dialog", { name: "插件与 MCP" });
  await expect(drawer.getByRole("button", { name: /演练搜索|测试连接/ })).toHaveCount(0);
  await expect(drawer.getByRole("button", { name: "关闭插件面板" })).toBeFocused();
  await drawer.getByRole("combobox", { name: "预设", exact: true }).selectOption("local");
  await drawer.getByLabel("名称", { exact: true }).fill("本地科研工具测试记录");
  await drawer.getByRole("button", { name: "保存连接描述" }).click();
  await expect(drawer.getByText("本地科研工具测试记录", { exact: true })).toBeVisible();
  await drawer.getByRole("button", { name: "关闭插件面板" }).click();
  await settings.getByRole("button", { name: "自进化", exact: true }).click();
  const ledger = settings.getByRole("region", { name: "本地自进化账本" });
  await expect(ledger).toContainText("RUN-REVIEW-01");
  await expect(settings.getByRole("button", { name: /教学候选|回滚|批准/ })).toHaveCount(0);
  const beforeRefresh = observed.length;
  failObservations = true;
  await ledger.getByRole("button", { name: "刷新账本" }).click();
  await expect(ledger.getByRole("alert")).toContainText("读取反馈失败");
  await expect(ledger).toContainText("运行服务当前没有已启用的策略");
  await expect(ledger).not.toContainText("账本还没有反馈记录");
  expect(observed).toHaveLength(beforeRefresh + 2);
  expect(observed.every((method) => method === "GET")).toBe(true);
  expect(externalRequests.filter((url) => url.includes("github.com"))).toEqual([]);
});

test("the teaching session can approve a sample and roll back a sample candidate", async ({ page }) => {
  const externalRequests: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).hostname.endsWith("github.com")) externalRequests.push(request.url());
  });
  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: "教学回放", exact: true }).click();
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await settings.getByRole("button", { name: "插件与 MCP", exact: true }).click();
  const enable = settings.getByRole("switch", { name: "启用 GitHub MCP" });
  if (await enable.isVisible()) await enable.click();
  await settings.getByRole("button", { name: "演练 GitHub 搜索提议" }).click();
  const drawer = page.getByRole("dialog", { name: "插件与 MCP" });
  await drawer.getByRole("button", { name: "批准演练结果" }).click();
  const permission = page.getByRole("alertdialog");
  await expect(permission.getByRole("button", { name: "取消", exact: true })).toBeFocused();
  await permission.getByRole("button", { name: "允许本次" }).click();
  await expect(drawer.getByText(/2 repositories.*演示数据，未联网/)).toBeVisible();
  await drawer.getByRole("button", { name: "关闭插件面板" }).click();
  await settings.getByRole("button", { name: "自进化", exact: true }).click();
  await settings.getByRole("button", { name: "演练批准候选" }).click();
  await permission.getByRole("button", { name: "允许本次" }).click();
  await settings.getByRole("button", { name: "演练撤销并回滚" }).click();
  await expect(settings.getByText("演练状态：rolled_back", { exact: true })).toBeVisible();
  expect(externalRequests).toEqual([]);
});
