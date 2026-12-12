import { test } from "node:test";
import assert from "node:assert/strict";
import { assertBrokerPlan, assertBrokerReceipt, FLOW_STEPS, isConflict, splitList, statusLabel } from "../src/features/research-flow/presentation.ts";
import type { BrokerPlan, BrokerReceipt } from "../src/adapters/localBrokerApi.ts";

const command = { argv: ["python", "-m", "research_agent", "research-flow", "execute"], cwd: "runs/test-copy", timeout_sec: 60 };
const plan: BrokerPlan = { plan_id: "fixture-plan", plan_sha256: "a".repeat(64), kind: "command", payload: command, expires_in_sec: 600, boundary: "fixture only" };
const receipt: BrokerReceipt = { status: "completed", returncode: 0, plan_id: plan.plan_id, plan_sha256: plan.plan_sha256, human_reason: "fixture only" };

test("six displayed tasks remain distinct from problem solving stages", () => {
  assert.deepEqual(FLOW_STEPS.map((step) => step.id), ["problem", "radar", "method", "experiment", "paper", "results"]);
  assert.deepEqual(FLOW_STEPS.map((step) => step.checkpoint), ["H1", "H2", "M3", "H4", "H5", "M6"]);
  assert.ok(FLOW_STEPS.every((step) => step.input && step.output));
  assert.equal(statusLabel("filled_unpublished"), "已填表，未发表");
  assert.equal(statusLabel("future_status"), "future_status");
});
test("a visible authorization cannot execute an altered or expired broker plan", () => {
  assert.doesNotThrow(() => assertBrokerPlan(plan, command));
  for (const patch of [
    { payload: { ...command, argv: ["other"] } }, { payload: { ...command, cwd: "other" } },
    { payload: { ...command, timeout_sec: 120 } }, { expires_in_sec: 0 }, { expires_in_sec: Number.NaN }, { plan_sha256: "not-a-hash" },
    { kind: "file" as const }
  ]) assert.throws(() => assertBrokerPlan({ ...plan, ...patch }, command), /不一致或已过期/);
});
test("process success is necessary and the receipt must match the broker plan", () => {
  assert.doesNotThrow(() => assertBrokerReceipt(receipt, plan));
  for (const patch of [{ status: "failed" }, { status: "timeout" }, { returncode: 1 }, { returncode: undefined }]) {
    assert.throws(() => assertBrokerReceipt({ ...receipt, ...patch }, plan), /执行未成功/);
  }
  assert.throws(() => assertBrokerReceipt({ ...receipt, plan_sha256: "b".repeat(64) }, plan), /不匹配/);
  assert.throws(() => assertBrokerReceipt({ ...receipt, plan_id: "different" }, plan), /不匹配/);
});
test("failed execution shows the experiment error before broker warnings", () => {
  const stdout = { text: JSON.stringify({ verified: false, error: "train split not found" }), truncated: false, bytes: 60 };
  const stderr = { text: "Pydantic warning", truncated: false, bytes: 16 };
  assert.throws(() => assertBrokerReceipt({ ...receipt, status: "failed", returncode: 2, stdout, stderr }, plan), /train split not found/);
});

test("conflicts require explicit recovery; ordinary form lists are not JSON", () => {
  assert.equal(isConflict(new Error("409 stale revision")), true);
  assert.equal(isConflict(new Error("500 server")), false);
  assert.deepEqual(splitList("baseline， method\ndataset, "), ["baseline", "method", "dataset"]);
});

// Artwork asset optimization entries (design/197 §9.2)
import { anyAssetJobActive, assetPhaseLabel, assetRowState, figureCandidateGroups, nextPollDelay } from "../src/features/research-flow/assetJobs.ts";
import type { FlowArtifact, PaperAssetJob, WorkingPaper } from "../src/adapters/researchFlowApi.ts";

const emptyPaper = { paper_sha256: "p0", figures: [], tables: [] } as unknown as WorkingPaper;
const job = (patch: Partial<PaperAssetJob> & Pick<PaperAssetJob, "status">): PaperAssetJob => ({
  job_id: "asset-x", kind: patch.kind ?? "figure", base_paper_sha256: "p0", result_paper_sha256: "",
  progress: "", candidate_artifact_ids: [], error: "", started_at: "2026-12-10T08:00:00Z",
  finished_at: "", ...patch,
} as PaperAssetJob);

test("an interrupted job is not an active job, so the other entry stays usable", () => {
  assert.equal(anyAssetJobActive({ figure: job({ status: "running" }), table: null }), true);
  assert.equal(anyAssetJobActive({ figure: job({ status: "running", interrupted: true }), table: null }), false);
  assert.equal(anyAssetJobActive({ figure: job({ status: "running", interrupted: true }), table: job({ status: "running" }) }), true);
  assert.equal(anyAssetJobActive({ figure: job({ status: "succeeded" }), table: job({ status: "failed" }) }), false);
});

test("button wording always describes the real outcome per job state", () => {
  assert.equal(assetRowState("figure", null, emptyPaper).primaryLabel, "优化方法图并插入");
  assert.equal(assetRowState("figure", job({ status: "running" }), emptyPaper).primaryLabel, "正在优化方法图…");
  assert.equal(assetRowState("table", job({ status: "failed" }), emptyPaper).primaryLabel, "重试优化结果表并插入");
  assert.equal(assetRowState("figure", job({ status: "stale" }), emptyPaper).primaryLabel, "在最新稿上重新优化方法图");
  assert.equal(assetRowState("figure", job({ status: "succeeded", result_paper_sha256: "p0" }), emptyPaper).primaryLabel, "重新优化方法图并插入");
  assert.equal(assetRowState("figure", job({ status: "needs_review" }), emptyPaper).primaryLabel, "优化方法图并插入");
});

test("inserted and already-applied markers follow the current draft, not the job alone", () => {
  const appliedPaper = {
    paper_sha256: "p9",
    figures: [{ figure_id: "FIG-METHOD", kind: "schematic", caption: "x", publication_asset: true }],
  } as unknown as WorkingPaper;
  const staleJob = job({ status: "succeeded", result_paper_sha256: "p0" });
  assert.equal(assetRowState("figure", staleJob, emptyPaper).inserted, true);
  assert.equal(assetRowState("figure", staleJob, appliedPaper).inserted, false);
  assert.equal(assetRowState("figure", null, appliedPaper).alreadyApplied, true);
  const styledPaper = { paper_sha256: "p9", tables: [], asset_rendering: { styled_tables: "v1" } } as unknown as WorkingPaper;
  assert.equal(assetRowState("table", null, styledPaper).alreadyApplied, true);
});

test("long artwork jobs poll with 2s→15s backoff and no fixed cap", () => {
  assert.equal(nextPollDelay(1, false), 2000);
  assert.equal(nextPollDelay(90, false), 2000);
  assert.equal(nextPollDelay(1, true), 2000);
  assert.ok(nextPollDelay(5, true) > nextPollDelay(2, true));
  assert.equal(nextPollDelay(500, true), 15000);
  assert.ok(nextPollDelay(500, true) <= 15000);
});

test("job progress phases map to explainable stage labels", () => {
  assert.equal(assetPhaseLabel("draw-2"), "绘制场景（第 2 轮）");
  assert.equal(assetPhaseLabel("review-1"), "独立看图审阅（第 1 轮）");
  assert.equal(assetPhaseLabel("table-design-3"), "选取范表并生成版式（第 3 轮）");
  assert.equal(assetPhaseLabel("table-validate"), "校验槽位覆盖");
  assert.equal(assetPhaseLabel("export"), "导出 SVG / PNG / PPTX");
  assert.equal(assetPhaseLabel(""), "");
});

test("a failed figure job offers scene reuse while table failures start fresh", () => {
  assert.equal(assetRowState("figure", job({ status: "failed" }), emptyPaper).failedResumable, true);
  assert.equal(assetRowState("table", job({ status: "failed", kind: "table" }), emptyPaper).failedResumable, false);
  assert.equal(assetRowState("figure", job({ status: "needs_review" }), emptyPaper).failedResumable, false);
  assert.equal(assetRowState("figure", job({ status: "succeeded" }), emptyPaper).failedResumable, false);
});

test("manual insertion installs a rejected candidate with an honest review record", () => {
  const manualJob = job({ status: "succeeded", result_paper_sha256: "p0", manual_insert: true });
  const state = assetRowState("figure", manualJob, emptyPaper);
  assert.equal(state.inserted, true);
  assert.equal(state.manual, true);
  assert.equal(state.primaryLabel, "重新优化方法图并插入");
  const auto = assetRowState("figure", job({ status: "succeeded", result_paper_sha256: "p0" }), emptyPaper);
  assert.equal(auto.inserted, true);
  assert.equal(auto.manual, false);
});

test("the picker groups registered figure candidates and hides jobs without a final SVG", () => {
  const artifact = (id: string, name: string, kind = "json"): FlowArtifact =>
    ({ id, name, stage: "paper", kind, url: "/x" }) as FlowArtifact;
  const artifacts = [
    artifact("paper-asset-aaa111-method.svg", "method.svg", "image"),
    artifact("paper-asset-aaa111-method.manifest.json", "method.manifest.json"),
    artifact("paper-asset-aaa111-review.json", "review.json"),
    artifact("paper-asset-bbb222-method.svg", "method.svg", "image"),
    artifact("paper-asset-bbb222-method.png", "method.png", "image"),
    artifact("paper-asset-ccc333-job-error.json", "job-error.json"),
    artifact("paper-other.json", "other.json"),
  ];
  const groups = figureCandidateGroups(artifacts);
  assert.deepEqual(groups.map((group) => group.job_id), ["asset-bbb222", "asset-aaa111"]);
  assert.equal(groups[0].svg.name, "method.svg");
  assert.deepEqual(groups[1].files.map((item) => item.name),
    ["method.svg", "method.manifest.json", "review.json"]);
  assert.equal(figureCandidateGroups([]).length, 0);
  const failedOnly = figureCandidateGroups([artifact("paper-asset-ccc333-job-error.json", "job-error.json")]);
  assert.equal(failedOnly.length, 0);
});
