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
test("conflicts require explicit recovery; ordinary form lists are not JSON", () => {
  assert.equal(isConflict(new Error("409 stale revision")), true);
  assert.equal(isConflict(new Error("500 server")), false);
  assert.deepEqual(splitList("baseline， method\ndataset, "), ["baseline", "method", "dataset"]);
});
