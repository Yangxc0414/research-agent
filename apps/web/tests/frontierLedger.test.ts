import assert from "node:assert/strict";
import test from "node:test";

import {
  conceptOptions,
  ledgerReadiness,
  normaliseProblemsForScope,
  seedCompletionRows
} from "../src/domain/frontierLedger.ts";

const SIGNALS = [
  {
    id: "SIG-1",
    title: "Rule replay",
    evidence_ref: "https://example.org/rule-replay",
    concepts: ["规则回放"],
    keywords: ["waf"],
    year: 2026,
    source_id: "src-1",
    source_type: "paper",
    source_sha256: "a".repeat(64),
    fixture: true
  },
  {
    id: "SIG-2",
    title: "False positive triage",
    evidence_ref: "https://example.org/fp-triage",
    concepts: ["误报分流", "规则回放"],
    keywords: ["waf"],
    year: 2026,
    source_id: "src-2",
    source_type: "news",
    source_sha256: "b".repeat(64),
    fixture: true
  }
];

function readinessMap(payload: Record<string, unknown>, domain = "软件安全") {
  return Object.fromEntries(ledgerReadiness(payload, domain).map((item) => [item.key, item.ready]));
}

test("a search ledger with only signals reports exactly three missing materials", () => {
  const payload = {
    year: 2026,
    keywords: ["waf"],
    domain: "软件安全",
    signals: SIGNALS,
    problems: [],
    existing_solutions: [],
    saturation_evidence_complete: false,
    technical_combinations: []
  };
  assert.deepEqual(readinessMap(payload), {
    signals: true,
    problems: false,
    solutions: false,
    links: false
  });
});

test("seedCompletionRows creates editable rows without inventing mechanism text", () => {
  const seeded = seedCompletionRows({
    year: 2026,
    keywords: ["waf"],
    domain: "软件安全",
    signals: SIGNALS,
    problems: [],
    existing_solutions: [],
    saturation_evidence_complete: false,
    technical_combinations: []
  }, "软件安全", "waf、误报");

  assert.equal(seeded.focus, "problems");
  assert.equal(seeded.payload.signals.length, 2);
  assert.equal(seeded.payload.problems.length, 1);
  assert.equal(seeded.payload.existing_solutions.length, 1);
  assert.equal(seeded.payload.composition_links.length, 1);

  const problem = seeded.payload.problems[0] as Record<string, unknown>;
  const link = seeded.payload.composition_links[0] as Record<string, unknown>;
  assert.equal(problem.statement, "");
  assert.deepEqual(problem.evidence_refs, [
    "https://example.org/rule-replay",
    "https://example.org/fp-triage"
  ]);
  assert.equal(link.mechanism, "");
  assert.equal(link.expected_observation, "");
});

test("filled completion rows turn readiness green", () => {
  const seeded = seedCompletionRows({
    signals: SIGNALS,
    problems: [],
    existing_solutions: [],
    saturation_evidence_complete: false,
    technical_combinations: []
  }, "软件安全", "waf");

  const payload = {
    ...seeded.payload,
    saturation_evidence_complete: true,
    problems: [{
      ...(seeded.payload.problems[0] as Record<string, unknown>),
      statement: "如何区分规则缺陷与真实误报？",
      domain: "软件安全"
    }],
    existing_solutions: [{
      id: "S-01",
      concepts: ["规则回放"],
      evidence_refs: ["https://example.org/nearest"]
    }],
    composition_links: [{
      ...(seeded.payload.composition_links[0] as Record<string, unknown>),
      mechanism: "先回放规则命中，再对可疑样本做误报分流。",
      expected_observation: "相对只看命中数，减少被误判为误报的真实攻击。"
    }]
  };
  assert.deepEqual(readinessMap(payload), {
    signals: true,
    problems: true,
    solutions: true,
    links: true
  });
});

test("concept options keep one option per concept with all matching signal refs", () => {
  const options = conceptOptions({ signals: SIGNALS });
  assert.deepEqual(options, [
    { concept: "规则回放", signalRefs: ["https://example.org/rule-replay", "https://example.org/fp-triage"] },
    { concept: "误报分流", signalRefs: ["https://example.org/fp-triage"] }
  ]);
});

test("normaliseProblemsForScope keeps the workbench scope aligned", () => {
  const payload = normaliseProblemsForScope({
    problems: [{ id: "P-01", statement: "x", domain: "旧领域", evidence_refs: ["u"], method_candidates: ["m"] }]
  }, "Web 应用安全");
  assert.equal((payload.problems[0] as Record<string, unknown>).domain, "web 应用安全");
});
