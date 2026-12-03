import assert from "node:assert/strict";
import test from "node:test";

import { activeTranscript, artifactOrigin, artifactShape, artifactStage, buildRuntimeHistory, eventTone, type RuntimeRunCard } from "../src/domain/runtimeHistory.ts";
import type { ResearchTask } from "../src/domain/types.ts";

const card = {
  type: "runtime-run",
  jobId: "JOB-1",
  status: "completed",
  events: 45,
  warnings: ["advisory warning"],
  note: "test",
  eventLog: [
    { seq: 1, type: "stage_start", stage: "S1", message: "retrieval started" },
    { seq: 2, type: "stage_complete", stage: "S1", message: "spans validated", data: { spans: 2 } },
    { seq: 3, type: "gate_blocked", stage: "S2–S3", message: "G1 missing" }
  ],
  artifacts: [
    { path: "literature.json", size: 10, kind: "data", sha256: "a".repeat(64), url: "/artifacts/literature.json" },
    { path: "g1-decision.json", size: 10, kind: "data", sha256: "b".repeat(64), url: "/artifacts/g1-decision.json" },
    { path: "run/ea.json", size: 10, kind: "data", sha256: "c".repeat(64), url: "/artifacts/run/ea.json" }
  ],
  gates: [{ gate: "G1", status: "needs_human", reason: "missing" }]
} as RuntimeRunCard;

test("runtime history groups every event and artifact by real stage", () => {
  const groups = buildRuntimeHistory(card);
  assert.equal(groups.length, 3);
  assert.equal(groups.find((group) => group.stage === "S1")?.events.length, 2);
  assert.equal(groups.find((group) => group.stage === "S1")?.artifacts[0].sha256, "a".repeat(64));
  assert.equal(groups.find((group) => group.stage === "S2–S3")?.events[0].type, "gate_blocked");
});

test("backend stage aliases share the canonical artifact group", () => {
  const groups = buildRuntimeHistory({
    ...card,
    eventLog: [
      { seq: 1, type: "stage_complete", stage: "literature", message: "done", data: { status: "completed" } },
      { seq: 2, type: "stage_complete", stage: "idea", message: "done" }
    ],
    artifacts: [
      { path: "literature.json", size: 10, kind: "data", sha256: "a".repeat(64), url: "/artifacts/literature.json" },
      { path: "idea.json", size: 10, kind: "data", sha256: "b".repeat(64), url: "/artifacts/idea.json" }
    ]
  });
  assert.deepEqual(groups.map((group) => group.stage), ["S1", "S2–S3"]);
  assert.equal(groups[0].events[0].data?.status, "completed");
  assert.equal(groups[0].artifacts.length, 1);
});

test("flow history excludes prior runs once a live transcript exists", () => {
  const task = {
    runtime: { source: "local" },
    messages: [
      { id: "old", role: "agent", at: "22:00:00", text: "old", stage: "S1", origin: "recorded_run" },
      { id: "new", role: "agent", at: "22:00:01", text: "new", stage: "S4", origin: "live_run" }
    ]
  } as ResearchTask;
  assert.deepEqual(activeTranscript(task).map((item) => item.id), ["new"]);
});

test("artifact provenance distinguishes human, execution and rule outputs", () => {
  assert.equal(artifactStage("run/ea.json"), "S5");
  assert.equal(artifactStage("workflow-receipt.json"), "workflow");
  assert.equal(artifactOrigin("g1-decision.json"), "human");
  assert.equal(artifactOrigin("run/ea.json"), "execution");
  assert.equal(artifactOrigin("method-check.json"), "rule");
  assert.equal(artifactOrigin("paper.json"), "agent");
  assert.equal(artifactStage("research-frame.json"), "S0");
  assert.equal(artifactStage("frontier-plan.json"), "S0");
  assert.equal(artifactStage("research-blueprint.json"), "S0");
  assert.equal(artifactStage("security-report.md"), "S5");
  assert.equal(artifactOrigin("research-blueprint.json"), "rule");
});

test("artifact shape explains the real structured output", () => {
  assert.match(artifactShape("idea.json"), /falsification/);
  assert.match(artifactShape("experiment.json"), /stopping|budget/);
  assert.match(artifactShape("paper.json"), /slots/);
  assert.match(artifactShape("research-frame.json"), /problem/);
  assert.match(artifactShape("research-blueprint.json"), /workflow/);
  assert.match(artifactShape("security-report.md"), /candidate metrics/);
  assert.equal(artifactShape("unknown.bin"), "");
});

test("event tone never turns a blocked gate green", () => {
  assert.equal(eventTone({ seq: 1, type: "gate_blocked", message: "G1" }), "warn");
  assert.equal(eventTone({ seq: 2, type: "stage_failed", message: "failed" }), "bad");
  assert.equal(eventTone({ seq: 3, type: "stage_complete", message: "done" }), "ok");
  assert.equal(eventTone({ seq: 4, type: "run_complete", message: "stopped", data: { status: "needs_human" } }), "warn");
});
