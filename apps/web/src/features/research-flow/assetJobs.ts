import type { FlowArtifact, PaperAssetJob, WorkingPaper } from "../../adapters/researchFlowApi";

export const ASSET_KIND_LABELS: Record<PaperAssetJob["kind"], string> = { figure: "方法图", table: "结果表" };

/** Manual insertion reuses an already exported candidate instead of running a new DSH round. */
export type AssetAction = "optimize_paper_figure" | "optimize_paper_tables" | "insert_paper_figure" | "relayout_paper";

/** Human label for a job-directory progress phase (design/197 §3.3). */
export function assetPhaseLabel(progress: string): string {
  if (!progress) return "";
  const draw = /^draw-(\d+)$/.exec(progress);
  if (draw) return `绘制场景（第 ${draw[1]} 轮）`;
  const review = /^review-(\d+)$/.exec(progress);
  if (review) return `独立看图审阅（第 ${review[1]} 轮）`;
  const design = /^table-design-(\d+)$/.exec(progress);
  if (design) return `选取范表并生成版式（第 ${design[1]} 轮）`;
  return { export: "导出 SVG / PNG / PPTX", "table-select": "选择范表", "table-validate": "校验槽位覆盖" }[progress] ?? progress;
}

export function assetElapsedLabel(startedAt: string, finishedAt: string, nowMs = Date.now()): string {
  const start = Date.parse(startedAt);
  const end = finishedAt ? Date.parse(finishedAt) : nowMs;
  if (!Number.isFinite(start) || !Number.isFinite(end) || end < start) return "";
  const seconds = Math.round((end - start) / 1000);
  if (seconds < 60) return `${seconds} 秒`;
  return `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
}

/** Whether a job slot is actually executing right now (interrupted jobs are not active). */
export function assetJobActive(job: PaperAssetJob | null | undefined): boolean {
  return job?.status === "running" && job.interrupted !== true;
}

export function anyAssetJobActive(jobs: { figure?: PaperAssetJob | null; table?: PaperAssetJob | null } | undefined): boolean {
  return assetJobActive(jobs?.figure) || assetJobActive(jobs?.table);
}

/**
 * Pure view state for one optimization row: button wording always describes the real outcome
 * (design/197 §3.1) and disabled follows same-kind serialization, never the other kind.
 */
export interface AssetRowState {
  running: boolean;
  interrupted: boolean;
  inserted: boolean;
  manual: boolean;
  alreadyApplied: boolean;
  failedResumable: boolean;
  primaryLabel: string;
}

export function assetRowState(kind: PaperAssetJob["kind"], job: PaperAssetJob | null | undefined,
                              paper: WorkingPaper): AssetRowState {
  const label = ASSET_KIND_LABELS[kind];
  const running = assetJobActive(job);
  const interrupted = job?.status === "running" && job.interrupted === true;
  const inserted = job?.status === "succeeded" && job.result_paper_sha256 === paper.paper_sha256;
  const alreadyApplied = kind === "figure"
    ? (paper.figures?.some((figure) => figure.figure_id === "FIG-METHOD" && figure.publication_asset === true) === true)
    : paper.asset_rendering?.styled_tables === "v1";
  // A failed figure job may already hold a finished-but-unreviewed scene; resume keeps the
  // job directory so the platform continues at review instead of redrawing (design/197 §4.3).
  const failedResumable = kind === "figure" && job?.status === "failed";
  const manual = Boolean(job?.manual_insert);
  const primaryLabel = running ? `正在优化${label}…`
    : interrupted ? `重新优化${label}`
      : inserted || alreadyApplied ? `重新优化${label}并插入`
        : job?.status === "failed" ? `重试优化${label}并插入`
          : job?.status === "stale" ? `在最新稿上重新优化${label}`
            : `优化${label}并插入`;
  return { running, interrupted, inserted, manual, alreadyApplied, failedResumable, primaryLabel };
}

/** One picker entry: a figure job whose final SVG is registered as a session artifact. */
export interface FigureCandidateGroup {
  job_id: string;
  svg: FlowArtifact;
  files: FlowArtifact[];
}

/**
 * Group registered figure-job candidate artifacts by job id, newest registration first
 * (design/197 v3). A job appears exactly when its exported final SVG survived hashing and
 * registration; failed jobs (job-error only) and the current running job stay invisible.
 */
export function figureCandidateGroups(artifacts: FlowArtifact[]): FigureCandidateGroup[] {
  const svgByJob = new Map<string, FlowArtifact>();
  for (const artifact of artifacts) {
    const match = /^paper-(asset-[0-9a-f]+)-method\.svg$/.exec(artifact.id);
    if (!match || svgByJob.has(match[1])) continue;
    svgByJob.set(match[1], artifact);
  }
  return [...svgByJob.keys()].reverse().map((job_id) => {
    const prefix = `paper-${job_id}-`;
    const svg = svgByJob.get(job_id)!;
    const files = artifacts.filter((item) => item.id.startsWith(prefix));
    return { job_id, svg, files };
  });
}

/**
 * Poll delay for a session that may carry long artwork jobs: steady 2 s for stage generation
 * (capped by the caller), exponential 2 s→15 s backoff with no fixed cap while jobs run
 * (design/197 §3.3).
 */
export function nextPollDelay(pollCount: number, assetActive: boolean): number {
  if (!assetActive) return 2000;
  return Math.min(2000 * Math.pow(1.6, Math.max(0, pollCount - 1)), 15000);
}
