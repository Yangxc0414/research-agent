import type { Card, Message, ResearchTask } from "./types";

export type RuntimeRunCard = Extract<Card, { type: "runtime-run" }>;
export type HistoryFilter = "all" | "events" | "artifacts" | "gates" | "warnings";
export type ArtifactOrigin = "human" | "execution" | "rule" | "agent";

export interface HistoryGroup {
  stage: string;
  label: string;
  events: NonNullable<RuntimeRunCard["eventLog"]>;
  artifacts: NonNullable<RuntimeRunCard["artifacts"]>;
}

const STAGE_LABELS: Record<string, string> = {
  S0: "问题框定",
  S1: "文献检索",
  "S1b": "跨来源综合",
  S2: "假设收敛",
  "S2–S3": "假设收敛",
  S4: "研究设计",
  S5: "执行与证据",
  "S5a": "复现执行",
  "S5b": "证据判定",
  S6: "结果图",
  S8: "写作与评审",
  "S8–S12": "写作与评审",
  S13: "闭包检查",
  "S13–S16": "闭包检查",
  META: "自改进",
  workflow: "动态工作流",
  composition: "过程建模",
  run: "运行记录"
};

const STAGE_ALIASES: Record<string, string> = {
  literature: "S1",
  idea: "S2–S3",
  experiment: "S4",
  run: "S5",
  figure: "S6",
  paper: "S8–S12",
  closure: "S13–S16"
};

function normalizeStage(stage: string): string {
  return STAGE_ALIASES[stage] ?? stage;
}

export function stageLabel(stage: string): string {
  return STAGE_LABELS[normalizeStage(stage)] ?? stage;
}

export function activeTranscript(task: ResearchTask): Message[] {
  const messages = task.messages ?? [];
  const originFor = (item: Message) =>
    item.origin ?? (task.runtime ? "live_run" : task.replay?.basis === "real" || task.replay?.basis === "fixture" ? "recorded_run" : "teaching");
  const liveHistory = Boolean(task.runtime) || messages.some((item) => originFor(item) === "live_run");
  return liveHistory ? messages.filter((item) => originFor(item) === "live_run") : messages;
}

export function artifactStage(path: string): string {
  if (path.startsWith("workflow-")) return "workflow";
  if (path.startsWith("claim/")) return "S5b";
  if (path.startsWith("run/")) return path.includes("claim") ? "S5b" : "S5";
  if (path.startsWith("closure")) return "S13–S16";
  if (path.startsWith("manuscript") || path.startsWith("writing") || path.startsWith("paper")) return "S8–S12";
  if (path.startsWith("figure") || path.startsWith("result-figure")) return "S6";
  if (path.startsWith("security-report")) return "S5";
  if (path.startsWith("protocol") || path.startsWith("experiment") || path.startsWith("design")) return "S4";
  if (path.startsWith("idea") || path.startsWith("g1-")) return "S2–S3";
  if (path.startsWith("research-frame") || path.startsWith("frontier-plan") || path.startsWith("research-blueprint")) return "S0";
  if (path.startsWith("synthesis")) return "S1b";
  if (path.startsWith("literature") || path.startsWith("source")) return "S1";
  return "run";
}

export function artifactOrigin(path: string): ArtifactOrigin {
  if (/(?:^|\/)(?:g1-decision|protocol-card|claim|closure-signature|signature)\.json$/.test(path)) return "human";
  if (/(?:run-capsule|metrics|execution|receipt|artifact-manifest)/.test(path) || /(?:^|\/)ea\.json$/.test(path)) return "execution";
  if (/(?:audit|workflow-(?:plan|receipt|state)|method-(?:check|support)|synthesis-matrix|frontier-plan|research-blueprint|events\.ndjson)/.test(path)) return "rule";
  return "agent";
}

export function artifactShape(path: string): string {
  if (path === "idea.json") return "IdeaCard[] · title / hypothesis / falsification / evidence_refs";
  if (path === "experiment.json") return "DesignCard · hypothesis / baseline / metric / controls / seeds / budget";
  if (path === "paper.json") return "PaperContract · sections / draft / slots / writer_mode";
  if (path === "literature.json") return "LiteratureResult · hits / spans / coverage / brief / gaps";
  if (path === "research-frame.json") return "SecurityResearchFrame · signal / problem / solution / idea / blueprint";
  if (path === "frontier-plan.json") return "FrontierPlan · assessments / candidates / review / plan_sha256";
  if (path === "research-blueprint.json") return "ResearchBlueprint · method / efficacy / workflow / evidence / writing contracts";
  if (path === "security-report.md") return "Security evidence attachment · candidate metrics / limitations";
  if (path.endsWith("run-capsule.json")) return "RunCapsule · seeds / metrics / hashes / environment";
  if (path.endsWith("ea.json")) return "EvidenceArtifact · artifact_id / sha256 / scope";
  return "";
}

export function eventTone(event: NonNullable<RuntimeRunCard["eventLog"]>[number]): "ok" | "warn" | "bad" | "info" {
  const kind = event.type;
  const payloadStatus = String(event.data?.status ?? "");
  if (payloadStatus === "failed" || payloadStatus === "blocked") return "bad";
  if (payloadStatus === "needs_human") return "warn";
  if (["failed", "stage_failed", "gate_rejected", "run_failed"].includes(kind)) return "bad";
  if (["gate_blocked", "needs_human", "stage_repeat"].includes(kind)) return "warn";
  if (["stage_end", "stage_complete", "stage_reused", "boundary_committed", "run_complete"].includes(kind)) return "ok";
  return "info";
}

export function buildRuntimeHistory(card: RuntimeRunCard): HistoryGroup[] {
  const groups = new Map<string, HistoryGroup>();
  const ensure = (stage: string): HistoryGroup => {
    const key = stage || "run";
    if (!groups.has(key)) {
      groups.set(key, { stage: key, label: stageLabel(key), events: [], artifacts: [] });
    }
    return groups.get(key)!;
  };
  for (const event of card.eventLog ?? []) {
    ensure(normalizeStage(event.stage ?? "run")).events.push(event);
  }
  for (const artifact of card.artifacts ?? []) {
    ensure(artifactStage(artifact.path)).artifacts.push(artifact);
  }
  return [...groups.values()];
}
