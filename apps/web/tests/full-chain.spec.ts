import { expect, test } from "@playwright/test";
import type { Page } from "@playwright/test";
import type { FrameSourceJob, ResearchFrame, SolutionSpaceResult } from "../src/adapters/runtimeApi";

test("no-API conversation compiles a candidate and completes the research chain", async ({ page }) => {
  await page.addInitScript(() => localStorage.clear());
  let jobId = "";
  page.on("response", async (response) => {
    if (response.request().method() === "POST" && new URL(response.url()).pathname === "/api/runs") {
      const body = await response.json().catch(() => ({}));
      jobId = body.job_id || "";
    }
  });

  await page.goto("/?view=advanced");
  await page.getByRole("button", { name: /找研究方向/ }).click();
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  const thread = page.getByRole("log", { name: "Agent 会话" });
  await thread.getByText("查找与评估前沿资料", { exact: true }).click();
  await thread.getByRole("button", { name: "载入示例" }).click();
  await thread.getByRole("button", { name: "评估选题" }).click();
  await expect(thread.getByRole("heading", { name: "1 条待审候选" })).toBeVisible();
  await thread.getByRole("button", { name: "生成研究蓝图" }).first().click();
  await expect(page.getByRole("region", { name: "研究蓝图" })).toBeVisible();
  await page.getByRole("button", { name: "带入运行候选" }).click();
  await page.getByRole("button", { name: "核对研究说明并选择来源" }).click();
  await page.getByRole("combobox", { name: "选择证据来源" }).selectOption("fixture");
  await page.getByRole("combobox", { name: "选择实验数据集" }).selectOption("iris");
  await page.getByRole("combobox", { name: "选择流程模式" }).selectOption("review");
  const candidate = page.locator("#frontier-run-candidate");
  await expect(candidate).toBeVisible();
  await candidate.selectOption({ index: 1 });
  await expect(candidate).not.toHaveValue("");
  await page.getByRole("button", { name: "提交本地运行" }).click();
  await expect(page.locator(".task-head")).toContainText(/NEEDS EVIDENCE|NEEDS HUMAN|COMPLETED|FAILED/, { timeout: 120_000 });
  expect(jobId).toBeTruthy();

  let job: { status?: string; error?: string; result?: { status?: string; stopped_at?: string } } | null = null;
  for (let index = 0; index < 120; index += 1) {
    job = await page.request.get(`/api/runs/${jobId}`).then((response) => response.json());
    if (job?.status === "completed" || job?.status === "failed") break;
    await new Promise((resolve) => setTimeout(resolve, 1000));
  }
  expect(job?.status).toBe("completed");
  expect(job?.error || "").toBe("");
  const artifacts = await page.request.get(`/api/runs/${jobId}/artifacts`).then((response) => response.json());
  const paths: string[] = (artifacts.artifacts || []).map((item: { path: string }) => item.path);
  for (const required of [
    "frontier-selection.json",
    "research-frame.json",
    "frontier-plan.json",
    "research-blueprint.json",
    "experiment.json",
    "run/run-capsule.json",
    "run/ea.json",
    "manuscript.md",
    "paper.md",
    "manuscript-audit.json"
  ]) {
    expect(paths).toContain(required);
  }
  const frame = await page.request.get(`/api/runs/${jobId}/artifacts/research-frame.json`).then((response) => response.json());
  const manuscript = await page.request.get(`/api/runs/${jobId}/artifacts/manuscript.md`).then((response) => response.text());
  expect(frame.selected_candidate_id).toBeTruthy();
  expect(frame.idea_candidates.length).toBeGreaterThan(0);
  expect(manuscript).toContain("问题空间");
  expect(manuscript).toContain("解空间");
  expect(manuscript).toContain("候选 Idea");
});

// Synthetic route fixtures only; none of these proposals ship in the product.
function dualSourceFixtures() {
  const problemPool = { role: "problem", query: "领域实验的失效条件", source_count: 1, span_count: 3,
    sources: [{ source_id: "DOMAIN-1", title: "领域全文：实验与局限", year: 2026, sections: ["Experiments", "Discussion"] }] };
  const technologyPool = { role: "technology", query: "异常检测与复核", source_count: 2, span_count: 4,
    sources: [{ source_id: "TECH-1", title: "独立技术全文：序贯检测", year: 2025, sections: ["Methods"] },
      { source_id: "DOMAIN-1", title: "重叠来源如实披露", year: 2026, sections: ["Discussion"] }] };
  const frame: ResearchFrame = {
    schema_version: "generic-research-frame-0.1", status: "needs_technology_sources", frame_sha256: "a".repeat(64),
    fixture_mode: false, source_pools: { problem: problemPool },
    problem_space: { source: "model", problems: [
      { id: "P-1", statement: "领域实验中如何定位误判？", problem_stage: "异常检测与复核", source: "model",
        evidence_refs: ["DOMAIN-1:span-1", "DOMAIN-1:span-2"] },
      { id: "P-2", statement: "如何减少验证成本？", problem_stage: "验证调度", source: "model", evidence_refs: ["DOMAIN-1:span-3"] }
    ], coverage_gaps: [{ code: "missing_full_text", message: "尚缺部分讨论全文" }] },
    solution_space: { technical_combinations: [] }, boundary: "advisory only; requires human G1"
  };
  const solution: SolutionSpaceResult = {
    schema_version: "research-solution-space-0.1", status: "ready_for_review", problem_id: "P-1",
    problem_stage: "异常检测与复核", problem_frame_sha256: frame.frame_sha256!, technology_job_id: "job-tech",
    technology_literature_sha256: "b".repeat(64),
    source_pools: { problem: problemPool, technology: technologyPool, overlap_source_ids: ["DOMAIN-1"] },
    technical_combinations: [{ proposal_id: "SOL-1", components: ["序贯检测"], mechanism: "通过序贯检测定位误判来源。",
      adaptation: "将通用检测输入映射到领域观测窗口。", expected_observation: "减少无效复核，保持漏检率可检验。",
      baselines: ["领域原基线", "不迁移检测"], implementation_steps: ["映射领域输入", "预注册检测阈值", "比较误判分布"],
      problem_evidence_refs: ["DOMAIN-1:span-1", "DOMAIN-1:span-2"],
      technology_evidence_refs: ["TECH-1:span-1", "TECH-1:span-2", "TECH-1:span-3", "TECH-1:span-4"] }],
    warnings: [], fixture_mode: false, requires_human_g1: true, boundary: "研究草案，不是 G1 签核。"
  };
  const sources: FrameSourceJob[] = [
    { job_id: "job-domain", topic: "领域问题任务", source_count: 1, span_count: 3, fixture_mode: false, source_kind: "local" },
    { job_id: "job-tech", topic: "跨域技术任务", source_count: 2, span_count: 4, fixture_mode: false, source_kind: "local" },
    { job_id: "job-abstract", topic: "摘要任务", source_count: 3, span_count: 0, fixture_mode: false, source_kind: "openalex" },
    { job_id: "job-fixture", topic: "演练任务", source_count: 2, span_count: 2, fixture_mode: true, source_kind: "fixture" }
  ];
  return { frame, solution, sources };
}

async function mockDualSource(page: Page) {
  const fixtures = dualSourceFixtures();
  const mock = {
    jobId: "job-domain", jobStatus: "completed", hasLiterature: true,
    frame: fixtures.frame as ResearchFrame | null, solution: null as SolutionSpaceResult | null,
    generatedFrame: fixtures.frame, generatedSolution: fixtures.solution,
    sources: fixtures.sources, technologyStatus: "queued", localCorpus: true,
    posts: [] as Array<{ path: string; body: Record<string, unknown> }>, artifactReads: 0, sourceReads: 0,
    solutionStatus: 200, waitSolution: null as Promise<void> | null,
    solutionBody: null as Record<string, unknown> | null
  };
  await page.addInitScript(() => localStorage.clear());
  await page.route("**/api/**", async (route) => {
    const path = new URL(route.request().url()).pathname;
    const method = route.request().method();
    if (method === "POST") mock.posts.push({ path, body: route.request().postDataJSON() });
    if (path === "/api/health") return route.fulfill({ json: {
      status: "ok", service: "research-agent", mode: "local", version: "test", real_corpus: true,
      local_corpus: mock.localCorpus, model_gateway: false, human_sign: false, rsi_read_only: true,
      queue: { pending: 0, max_pending: 5 }, cors_origins: []
    } });
    if (path === "/api/runs" && method === "POST") {
      const technology = route.request().postDataJSON().article_pages === 0;
      return route.fulfill({ status: 202, json: { job_id: technology ? "job-tech-new" : mock.jobId, status: "queued" } });
    }
    if (path === "/api/runs") return route.fulfill({ json: { jobs: [] } });
    if (/\/api\/runs\/[^/]+$/.test(path)) return route.fulfill({ json: {
      job_id: path.split("/").pop(), status: path.endsWith("job-tech-new") ? mock.technologyStatus : mock.jobStatus,
      created_at: "2026-12-02T00:00:00Z", updated_at: "2026-12-02T00:01:00Z", events_count: 0, error: "",
      request: { topic: "领域全文研究", task_type: "literature_review", local_corpus: true },
      result: { status: "completed", job_dir: "runtime_data/jobs/test-only" }
    } });
    if (path.endsWith("/events/stream")) return route.fulfill({ status: 204 });
    if (path.endsWith("/events")) return route.fulfill({ json: { events: [], status: mock.jobStatus, terminal: mock.jobStatus === "completed" } });
    if (path.endsWith("/artifacts")) {
      mock.artifactReads += 1;
      const names = [mock.hasLiterature && "literature.json", mock.frame && "research-frame.json", mock.solution && "solution-space.json"].filter(Boolean);
      return route.fulfill({ json: { artifacts: names.map((name) => ({ path: name, size: 100, kind: "json", url: `${path}/${name}` })) } });
    }
    if (path.endsWith("/artifacts/research-frame.json")) return route.fulfill({ json: mock.frame });
    if (path.endsWith("/artifacts/solution-space.json")) return route.fulfill({ json: mock.solution });
    if (path.endsWith("/artifacts/literature.json")) return route.fulfill({ json: { spans: [], coverage: { sources_found: 1, spans_extracted: 3, gaps: [] } } });
    if (path === "/api/research/frame/source-jobs") {
      mock.sourceReads += 1;
      return route.fulfill({ json: { sources: mock.sources } });
    }
    if (path === "/api/research/frame/problems") {
      mock.frame = mock.generatedFrame;
      return route.fulfill({ json: mock.generatedFrame });
    }
    if (path === "/api/research/frame/solutions") {
      const body = mock.solutionBody ?? mock.generatedSolution;
      if (mock.waitSolution) await mock.waitSolution;
      if (mock.solutionStatus === 200 && !mock.solutionBody) mock.solution = mock.generatedSolution;
      return route.fulfill({ status: mock.solutionStatus, json: body });
    }
    return route.fulfill({ status: 404, json: { detail: "Endpoint outside this route-mocked test" } });
  });
  return mock;
}

async function enterDomainFrame(page: Page, navigate = true) {
  if (navigate) await page.goto("/?view=advanced");
  await page.getByRole("textbox", { name: "新会话输入" }).fill("从领域全文的实验和讨论中寻找问题。");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await page.getByRole("button", { name: "核对研究说明并选择来源" }).click();
  await page.getByLabel("选择任务类型").selectOption("literature_review");
  await page.getByLabel("选择证据来源").selectOption("local");
  await page.getByRole("button", { name: "提交本地运行" }).click();
  await page.getByRole("tab", { name: "研究框架", exact: true }).click();
  await expect(page.getByRole("button", { name: "刷新框架与方案" })).toBeVisible();
}

async function chooseDualSources(page: Page) {
  await page.getByRole("radio", { name: /P-1/ }).check();
  await page.getByLabel("技术文献任务", { exact: true }).selectOption("job-tech");
  await expect(page.getByRole("button", { name: "生成解决方案", exact: true })).toBeEnabled();
}

test.describe("dual-source research frame", () => {
  test("explicit problem/stage/technology selection generates mechanisms, adaptation and both reference sets", async ({ page }) => {
    const mock = await mockDualSource(page);
    await enterDomainFrame(page);
    await expect(page.getByText("领域全文：实验与局限", { exact: true })).toBeVisible();
    await expect(page.getByText("章节：Experiments / Discussion", { exact: true })).toBeVisible();
    await expect(page.getByLabel("要解决的环节", { exact: true })).toBeDisabled();
    const technology = page.getByLabel("技术文献任务", { exact: true });
    await expect(technology.locator('option[value="job-domain"]')).toHaveJSProperty("disabled", true);
    await expect(technology.locator('option[value="job-abstract"]')).toHaveJSProperty("disabled", true);
    await expect(technology.locator('option[value="job-fixture"]')).toHaveJSProperty("disabled", true);
    await expect(page.getByLabel("选择组合部件 A")).toHaveCount(0);
    await chooseDualSources(page);
    await expect(page.getByLabel("要解决的环节", { exact: true })).toHaveValue("异常检测与复核");
    expect(mock.posts.filter((post) => post.path.includes("/frame/"))).toEqual([]);
    await page.getByRole("button", { name: "生成解决方案", exact: true }).click();
    const result = page.getByLabel("当前方案结果");
    await expect(result.getByText("方案待审阅", { exact: true })).toBeVisible();
    await expect(result.getByText("将通用检测输入映射到领域观测窗口。", { exact: true })).toBeVisible();
    await expect(result.getByText("比较误判分布", { exact: true })).toBeVisible();
    await expect(result.getByText("问题证据引用", { exact: true })).toBeVisible();
    await expect(result.getByText("技术证据引用", { exact: true })).toBeVisible();
    await expect(result.getByText("TECH-1:span-4", { exact: true })).toBeVisible();
    await expect(result.getByText(/与领域来源重叠：DOMAIN-1/)).toBeVisible();
    expect(mock.posts.find((post) => post.path.endsWith("/solutions"))?.body).toEqual({
      job_id: "job-domain", technology_job_id: "job-tech", problem_id: "P-1",
      problem_stage: "异常检测与复核", expected_frame_sha256: "a".repeat(64)
    });
    await page.getByLabel("要解决的环节", { exact: true }).fill("验证调度");
    await expect(page.getByText(/选择已改变，旧方案不代表当前选择/)).toBeVisible();
    await expect(result).toHaveCount(0);
    await page.getByLabel("要解决的环节", { exact: true }).fill("异常检测与复核");
    await expect(result).toBeVisible();
    await technology.selectOption("");
    await expect(result).toHaveCount(0);
  });

  test("fixture rehearsal permits only a matching fixture technology pool", async ({ page }) => {
    const mock = await mockDualSource(page);
    mock.frame!.fixture_mode = true;
    await enterDomainFrame(page);
    const technology = page.getByLabel("技术文献任务", { exact: true });
    await expect(technology.locator('option[value="job-tech"]')).toHaveJSProperty("disabled", true);
    await expect(technology.locator('option[value="job-fixture"]')).toHaveJSProperty("disabled", false);
    await expect(page.getByText("固定样本（fixture）仅供演练，不是真实研究证据。", { exact: true })).toBeVisible();
  });

  test("no technical pool requires explicit configured corpus and a separate literature-only task", async ({ page }) => {
    const mock = await mockDualSource(page);
    mock.sources = mock.sources.filter((source) => source.job_id !== "job-tech");
    await enterDomainFrame(page);
    await page.getByRole("radio", { name: /P-1/ }).check();
    await expect(page.getByText(/没有可用的独立技术全文任务/)).toBeVisible();
    await expect(page.getByRole("button", { name: "生成解决方案", exact: true })).toBeDisabled();
    await page.getByText("准备技术来源", { exact: true }).click();
    const create = page.getByRole("button", { name: "创建独立技术文献任务" });
    await expect(create).toBeDisabled();
    await expect(page.getByLabel("技术功能查询")).toHaveValue("异常检测与复核");
    await page.getByLabel("技术功能查询").fill("跨领域序贯检测方法");
    await page.getByLabel("技术来源语料").selectOption("local");
    await create.click();
    await expect(page.getByText("技术任务：job-tech-new", { exact: true })).toBeVisible();
    const post = mock.posts.filter((entry) => entry.path === "/api/runs").at(-1)!;
    expect(post.body).toMatchObject({ task_type: "literature_review", topic: "跨领域序贯检测方法", article_pages: 0,
      local_corpus: true, real_corpus: false, openalex: false, run_dataset: "", flow_mode: "strict" });
    expect(post.body).not.toHaveProperty("allow_network");
    mock.technologyStatus = "completed";
    mock.sources.push({ job_id: "job-tech-new", topic: "跨领域序贯检测方法", source_count: 2, span_count: 4, fixture_mode: false, source_kind: "local" });
    await page.getByRole("button", { name: "刷新技术来源列表", exact: true }).click();
    await expect(page.getByText(/状态：completed。完成后点击/)).toBeVisible();
    await expect(page.getByLabel("技术文献任务", { exact: true })).toHaveValue("");
    await page.getByLabel("技术文献任务", { exact: true }).selectOption("job-tech-new");
    await expect(page.getByRole("button", { name: "生成解决方案", exact: true })).toBeEnabled();
  });

  test("same-job completion and manual refresh reload artifacts and mark hash-bound results stale", async ({ page }) => {
    const mock = await mockDualSource(page);
    mock.jobStatus = "running"; mock.frame = null; mock.hasLiterature = false;
    await enterDomainFrame(page);
    await expect(page.getByText(/文献任务尚未完成/)).toBeVisible();
    mock.hasLiterature = true; mock.frame = mock.generatedFrame; mock.jobStatus = "completed";
    await expect(page.getByRole("radio", { name: /P-1/ })).toBeVisible({ timeout: 15_000 });
    await chooseDualSources(page);
    await page.getByRole("button", { name: "生成解决方案", exact: true }).click();
    await expect(page.getByLabel("当前方案结果")).toBeVisible();
    mock.frame = { ...mock.generatedFrame, frame_sha256: "c".repeat(64) };
    await page.getByRole("button", { name: "刷新框架与方案", exact: true }).click();
    await expect(page.getByText(/已有方案已过期：问题框架 SHA 不匹配/)).toBeVisible();
    await expect(page.getByLabel("当前方案结果")).toHaveCount(0);
    expect(mock.artifactReads).toBeGreaterThan(2);
  });

  test("a literature-only job can generate problems without rerunning or retrieving", async ({ page }) => {
    const mock = await mockDualSource(page);
    mock.frame = null;
    await enterDomainFrame(page);
    await expect(page.getByText(/已有文献产物，可直接生成问题，无需重跑原任务/)).toBeVisible();
    await page.getByRole("button", { name: "从领域文献生成问题", exact: true }).click();
    await expect(page.getByRole("radio", { name: /P-1/ })).toBeVisible();
    expect(mock.posts.filter((post) => post.path.endsWith("/problems")).map((post) => post.body)).toEqual([{ job_id: "job-domain" }]);
    expect(mock.posts.filter((post) => post.path === "/api/runs")).toHaveLength(1);
    expect(mock.posts.filter((post) => post.path.endsWith("/solutions"))).toHaveLength(0);
  });

  test("missing model, pending host turn and stale-source errors are not successful generation", async ({ page }) => {
    const mock = await mockDualSource(page);
    mock.generatedSolution = { ...mock.generatedSolution, status: "needs_model", technical_combinations: [], warnings: ["solution_proposer 未绑定模型"] };
    await enterDomainFrame(page);
    await chooseDualSources(page);
    await page.getByRole("button", { name: "生成解决方案", exact: true }).click();
    await expect(page.getByText("缺少可用模型", { exact: true })).toBeVisible();
    await expect(page.getByText("solution_proposer 未绑定模型", { exact: true })).toBeVisible();
    mock.solutionStatus = 202; mock.solutionBody = { status: "pending_host_turn", turn_id: "MT-TEST-1" };
    await page.getByRole("button", { name: "生成解决方案", exact: true }).click();
    await expect(page.getByText(/等待宿主模型交接 · MT-TEST-1/)).toBeVisible();
    await expect(page.getByText("打开模型交接面板", { exact: true })).toBeVisible();
    await expect(page.getByLabel("当前方案结果")).toHaveCount(0);
    mock.solutionStatus = 409; mock.solutionBody = { detail: "technology literature changed during generation" };
    await page.getByRole("button", { name: "生成解决方案", exact: true }).click();
    await expect(page.getByRole("alert")).toContainText("框架或来源已过期");
    await expect(page.getByLabel("当前方案结果")).toHaveCount(0);
  });

  test("a late generation reply never enters a different job", async ({ page }) => {
    const mock = await mockDualSource(page);
    let release!: () => void;
    mock.waitSolution = new Promise<void>((resolve) => { release = resolve; });
    await enterDomainFrame(page);
    await chooseDualSources(page);
    await page.getByRole("button", { name: "生成解决方案", exact: true }).click();
    await expect(page.getByLabel("要解决的环节", { exact: true })).toBeDisabled();
    await page.getByRole("button", { name: "回到新会话", exact: true }).click();
    mock.jobId = "job-domain-2";
    mock.frame = { ...mock.generatedFrame, frame_sha256: "d".repeat(64), problem_space: { problems: [
      { id: "P-NEW", statement: "新任务领域问题", evidence_refs: ["NEW:span-1"] }
    ] } };
    await enterDomainFrame(page, false);
    await expect(page.getByRole("radio", { name: /P-NEW/ })).toBeVisible();
    const lateReply = page.waitForResponse((response) => response.url().endsWith("/api/research/frame/solutions"));
    release();
    await lateReply;
    await expect(page.getByLabel("当前方案结果")).toHaveCount(0);
    await expect(page.getByRole("button", { name: "生成解决方案", exact: true })).toBeDisabled();
  });

  test("saved dual-source artifacts rehydrate selection and detect changed technology evidence", async ({ page }) => {
    const mock = await mockDualSource(page);
    mock.solution = mock.generatedSolution;
    mock.sources = mock.sources.map((source) => ({ ...source, literature_sha256: source.job_id === "job-tech" ? "b".repeat(64) : "e".repeat(64) }));
    await enterDomainFrame(page);
    await expect(page.getByRole("radio", { name: /P-1/ })).toBeChecked();
    await expect(page.getByLabel("技术文献任务", { exact: true })).toHaveValue("job-tech");
    await expect(page.getByLabel("当前方案结果")).toBeVisible();
    expect(mock.posts.filter((post) => post.path.endsWith("/solutions"))).toHaveLength(0);
    mock.sources = mock.sources.map((source) => source.job_id === "job-tech" ? { ...source, literature_sha256: "f".repeat(64) } : source);
    await page.getByRole("button", { name: "刷新技术来源列表", exact: true }).click();
    await expect(page.getByText(/已有方案已过期：技术文献 SHA 已变化/)).toBeVisible();
    await expect(page.getByLabel("当前方案结果")).toHaveCount(0);
  });

  test("empty and failed jobs do not claim a frame or offer unsupported generation", async ({ page }) => {
    const mock = await mockDualSource(page);
    mock.frame = null; mock.hasLiterature = false; mock.jobStatus = "failed";
    await enterDomainFrame(page);
    await expect(page.getByText(/任务失败，尚无 literature.json/)).toBeVisible();
    await expect(page.getByRole("button", { name: "从领域文献生成问题", exact: true })).toBeDisabled();
    await expect(page.getByRole("button", { name: "生成解决方案", exact: true })).toBeDisabled();
  });

  test("the compact evidence rail wraps long references and supports keyboard selection", async ({ page }, testInfo) => {
    const mock = await mockDualSource(page);
    mock.solution = mock.generatedSolution;
    mock.solution.technical_combinations[0].technology_evidence_refs.push(`TECH-long:${"evidence-location-".repeat(12)}`);
    await enterDomainFrame(page);
    const rail = page.locator(".research-frame-panel");
    await expect(page.getByLabel("当前方案结果")).toBeVisible();
    const radio = page.getByRole("radio", { name: /P-1/ });
    await radio.focus();
    await radio.press("ArrowDown");
    await expect(page.getByRole("radio", { name: /P-2/ })).toBeChecked();
    await expect(page.getByLabel("当前方案结果")).toHaveCount(0);
    await page.getByRole("radio", { name: /P-2/ }).press("ArrowUp");
    await expect(page.getByLabel("当前方案结果")).toBeVisible();
    await rail.evaluate((element) => { element.closest(".context-body")!.scrollTop = 0; });
    await page.screenshot({ path: testInfo.outputPath("frame-desktop.png") });
    await page.getByLabel("当前方案结果").scrollIntoViewIfNeeded();
    await page.screenshot({ path: testInfo.outputPath("frame-solution.png") });
    await page.setViewportSize({ width: 960, height: 900 });
    await expect(rail).toBeVisible();
    expect(await rail.evaluate((element) => element.scrollWidth <= element.clientWidth + 1)).toBe(true);
    await page.screenshot({ path: testInfo.outputPath("frame-narrow.png") });
  });

  test("non-generic frontier/security frames stay read-only and do not call generic APIs", async ({ page }) => {
    const mock = await mockDualSource(page);
    mock.frame = { ...mock.generatedFrame, schema_version: "security-research-frame-0.1", solution_space: { technical_combinations: [
      { proposal_id: "SEC-1", components: ["已有部件"], mechanism: "保留既有安全框架的机制说明" }
    ] } };
    await enterDomainFrame(page);
    await expect(page.getByText("保留既有安全框架的机制说明", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "生成解决方案", exact: true })).toHaveCount(0);
    expect(mock.sourceReads).toBe(0);
    expect(mock.posts.filter((post) => post.path.includes("/frame/"))).toHaveLength(0);
  });
});
