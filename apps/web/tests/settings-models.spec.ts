import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";

type Binding = { module: string; profile_id: string };

function fixtureRegistry() {
  const bindings: Record<string, string> = { literature: "profile-a", idea: "profile-a" };
  const providers = [{
    provider_id: "fixture", label: "测试供应商", configured: true,
    key_source: "env", api_key_env: "FIXTURE_API_KEY"
  }];
  const profiles = ["a", "b"].map((id) => ({
    profile_id: `profile-${id}`, label: `测试档案 ${id}`, model: id, provider_id: "fixture"
  }));
  const modules = ["literature", "idea", "experiment", "paper", "judge"];
  const readiness = () => ({
    production_ready: false,
    blocking: ["paper: no model profile binding"],
    warnings: [],
    modules: Object.fromEntries(modules.map((id) => [id, {
      wired: true, bound_profile: bindings[id] ?? "",
      key_configured: Boolean(bindings[id])
    }]))
  });
  const snapshot = () => ({
    bindings, providers, profiles,
    wired: Object.fromEntries(modules.map((id) => [id, { wired: true }])),
    readiness: readiness()
  });
  return { bindings, providers, profiles, snapshot, readiness };
}

function settings(page: Page) {
  return page.getByRole("dialog", { name: "设置", exact: true });
}

async function openModels(page: Page) {
  await page.getByRole("button", { name: "打开设置", exact: true }).click();
  await settings(page).getByRole("navigation").getByRole("button", { name: "模型设置", exact: true }).click();
}

test("stage saves preserve other drafts through a refusal and a failed refresh", async ({ page }) => {
  const registry = fixtureRegistry();
  const writes: Binding[] = [];
  let failLoad = false;
  let rejectIdea = true;
  await page.route("**/api/models", (route) => failLoad
    ? route.fulfill({ status: 503, json: { detail: "暂时离线" } })
    : route.fulfill({ json: registry.snapshot() }));
  await page.route("**/api/models/bindings", (route) => {
    const input = route.request().postDataJSON() as Binding;
    writes.push(input);
    if (input.module === "idea" && rejectIdea) {
      return route.fulfill({ status: 422, json: { detail: "测试绑定拒绝" } });
    }
    registry.bindings[input.module] = input.profile_id;
    return route.fulfill({ json: registry.snapshot() });
  });
  await page.route("**/api/health", (route) => route.fulfill({ json: {
    status: "ok", service: "research-agent-runtime", research_mode: "test",
    production_ready: false, model_readiness: registry.readiness()
  } }));

  await page.goto("/?view=advanced");
  await page.getByRole("textbox", { name: "新会话输入" }).fill("核对实际运行阶段模型");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await page.getByRole("button", { name: "核对研究说明并选择来源" }).click();
  const bindingsDetails = page.locator(".run-model-bindings");
  await bindingsDetails.getByText("查看运行服务的模型绑定", { exact: true }).click();
  await expect(bindingsDetails).toContainText("profile-a · 密钥已配置");

  await page.getByRole("button", { name: "打开模型设置", exact: true }).click();
  const bindings = settings(page).getByRole("region", { name: "运行服务的阶段绑定" });
  const literature = bindings.getByRole("combobox", { name: "问题空间的模型档案" });
  const idea = bindings.getByRole("combobox", { name: "技术雷达与改进方案的模型档案" });
  const saveIdea = bindings.getByRole("button", { name: "保存技术雷达与改进方案绑定" });
  await literature.selectOption("profile-b");
  await idea.selectOption("profile-b");
  await bindings.getByRole("button", { name: "保存问题空间绑定" }).click();
  await expect(bindings.getByRole("status")).toContainText("问题空间已保存为「测试档案 b」");
  await expect(idea).toHaveValue("profile-b");
  await saveIdea.click();
  await expect(bindings.getByRole("alert")).toContainText("测试绑定拒绝");
  await expect(idea).toHaveValue("profile-b");
  await expect(bindings.locator(".model-binding-row").filter({ hasText: "技术雷达与改进方案" })).toContainText("已保存 测试档案 a");

  failLoad = true;
  const reload = bindings.getByRole("button", { name: "重新读取" });
  await reload.click();
  await expect(bindings).toContainText("以下是上次读取的配置");
  await expect(saveIdea).toBeDisabled();
  failLoad = false;
  rejectIdea = false;
  await reload.click();
  await expect(saveIdea).toBeEnabled();
  await saveIdea.click();
  await expect(bindings.getByRole("status")).toContainText("技术雷达与改进方案已保存为「测试档案 b」");
  await settings(page).getByRole("button", { name: "关闭设置" }).click();
  await expect(bindingsDetails).toContainText("profile-b · 密钥已配置");
  expect(writes).toEqual([
    { module: "literature", profile_id: "profile-b" },
    { module: "idea", profile_id: "profile-b" },
    { module: "idea", profile_id: "profile-b" }
  ]);
});

test("a failed profile sync can retry without duplicating the local profile", async ({ page }) => {
  const registry = fixtureRegistry();
  let rejectProfile = true;
  const receivedProfileIds: string[] = [];
  const calls: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).pathname === "/api/models/probe") calls.push(request.url());
  });
  await page.route("**/api/models", (route) => route.fulfill({ json: registry.snapshot() }));
  await page.route("**/api/models/providers", (route) => {
    const body = route.request().postDataJSON();
    expect(body).not.toHaveProperty("api_key");
    return route.fulfill({ json: registry.snapshot() });
  });
  await page.route("**/api/models/profiles", (route) => {
    const body = route.request().postDataJSON() as (typeof registry.profiles)[number];
    receivedProfileIds.push(body.profile_id);
    if (rejectProfile) return route.fulfill({ status: 503, json: { detail: "临时失败" } });
    registry.profiles.push(body);
    return route.fulfill({ json: registry.snapshot() });
  });
  await page.goto("/?view=advanced");
  await openModels(page);
  const providers = settings(page).locator(".model-provider-card");
  await providers.getByRole("button", { name: "添加模型", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "添加模型", exact: true });
  const modelId = dialog.getByRole("textbox", { name: "模型 ID", exact: true });
  await expect(modelId).toBeFocused();
  await modelId.fill("fixture-no-network-model");
  await dialog.getByRole("textbox", { name: "显示名称" }).fill("隔离测试档案");
  await dialog.getByRole("button", { name: "保存模型", exact: true }).click();
  await expect(providers.getByRole("status")).toContainText("已保存在浏览器，同步到运行服务失败");
  rejectProfile = false;
  await providers.getByRole("button", { name: "同步 隔离测试档案 到运行服务" }).click();
  await expect(providers.getByRole("status")).toContainText("已同步到运行服务");
  const literature = settings(page).getByRole("combobox", { name: "问题空间的模型档案" });
  await expect(literature.getByRole("option", { name: /隔离测试档案/ })).toHaveCount(1);
  expect(receivedProfileIds).toHaveLength(2);
  expect(new Set(receivedProfileIds).size).toBe(1);
  expect(calls).toEqual([]);
});

test("writing and clearing a session key use service receipts without retaining the key", async ({ page }) => {
  const registry = fixtureRegistry();
  const writes: string[] = [];
  const testValue = "isolated-placeholder-key-for-test";
  await page.route("**/api/models", (route) => route.fulfill({ json: registry.snapshot() }));
  await page.route("**/api/models/providers/fixture/key", (route) => {
    const method = route.request().method();
    writes.push(method);
    if (method === "POST") expect(route.request().postDataJSON()).toEqual({ api_key: testValue });
    registry.providers[0].key_source = method === "POST" ? "session" : "env";
    return route.fulfill({ json: registry.snapshot() });
  });
  await page.goto("/?view=advanced");
  await openModels(page);
  const bindings = settings(page).getByRole("region", { name: "运行服务的阶段绑定" });
  const key = bindings.getByLabel("测试供应商 API key");
  await key.fill(testValue);
  await bindings.getByRole("button", { name: "写入", exact: true }).click();
  await expect(key).toHaveValue("");
  await expect(bindings.getByRole("status")).toContainText("会话密钥已写入运行服务");
  await bindings.getByRole("button", { name: "清除", exact: true }).click();
  await expect(bindings.getByRole("status")).toContainText("当前使用环境变量");
  expect(await page.evaluate((secret) => JSON.stringify(localStorage).includes(secret), testValue)).toBe(false);
  expect(writes).toEqual(["POST", "DELETE"]);
});
