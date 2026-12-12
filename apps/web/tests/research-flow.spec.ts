import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import type { FlowIndex, ResearchSession, StageId, StageStatus, WorkingPaper } from "../src/adapters/researchFlowApi";

// Test fixtures only: these mocks prove interaction contracts, NOT scientific capability or real execution.
const ids: StageId[] = ["problem", "radar", "method", "experiment", "paper", "results"];
const labels = ["问题空间", "跨域技术", "方法跑通", "RQ 与实验", "全篇占位稿", "执行与填表"];
const pool = (prefix: string) => ({ role: prefix, query: `${prefix} fixture query`, source_count: 2, span_count: 4,
  sources: [{ source_id: `${prefix}:1`, title: `${prefix} 测试全文`, year: 2026, sections: ["Experiments"] }] });
const plan = {
  status: "prepared", plan_sha256: "c".repeat(64), plan_path: "fixture/execution-plan.json", executable_available: true, validation_mode: "static",
  command_preview: "python -m research_agent research-flow execute", warnings: ["测试执行计划，不会在测试中启动真实进程"],
  broker_command: { argv: ["python", "-m", "research_agent", "research-flow", "execute", "--plan", "fixture/plan.json"], cwd: "fixture/work-copy", timeout_sec: 60 }
};
const workingPaper: WorkingPaper = {
  phase: "pre_experiment", status: "awaiting_confirmation", paper_sha256: "d".repeat(64), submission_ready: false,
  sections: [{ id: "abstract", title: "摘要", text: "测试用预实验全文。结果尚待数据。", word_count: 60, budget_min: 50, budget_max: 100 },
    { id: "method", title: "方法", text: "固定方法实现与测量入口。<script>window.paperInjected = true</script>", word_count: 300, budget_min: 200, budget_max: 400 },
    { id: "experiments", title: "实验", text: "总体效果、机制诊断与消融按同一协议测量。", word_count: 400, budget_min: 300, budget_max: 500 }],
  tables: [{ table_id: "TABLE-RQ1", markdown: "| method | result |\n| baseline | {{RESULT:cell1}} |" }],
  slots: [{ slot_id: "slot1", token: "{{RESULT:cell1}}", metric: "score", method: "baseline", dataset: "fixture-data", rq_id: "RQ1", condition: "overall", unit: "ratio" }],
  figures: [{ figure_id: "figure1", kind: "schematic", svg: '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 120"><rect x="1" y="1" width="598" height="118" fill="#eef4ff"/><text x="30" y="60">Fixture method</text><script>window.paperInjected=true</script></svg>', caption: "测试方法示意图，不是实验结果" }],
  markdown: "# Test fixture\n<script>window.paperInjected = true</script>", layout: { target_pages: 6, language: "zh" }, audit: { ok: true, checks: { section_budgets: true } }
};
const stageCard = { label: "候选重排", purpose: "在固定预算内整合检索线索",
  inputs: ["候选列表"], outputs: ["重排列表"], constraints: ["固定预算"], status: "defined", sha256: "a".repeat(64) };
const artifacts: Record<StageId, object> = {
  problem: { frame: { schema_version: "generic-research-frame-0.1", status: "ready", fixture_mode: true,
    problem_space: { problems: [{ id: "P1", statement: "测试：如何在缺陷定位中整合测试变化？", problem_stage: "候选定位", evidence_refs: ["P:1:span1"], stage_card: stageCard }] },
    problem_evidence: [{ ref: "P:1:span1", source_id: "P:1", section: "Discussion", page: 4, text: "测试论文中的讨论原句。" }],
    source_pools: { problem: pool("P") }, warnings: ["测试数据"] }, literature_summary: { source_count: 2, span_count: 4 },
    repositories: [{ url: "https://example.org/fixture/baseline", source_ref: "P:1", role: "domain_baseline" }] },
  radar: { schema_version: "research-solution-space-0.1", status: "ready", fixture_mode: true, problem_id: "P1", problem_stage: "候选定位",
    stage_card: stageCard, retrieval_trace: { reused: [{ run_id: "RUN-INDEX", sha256: "e".repeat(64) }], supplement: "local", query: "budgeted reranking", gap: "覆盖补充机制" },
    source_pools: { problem: pool("P"), technology: pool("T"), overlap_source_ids: [] }, warnings: [],
    stage_index: [{ id: "TECH-01", name: "候选校准索引", input: "候选列表", output: "重排列表",
      mechanism: "通过对其他领域论文的机制归纳形成索引", evidence_refs: ["T:1:span2"] }],
    technical_combinations: [{ proposal_id: "S1", components: ["检索校准"], mechanism: "跨领域检索机制", adaptation: "映射到测试变化的候选定位阶段",
      implementation_steps: ["准备工作副本", "实现候选重排", "验证度量入口"], expected_observation: "待测量的定位差异", baselines: ["baseline"],
      problem_evidence_refs: ["P:1:span1"], technology_evidence_refs: ["T:1:span2"] }] },
  method: { execution_plan: plan },
  experiment: { matrix: { dimensions: ["overall", "diagnostic", "ablation"].map((kind, i) => ({ id: `RQ${i + 1}`, question: ["总体效果是否变化？", "哪个机制产生变化？", "移除组件后怎样？"][i], kind,
    count: i + 1, denominator: 4, frequency: (i + 1) / 4, paper_ids: [`paper-${i}`], evidence_refs: [`P:${i}:span`], reason: "模型归并后的测试维度", selected: true })) },
    plan_config: { methods: ["baseline", "proposed"], datasets: ["fixture-data"], metrics: [{ id: "score", unit: "ratio" }], seeds: [1, 2, 3], budget_seconds: 60 } },
  paper: workingPaper,
  results: { execution_plan: { ...plan, plan_sha256: "e".repeat(64) } }
};
function sessionAt(current: StageId = "problem", status?: StageStatus): ResearchSession {
  const position = ids.indexOf(current);
  const statuses: StageStatus[] = ["awaiting_confirmation", "ready", "needs_execution", "awaiting_confirmation", "awaiting_confirmation", "needs_execution"];
  const decisions: Record<string, unknown> = {};
  if (position > 0) decisions.problem = { checkpoint: "H1", object_id: "P1", content_sha256: "a".repeat(64), human_reason: "" };
  if (position > 1) decisions.plan = { checkpoint: "H2", object_id: "S1", content_sha256: "b".repeat(64), human_reason: "" };
  if (position > 3) decisions.rq = { checkpoint: "H4", object_id: "PLAN-1", content_sha256: "c".repeat(64), human_reason: "" };
  if (position > 4) decisions.paper = { checkpoint: "H5", object_id: "PAPER-1", content_sha256: workingPaper.paper_sha256, human_reason: "" };
  return { schema_version: "research-session-0.1", session_id: "FLOW-fixture-ui", domain: "测试领域：代码评审与缺陷定位", revision: position + 1,
    status: status ?? statuses[position], current_stage: current, updated_at: "2026-12-02T12:00:00Z",
    config: { source: "local", technology_source: "real", allow_network: false, max_sources: 8, repository_path: "fixture/repo" }, decisions,
    artifacts: [{ id: "artifact-1", name: "research-note.md", stage: "problem", url: "/ignored-untrusted-url", kind: "markdown" }], warnings: ["路由 mock 测试；不是实际研究"],
    stages: ids.map((id, i) => ({ id, label: labels[i], status: i < position ? "completed" : i === position ? status ?? statuses[i] : "pending",
      artifact: i <= position ? structuredClone(artifacts[id]) as Record<string, unknown> : null, error: "", attempt: i <= position ? 1 : 0 })) };
}
const capabilities: FlowIndex["capabilities"] = { local_corpus: true, real_corpus: true, network_sources: ["arxiv"], stages: ids.map((id, i) => ({ id, label: labels[i] })), project_label: "Fixture 测试项目" };
async function mockFlow(page: Page, initial: ResearchSession | null = null) {
  let session = initial;
  let failure = "";
  let conflict = false;
  let reads = 0;
  let readFailure = false;
  const posts: Array<{ action: string; expected_revision: number; payload: Record<string, unknown> }> = [];
  const creates: Record<string, unknown>[] = [];
  await page.route("**/api/**", (route) => route.fulfill({ status: 503, json: { detail: "Unconfigured test fixture API" } }));
  await page.route("**/api/research/flows**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.endsWith("/settings/executor")) return route.fulfill({ json: {
      backend: "command", command: ["python", "fixture-runner.py"], timeout_seconds: 600, allow_network: false
    } });
    if (path.endsWith("/artifacts/artifact-1")) return route.fulfill({ body: "# Test fixture artifact", contentType: "text/markdown", headers: { "Content-Disposition": "attachment; filename=research-note.md" } });
    if (path.endsWith("/artifacts/paper-2-pre-experiment-paper.pdf")) return route.fulfill({
      body: "%PDF-1.4\nFixture", contentType: "application/pdf",
      headers: { "Content-Disposition": "attachment; filename=pre-experiment-paper.pdf" }
    });
    if (path.endsWith("/artifacts/paper-2-pre-experiment-paper.tex")) return route.fulfill({
      body: "Fixture TeX source",
      headers: { "Content-Disposition": "attachment; filename=pre-experiment-paper.tex" }
    });
    if (path.endsWith("/actions")) {
      const post = route.request().postDataJSON(); posts.push(post);
      if (conflict) { conflict = false; session = { ...session!, revision: session!.revision + 1 }; return route.fulfill({ status: 409, json: { detail: "fixture revision conflict" } }); }
      if (failure) return route.fulfill({ status: 422, json: { detail: failure } });
      const previous = session!;
      if (post.action === "select_problem") session = sessionAt("radar");
      else if (post.action === "select_plan") {
        session = sessionAt("method", "needs_input");
        session.stages[2].artifact = { execution_plan: { ...plan, status: "needs_environment", executable_available: false } };
      }
      else if (post.action === "confirm_rqs") session = sessionAt("paper");
      else if (post.action === "confirm_paper") session = sessionAt("results");
      else if (post.action === "reopen_paper") session = sessionAt("paper");
      else if (post.action === "ingest_execution" && post.payload.purpose === "validation") session = sessionAt("experiment");
      else if (post.action === "ingest_execution") {
        session = sessionAt("results", "completed"); session.status = "completed";
        const filled = structuredClone(workingPaper); filled.status = "filled_unpublished"; filled.phase = "observational_working_draft";
        filled.slots[0].display = "0.42 ± 0.03"; filled.bindings = { source_paper_sha256: workingPaper.paper_sha256, receipt_sha256: "f".repeat(64) };
        session.stages[5].artifact = { paper: filled, receipt: { verified: true } };
      } else if (post.action === "revise") session = sessionAt(post.payload.from_stage);
      else if (post.action === "retry") session = sessionAt(previous.current_stage);
      session!.revision = previous.revision + 1;
      return route.fulfill({ json: session });
    }
    if (path === "/api/research/flows") {
      if (route.request().method() === "POST") {
        creates.push(route.request().postDataJSON()); session = sessionAt();
        return route.fulfill({ status: 202, json: session });
      }
      return route.fulfill({ json: { sessions: session ? [session] : [], capabilities } });
    }
    reads += 1;
    if (readFailure) return route.fulfill({ status: 503, json: { detail: "fixture disconnected" } });
    return route.fulfill({ status: session ? 200 : 404, json: session ?? { detail: "not found" } });
  });
  if (initial) await page.addInitScript((id) => localStorage.setItem("researchAgent.researchFlow.sessionId", id), initial.session_id);
  return { posts, creates, setConflict: () => { conflict = true; }, setFailure: (value: string) => { failure = value; }, setSession: (value: ResearchSession) => { session = value; }, reads: () => reads, setReadFailure: () => { readFailure = true; } };
}
async function mockBroker(page: Page, options: { process?: boolean; available?: boolean; corrupt?: boolean; fail?: boolean } = {}) {
  const executions: Record<string, unknown>[] = [];
  const planned: Record<string, unknown>[] = [];
  await page.addInitScript(() => localStorage.setItem("researchAgent.localBrokerUrl", "http://127.0.0.1:18973"));
  await page.route("http://127.0.0.1:18973/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    if (options.available === false) return route.fulfill({ status: 503, json: { detail: "fixture broker offline" } });
    if (path === "/api/status") return route.fulfill({ json: { root_name: "fixture-only", allow_process: options.process ?? true, allow_executables: ["python"], remote_allowed: false, limits: {}, boundary: "mock" } });
    if (path === "/api/command/plan") {
      const payload = route.request().postDataJSON(); planned.push(payload);
      return route.fulfill({ json: { plan_id: "broker-plan", plan_sha256: "a".repeat(64), kind: "command", payload: options.corrupt ? { ...payload, cwd: "other-root" } : payload, expires_in_sec: 600, boundary: "mock" } });
    }
    executions.push(route.request().postDataJSON());
    return route.fulfill({ json: { plan_id: "broker-plan", plan_sha256: "a".repeat(64), status: options.fail ? "failed" : "completed", returncode: options.fail ? 1 : 0, stderr: { text: options.fail ? "fixture validation failed" : "" }, human_reason: "fixture" } });
  });
  return { executions, planned };
}
async function start(page: Page) {
  await page.goto("/");
  await page.getByLabel("研究领域", { exact: true }).fill("测试领域：代码评审与缺陷定位");
  await page.getByRole("button", { name: "确认领域，开始研究" }).click();
  await expect(page.getByRole("heading", { name: "问题空间", exact: true })).toBeVisible();
}

test("six-stage model bindings reuse the saved M1 profile and save M2 independently", async ({ page }) => {
  await mockFlow(page);
  const bindings: Record<string, string> = { literature: "relay" };
  const snapshot = () => ({
    bindings, providers: [{ provider_id: "ds", kind: "anthropic", configured: true }],
    profiles: [{ profile_id: "relay", provider_id: "ds", label: "自定义中转", context_window: 64000, max_output_tokens: 4096 }],
    wired: { literature: { wired: true }, idea: { wired: true } }
  });
  await page.route("**/api/models", route => route.fulfill({ json: snapshot() }));
  await page.route("**/api/models/bindings", route => {
    const { module, profile_id } = route.request().postDataJSON();
    bindings[module] = profile_id;
    return route.fulfill({ json: snapshot() });
  });
  await page.goto("/");
  await page.getByRole("button", { name: "模型与环境设置" }).click();
  const panel = page.getByRole("region", { name: "运行服务的阶段绑定" });
  await expect(panel.locator(".model-binding-row .settings-state")).toHaveText(["M1", "M2", "M3", "M4", "M5", "M6"]);
  await expect(panel.getByRole("combobox")).toHaveCount(4);
  await expect(panel.getByLabel("问题空间的模型档案")).toHaveValue("relay");
  await panel.getByLabel("技术雷达与改进方案的模型档案").selectOption("relay");
  await panel.getByRole("button", { name: "保存技术雷达与改进方案绑定" }).click();
  await expect(panel.getByRole("status")).toContainText("技术雷达与改进方案已保存");
  expect(bindings).toEqual({ literature: "relay", idea: "relay" });
});

test("DSH installation settings are submitted independently of the domain repository", async ({ page }) => {
  const initial = sessionAt("method", "needs_input");
  initial.stages[2].artifact = { execution_plan: { ...plan, status: "needs_input" } };
  const mock = await mockFlow(page, initial);
  await mockBroker(page);
  const endpoint = "**/api/research/flows/settings/executor";
  let saved: Record<string, unknown> | null = null;
  await page.route("**/api/models", route => route.fulfill({ json: { profiles: [], providers: [], bindings: {} } }));
  await page.route(endpoint, route => {
    if (route.request().method() === "POST") saved = route.request().postDataJSON();
    return route.fulfill({ contentType: "application/json", body: JSON.stringify(saved) });
  });
  await page.route(endpoint + "/pick/entry", route => route.fulfill({ json: { path: "/opt/test-dsh/bin.js" } }));
  await page.route(endpoint + "/pick/workspace_root", route => route.fulfill({ json: { path: "/experiment-work" } }));
  await page.goto("/");
  await page.getByLabel("或本地仓库路径").fill("inputs/domain");
  await expect(page.getByRole("button", { name: "生成执行计划" })).toBeDisabled();
  await page.getByRole("button", { name: "去设置" }).click();
  await page.getByText("配置 M3 方法执行器", { exact: true }).click();
  await page.getByRole("textbox", { name: "DSH 或 Node 可执行文件", exact: true }).fill("node");
  await page.getByRole("button", { name: /选择DSH 的 JS 入口/ }).click();
  const workspaceRoot = page.getByRole("textbox", { name: "实验工作目录" });
  await expect(workspaceRoot).not.toBeEditable();
  await page.getByRole("button", { name: "选择目录…" }).click();
  await expect(workspaceRoot).toHaveValue("/experiment-work");
  await page.getByRole("textbox", { name: /DSH overlay/ }).fill("/opt/profile/test.yml");
  await page.getByRole("button", { name: "保存执行器" }).click();
  await expect.poll(() => saved).toMatchObject({
    backend: "dsh-headless", workspace_root: "/experiment-work",
    dsh: { executable: "node", entry: "/opt/test-dsh/bin.js", overlay: "/opt/profile/test.yml" }
  });
  await page.keyboard.press("Escape");
  await expect(page.getByText("新计划使用 dsh-headless · 600 秒")).toBeVisible();
  await page.getByRole("button", { name: "生成执行计划" }).click();
  await expect.poll(() => mock.posts.at(-1)?.payload).toEqual({ repository_path: "inputs/domain", repository_url: "" });
});

test("GitHub baseline refresh is scoped to the submitted plan", async ({ page }) => {
  const initial = sessionAt("method", "needs_input");
  initial.stages[2].artifact = { execution_plan: { ...plan, status: "needs_input" } };
  const mock = await mockFlow(page, initial);
  await page.route("**/api/research/flows/settings/executor", route => route.fulfill({ json: {
    backend: "command", command: ["python", "fixture-runner.py"], timeout_seconds: 600, allow_network: true
  } }));
  await page.goto("/");
  const url = "https://github.com/example/fixture";
  await page.getByLabel("原论文仓库 URL").fill(url);
  await page.getByLabel("刷新基线（重新从 GitHub 拉取）").check();
  await page.getByRole("button", { name: "生成执行计划" }).click();
  await expect.poll(() => mock.posts.at(-1)?.payload).toEqual({
    repository_path: "", repository_url: url, refresh_baseline: true
  });
  await page.getByText("修改原论文仓库", { exact: true }).click();
  await expect(page.getByLabel("刷新基线（重新从 GitHub 拉取）")).not.toBeChecked();
});

test("a fresh problem can be confirmed without a prior record or typed reason", async ({ page }) => {
  const mock = await mockFlow(page);
  await start(page);
  await page.getByRole("radio", { name: /如何在缺陷定位/ }).check();
  await expect(page.getByText("测试论文中的讨论原句。", { exact: true })).toBeVisible();
  await expect(page.getByText(/Discussion · 第 4 页/)).toBeVisible();
  await page.getByLabel("问题解决阶段").fill("候选重排");
  await page.getByRole("button", { name: "采用问题与阶段，搜索技术" }).click();
  await expect(page.getByRole("heading", { name: "跨域技术", exact: true })).toBeVisible();
  expect(mock.posts[0]).toMatchObject({ action: "select_problem", payload: { problem_stage: "候选重排" } });
  expect(mock.posts[0].payload).not.toHaveProperty("human_reason");
});

test("default six-step research completes with explicit fixture mocks, separate broker authorization and unpublished fill", async ({ page }) => {
  const mock = await mockFlow(page);
  const broker = await mockBroker(page);
  await start(page);
  expect(mock.creates[0]).toMatchObject({ source: "local", technology_source: "local", allow_network: false });
  await expect(page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button")).toHaveCount(6);
  await expect(page.getByRole("region", { name: "本阶段输入输出" })).toContainText("问题卡 + 解决阶段 + 文献 + 仓库线索");
  await expect(page.getByText(/确认记录 · H1/)).toHaveCount(0);
  await expect(page.getByRole("log", { name: "Agent 会话" })).toHaveCount(0);
  await page.getByRole("radio", { name: /如何在缺陷定位/ }).check();
  await page.getByLabel("问题解决阶段").fill("候选重排");
  await page.getByRole("button", { name: "采用问题与阶段，搜索技术" }).click();
  await expect(page.getByText("跨领域检索机制", { exact: true })).toBeVisible();
  await expect(page.getByText("在固定预算内整合检索线索", { exact: true })).toBeVisible();
  await page.getByText("本轮技术检索 · 复用 1 份索引 · 已补查", { exact: true }).click();
  await expect(page.getByText("RUN-INDEX", { exact: true })).toBeVisible();
  await expect(page.getByText("补查：budgeted reranking", { exact: true })).toBeVisible();
  await page.getByText("阶段技术索引（1）", { exact: true }).click();
  await expect(page.getByText("输入 候选列表 · 输出 重排列表", { exact: true })).toBeVisible();
  await page.getByRole("radio", { name: /检索校准/ }).check();
  await expect(page.getByLabel("方法执行器")).toHaveCount(0);
  await page.getByRole("button", { name: "采用方案，进入方法准备" }).click();
  await expect(page.getByRole("button", { name: "授权准备代码并静态验收" })).toBeDisabled();
  await expect(page.getByText("新计划使用 command · 600 秒")).toBeVisible();
  await page.getByRole("button", { name: "生成执行计划" }).click();
  await expect(page.getByRole("button", { name: "授权准备代码并静态验收" })).toBeEnabled();
  expect(broker.executions).toHaveLength(0);
  await page.getByRole("button", { name: "授权准备代码并静态验收" }).click();
  await expect(page.getByRole("heading", { name: "RQ 与实验", exact: true })).toBeVisible();
  await expect(page.getByRole("table").first()).toContainText("25.0%");
  await page.getByLabel("总体效果是否变化？", { exact: true }).uncheck();
  await expect(page.getByRole("button", { name: "确认 RQ 与安排，生成全篇占位稿" })).toBeDisabled();
  await page.getByLabel("总体效果是否变化？", { exact: true }).check();
  await page.getByRole("button", { name: "确认 RQ 与安排，生成全篇占位稿" }).click();
  await expect(page.getByRole("article", { name: "整稿预览" })).toContainText("固定方法实现");
  expect(await page.evaluate(() => (window as unknown as { paperInjected?: boolean }).paperInjected)).toBeUndefined();
  await expect(page.locator(".rf-paper img")).toHaveAttribute("src", /^data:image\/svg\+xml/);
  await page.getByText("添加确认备注（可选）", { exact: true }).click();
  await page.getByLabel("本次确认备注").fill("已核对占位稿、表格槽位与篇幅预算");
  await page.getByRole("button", { name: "确认论文与实验安排", exact: true }).click();
  await expect(page.getByRole("button", { name: "授权正式执行并填表" })).toBeEnabled();
  expect(broker.executions).toHaveLength(1);
  await page.getByRole("button", { name: "授权正式执行并填表" }).click();
  await expect(page.getByRole("heading", { name: "已填表，未发表" })).toBeVisible();
  await expect(page.getByRole("table").last()).toContainText("0.42 ± 0.03");
  expect(broker.executions).toHaveLength(2);
  expect(broker.planned[0]).toEqual(plan.broker_command);
  expect(broker.executions[0]).toMatchObject({ plan_id: "broker-plan", plan_sha256: "a".repeat(64) });
  expect(mock.posts.map((post) => post.action)).toEqual(["select_problem", "select_plan", "retry", "ingest_execution", "confirm_rqs", "confirm_paper", "ingest_execution"]);
  expect(mock.posts[1].payload).toEqual({ proposal_id: "S1" });
  expect(mock.posts[2].payload).toEqual({ repository_path: "fixture/repo", repository_url: "" });
  expect(mock.posts[5].payload).toEqual({ paper_sha256: workingPaper.paper_sha256, human_reason: "已核对占位稿、表格槽位与篇幅预算" });
  expect(mock.posts.map((post) => post.expected_revision)).toEqual([1, 2, 3, 4, 5, 6, 7]);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载 research-note.md" }).click();
  expect((await download).suggestedFilename()).toBe("research-note.md");
  await page.reload();
  await expect(page.getByRole("heading", { name: "已填表，未发表" })).toBeVisible();
  expect(broker.executions).toHaveLength(2);
});

test("new flow has no silent fixture fallback, network consent is explicit and settings need no legacy session", async ({ page }) => {
  const mock = await mockFlow(page);
  await page.goto("/");
  await page.getByLabel("研究领域", { exact: true }).fill("测试研究");
  await expect(page.getByLabel("领域文献来源")).toBeHidden();
  await expect(page.getByRole("button", { name: "确认领域，开始研究" })).toBeEnabled();
  await page.getByText("文献与技术来源", { exact: false }).click();
  await page.getByLabel("领域文献来源").selectOption("fixture");
  await expect(page.getByRole("alert")).toContainText("两类来源须同时选择演练语料");
  await expect(page.getByRole("button", { name: "确认领域，开始研究" })).toBeDisabled();
  await page.getByLabel("领域文献来源").selectOption("arxiv");
  await expect(page.getByRole("button", { name: "确认领域，开始研究" })).toBeDisabled();
  await page.getByLabel("允许为本研究访问 arXiv 获取文献").check();
  await page.getByRole("button", { name: "确认领域，开始研究" }).click();
  await expect.poll(() => mock.creates.length).toBe(1);
  expect(mock.creates[0]).toMatchObject({ source: "arxiv", allow_network: true, allow_publication_lookup: true });
  await expect(page.getByRole("heading", { name: "问题空间", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "模型与环境设置" }).click();
  await expect(page.getByRole("dialog", { name: "设置", exact: true })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog", { name: "设置", exact: true })).toBeHidden();
  await expect(page.getByRole("button", { name: "模型与环境设置" })).toBeFocused();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toHaveCount(0);
});

test("without configured corpora the empty state requires a real source or explicit fixture choice", async ({ page }) => {
  await mockFlow(page);
  await page.route("**/api/research/flows", (route) => route.fulfill({ json: { sessions: [], capabilities: { ...capabilities, local_corpus: false, real_corpus: false } } }));
  await page.goto("/");
  await expect(page.getByLabel("领域文献来源")).toHaveValue("");
  await expect(page.getByLabel("跨域技术来源")).toHaveValue("");
  await page.getByLabel("研究领域", { exact: true }).fill("测试领域");
  await expect(page.getByRole("button", { name: "确认领域，开始研究" })).toBeDisabled();
  await expect(page.getByText(/尚未配置本地或真实语料/)).toBeVisible();
  await page.getByLabel("领域文献来源").selectOption("fixture");
  await page.getByLabel("跨域技术来源").selectOption("fixture");
  await expect(page.getByText("当前已选择 fixture 演练；产生的材料不能作为真实科研结果。", { exact: true })).toBeVisible();
});

test("stale execution decision is refreshed before any broker plan or process", async ({ page }) => {
  const initial = sessionAt("method");
  const mock = await mockFlow(page, initial);
  const broker = await mockBroker(page);
  await page.goto("/");
  await expect(page.getByRole("button", { name: "授权准备代码并静态验收" })).toBeEnabled();
  mock.setSession({ ...initial, revision: initial.revision + 1 });
  await page.getByRole("button", { name: "授权准备代码并静态验收" }).click();
  await expect(page.getByRole("alert")).toContainText("研究版本已变化");
  expect(broker.planned).toHaveLength(0);
  expect(broker.executions).toHaveLength(0);
  expect(mock.posts).toHaveLength(0);
});

test("unavailable research service remains an honest error with recovery, never a demo", async ({ page }) => {
  await page.route("**/api/research/flows", (route) => route.fulfill({ status: 503, json: { detail: "fixture unavailable" } }));
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("研究服务未连接或不可用");
  await expect(page.getByRole("button", { name: "确认领域，开始研究" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "重新连接研究服务" })).toBeVisible();
});

test("409 refresh keeps edited problem stage, never blindly retries", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt());
  await page.goto("/");
  await page.getByRole("radio", { name: /如何在缺陷定位/ }).check();
  await page.getByLabel("问题解决阶段").fill("保留我编辑的环节");
  mock.setConflict();
  await page.getByRole("button", { name: "采用问题与阶段，搜索技术" }).click();
  await expect(page.getByRole("alert")).toContainText("你的表单草稿已保留");
  await expect(page.getByLabel("问题解决阶段")).toHaveValue("保留我编辑的环节");
  expect(mock.posts).toHaveLength(1);
  await page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button", { name: /全篇占位稿/ }).click();
  await page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button", { name: /问题空间/ }).click();
  await expect(page.getByLabel("问题解决阶段")).toHaveValue("保留我编辑的环节");
  await page.getByRole("button", { name: "采用问题与阶段，搜索技术" }).click();
  await expect(page.getByRole("heading", { name: "跨域技术", exact: true })).toBeVisible();
  expect(mock.posts[1]).toMatchObject({ expected_revision: 2, payload: { problem_stage: "保留我编辑的环节" } });
});

test("changed RQ identities preserve form drafts but require explicit removal of stale selections", async ({ page }) => {
  const initial = sessionAt("experiment");
  const mock = await mockFlow(page, initial);
  await page.goto("/");
  await page.getByText("调整实验参数与论文语言", { exact: false }).click();
  await page.getByLabel("比较方法（逗号分隔）").fill("baseline, preserved-method");
  const changed = structuredClone(initial);
  const matrix = changed.stages[3].artifact!.matrix as { dimensions: Array<{ id: string }> };
  matrix.dimensions[0].id = "RQ-new";
  mock.setSession(changed); mock.setConflict();
  await page.getByRole("button", { name: "确认 RQ 与安排，生成全篇占位稿" }).click();
  await expect(page.getByRole("alert")).toContainText("409");
  await expect(page.getByLabel("比较方法（逗号分隔）")).toHaveValue("baseline, preserved-method");
  await expect(page.getByRole("button", { name: "确认 RQ 与安排，生成全篇占位稿" })).toBeDisabled();
  await page.getByRole("button", { name: "移除已失效的选择" }).click();
  await page.getByLabel("总体效果是否变化？", { exact: true }).check();
  await expect(page.getByRole("button", { name: "确认 RQ 与安排，生成全篇占位稿" })).toBeEnabled();
  expect(mock.posts).toHaveLength(1);
});

test("source failure and unmet inputs do not unlock downstream tasks; retry stays scoped", async ({ page }) => {
  const initial = sessionAt("problem", "failed"); initial.stages[0].error = "没有领域全文，来源读取失败"; initial.stages[0].artifact = null;
  const mock = await mockFlow(page, initial);
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("没有领域全文");
  await page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button", { name: /全篇占位稿/ }).click();
  await expect(page.getByText("下一步：先完成上游任务；本步尚未开始。", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "确认论文与实验安排", exact: true })).toHaveCount(0);
  await page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button", { name: /问题空间/ }).click();
  await page.getByRole("button", { name: "重试当前步骤" }).click();
  await expect(page.getByRole("radio", { name: /如何在缺陷定位/ })).toBeVisible();
  expect(mock.posts).toEqual([{ action: "retry", expected_revision: 1, payload: {} }]);
});

test("return to an upstream stage explicitly invalidates descendants and preserves artifacts", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt("paper"));
  await page.goto("/");
  await page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button", { name: /问题空间/ }).click();
  await page.getByRole("button", { name: "返回修改此步" }).click();
  await expect(page.getByText(/历史产物仍可下载/)).toBeVisible();
  expect(mock.posts).toHaveLength(0);
  await page.getByLabel("研究领域", { exact: true }).fill("更新后的研究领域");
  await page.getByLabel("修改意见（可选）").fill("优先纳入具有真实复现记录的研究");
  await page.getByRole("button", { name: "按修改重新运行" }).click();
  await expect(page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button", { name: /全篇占位稿/ })).toContainText("等待上游");
  expect(mock.posts[0]).toMatchObject({ action: "revise", payload: { from_stage: "problem", domain: "更新后的研究领域", feedback: "优先纳入具有真实复现记录的研究" } });
  await expect(page.getByRole("button", { name: "下载 research-note.md" })).toBeVisible();
});

for (const state of ["offline", "disabled", "missing-tool"] as const) {
  test(`execution blocks safely with ${state}`, async ({ page }) => {
    const initial = sessionAt("method");
    if (state === "missing-tool") (initial.stages[2].artifact!.execution_plan as typeof plan).executable_available = false;
    await mockFlow(page, initial);
    const broker = await mockBroker(page, { available: state !== "offline", process: state !== "disabled" });
    await page.goto("/");
    await expect(page.getByText(state === "offline" ? /broker 未连接/ : state === "disabled" ? /已连接 · 未开启进程执行/ : /执行器不可用或未安装/)).toBeVisible();
    await expect(page.getByRole("button", { name: "授权准备代码并静态验收" })).toBeDisabled();
    expect(broker.executions).toHaveLength(0);
  });
}

test("a blocked method plan cannot reach the broker even when its executable exists", async ({ page }) => {
  const initial = sessionAt("method", "needs_input");
  initial.stages[2].artifact = { execution_plan: { ...plan, status: "needs_input" } };
  await mockFlow(page, initial);
  const broker = await mockBroker(page);
  await page.goto("/");
  await expect(page.getByLabel("原论文仓库 URL")).toBeVisible();
  await expect(page.getByRole("button", { name: "授权准备代码并静态验收" })).toBeDisabled();
  expect(broker.planned).toHaveLength(0);
  expect(broker.executions).toHaveLength(0);
});

test("upstream panel lists the active attempt while historical outputs remain available", async ({ page }) => {
  const initial = sessionAt("radar");
  initial.stages[0].attempt = 2;
  initial.artifacts = [
    { id: "problem-1-older.json", name: "older.json", stage: "problem", url: "", kind: "json" },
    { id: "problem-2-current.json", name: "current.json", stage: "problem", url: "", kind: "json" }
  ];
  await mockFlow(page, initial);
  await page.goto("/");
  const panel = page.getByRole("region", { name: "本阶段输入输出" });
  await panel.getByText("本次使用的上游产物", { exact: true }).click();
  await expect(panel.getByText("current.json", { exact: true })).toBeVisible();
  await expect(panel.getByText("older.json", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "下载 older.json", exact: true })).toBeVisible();
});

for (const failure of ["changed-plan", "process-failed"] as const) {
  test(`broker ${failure} cannot ingest evidence or advance the research`, async ({ page }) => {
    const mock = await mockFlow(page, sessionAt("method"));
    const broker = await mockBroker(page, { corrupt: failure === "changed-plan", fail: failure === "process-failed" });
    await page.goto("/");
    await page.getByRole("button", { name: "授权准备代码并静态验收" }).click();
    await expect(page.getByRole("alert")).toContainText(failure === "changed-plan" ? "不一致或已过期" : "执行未成功");
    expect(mock.posts).toHaveLength(0);
    expect(broker.executions).toHaveLength(failure === "changed-plan" ? 0 : 1);
    await expect(page.getByRole("heading", { name: "方法跑通", exact: true })).toBeVisible();
  });
}

test("M6 shows the failed attempt and prepares external data without authorizing execution", async ({ page }) => {
  const session = sessionAt("results");
  session.stages[5].artifact = { execution_plan: { ...plan, execution_error: "train split not found",
    data_input: { dataset_id: "coraza_shadow_replay_v1", directory: "", required_files: ["train.jsonl", "holdout.jsonl"],
      missing_files: ["train.jsonl", "holdout.jsonl"] } } };
  const mock = await mockFlow(page, session);
  const broker = await mockBroker(page);
  await page.goto("/");
  await expect(page.getByRole("alert")).toContainText("train split not found");
  await expect(page.getByRole("button", { name: "授权正式执行并填表" })).toBeDisabled();
  await expect(page.getByText("缺少或为空：train.jsonl、holdout.jsonl")).toBeVisible();
  await page.getByLabel("外部数据目录").fill("C:/study/offline");
  await page.getByRole("button", { name: "检查数据并准备计划" }).click();
  await expect.poll(() => mock.posts.length).toBe(1);
  expect(mock.posts[0]).toMatchObject({ action: "retry", payload: { data_directory: "C:/study/offline" } });
  expect(broker.executions).toHaveLength(0);
});

test("reopen paper keeps the draft without running the broker or rewriting", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt("results"));
  const broker = await mockBroker(page);
  await page.goto("/");
  const reopen = page.getByRole("button", { name: "返回论文并保留当前稿" });
  page.once("dialog", dialog => dialog.dismiss());
  await reopen.click();
  expect(mock.posts).toHaveLength(0);
  page.once("dialog", dialog => dialog.accept());
  await reopen.click();
  await expect(page.getByRole("button", { name: "确认论文与实验安排", exact: true })).toBeVisible();
  expect(mock.posts.map(post => post.action)).toEqual(["reopen_paper"]);
  expect(broker.executions).toHaveLength(0);
});

test("refresh recovery can verify an existing receipt without executing again", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt("method"));
  const broker = await mockBroker(page);
  await page.goto("/");
  await page.getByRole("button", { name: "核对执行回执", exact: true }).click();
  await expect(page.getByRole("heading", { name: "RQ 与实验", exact: true })).toBeVisible();
  expect(broker.executions).toHaveLength(0);
  expect(mock.posts[0]).toMatchObject({ action: "ingest_execution", payload: { purpose: "validation" } });
});

test("server validation errors keep RQ selections and expose an honest recovery", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt("experiment")); mock.setFailure("missing dataset fixture-data");
  await page.goto("/");
  await page.getByText("调整实验参数与论文语言", { exact: false }).click();
  await page.getByLabel("比较方法（逗号分隔）").fill("baseline, user-edited-method");
  await page.getByRole("button", { name: "确认 RQ 与安排，生成全篇占位稿" }).click();
  await expect(page.getByRole("alert")).toContainText("missing dataset");
  await expect(page.getByLabel("比较方法（逗号分隔）")).toHaveValue("baseline, user-edited-method");
  await expect(page.getByRole("heading", { name: "RQ 与实验", exact: true })).toBeVisible();
});

test("RQ counts stay visible while an incomplete design blocks the paper", async ({ page }) => {
  const initial = sessionAt("experiment");
  const matrix = initial.stages[3].artifact!.matrix as { dimensions: Array<Record<string, unknown>> };
  Object.assign(matrix.dimensions[1], {
    design_status: "needs_design",
    design_gaps: [{ code: "diagnostic_requires_variation", detail: "Harness 只提供一种条件" }]
  });
  const mock = await mockFlow(page, initial);
  await page.goto("/");
  await expect(page.getByRole("table").first()).toContainText("50.0%");
  await expect(page.getByRole("table").first()).toContainText("Harness 只提供一种条件");
  await expect(page.getByRole("button", { name: "确认 RQ 与安排，生成全篇占位稿" })).toBeDisabled();
  expect(mock.posts).toHaveLength(0);
});

test("the paper review can revise page and section budgets without submitting confirmation", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt("paper"));
  await page.goto("/");
  await page.getByText("调整篇幅预算", { exact: true }).click();
  await page.getByLabel("目标总页数").fill("7");
  await page.getByLabel("摘要最高字词数").fill("95");
  await page.getByRole("button", { name: "按新预算重新生成占位稿" }).click();
  await expect.poll(() => mock.posts).toEqual([{
    action: "revise", expected_revision: 5,
    payload: { from_stage: "paper", layout: { target_pages: 7, profile_id: "meeting_6p", section_budgets: { abstract: { min: 50, max: 95 } } } }
  }]);
});

test("completed RQ review uses the confirmed artifact, and paper download targets the current attempt", async ({ page }) => {
  const initial = sessionAt("paper");
  initial.stages[4].attempt = 2;
  initial.artifacts.push(
    { id: "experiment-1-experiment-plan.json", name: "experiment-plan.json", stage: "experiment", url: "", kind: "json" },
    { id: "paper-1-pre-experiment-paper.tex", name: "pre-experiment-paper.tex", stage: "paper", url: "", kind: "latex" },
    { id: "paper-2-pre-experiment-paper.tex", name: "pre-experiment-paper.tex", stage: "paper", url: "", kind: "latex" },
    { id: "paper-2-pre-experiment-paper.pdf", name: "pre-experiment-paper.pdf", stage: "paper", url: "", kind: "pdf" }
  );
  const mock = await mockFlow(page, initial);
  await page.goto("/");
  await page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button", { name: /RQ 与实验/ }).click();
  await expect(page.getByRole("button", { name: "下载已确认的实验计划", exact: true })).toBeVisible();
  await expect(page.getByRole("checkbox", { name: "总体效果是否变化？", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "返回当前步骤", exact: true }).click();
  await expect(page.getByRole("heading", { name: "全篇占位稿", exact: true })).toBeFocused();
  await page.getByRole("link", { name: "前往确认区", exact: true }).click();
  await expect(page).toHaveURL(/#rf-paper-confirm$/);
  await expect(page.getByRole("button", { name: "确认论文与实验安排", exact: true })).toBeInViewport();
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载当前 LaTeX 稿", exact: true }).click();
  expect((await downloadPromise).suggestedFilename()).toBe("pre-experiment-paper.tex");
  const pdfDownload = page.waitForEvent("download");
  await page.getByRole("button", { name: "下载当前 PDF 稿", exact: true }).click();
  expect((await pdfDownload).suggestedFilename()).toBe("pre-experiment-paper.pdf");
  expect(mock.posts).toHaveLength(0);
});

test("running state polls only until a transport error; manual refresh is visible", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt("problem", "running"));
  await page.clock.install();
  await page.goto("/");
  await expect(page.getByText("服务端正在处理；完成后自动更新。无需再次确认或提交。", { exact: true })).toBeVisible();
  const before = mock.reads(); mock.setReadFailure();
  await page.clock.runFor(2000);
  await expect(page.getByText(/自动刷新已停止/)).toBeVisible();
  await page.clock.runFor(20000);
  expect(mock.reads()).toBe(before + 1);
  await expect(page.getByRole("button", { name: "刷新状态", exact: true })).toBeVisible();
});

test("M2 progress shows a pending call, its reply after polling, and retry history after refresh", async ({ page }) => {
  const initial = sessionAt("radar", "running");
  const stage = initial.stages[1];
  const at = new Date().toISOString();
  stage.attempt = 2;
  stage.artifact = null;
  stage.activity = [
    { attempt: 1, status: "needs_input", error: "未取得可用全文", events: [{ label: "执行主查询", at }] },
    { attempt: 2, status: "running", events: [
      { label: "执行备用查询", detail: "interrupted time series", at },
      { label: "从已读文献提取技术", task: "提取文献中的方法", inputs: ["Paper A"], model: "test-model", at }
    ] }
  ];
  const mock = await mockFlow(page, initial);
  await page.goto("/");
  const panel = page.getByRole("region", { name: "M2 执行进度" });
  const latest = panel.locator(":scope > div").first();
  await expect(latest.getByRole("status")).toContainText("等待模型回复");
  await latest.getByText(/查看执行记录与模型回复/).click();
  await expect(latest.getByText("interrupted time series")).toBeVisible();
  await latest.getByText("模型任务与回复").click();
  await expect(latest.getByText(/Paper A/)).toBeVisible();
  const finished = structuredClone(initial);
  finished.status = "waiting";
  finished.stages[1].status = "ready";
  const attempt = finished.stages[1].activity![1];
  attempt.status = "completed";
  attempt.events[1].reply = '{"name":"技术 A"}';
  mock.setSession(finished);
  await expect(latest.getByText(/"技术 A"/)).toBeVisible();
  await expect(latest.getByRole("status")).toContainText("已完成");
  await page.reload();
  const older = panel.locator(":scope > div").nth(1);
  await older.getByText(/查看执行记录与模型回复/).click();
  await expect(older.getByText("未取得可用全文")).toBeVisible();
  await expect(latest.getByRole("status")).toContainText("第 2 次");
});

test("background progress keeps the stage under review selected", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt("radar", "running"));
  await page.clock.install();
  await page.goto("/");
  const steps = page.getByRole("navigation", { name: "研究六步骤" });
  await steps.getByRole("button", { name: /问题空间/ }).click();
  mock.setSession(sessionAt("method"));
  await page.clock.runFor(2000);
  await expect(steps.getByRole("button", { name: /跨域技术/ })).toContainText("已完成");
  await expect(page.getByRole("heading", { name: "问题空间", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "返回当前步骤" }).click();
  await expect(page.getByRole("heading", { name: "方法跑通", exact: true })).toBeFocused();
});

test("host-model pause never auto-answers or auto-retries", async ({ page }) => {
  const initial = sessionAt("problem", "needs_model"); initial.stages[0].artifact = null;
  initial.pending_host_model = { turn_id: "MT-fixture", status: "pending_host_model", next_action: "respond then retry" };
  const mock = await mockFlow(page, initial);
  await page.goto("/");
  await expect(page.getByRole("button", { name: "打开宿主模型答卷", exact: true })).toBeVisible();
  await expect(page.getByText(/MT-fixture/)).toBeVisible();
  expect(mock.posts).toHaveLength(0);
});

test("narrow default workspace is keyboard accessible and uses actual advanced navigation", async ({ page }) => {
  await mockFlow(page);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "你想研究什么？" })).toBeVisible();
  await page.getByLabel("研究领域", { exact: true }).focus();
  await page.keyboard.type("fixture keyboard research");
  await expect(page.getByLabel("研究领域", { exact: true })).toHaveValue("fixture keyboard research");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await expect(page.getByRole("button", { name: "确认领域，开始研究" })).toHaveCSS("background-color", "rgb(32, 88, 64)");
  await expect(page.getByRole("button", { name: "确认领域，开始研究" })).toHaveCSS("color", "rgb(255, 255, 255)");
  await page.screenshot({ path: "test-results/research-flow/narrow-new.png", fullPage: true });
  await page.getByRole("link", { name: "高级工具", exact: true }).click();
  await expect(page).toHaveURL(/view=advanced/);
  await expect(page.getByLabel("新会话输入")).toBeVisible();
  await page.getByRole("link", { name: "返回六步研究" }).click();
  await expect(page.getByRole("heading", { name: "你想研究什么？" })).toBeVisible();
});

test("narrow RQ table and paper preview scroll locally without overflowing the app", async ({ page }) => {
  const mock = await mockFlow(page, sessionAt("experiment"));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.getByRole("table")).toContainText("总体效果是否变化");
  const mobileSteps = page.getByRole("navigation", { name: "研究六步骤" });
  await expect(mobileSteps.getByText(/^输入：/).first()).toBeHidden();
  await expect(page.getByRole("region", { name: "本阶段输入输出" })).toContainText("已验收的方法");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: "test-results/research-flow/narrow-rq.png", fullPage: true });
  mock.setSession(sessionAt("paper"));
  await page.getByRole("button", { name: "刷新状态", exact: true }).click();
  await page.getByRole("navigation", { name: "研究六步骤" }).getByRole("button", { name: /全篇占位稿/ }).click();
  await expect(page.getByRole("article", { name: "整稿预览" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.locator(".rf-scroll").evaluate((scroll) => { scroll.scrollTop = 0; });
  const geometry = await page.locator(".rf-review-grid").evaluate((grid) => {
    const navigation = grid.querySelector("nav")!.getBoundingClientRect();
    const stage = grid.querySelector(".rf-review-stage")!.getBoundingClientRect();
    return { leftOfStage: navigation.right < stage.left, aligned: Math.abs(navigation.top - stage.top) < 1 };
  });
  expect(geometry.leftOfStage).toBe(true);
  expect(geometry.aligned).toBe(true);
  await page.screenshot({ path: "test-results/research-flow/desktop-paper.png", fullPage: true });
});
