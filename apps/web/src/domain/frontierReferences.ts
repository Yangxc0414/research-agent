import type { FrontierReference } from "./types";

export function frontierReferenceKey(reference: FrontierReference): string {
  return `${reference.planSha256}/${reference.candidateId}`;
}

export function addFrontierReference(references: FrontierReference[], reference: FrontierReference): FrontierReference[] {
  const key = frontierReferenceKey(reference);
  const existing = references.find((item) => frontierReferenceKey(item) === key);
  if (!existing) return [...references, reference];
  return references.map((item) => item === existing ? { ...existing, ...reference } : item);
}

export function normalizeFrontierReferences(value: unknown): FrontierReference[] | undefined {
  if (!Array.isArray(value)) return undefined;
  const references: FrontierReference[] = [];
  const keys = new Set<string>();
  for (const entry of value) {
    if (!entry || typeof entry !== "object") continue;
    const { candidateId, planSha256, fixture, scope, title, problem, method, mechanism, observation,
      baselines, signalRefs, problemRef, nearestRefs, planInput, blueprint, blueprintSha256, blueprintStatus } = entry as Partial<FrontierReference>;
    if (typeof candidateId !== "string" || !candidateId || typeof planSha256 !== "string"
      || !/^[a-f0-9]{64}$/.test(planSha256) || typeof fixture !== "boolean"
      || typeof scope !== "string" || typeof title !== "string" || typeof problem !== "string"
      || typeof method !== "string" || typeof mechanism !== "string" || typeof observation !== "string"
      || typeof problemRef !== "string" || !isStringList(baselines) || !isStringList(signalRefs)
      || !isStringList(nearestRefs)) continue;
    const reference = { candidateId, planSha256, fixture, scope, title, problem, method, mechanism,
      observation, baselines, signalRefs, problemRef, nearestRefs,
      planInput: planInput && typeof planInput === "object" && !Array.isArray(planInput) ? planInput : undefined,
      blueprint: blueprint && typeof blueprint === "object" && !Array.isArray(blueprint) ? blueprint : undefined,
      blueprintSha256: typeof blueprintSha256 === "string" ? blueprintSha256 : undefined,
      blueprintStatus: typeof blueprintStatus === "string" ? blueprintStatus : undefined };
    const key = frontierReferenceKey(reference);
    if (keys.has(key)) continue;
    references.push(reference);
    keys.add(key);
  }
  return references.length ? references : undefined;
}

function isStringList(value: unknown): value is string[] {
  return Array.isArray(value) && value.every((entry) => typeof entry === "string");
}
