import test from "node:test";
import assert from "node:assert/strict";

import { compactRuntimeLoop } from "../src/domain/runtimeLoop.ts";
import { applyRuntimeSnapshot, runtimeRunState } from "../src/domain/runtimeSnapshot.ts";
import type { ResearchTask } from "../src/domain/types.ts";

test("running and failed jobs are distinguished from evidence and human stops", () => {
  assert.equal(runtimeRunState({ status: "completed", stoppedAt: "Q0" }), "NEEDS EVIDENCE");
  assert.equal(runtimeRunState({ status: "completed", taskStatus: "needs_evidence", stoppedAt: "workflow" }), "NEEDS EVIDENCE");
  assert.equal(runtimeRunState({ status: "completed", taskStatus: "needs_human", stoppedAt: "G1" }), "NEEDS HUMAN");
  assert.equal(runtimeRunState({ status: "completed", taskStatus: "blocked", stoppedAt: "workflow" }), "BLOCKED");
  assert.equal(runtimeRunState({ status: "running", stoppedAt: "Q0" }), "RUNNING");
  assert.equal(runtimeRunState({ status: "failed", stoppedAt: "Q0" }), "FAILED");
});

test("projects linked experiment, writing audit and next actions", () => {
  const loop = compactRuntimeLoop({
    idea: {
      status: "candidates_need_human",
      candidates: [{ idea_id: "IDEA-01", title: "candidate", hypothesis: "h" }],
      shortlist: { selection: "human_g1", ranked: [{ idea_id: "IDEA-01", rank: 1, evidence_count: 2, source_count: 2, prior_art_scope: "s1_corpus", novelty_status: "unverified", testability: "measurable", has_kill_criteria: true, has_contrast: true }] }
    },
    experiment: { status: "needs_human", idea_id: "IDEA-01", seeds: 3 },
    paper: { status: "needs_evidence", sections: ["a"], slots: [{ slot_id: "result.primary", status: "pending_evidence" }] },
    loopCapsule: {
      writing: { status: "blocked", submission_ready: false, blockers: ["results.signed_claim: pending"], external_gates: { external_lint: { status: "blocked", issue_count: 1 }, external_consistency: { status: "attention", issue_count: 0 } } },
      experiments: [{ experiment_id: "EXP-1", idea_id: "IDEA-01", status: { stages: { claim: "signed", closure: "ready_for_signature" }, next_action: "experiment sign (human only)" } }],
      blockers: ["EXPERIMENT_CLOSURE_UNSIGNED"],
      next_actions: [{ owner: "human", gate: "G5", command: "python -m research_agent experiment sign" }]
    },
    appliedPolicy: { policy_id: "EP-1", patch: { max_sources: 5 } },
    activeLease: { lease_id: "LEASE-1", seeds: 2, scope: "S5/demo/iris" }
  });
  assert.equal(loop.idea?.candidates[0].idea_id, "IDEA-01");
  assert.equal(loop.idea?.ranked?.[0].source_count, 2);
  assert.equal(loop.idea?.ranked?.[0].prior_art_scope, "s1_corpus");
  assert.equal(loop.idea?.ranked?.[0].has_kill_criteria, true);
  assert.equal(loop.experiments?.[0].experiment_id, "EXP-1");
  assert.equal(loop.experiments?.[0].stages?.claim, "signed");
  assert.equal(loop.writing?.status, "blocked");
  assert.equal(loop.writing?.externalGates?.external_lint.status, "blocked");
  assert.equal(loop.writing?.externalGates?.external_consistency.status, "attention");
  assert.deepEqual(loop.blockers, ["EXPERIMENT_CLOSURE_UNSIGNED"]);
  assert.equal(loop.nextActions?.[0].gate, "G5");
  assert.equal(loop.appliedPolicy?.policy_id, "EP-1");
  assert.equal(loop.activeLease?.lease_id, "LEASE-1");
  assert.equal(loop.activeLease?.seeds, 2);
});

test("caps declarations without inventing experiments or writing", () => {
  const loop = compactRuntimeLoop({ loopCapsule: { blockers: ["S5_NOT_RUN"] } });
  assert.equal(loop.experiments, undefined);
  assert.equal(loop.writing, undefined);
  assert.deepEqual(loop.blockers, ["S5_NOT_RUN"]);
});

test("a new runtime snapshot clears run-derived state from the previous run", () => {
  const task = {
    id: "T-1", goal: "old", protocol: { hypothesis: "old" }, protocolFrozen: true,
    run: { id: "RUN-OLD" }, completedStages: [0, 1, 2, 3, 4, 5, 6], stage: 6,
    evidencePackages: [{ id: "OLD" }], methodId: "controlled-experiment"
  } as ResearchTask;
  const patch = applyRuntimeSnapshot(task, {
    run_id: "RUN-NEW", topic: "new", gates: [{ gate: "Q0", status: "pass" }],
    modules: { literature: { spans: [{ span_id: "S-1", source_id: "SRC-1" }] } }
  }, "fixture");
  assert.equal(patch.run, null);
  assert.equal(patch.protocol, null);
  assert.equal(patch.protocolFrozen, false);
  assert.deepEqual(patch.evidencePackages, []);
  assert.equal(patch.methodId, undefined);
  assert.deepEqual(patch.completedStages, [0]);
});

test("runtime run baseline averages finite per-seed values", () => {
  const patch = applyRuntimeSnapshot({ id: "T-1", goal: "old" } as ResearchTask, {
    run_id: "RUN-BASE",
    modules: {
      run: {
        capsule: {
          run_id: "RUN-BASE", dataset_id: "chemlab", seeds: [1, 2, 3], metric_name: "r2", mean: 0.5,
          metrics_by_seed: [
            { baseline_r2: 0.1 }, { baseline_r2: 0.3 }, { baseline_r2: null }
          ]
        },
        evidence: { artifact_id: "EA-1" }
      }
    }
  }, "real_corpus");
  assert.ok(Math.abs((patch.run?.baseline ?? 0) - 0.2) < 1e-9);
});

test("runtime progress requires frozen design and a data result figure", () => {
  const task = { id: "T-1", goal: "old" } as ResearchTask;
  const patch = applyRuntimeSnapshot(task, {
    run_id: "RUN-NEW",
    gates: [
      { gate: "Q0", status: "pass" }, { gate: "G1", status: "needs_human" },
      { gate: "G2", status: "needs_human" }
    ],
    modules: {
      composition_plan: { covered_stages: ["literature", "idea", "experiment", "run", "figure", "paper"] },
      literature: { spans: [{ span_id: "S-1", source_id: "SRC-1" }] },
      synthesis: { themes: [{ id: "theme-1" }] },
      idea: { candidates: [{ idea_id: "IDEA-1" }] },
      experiment: { hypothesis: "draft only" },
      figure: { figure_id: "FIG-SCHEMATIC" },
      paper: { status: "needs_evidence", draft: [{ section: "Introduction" }] }
    }
  }, "fixture");
  const byId = Object.fromEntries((patch.autoStages || []).map((stage) => [stage.id, stage.status]));
  assert.equal(byId.S1, "done");
  assert.equal(byId["S2–S3"], "waiting");
  assert.equal(byId.S4, "waiting");
  assert.equal(byId.S6, "pending");
  assert.equal(byId["S8–S12"], "waiting");
});
