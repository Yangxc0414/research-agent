export type LedgerPayload = Record<string, unknown>;

export const EMPTY_FRONTIER_LEDGER: LedgerPayload = {
  signals: [],
  problems: [],
  existing_solutions: [],
  saturation_evidence_complete: false,
  technical_combinations: []
};

export interface ReadinessItem {
  key: "signals" | "problems" | "solutions" | "links";
  label: string;
  ready: boolean;
  hint: string;
}

export interface ConceptOption {
  concept: string;
  signalRefs: string[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

function text(value: unknown): string {
  return typeof value === "string" ? value.trim() : "";
}

export function stringList(value: unknown): string[] {
  if (typeof value === "string") {
    return value.split(/[\n、，,;；]+/).map((item) => item.trim()).filter(Boolean);
  }
  if (!Array.isArray(value)) return [];
  return value.map((item) => text(item)).filter(Boolean);
}

export function recordList(payload: LedgerPayload, key: string): Array<Record<string, unknown>> {
  const value = payload[key];
  return Array.isArray(value) ? value.filter(isRecord) : [];
}

export function parseLines(value: string): string[] {
  return value.split(/\r?\n/).map((item) => item.trim()).filter(Boolean);
}

export function parseTags(value: string): string[] {
  return stringList(value);
}

export function conceptOptions(payload: LedgerPayload): ConceptOption[] {
  const byConcept = new Map<string, Set<string>>();
  for (const signal of recordList(payload, "signals")) {
    const ref = text(signal.evidence_ref);
    for (const concept of stringList(signal.concepts)) {
      const refs = byConcept.get(concept) ?? new Set<string>();
      if (ref) refs.add(ref);
      byConcept.set(concept, refs);
    }
  }
  return [...byConcept.entries()]
    .map(([concept, refs]) => ({ concept, signalRefs: [...refs] }))
    .sort((left, right) => {
      if (left.concept === right.concept) return 0;
      return left.concept < right.concept ? -1 : 1;
    });
}

function problemReady(problem: Record<string, unknown>, expectedDomain: string): boolean {
  const domainMatches = !expectedDomain
    || text(problem.domain).toLowerCase() === expectedDomain.toLowerCase();
  return Boolean(text(problem.statement))
    && stringList(problem.evidence_refs).length > 0
    && stringList(problem.method_candidates).length > 0
    && domainMatches;
}

function linkReady(link: Record<string, unknown>): boolean {
  return Boolean(text(link.concept))
    && Boolean(text(link.problem_id))
    && Boolean(text(link.signal_ref))
    && Boolean(text(link.problem_ref))
    && Boolean(text(link.mechanism))
    && Boolean(text(link.expected_observation));
}

function technicalReady(proposal: Record<string, unknown>): boolean {
  const components = recordList({ components: proposal.components }, "components");
  return Boolean(text(proposal.proposal_id))
    && Boolean(text(proposal.problem_id))
    && Boolean(text(proposal.mechanism))
    && Boolean(text(proposal.expected_observation))
    && components.length >= 2;
}

export function ledgerReadiness(payload: LedgerPayload, expectedDomain = ""): ReadinessItem[] {
  const hasSignals = recordList(payload, "signals").length > 0;
  const problems = recordList(payload, "problems");
  const hasProblems = problems.some((problem) => problemReady(problem, expectedDomain));
  const hasSolutions = payload.saturation_evidence_complete === true;
  const hasLinks = recordList(payload, "composition_links").some(linkReady)
    || recordList(payload, "technical_combinations").some(technicalReady);
  return [
    {
      key: "signals",
      label: "带出处的信号",
      ready: hasSignals,
      hint: "至少保留一条带 evidence_ref 的来源线索。"
    },
    {
      key: "problems",
      label: "目标领域问题卡",
      ready: hasProblems,
      hint: "填写问题陈述、出处和候选方法；领域需与目标领域一致。"
    },
    {
      key: "solutions",
      label: "已有方案台账与完整性声明",
      ready: hasSolutions,
      hint: "登记已查到的近邻方案，并勾选“已完成已有方案检索”。"
    },
    {
      key: "links",
      label: "概念—问题连接或多部件方案",
      ready: hasLinks,
      hint: "至少写清一条连接的作用机制和预期观察，或提供多部件方案。"
    }
  ];
}

function nextId(prefix: string, existing: Array<Record<string, unknown>>, field = "id"): string {
  const used = new Set(existing.map((item) => text(item[field])).filter(Boolean));
  for (let index = 1; index <= 99; index += 1) {
    const candidate = `${prefix}-${String(index).padStart(2, "0")}`;
    if (!used.has(candidate)) return candidate;
  }
  return `${prefix}-${Date.now()}`;
}

function uniqueRefs(values: string[]): string[] {
  return [...new Set(values.filter(Boolean))];
}

export function seedCompletionRows(
  payload: LedgerPayload,
  domain: string,
  keywords: string
): { payload: LedgerPayload; focus: ReadinessItem["key"] | "" } {
  const next: LedgerPayload = {
    ...payload,
    signals: [...recordList(payload, "signals")],
    problems: [...recordList(payload, "problems")],
    existing_solutions: [...recordList(payload, "existing_solutions")],
    technical_combinations: [...recordList(payload, "technical_combinations")],
    composition_links: [...recordList(payload, "composition_links")]
  };
  const signals = recordList(next, "signals");
  const concepts = conceptOptions(next);
  const tags = parseTags(keywords);
  const scopeDomain = text(domain) || "目标领域待填写";
  const signalRefs = uniqueRefs(signals.map((signal) => text(signal.evidence_ref)));
  const conceptRefs = concepts[0]?.signalRefs ?? [];
  let focus: ReadinessItem["key"] | "" = "";

  if (recordList(next, "problems").length === 0) {
    const problems = recordList(next, "problems");
    next.problems = [...problems, {
      id: nextId("P", problems),
      statement: "",
      domain: scopeDomain,
      keywords: tags,
      evidence_refs: signalRefs.slice(0, 4),
      method_candidates: ["benchmark-evaluation"]
    }];
    focus = "problems";
  }

  if (next.saturation_evidence_complete !== true && recordList(next, "existing_solutions").length === 0) {
    const solutions = recordList(next, "existing_solutions");
    next.existing_solutions = [...solutions, {
      id: nextId("S", solutions),
      concepts: concepts.slice(0, 2).map((item) => item.concept),
      evidence_refs: []
    }];
    if (!focus) focus = "solutions";
  }

  const hasLinks = recordList(next, "composition_links").some(linkReady)
    || recordList(next, "technical_combinations").some(technicalReady);
  if (!hasLinks && recordList(next, "composition_links").length === 0
    && recordList(next, "technical_combinations").length === 0
    && recordList(next, "problems").length > 0) {
    const links = recordList(next, "composition_links");
    const problem = recordList(next, "problems")[0];
    const problemRefs = stringList(problem.evidence_refs);
    const concept = concepts[0];
    next.composition_links = [...links, {
      concept: concept?.concept ?? "",
      problem_id: text(problem.id),
      signal_ref: conceptRefs[0] ?? signalRefs[0] ?? "",
      problem_ref: problemRefs[0] ?? "",
      mechanism: "",
      expected_observation: ""
    }];
    if (!focus) focus = "links";
  }

  const firstMissing = ledgerReadiness(next, text(domain)).find((item) => !item.ready);
  return { payload: next, focus: firstMissing?.key ?? "" };
}

export function normaliseProblemsForScope(payload: LedgerPayload, domain: string): LedgerPayload {
  const scope = text(domain).toLowerCase();
  if (!scope) return payload;
  return {
    ...payload,
    problems: recordList(payload, "problems").map((problem) => ({ ...problem, domain: scope }))
  };
}
