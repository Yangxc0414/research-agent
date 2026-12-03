import { expect, test } from "@playwright/test";

test("a source can go from discovery into chat or into a scoped assessment", async ({ page }) => {
  const searches: unknown[] = [];
  const url = "https://github.blog/engineering/example/";
  const signal = { id: "feed-01", title: "Agent evaluation", evidence_ref: url, concepts: ["Testing"],
    metadata: { published: "2026-04-03" }, source_id: "fixture-publisher", source_type: "news",
    source_sha256: "a".repeat(64), fixture: true, year: 2026, keywords: ["agent"] };
  await page.route("**/api/research/tools/research_frontier_search", (route) => {
    searches.push(route.request().postDataJSON());
    return route.fulfill({ json: { result: { year: 2026, keywords: ["agent"], signals: [signal],
      coverage: [{ publisher: "Test RSS", url, status: "ok", entries: 3, matched: 1, earliest: "2026-04-01", latest: "2026-04-05" },
        { publisher: "Other RSS", url: "https://example.org", status: "error", error: "HTTP 503" }] } } });
  });
  await page.goto("/?view=advanced");
  await page.getByLabel("新会话输入").fill("看 2025 年的方法。关键词：retrieval。");
  await page.getByText("查找与评估前沿资料", { exact: true }).click();
  await expect(page.getByLabel("检索年份")).toHaveValue("2025");
  await expect(page.getByLabel("检索关键词")).toHaveValue("retrieval");
  await page.getByLabel("检索年份").fill("2026");
  await page.getByLabel("检索关键词").fill("agent");
  expect(searches).toHaveLength(0);
  await page.getByRole("button", { name: "联网检索技术动态" }).click();
  await expect(page.getByText(/3 条中命中 1 条/)).toBeVisible();
  await expect(page.getByText(/读取失败（HTTP 503）/)).toBeVisible();
  await page.getByRole("button", { name: "引用这条线索" }).click();
  await expect(page.getByLabel("新会话输入")).toHaveValue(/Agent evaluation[\s\S]+github\.blog/);
  await page.getByRole("button", { name: "带入线索，补齐问题卡" }).click();
  await expect(page.getByRole("textbox", { name: "目标领域" })).toBeFocused();
  await page.getByRole("textbox", { name: "目标领域" }).fill("软件工程");
  await expect(page.getByRole("button", { name: /还缺 \d+ 项材料/ })).toBeDisabled();
  await expect(page.getByText(/技术动态只提供信号线索/)).toBeVisible();
  await expect(page.getByRole("heading", { name: "需补充选题输入" })).toHaveCount(0);
  await page.getByRole("button", { name: "补齐材料" }).click();
  await expect(page.getByText("补齐缺失材料", { exact: true })).toBeVisible();
  await page.getByLabel("问题陈述").fill("如何判断代码评审建议是否真的减少了回归缺陷？");
  await page.getByRole("checkbox").check();
  await page.getByLabel("方案出处（每行一个 URL 或来源 ID）").fill("https://example.org/nearest-work");
  await page.getByLabel("作用机制").fill("先用差异语义分析定位风险，再检索历史评审样例做复核。");
  await page.getByLabel("预期观察").fill("相对只看 diff，能减少漏掉的回归缺陷，并报告人工复核成本。");
  await expect(page.getByRole("button", { name: "评估选题" })).toBeEnabled();
  expect(searches).toEqual([{ year: 2026, keywords: ["agent"], allow_network: true }]);
});

test("research starts in chat and candidate references return to the same composer", async ({ page }) => {
  const runRequests: string[] = [];
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/runs") {
      runRequests.push(request.url());
    }
  });

  await page.goto("/?view=advanced");
  await expect(page.getByRole("heading", { name: "你想研究什么？" })).toBeVisible();
  await expect(page.getByLabel("导入资料清单（JSON）")).toBeHidden();
  await page.getByRole("button", { name: /找研究方向/ }).click();
  await expect(page.getByRole("textbox", { name: "新会话输入" })).toHaveValue(/代码评审和测试演化/);
  await page.getByRole("button", { name: "发送并开始新会话" }).click();

  const thread = page.getByRole("log", { name: "Agent 会话" });
  const composer = page.getByRole("textbox", { name: "给 Research Agent 发消息" });
  await expect(thread.getByText("工作台引导", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "核对研究说明并选择来源" })).toBeVisible();
  await composer.fill("请优先看跨仓库的证据。");
  await thread.getByText("查找与评估前沿资料", { exact: true }).click();
  await expect(thread.getByRole("button", { name: "评估选题" })).toHaveCount(0);
  await thread.getByRole("button", { name: "载入示例" }).click();
  await thread.getByRole("button", { name: "评估选题" }).click();
  await expect(thread.getByRole("heading", { name: "1 条待审候选" })).toBeVisible();
  await thread.getByRole("button", { name: "引用到输入框" }).click();
  await expect(composer).toHaveValue(/^请优先看跨仓库的证据。[\s\S]+请帮我查证「按需补历史样例」/);
  expect(await composer.inputValue()).not.toMatch(/[a-f0-9]{64}/);
  await expect(composer).toBeFocused();
  await thread.getByRole("button", { name: "引用到输入框" }).click();
  await expect(thread.getByText("已引用的选题 · 1 条", { exact: true })).toBeVisible();
  await page.reload();
  await thread.getByText("已引用的选题 · 1 条", { exact: true }).click();
  const card = thread.getByRole("article").filter({ hasText: "固定样本演练" });
  await expect(card.getByText(/^[a-f0-9]{64}$/)).toBeVisible();
  await expect(card.getByText("组合依据", { exact: true })).toBeVisible();
  await expect(card.getByRole("link", { name: /github.com\/pallets/ })).toBeVisible();
  await card.getByRole("button", { name: /移除候选卡/ }).click();
  await expect(thread.getByText(/已引用的选题/)).toHaveCount(0);
  expect(runRequests).toHaveLength(0);
});

test("a reference selected at the welcome screen belongs to the new conversation", async ({ page }) => {
  await page.goto("/?view=advanced");
  await page.getByText("查找与评估前沿资料", { exact: true }).click();
  await page.getByRole("button", { name: "载入示例" }).click();
  await page.getByRole("button", { name: "评估选题" }).click();
  await page.getByRole("button", { name: "引用到输入框" }).click();
  await expect(page.getByRole("textbox", { name: "新会话输入" })).toHaveValue(/查证[\s\S]+检验这个组合[\s\S]+我想试试下面的组合/);
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await expect(page.getByRole("log").getByText("已引用的选题 · 1 条", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "回到新会话", exact: true }).click();
  await page.getByRole("textbox", { name: "新会话输入" }).fill("研究另一类软件工程问题。");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await expect(page.getByRole("log").getByText(/已引用的选题/)).toHaveCount(0);
});

test("the run uses the reviewed conversation brief and keeps it after a rejected submission", async ({ page }) => {
  const inputs: Array<{ topic: string; openalex: boolean }> = [];
  const jobId = "job-conversation-check";
  await page.route("**/api/runs", async (route) => {
    inputs.push(route.request().postDataJSON());
    if (inputs.length === 1) {
      await route.fulfill({ status: 503, json: { detail: "测试提交失败" } });
    } else {
      await route.fulfill({ status: 202, json: { job_id: jobId, status: "queued" } });
    }
  });
  await page.route(`**/api/runs/${jobId}`, (route) => route.fulfill({
    json: { job_id: jobId, status: "completed", events_count: 0, result: { status: "needs_human", stopped_at: "G1" } }
  }));
  await page.route(`**/api/runs/${jobId}/events?*`, (route) => route.fulfill({ json: { events: [] } }));
  await page.route(`**/api/runs/${jobId}/events/stream?*`, (route) => route.fulfill({ status: 204 }));
  await page.route(`**/api/runs/${jobId}/artifacts`, (route) => route.fulfill({ json: { artifacts: [] } }));

  await page.goto("/?view=advanced");
  const question = "我想了解今年的代码评审方法。";
  const supplement = "关注测试缺陷识别，优先看跨仓库资料。";
  await page.getByRole("textbox", { name: "新会话输入" }).fill(question);
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  const composer = page.getByRole("textbox", { name: "给 Research Agent 发消息" });
  await composer.fill(supplement);
  await page.getByRole("button", { name: "补充说明", exact: true }).click();
  const thread = page.getByRole("log", { name: "Agent 会话" });
  await expect(thread.getByText(/研究说明已更新/)).toBeVisible();
  await thread.getByText("查找与评估前沿资料", { exact: true }).click();
  await thread.getByRole("button", { name: "载入示例" }).click();
  await thread.getByRole("button", { name: "评估选题" }).click();
  await thread.getByRole("button", { name: "引用到输入框" }).click();
  await page.getByRole("button", { name: "核对研究说明并选择来源" }).click();
  await expect(page.getByText("GATES", { exact: true })).toHaveCount(0);
  const brief = page.getByRole("textbox", { name: "准备提交的研究说明" });
  const submit = page.getByRole("button", { name: "提交本地运行" });
  await expect(brief).toBeFocused();
  await expect(brief).toHaveValue(`${question}\n\n${supplement}`);
  await expect(submit).toBeDisabled();
  await page.getByRole("combobox", { name: "选择证据来源" }).selectOption("openalex");
  await brief.fill("前".repeat(501));
  await expect(brief).toHaveAttribute("aria-invalid", "true");
  await expect(submit).toBeDisabled();
  const edited = `${question}\n\n${supplement} 单独记录尚未取得全文的来源。`;
  await brief.fill(edited);
  await submit.click();
  await expect(thread.getByText(/提交未获确认/)).toBeVisible();
  await expect(brief).toHaveValue(edited);
  await expect(thread.getByText("本地运行已受理。")).toHaveCount(0);
  await submit.click();
  await expect(thread.getByText("本地运行已受理。")).toBeVisible();
  await expect(thread.getByText("已引用的选题 · 1 条", { exact: true })).toBeVisible();
  await expect(thread.getByText(supplement, { exact: true })).toBeVisible();
  await composer.fill("下一轮补做文献检索。");
  await composer.press("Enter");
  await expect(thread.getByText("下一轮补做文献检索。", { exact: true })).toBeVisible();
  expect(inputs.map(({ topic, openalex }) => ({ topic, openalex }))).toEqual([
    { topic: edited, openalex: true },
    { topic: edited, openalex: true }
  ]);
});

test("a method selected in settings stays with its draft and is visible on the accepted run", async ({ page }) => {
  const requests: Array<{ method: string; topic: string }> = [];
  const jobId = "method-handoff-test";
  const methodUrl = `/api/runs/${jobId}/artifacts/method-stage-receipts.json`;
  await page.route("**/api/runs", (route) => {
    const input = route.request().postDataJSON();
    requests.push(input);
    return route.fulfill({ status: 202, json: { job_id: jobId, status: "queued", request: { method: input.method } } });
  });
  await page.route(`**/api/runs/${jobId}`, (route) => route.fulfill({
    json: { job_id: jobId, status: "completed", events_count: 0, result: { status: "needs_human", stopped_at: "G1" } }
  }));
  await page.route(`**/api/runs/${jobId}/events?*`, (route) => route.fulfill({ json: { events: [] } }));
  await page.route(`**/api/runs/${jobId}/events/stream?*`, (route) => route.fulfill({ status: 204 }));
  await page.route(`**/api/runs/${jobId}/artifacts`, (route) => route.fulfill({ json: {
    artifacts: [{ path: "method-stage-receipts.json", url: methodUrl, kind: "data", size: 985 }]
  } }));

  const topic = "用系统文献综述整理已有公开研究。";
  const begin = async (question: string) => {
    await page.getByRole("textbox", { name: "新会话输入" }).fill(question);
    await page.getByRole("button", { name: "发送并开始新会话" }).click();
  };
  const openRun = () => page.getByRole("button", { name: "核对研究说明并选择来源" }).click();
  const method = page.getByRole("combobox", { name: "选择研究方法" });
  await page.goto("/?view=advanced");
  await begin(topic);
  await openRun();
  await expect(page.getByText("核对方法和资料来源后提交，由本地运行服务执行。", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "查看方法与选择依据", exact: true }).click();
  const settings = page.getByRole("dialog", { name: "设置", exact: true });
  await expect(settings.getByRole("textbox", { name: "用于方法推荐的研究说明" })).toHaveValue(topic);
  await settings.getByRole("combobox", { name: "准备采用的方法" }).selectOption("case-study");
  await settings.getByRole("button", { name: "带回草稿并核对运行" }).click();
  await expect(settings).toHaveCount(0);
  await expect(method).toHaveValue("case-study");
  await page.getByRole("button", { name: "查看方法与选择依据", exact: true }).click();
  await settings.getByRole("button", { name: "推荐方法", exact: true }).click();
  await expect(settings.getByText("建议：系统文献综述（SLR）", { exact: true })).toBeVisible();
  await expect(settings.getByRole("combobox", { name: "准备采用的方法" })).toHaveValue("case-study");
  await settings.getByRole("button", { name: "带回建议的方法", exact: true }).click();
  await expect(method).toHaveValue("systematic-literature-review");
  expect(requests).toHaveLength(0);

  await page.getByRole("button", { name: "回到新会话", exact: true }).click();
  await begin("另一个关于案例研究的独立会话。");
  await openRun();
  await expect(method).toHaveValue("");
  await page.locator(".task-row").filter({ hasText: "用系统文献综述" }).click();
  await page.reload();
  await openRun();
  await expect(method).toHaveValue("systematic-literature-review");
  await page.getByRole("combobox", { name: "选择证据来源" }).selectOption("fixture");
  await page.getByRole("button", { name: "提交本地运行" }).click();
  const thread = page.getByRole("log", { name: "Agent 会话" });
  await expect(thread.getByText("运行声明的方法", { exact: true })).toBeVisible();
  await expect(thread.getByRole("link", { name: "查看方法回执", exact: true })).toHaveAttribute("href", methodUrl);
  expect(requests).toHaveLength(1);
  expect(requests[0]).toMatchObject({ topic, method: "systematic-literature-review" });
});

test("an explicitly selected candidate is carried into the run receipt", async ({ page }) => {
  const posted: Array<{ method: string; frontier_candidate: {
    candidate_id: string; plan_sha256: string; ledger: { domain: string };
  } }> = [];
  const jobId = "candidate-receipt-test";
  const receiptPath = `/api/runs/${jobId}/artifacts/frontier-selection.json`;
  let oldRuntime = false;
  await page.route("**/api/health", async (route) => {
    if (!oldRuntime) return route.continue();
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), frontier_selection: false } });
  });
  await page.route("**/api/runs", async (route) => {
    const request = route.request().postDataJSON();
    posted.push(request);
    if (posted.length === 1) {
      await route.fulfill({ status: 422, json: { detail: "评估版本已变化，请重新评估并选择候选" } });
      return;
    }
    const candidate = request.frontier_candidate;
    await route.fulfill({ status: 202, json: { job_id: jobId, status: "queued", request: {
      method: request.method, frontier_selection: {
        candidate_id: candidate.candidate_id, plan_sha256: candidate.plan_sha256,
        title: "按需补历史样例", method_id: request.method, fixture_mode: true,
        artifact: "frontier-selection.json"
      }
    } } });
  });
  await page.route(`**/api/runs/${jobId}`, (route) => route.fulfill({
    json: { job_id: jobId, status: "completed", events_count: 0, result: { status: "needs_human", stopped_at: "Q0",
      frontier_review: { status: "found", query: "测试组合查新", source_scope: ["fixture"], hit_count: 2,
        full_text_hits: 1, known_neighbours: 2, artifact: "frontier-review.json" } } }
  }));
  await page.route(`**/api/runs/${jobId}/events?*`, (route) => route.fulfill({ json: { events: [] } }));
  await page.route(`**/api/runs/${jobId}/events/stream?*`, (route) => route.fulfill({ status: 204 }));
  await page.route(`**/api/runs/${jobId}/artifacts`, (route) => route.fulfill({ json: { artifacts: [] } }));

  await page.goto("/?view=advanced");
  await page.getByRole("textbox", { name: "新会话输入" }).fill("看看历史样例能否帮助识别回归保护。");
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  const thread = page.getByRole("log", { name: "Agent 会话" });
  await thread.getByText("查找与评估前沿资料", { exact: true }).click();
  await thread.getByRole("button", { name: "载入示例" }).click();
  await thread.getByRole("button", { name: "评估选题" }).click();
  await thread.getByRole("button", { name: "引用到输入框" }).click();
  await expect(thread.getByText("已引用的选题 · 1 条", { exact: true })).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "核对研究说明并选择来源" }).click();
  const selector = page.getByRole("combobox", { name: "本次运行采用的选题" });
  await expect(selector).toHaveValue("");
  await page.getByRole("combobox", { name: "选择研究方法" }).selectOption("case-study");
  await selector.selectOption({ index: 1 });
  const selected = await selector.inputValue();
  const submit = page.getByRole("button", { name: "提交本地运行" });
  const source = page.getByRole("combobox", { name: "选择证据来源" });
  await source.selectOption("openalex");
  await expect(page.getByText("固定样本候选须选择示例语料。")).toBeVisible();
  await expect(submit).toBeDisabled();
  expect(posted).toHaveLength(0);
  await source.selectOption("fixture");
  oldRuntime = true;
  await submit.click();
  await expect(thread.getByText(/当前运行服务还不能接收选题回执/)).toBeVisible();
  expect(posted).toHaveLength(0);
  oldRuntime = false;
  await submit.click();
  await expect(thread.getByText(/评估版本已变化/)).toBeVisible();
  await expect(selector).toHaveValue(selected);
  await submit.click();
  await expect(thread.getByRole("link", { name: "查看评估回执" })).toHaveAttribute("href", receiptPath);
  await expect(thread.getByText(/新增 2 条线索，1 条有正文片段/)).toBeVisible();
  await expect(thread.getByText("待补证据", { exact: true })).toBeVisible();
  await thread.getByText("检索范围与线索", { exact: true }).click();
  await expect(thread.getByText("测试组合查新", { exact: true })).toBeVisible();
  await expect(thread.getByRole("link", { name: "查看查新回执 JSON" })).toHaveAttribute("href",
    `/api/runs/${jobId}/artifacts/frontier-review.json`);
  const [digest, candidateId] = selected.split("/");
  expect(posted).toHaveLength(2);
  expect(posted[1]).toEqual(posted[0]);
  expect(posted[1]).toMatchObject({
    method: "benchmark-evaluation",
    frontier_candidate: { candidate_id: candidateId, plan_sha256: digest, ledger: { domain: "实证软件工程" } }
  });
});

function blueprintResult(payload: Record<string, any>, ready = false) {
  return {
    schema_version: "research-blueprint-0.1",
    status: ready ? "ready_for_g1" : "needs_evidence",
    blueprint_id: "BP-test",
    blueprint_sha256: "a".repeat(64),
    candidate_id: payload.candidate_id,
    method_id: "benchmark-evaluation",
    claim_strength: "performance",
    domain: "实证软件工程",
    question: "已有测试变更能否保护目标修复？",
    candidate: {},
    method_contract: { canonical_evidence_form: "ea_rerun", independence_key: "per-benchmark-run" },
    efficacy_plan: {},
    orchestration_plan: {},
    workflow_plan: { nodes: [], waves: [], unsupported: [] },
    evidence_generation_plan: {
      schema_version: "evidence-generation-plan-0.1",
      status: "planned",
      method_id: "benchmark-evaluation",
      steps: [{
        step_id: "benchmark_iterative_run",
        authorized: ready,
        estimated_cost: 5,
        acquisition_mode: "approved_local_execution",
        collector: "experiment.run",
        raw_outputs: ["run_capsule", "metrics", "ea_rerun"],
        api_assistance: [{
          stage: "design_review",
          module: "experiment",
          purpose: "检查基线、指标与预算",
          input_refs: ["design_sha256"],
          output_schema: "benchmark_design_review.v1",
          evidence_eligible: false,
          validation: ["budget_matched"]
        }],
        required_provenance: ["budget-matched", "report-variance"],
        evidence_eligible: false,
        promotion_rule: "raw artifact + provenance + validation"
      }],
      unplanned_steps: [],
      authorized_steps: ready ? ["benchmark_iterative_run"] : [],
      estimated_cost: 5,
      api_policy: { network: "disabled during blueprint compilation" },
      boundary: "API output is candidate material only"
    },
    evidence_requirements: {},
    writing_contract: {
      research_question_id: "RQ-test",
      research_question: "已有测试变更能否保护目标修复？",
      sections: { abstract: ["pain_point", "quantified_evidence"], method: ["module_maps_to_challenge"] }
    },
    review_scope: {
      pre_g1: { mode: "composition_only", mutable_fields: ["mechanism", "baseline"] },
      post_g2: { mode: "frozen", frozen_fields: ["data_snapshot", "primary_metric"], feedback_action: "create a new protocol version" }
    },
    gaps: ready ? [] : [{ code: "efficacy_insufficient_independent_units", detail: "还需要一个独立基准运行" }],
    provenance: { workflow_plan_sha256: "b".repeat(64) },
    composition_search_space: {},
    boundary: "advisory blueprint; no G1/G2 approval"
  };
}

test("a reviewed candidate compiles into a visible research blueprint", async ({ page }) => {
  const requests: Array<Record<string, any>> = [];
  await page.route("**/api/research/tools/research_blueprint", (route) => {
    const body = route.request().postDataJSON();
    requests.push(body);
    const ready = body.payload.allowed_steps.includes("benchmark_iterative_run");
    return route.fulfill({ json: { result: blueprintResult(body.payload, ready) } });
  });
  await page.goto("/?view=advanced");
  await page.getByText("查找与评估前沿资料", { exact: true }).click();
  await page.getByRole("button", { name: "载入示例" }).click();
  await page.getByRole("button", { name: "评估选题" }).click();
  await page.getByRole("button", { name: "生成研究蓝图" }).click();
  const panel = page.getByRole("region", { name: "研究蓝图" });
  await expect(panel).toBeVisible();
  await expect(panel.getByText("需要补证据", { exact: true })).toBeVisible();
  await expect(panel.getByText("benchmark-evaluation", { exact: true })).toBeVisible();
  await expect(panel.getByText("API 辅助", { exact: true })).toBeVisible();
  await expect(panel.getByText("候选材料 · 不入库", { exact: true })).toBeVisible();
  await expect(panel.getByText("efficacy_insufficient_independent_units", { exact: true })).toBeVisible();
  expect(requests).toHaveLength(1);
  expect(requests[0].action).toBe("compile");
  expect(requests[0].payload.allowed_steps).toEqual([]);
  expect(requests[0].payload.candidate_id).toMatch(/^FRC-/);
  await panel.getByLabel("已有证据台账（JSON）").setInputFiles({
    name: "evidence.json",
    mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({
      forms: { ea_rerun: 1 },
      independent_units: { ea_rerun: 1 },
      instances: { ea_rerun: 1 },
      provenance: []
    }))
  });
  await panel.getByRole("checkbox", { name: /benchmark_iterative_run/ }).check();
  await panel.getByRole("button", { name: "按当前证据重新编译" }).click();
  await expect(panel.getByText("可提交人工 G1", { exact: true })).toBeVisible();
  expect(requests).toHaveLength(2);
  expect(requests[1].payload.evidence_ledger.forms).toEqual({ ea_rerun: 1 });
  expect(requests[1].payload.allowed_steps).toEqual(["benchmark_iterative_run"]);
  await panel.getByRole("button", { name: "带入运行候选" }).click();
  await page.getByRole("button", { name: "发送并开始新会话" }).click();
  await page.getByRole("button", { name: "核对研究说明并选择来源" }).click();
  await expect(page.getByLabel("本次运行采用的选题")).toContainText("蓝图 待人工 G1");
  await page.getByLabel("本次运行采用的选题").selectOption({ index: 1 });
  const posted: Array<Record<string, any>> = [];
  await page.route("**/api/runs", (route) => {
    posted.push(route.request().postDataJSON());
    return route.fulfill({ status: 422, json: { detail: "研究蓝图校验失败：test refusal" } });
  });
  await page.getByLabel("选择证据来源").selectOption("fixture");
  await page.getByRole("button", { name: "提交本地运行", exact: true }).click();
  await expect(page.getByRole("log", { name: "Agent 会话" })).toContainText("研究蓝图校验失败：test refusal");
  expect(posted[0].frontier_candidate).toMatchObject({ blueprint: { blueprint_sha256: "a".repeat(64) } });
  const savedReferences = await page.evaluate(() => Object.values(localStorage).map((value) => value).join("\n"));
  expect(savedReferences).toContain("research-blueprint-0.1");
});

test("blueprint failure is visible and does not leave a stale plan", async ({ page }) => {
  await page.route("**/api/research/tools/research_blueprint", (route) => route.fulfill({
    status: 503, json: { detail: "蓝图服务暂不可用" }
  }));
  await page.goto("/?view=advanced");
  await page.getByText("查找与评估前沿资料", { exact: true }).click();
  await page.getByRole("button", { name: "载入示例" }).click();
  await page.getByRole("button", { name: "评估选题" }).click();
  await page.getByRole("button", { name: "生成研究蓝图" }).click();
  await expect(page.getByRole("alert")).toContainText("研究蓝图编译失败");
  await expect(page.getByRole("region", { name: "研究蓝图" })).toHaveCount(0);
});

test("research blueprint stays within a 390px viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.route("**/api/research/tools/research_blueprint", (route) => {
    const body = route.request().postDataJSON();
    return route.fulfill({ json: { result: blueprintResult(body.payload) } });
  });
  await page.goto("/?view=advanced");
  await page.getByText("查找与评估前沿资料", { exact: true }).click();
  await page.getByRole("button", { name: "载入示例" }).click();
  await page.getByRole("button", { name: "评估选题" }).click();
  await page.getByRole("button", { name: "生成研究蓝图" }).click();
  await expect(page.getByRole("region", { name: "研究蓝图" })).toBeVisible();
  const layout = await page.evaluate(() => ({ viewport: innerWidth, scrollWidth: document.documentElement.scrollWidth }));
  expect(layout.scrollWidth).toBeLessThanOrEqual(layout.viewport + 1);
});
