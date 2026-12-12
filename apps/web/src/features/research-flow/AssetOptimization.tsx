import { useEffect, useState } from "react";
import type { PaperAssetJob, ResearchSession, WorkingPaper } from "../../adapters/researchFlowApi";
import { researchFlowApi } from "../../adapters/researchFlowApi";
import type { Act } from "./ProblemAndPlan";
import { runtimeUrl } from "../../adapters/runtimeApi";
import { authHeaders } from "../../adapters/runtimeAuth";
import { requireRuntime } from "../../domain/capabilities";
import { assetElapsedLabel, assetJobActive, assetPhaseLabel, assetRowState, ASSET_KIND_LABELS,
         anyAssetJobActive, figureCandidateGroups } from "./assetJobs";
import type { AssetAction } from "./assetJobs";

const ACTION_BY_KIND: Record<PaperAssetJob["kind"], "optimize_paper_figure" | "optimize_paper_tables"> = {
  figure: "optimize_paper_figure",
  table: "optimize_paper_tables",
};

const STATUS_NOTE: Record<PaperAssetJob["status"], string> = {
  running: "正在运行，原稿仍可查看",
  succeeded: "已结束",
  needs_review: "候选待人工复核，原图与稿版本不变",
  failed: "失败，原稿未改动",
  stale: "提交时基线已不可叠加，候选保留为审计产物",
  abandoned: "已放弃，半成品未装入论文",
};

function CandidateFigure({ session, artifactId }: { session: ResearchSession; artifactId?: string }) {
  const [svg, setSvg] = useState("");
  useEffect(() => {
    setSvg("");
    const artifact = session.artifacts.find((item) => item.id === artifactId);
    if (!artifact) return;
    let cancelled = false;
    requireRuntime(artifact.url);
    void fetch(runtimeUrl(artifact.url), { headers: authHeaders(), signal: AbortSignal.timeout(15000) })
      .then(async (response) => {
        const text = await response.text();
        if (!cancelled && response.ok && text.trim().startsWith("<svg")) setSvg(text);
      })
      .catch(() => undefined);
    return () => { cancelled = true; };
  }, [session, artifactId]);
  if (!artifactId || !svg) return null;
  return <figure className="rf-candidate">
    <img src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`} alt="候选方法图预览" />
    <figcaption>候选方法图（未插入当前稿）</figcaption>
  </figure>;
}

function AssetJobRow({ session, paper, job, kind, locked, act }: {
  session: ResearchSession; paper: WorkingPaper; job: PaperAssetJob | null;
  kind: PaperAssetJob["kind"]; locked: boolean;
  act: (action: AssetAction, payload?: Record<string, unknown>) => void;
}) {
  const label = ASSET_KIND_LABELS[kind];
  const action = ACTION_BY_KIND[kind];
  const state = assetRowState(kind, job, paper);
  const candidates = (job?.candidate_artifact_ids ?? []).map((id) => session.artifacts.find((item) => item.id === id))
    .filter((item): item is NonNullable<typeof item> => Boolean(item));
  const issues = (job?.error ?? "").split("；").map((item) => item.trim()).filter(Boolean).slice(0, 3);
  const start = (payload: Record<string, unknown> = {}) => act(action, { paper_sha256: paper.paper_sha256, ...payload });
  const current = kind === "figure"
    ? (state.alreadyApplied ? "当前：工作流方法图（矢量，可编辑）" : "当前：默认组件示意图")
    : (state.alreadyApplied ? `当前：优化表格 · ${paper.display_tables?.length ?? 0} 张` : "当前：默认表格");
  return <div className="rf-asset-row" data-kind={kind} data-status={state.running ? "running" : job?.status ?? "idle"}>
    <div className="rf-asset-main">
      <b>{label}</b>
      <span className="rf-asset-state">
        {state.running && <span role="status">{assetPhaseLabel(job?.progress ?? "") || "已启动"} · 已用时 {assetElapsedLabel(job?.started_at ?? "", "")}</span>}
        {!state.running && job && <span>{STATUS_NOTE[job.status]}{job.finished_at ? ` · 用时 ${assetElapsedLabel(job.started_at, job.finished_at)}` : ""}</span>}
        {!state.running && !job && <span>{current}</span>}
        {state.inserted && <span className="rf-asset-ok">{kind === "figure"
        ? (state.manual ? "已插入当前稿 · 人工确认（审阅问题见审阅记录）" : "已插入当前稿 · 审阅通过")
        : `已插入当前稿 · ${paper.display_tables?.length ?? 0} 张表`}</span>}
      </span>
      {state.interrupted && <span role="status" className="rf-asset-warn">上次优化已中断，原稿未改动。</span>}
    </div>
    <div className="rf-asset-actions">
      {state.interrupted
        ? <>
          <button type="button" disabled={locked} onClick={() => start({ resume: true })}>继续优化{label}（沿用原任务）</button>
          <button type="button" disabled={locked} onClick={() => start()}>重新优化{label}</button>
        </>
        : state.failedResumable
          ? <>
            <button type="button" disabled={locked} onClick={() => start()}>{state.primaryLabel}</button>
            <button type="button" disabled={locked} onClick={() => start({ resume: true })}>继续上次任务（如已完成绘制则直接进入审阅）</button>
          </>
          : <button type="button" className={state.alreadyApplied || state.inserted ? undefined : "rf-primary"}
                    disabled={locked || state.running} onClick={() => start()}>{state.primaryLabel}</button>}
    </div>
    {job?.status === "needs_review" && <div className="rf-asset-detail">
      <CandidateFigure session={session} artifactId={candidates.find((item) => item.kind === "image" && item.name.endsWith(".svg"))?.id} />
      {issues.length > 0 && <ul>{issues.map((issue, index) => <li key={index}>{issue}</li>)}</ul>}
      <div className="rf-actions">
        <button type="button" className="rf-primary" disabled={locked}
                onClick={() => act("insert_paper_figure", { paper_sha256: paper.paper_sha256, job_id: job?.job_id ?? "" })}>
          插入此候选为当前方法图（人工确认上述审阅问题）
        </button>
      </div>
      <p className="rf-muted">插入不重跑 DSH；也可忽略候选、下载审阅记录并确认当前原稿。</p>
    </div>}
    {(job?.status === "failed" || job?.status === "stale") && job.error && <p className="rf-asset-error" role="alert">{job.error}</p>}
    {candidates.length > 0 && job?.status !== "running" && <details className="rf-asset-files">
      <summary>任务产物（{candidates.length}）</summary>
      <div className="rf-actions">{candidates.map((item) =>
        <button key={item.id} type="button" onClick={() => void researchFlowApi.download(session.session_id, item)}>下载 {item.name}</button>)}</div>
    </details>}
  </div>;
}

function FigureCandidateHistory({ session, paper, currentJobId, figureActive, disabled, act }: {
  session: ResearchSession; paper: WorkingPaper; currentJobId: string;
  figureActive: boolean; disabled: boolean;
  act: (action: AssetAction, payload?: Record<string, unknown>) => void;
}) {
  const groups = figureCandidateGroups(session.artifacts);
  if (groups.length === 0) return null;
  return <details className="rf-asset-files rf-asset-history">
    <summary>历史方法图候选（{groups.length}）</summary>
    <p className="rf-muted">选择任一历史任务的最终图插入当前稿；不重跑 DSH，审阅问题由你人工确认。</p>
    {groups.map((group) => <div key={group.job_id} className="rf-candidate-group"
                               data-current={group.job_id === currentJobId || undefined}>
      <CandidateFigure session={session} artifactId={group.svg.id} />
      <div className="rf-actions">
        <button type="button" disabled={disabled || figureActive}
                onClick={() => act("insert_paper_figure", { paper_sha256: paper.paper_sha256, job_id: group.job_id })}>
          插入此候选为当前方法图
        </button>
        {group.files.map((item) =>
          <button key={item.id} type="button" onClick={() => void researchFlowApi.download(session.session_id, item)}>下载 {item.name}</button>)}
      </div>
    </div>)}
  </details>;
}

export function PaperAssetJobsPanel({ session, paper, disabled, act }: {
  session: ResearchSession; paper: WorkingPaper; disabled: boolean; act: Act;
}) {
  const jobs = session.paper_asset_jobs ?? { figure: null, table: null };
  const trigger = (action: AssetAction, payload?: Record<string, unknown>) => {
    void act(action, payload);
  };
  return <section className="rf-asset-jobs" aria-label="图表优化（可选）">
    <h4>图表优化（可选）</h4>
    <p className="rf-muted">优化只替换对应资产并形成新稿版本；正文、研究问题、数值与结果槽位不变。图、表两项可同时运行，互不覆盖。</p>
    <div className="rf-asset-rows">
      {(["figure", "table"] as const).map((kind) =>
        <AssetJobRow key={kind} session={session} paper={paper} job={jobs[kind]} kind={kind}
                     locked={disabled} act={trigger} />)}
    </div>
    {paper.asset_rendering?.float_layout !== "v1" && <div className="rf-asset-row" data-kind="layout">
      <div className="rf-asset-main">
        <b>双栏版式</b>
        <span className="rf-asset-state">合并重复结果表，短表改用单栏，并减少表格浮动页空白</span>
      </div>
      <div className="rf-asset-actions">
        <button type="button" className="rf-primary" disabled={disabled || anyAssetJobActive(jobs)}
                onClick={() => trigger("relayout_paper", { paper_sha256: paper.paper_sha256 })}>按新版式重排</button>
      </div>
      <p className="rf-muted">只重算 Markdown、LaTeX 与 PDF；正文、研究问题、结果槽位和已插入图表不变。</p>
    </div>}
    <FigureCandidateHistory session={session} paper={paper} currentJobId={jobs.figure?.job_id ?? ""}
                            figureActive={assetJobActive(jobs.figure)} disabled={disabled} act={trigger} />
  </section>;
}
