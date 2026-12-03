import { useEffect, useRef, useState } from "react";
import {
  createRun as startRuntimeRun, generateFrameProblems, generateFrameSolutions, getRun,
  loadFrameSourceJobs, loadRunArtifactJson, loadRunArtifacts, probeRuntime
} from "../adapters/runtimeApi";
import type {
  FrameHostPending, FrameSourceJob, FrameSourcePool, ResearchFrame,
  RunJob, RuntimeHealth, SolutionSpaceResult
} from "../adapters/runtimeApi";
import { g1DecisionCommand } from "../domain/gateCommands";
import { HostModelPanel } from "./HostModelPanel";

export type { ResearchFrame } from "../adapters/runtimeApi";

type PanelProps = { jobId?: string; jobDir?: string; jobStatus?: string };
type Snapshot = { frame: ResearchFrame | null; solution: SolutionSpaceResult | null; hasLiterature: boolean };

const PROBLEM_SOURCE_LABEL: Record<string, string> = {
  coverage_gap: "检索覆盖缺口（不是科学问题）",
  span_limitation_sentence: "全文局限摘录 · 未经模型解释",
  unreviewed_limitation_excerpt: "全文局限摘录 · 未经模型解释（无可用模型）",
  model: "模型分析全文片段",
  model_grounded: "模型分析全文片段"
};
const STATUS_LABEL: Record<string, string> = {
  ready_for_review: "方案待审阅", candidate_needs_human: "方案待人工复核", needs_model: "缺少可用模型", needs_evidence: "需要补全文证据",
  model_error: "模型生成失败", no_qualified_solutions: "没有合格方案"
};
const errorText = (error: unknown) => error instanceof Error ? error.message : String(error);
function actionError(error: unknown): string {
  const text = errorText(error);
  if (text.startsWith("409")) return `框架或来源已过期，请刷新后重新选择。${text}`;
  if (text.startsWith("404")) return `任务或产物不存在，请刷新来源列表。${text}`;
  if (text.startsWith("400")) return `来源或选择无效，请核对全文、问题与解决环节。${text}`;
  if (text.startsWith("503") && text.includes("model unavailable")) return `模型不可用，请检查模型设置后重试。${text}`;
  return text;
}
function isPending(value: ResearchFrame | SolutionSpaceResult | FrameHostPending): value is FrameHostPending {
  return value.status === "pending_host_turn" && "turn_id" in value;
}

function EvidenceRefs({ label, refs }: { label: string; refs?: string[] }) {
  return <div className="frame-evidence-refs">
    <b>{label}</b>
    {refs?.length ? <ul>{refs.map((ref, index) => <li key={`${ref}-${index}`}><code>{ref}</code></li>)}</ul>
      : <p className="run-hint">未提供引用</p>}
  </div>;
}

function SourcePool({ title, pool }: { title: string; pool?: FrameSourcePool }) {
  return <div className="frame-source-pool" aria-label={title}>
    <h4>{title}</h4>
    {!pool ? <p className="run-hint">尚无来源池回执；生成问题后可查看领域来源，生成方案后可查看技术来源。</p> : <>
      <p className="run-hint">查询：{pool.query || "未记录"}</p>
      <p className="run-hint">{pool.source_count} 篇来源 · {pool.span_count} 个全文片段</p>
      <ul className="frame-source-cards">
        {pool.sources.map((source) => <li key={source.source_id}>
          <b>{source.title || source.source_id}</b>
          <small>{source.source_id} · {source.year ?? "年份未记录"}</small>
          {!!source.sections?.length && <small>章节：{source.sections.join(" / ")}</small>}
        </li>)}
      </ul>
      {pool.span_count === 0 && <p className="role-alert">没有可定位全文；摘要只能作线索。</p>}
    </>}
  </div>;
}

/** A keyed session prevents an earlier job's asynchronous replies from entering a new job. */
export function ResearchFramePanel(props: PanelProps) {
  return <FrameSession key={props.jobId ?? "no-job"} {...props} />;
}

function FrameSession({ jobId, jobDir, jobStatus }: PanelProps) {
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!jobId) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    void (async () => {
      try {
        const artifacts = await loadRunArtifacts(jobId);
        const find = (name: string) => artifacts.find((item) => item.path.replace(/\\/g, "/").split("/").pop() === name);
        const frameFile = find("research-frame.json");
        const solutionFile = find("solution-space.json");
        const [frame, solution] = await Promise.all([
          frameFile ? loadRunArtifactJson<ResearchFrame>(frameFile.url) : null,
          solutionFile ? loadRunArtifactJson<SolutionSpaceResult>(solutionFile.url) : null
        ]);
        if (!cancelled) setSnapshot({ frame, solution, hasLiterature: Boolean(find("literature.json")) });
      } catch (caught) {
        if (!cancelled) setError(errorText(caught));
      } finally {
        if (!cancelled) setLoading(false);
      }
    })();
    return () => { cancelled = true; };
  }, [jobId, jobStatus, refresh]);

  if (!jobId) return <div className="context-stack"><section className="context-section">
    <div className="section-title"><span>研究框架</span><em>NO RUN</em></div>
    <p className="context-empty">尚未选择运行。在「运行」提交文献任务后，可从领域全文的实验、讨论与限制中生成问题。</p>
  </section></div>;

  return <div className="context-stack research-frame-panel">
    <section className="context-section">
      <div className="section-title"><span>研究框架</span><em>研究草案 · 非 G1 签核</em></div>
      <p className="run-hint">任务 {jobId} · {jobStatus || "状态未报告"}</p>
      <button type="button" className="control" disabled={loading || busy} onClick={() => setRefresh((value) => value + 1)}>
        {loading ? "正在刷新…" : "刷新框架与方案"}
      </button>
      {error && <p className="role-alert" role="alert">读取产物失败：{error}。请重试刷新；未把失败当作空任务。</p>}
      {loading && <p className="run-hint" role="status">正在读取研究框架与方案…</p>}
    </section>
    {snapshot && (snapshot.frame && snapshot.frame.schema_version !== "generic-research-frame-0.1"
      ? <LegacyFrame frame={snapshot.frame} jobDir={jobDir} />
      : <GenericFrame
          jobId={jobId} jobStatus={jobStatus} snapshot={snapshot} locked={loading || Boolean(error)}
          refreshKey={refresh} onBusy={setBusy}
          onFrame={(frame) => setSnapshot((current) => current ? { ...current, frame } : current)}
          onSolution={(solution) => setSnapshot((current) => current ? { ...current, solution } : current)}
        />)}
  </div>;
}

function GenericFrame({ jobId, jobStatus, snapshot, locked, refreshKey, onBusy, onFrame, onSolution }: {
  jobId: string; jobStatus?: string; snapshot: Snapshot; locked: boolean; refreshKey: number;
  onBusy: (busy: boolean) => void; onFrame: (frame: ResearchFrame) => void;
  onSolution: (solution: SolutionSpaceResult | null) => void;
}) {
  const { frame, solution, hasLiterature } = snapshot;
  const [problemId, setProblemId] = useState(solution?.problem_id ?? "");
  const [stage, setStage] = useState(solution?.problem_stage ?? "");
  const [technologyId, setTechnologyId] = useState(solution?.technology_job_id ?? "");
  const [sources, setSources] = useState<FrameSourceJob[]>([]);
  const [sourcesLoading, setSourcesLoading] = useState(true);
  const [sourcesError, setSourcesError] = useState("");
  const [sourceRefresh, setSourceRefresh] = useState(0);
  const [health, setHealth] = useState<RuntimeHealth | null>(null);
  const [healthError, setHealthError] = useState("");
  const [sourceKind, setSourceKind] = useState<"" | "local" | "real_corpus">("");
  const [query, setQuery] = useState<string | null>(null);
  const [createdJob, setCreatedJob] = useState<RunJob | null>(null);
  const [createdJobError, setCreatedJobError] = useState("");
  const [busy, setBusy] = useState<"" | "problems" | "solutions" | "source">("");
  const [error, setError] = useState("");
  const [pending, setPending] = useState<FrameHostPending | null>(null);
  const mounted = useRef(true);
  const latest = useRef({ frame, locked });
  latest.current = { frame, locked };
  const createdJobId = createdJob?.job_id;

  useEffect(() => {
    mounted.current = true;
    return () => { mounted.current = false; onBusy(false); };
  }, [onBusy]);

  // Bounded refresh only: never poll the source task or assume that it has completed.
  useEffect(() => {
    let cancelled = false;
    setSourcesLoading(true);
    setSourcesError("");
    void loadFrameSourceJobs().then((result) => {
      if (!cancelled) setSources(result.sources);
    }).catch((caught) => {
      if (!cancelled) { setSources([]); setSourcesError(errorText(caught)); }
    }).finally(() => { if (!cancelled) setSourcesLoading(false); });
    void probeRuntime().then((result) => {
      if (!cancelled) { setHealth(result); setHealthError(""); }
    }).catch((caught) => {
      if (!cancelled) { setHealth(null); setHealthError(errorText(caught)); }
    });
    if (createdJobId) {
      setCreatedJobError("");
      void getRun(createdJobId).then((job) => {
        if (!cancelled) setCreatedJob(job);
      }).catch((caught) => { if (!cancelled) setCreatedJobError(errorText(caught)); });
    }
    return () => { cancelled = true; };
  }, [jobId, jobStatus, sourceRefresh, refreshKey, createdJobId]);

  const problems = frame?.problem_space?.problems ?? [];
  const selectedProblem = problems.find((problem) => problem.id === problemId);
  const selectedSource = sources.find((source) => source.job_id === technologyId);
  const usable = (source: FrameSourceJob) => source.job_id !== jobId && source.span_count > 0
    && source.fixture_mode === Boolean(frame?.fixture_mode);
  const sourceReady = Boolean(selectedSource && usable(selectedSource) && !sourcesError && !sourcesLoading);
  const disabled = locked || Boolean(busy);
  const problemSource = sources.find((source) => source.job_id === jobId);
  const problemEvidenceChanged = Boolean(frame?.problem_literature_sha256 && problemSource?.literature_sha256
    && frame.problem_literature_sha256 !== problemSource.literature_sha256);
  const canGenerate = !disabled && jobStatus === "completed" && Boolean(frame?.frame_sha256)
    && !problemEvidenceChanged && Boolean(selectedProblem) && Boolean(stage.trim()) && sourceReady;
  const queryValue = query ?? stage;
  const sourceConfigured = sourceKind === "local" ? health?.local_corpus === true
    : sourceKind === "real_corpus" && health?.real_corpus === true;
  const savedSource = sources.find((source) => source.job_id === solution?.technology_job_id);
  const stale = solution && (!frame?.frame_sha256 || solution.problem_frame_sha256 !== frame.frame_sha256
    ? "问题框架 SHA 不匹配"
    : problemEvidenceChanged ? "领域文献 SHA 已变化，请重新生成问题"
    : savedSource?.literature_sha256 && savedSource.literature_sha256 !== solution.technology_literature_sha256
      ? "技术文献 SHA 已变化" : "");
  const selectionChanged = solution && (solution.problem_id !== problemId || solution.problem_stage !== stage.trim()
    || solution.technology_job_id !== technologyId);
  const currentSolution = solution && !stale && !selectionChanged ? solution : null;
  const resultUnavailable = currentSolution && !sourceReady && !sourcesLoading;

  const begin = (kind: typeof busy) => { setBusy(kind); onBusy(true); setError(""); setPending(null); };
  const end = () => { if (mounted.current) { setBusy(""); onBusy(false); } };
  const generateProblems = async () => {
    begin("problems");
    try {
      const result = await generateFrameProblems(jobId);
      if (!mounted.current) return;
      if (isPending(result)) { setPending(result); return; }
      onFrame(result);
      setProblemId(""); setStage("");
    } catch (caught) { if (mounted.current) setError(actionError(caught)); }
    finally { end(); }
  };
  const generateSolutions = async () => {
    if (!canGenerate || !frame?.frame_sha256) return;
    const requestedHash = frame.frame_sha256;
    begin("solutions");
    onSolution(null);
    try {
      const result = await generateFrameSolutions({
        job_id: jobId, technology_job_id: technologyId, problem_id: problemId,
        problem_stage: stage.trim(), expected_frame_sha256: requestedHash
      });
      if (!mounted.current) return;
      if (latest.current.locked || latest.current.frame?.frame_sha256 !== requestedHash) {
        setError("请求期间框架已刷新或改变，请重新核对选择并生成。"); return;
      }
      if (isPending(result)) setPending(result);
      else onSolution(result);
    } catch (caught) { if (mounted.current) setError(actionError(caught)); }
    finally { end(); }
  };
  const prepareSource = async () => {
    if (!sourceConfigured || queryValue.trim().length < 2 || queryValue.trim().length > 500) return;
    begin("source");
    try {
      const job = await startRuntimeRun({
        topic: queryValue.trim(), task_type: "literature_review", article_pages: 0,
        local_corpus: sourceKind === "local", real_corpus: sourceKind === "real_corpus",
        openalex: false, run_dataset: "", flow_mode: "strict", max_sources: 6
      });
      if (!mounted.current) return;
      if (!job.job_id) throw new Error("运行服务未返回任务编号；请到运行历史核对，避免重复提交。");
      setCreatedJob(job);
      setSourceRefresh((value) => value + 1);
    } catch (caught) { if (mounted.current) setError(actionError(caught)); }
    finally { end(); }
  };

  return <>
    <section className="context-section">
      <div className="section-title"><span>01 · 领域问题证据</span><em>{frame?.status ?? "尚未生成"}</em></div>
      <p className="run-hint">问题来自本任务领域全文的实验、讨论与限制；技术材料不会反向充当领域问题。</p>
      {frame?.fixture_mode && <p className="role-alert" role="note">固定样本（fixture）仅供演练，不是真实研究证据。</p>}
      <SourcePool title="领域问题证据池" pool={frame?.source_pools?.problem} />
      {frame?.problem_space?.source && <p className="run-hint">问题提取：{({ model: "模型分析全文片段", excerpts_only: "无可用模型，仅保留未解释的局限摘录", model_error: "模型失败", needs_evidence: "没有足够证据形成问题" } as Record<string, string>)[frame.problem_space.source] ?? frame.problem_space.source}</p>}
      {problemEvidenceChanged && <p className="role-alert">领域文献已变化，请重新生成问题后再选择方案。</p>}
      {!hasLiterature && <p className="context-empty">{jobStatus === "failed" ? "任务失败，尚无 literature.json。请在运行面板核对失败原因。"
        : jobStatus === "running" || jobStatus === "queued" ? "文献任务尚未完成；完成后将自动刷新，也可手动刷新。"
        : "该任务没有文献产物，暂不能生成问题。请先完成领域文献任务。"}</p>}
      {hasLiterature && !frame && <p className="run-hint">已有文献产物，可直接生成问题，无需重跑原任务；此动作不检索网络。</p>}
      <button type="button" className="control" disabled={disabled || !hasLiterature || jobStatus !== "completed"} onClick={() => void generateProblems()}>
        {busy === "problems" ? "正在阅读领域全文…" : frame ? "重新生成问题" : "从领域文献生成问题"}
      </button>
      {!!frame?.warnings?.length && <ul className="frontier-records run-hint">{frame.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
      {!!frame?.problem_space?.coverage_gaps?.length && <details className="frontier-assessments">
        <summary>检索覆盖缺口（不是科学问题）</summary>
        <ul className="frontier-records">{frame.problem_space.coverage_gaps.map((gap, index) => <li key={index}>
          {typeof gap === "string" ? gap : [gap.code, gap.message || gap.detail].filter(Boolean).join(" · ")}
        </li>)}</ul>
      </details>}
    </section>

    <section className="context-section">
      <div className="section-title"><span>02 · 选择问题与解决环节</span><em>{problems.length} 个问题</em></div>
      <fieldset className="frame-form" disabled={disabled}>
        <legend className="frame-form-legend">研究草案选择</legend>
        {problems.length ? <div className="frame-problems">
          {problems.map((problem) => <label className={`frame-problem${problem.id === problemId ? " is-selected" : ""}`} key={problem.id}>
            <input type="radio" name="frame-problem" value={problem.id} checked={problemId === problem.id}
              onChange={() => { setProblemId(problem.id); setStage(problem.problem_stage ?? ""); setPending(null); }} />
            <span><b>{problem.id} · {problem.statement}</b>
              <small>{PROBLEM_SOURCE_LABEL[problem.source || ""] ?? problem.source ?? frame?.problem_space?.source ?? "来源未说明"}</small>
              {!!problem.evidence_refs?.length && <small>问题引用：{problem.evidence_refs.join(" · ")}</small>}
            </span>
          </label>)}
        </div> : <p className="context-empty">尚无可选问题。无全文时先补领域来源；无模型时只展示未解释的局限摘录，不用覆盖缺口凑问题。</p>}
        <label className="frame-field">要解决的环节
          <input className="control" value={stage} maxLength={200} onChange={(event) => { setStage(event.target.value); setPending(null); }}
            disabled={!selectedProblem} placeholder="先选问题，再明确需要改进的环节" />
        </label>
        <p className="run-hint">可编辑模型建议的环节，再据此寻找跨域技术。选择不是 G1 批准。</p>
      </fieldset>
    </section>

    <section className="context-section">
      <div className="section-title"><span>03 · 独立技术文献任务</span><em>单独选择来源</em></div>
      <p className="run-hint">两个任务可重叠论文；独立任务不自动等于跨学科。请按所选环节寻找可迁移技术，而非同池自动凑 A+B。</p>
      <fieldset className="frame-form" disabled={disabled}>
        <legend className="frame-form-legend">技术来源选择</legend>
        <label className="frame-field">技术文献任务
          <select className="control" aria-label="技术文献任务" value={technologyId} onChange={(event) => { setTechnologyId(event.target.value); setPending(null); }} disabled={sourcesLoading}>
            <option value="">选择已完成且有全文的独立任务</option>
            {technologyId && !sources.some((source) => source.job_id === technologyId) && <option value={technologyId} disabled>{technologyId}（已不在可用列表）</option>}
            {sources.map((source) => <option key={source.job_id} value={source.job_id} disabled={!usable(source)}>
              {source.topic} · {source.job_id} · {source.source_count} 篇 / {source.span_count} 片段
              {source.job_id === jobId ? "（当前任务不可选）" : source.fixture_mode !== Boolean(frame?.fixture_mode) ? "（真实/演练来源不可混用）" : source.span_count === 0 ? "（无全文）" : source.fixture_mode ? "（固定样本 · 仅演练）" : ""}
            </option>)}
          </select>
        </label>
        <button type="button" className="control" disabled={sourcesLoading} onClick={() => setSourceRefresh((value) => value + 1)}>
          {sourcesLoading ? "正在刷新来源…" : "刷新技术来源列表"}
        </button>
        {sourcesError && <p className="role-alert" role="alert">技术来源列表读取失败：{sourcesError}</p>}
        {!sourcesLoading && !sourcesError && !sources.some(usable) && <p className="context-empty">没有可用的独立技术全文任务。可以先准备技术来源，完成后手动刷新并选择；不会自动用领域池配对。</p>}
        {selectedSource && <div className="run-hint"><p>技术查询：{selectedSource.topic}</p><p>已选来源：{selectedSource.source_kind} · {selectedSource.source_count} 篇 · {selectedSource.span_count} 个全文片段{selectedSource.fixture_mode ? " · 固定样本" : ""}</p></div>}
        <details className="frontier-assessments">
          <summary>准备技术来源</summary>
          <label className="frame-field">技术功能查询
            <textarea className="control" rows={3} value={queryValue} maxLength={500} onChange={(event) => setQuery(event.target.value)} placeholder="默认使用解决环节，可改为技术功能检索词" />
          </label>
          <label className="frame-field">技术来源语料
            <select className="control" aria-label="技术来源语料" value={sourceKind} onChange={(event) => setSourceKind(event.target.value as typeof sourceKind)}>
              <option value="">请选择已配置语料</option>
              <option value="local" disabled={!health?.local_corpus}>本地全文（服务端语料）{!health?.local_corpus ? " · 未确认可用" : ""}</option>
              <option value="real_corpus" disabled={!health?.real_corpus}>真实 CC-BY 语料{!health?.real_corpus ? " · 未确认可用" : ""}</option>
            </select>
          </label>
          {healthError && <p className="role-alert">无法检测语料配置：{healthError}。刷新来源列表可重试。</p>}
          <p className="run-hint">仅用显式选择的已配置语料新建 literature_review；不隐式联网、不跑实验、不导出文章。</p>
          <button type="button" className="control" disabled={!sourceConfigured || queryValue.trim().length < 2 || queryValue.trim().length > 500}
            onClick={() => void prepareSource()}>{busy === "source" ? "正在创建技术任务…" : "创建独立技术文献任务"}</button>
        </details>
      </fieldset>
      {createdJob && <div className="frontier-readiness" role="status">
        <b>技术任务：{createdJob.job_id}</b>
        <p>状态：{createdJob.status}。完成后点击「刷新技术来源列表」，再显式选择该任务。</p>
        {createdJob.error && <p className="role-alert">任务失败：{createdJob.error}</p>}
        {createdJobError && <p className="role-alert">状态读取失败：{createdJobError}</p>}
      </div>}
    </section>

    <section className="context-section">
      <div className="section-title"><span>04 · 生成适配方案</span><em>按当前选择生成</em></div>
      <div className="frontier-readiness">
        <ul>
          <li className={selectedProblem ? "is-ready" : "is-missing"}>{selectedProblem ? `问题 ${problemId}` : "待选领域问题"}</li>
          <li className={stage.trim() ? "is-ready" : "is-missing"}>{stage.trim() ? `环节：${stage.trim()}` : "待明确解决环节"}</li>
          <li className={sourceReady ? "is-ready" : "is-missing"}>{sourceReady ? "独立技术全文已选" : "待选可用技术全文"}</li>
        </ul>
      </div>
      <button type="button" className="control primary" disabled={!canGenerate} onClick={() => void generateSolutions()}>
        {busy === "solutions" ? "正在生成方案…" : "生成解决方案"}
      </button>
      <p className="run-hint">仅显式点击才生成。方案单独保存为 solution-space.json，不改原框架或稿件，不推进人工门。</p>
      {error && <p className="role-alert" role="alert">操作未完成：{error}</p>}
      {pending && <div className="frontier-readiness" role="status">
        <b>等待宿主模型交接 · {pending.turn_id}</b>
        <p>pending_host_turn：尚未生成成功。完成模型交接后，回到这里重新提交同一步。</p>
        <details className="frontier-assessments"><summary>打开模型交接面板</summary><HostModelPanel /></details>
      </div>}
      {stale ? <p className="role-alert" role="status">已有方案已过期：{stale}。请核对问题、环节和技术来源后重新生成。</p>
        : selectionChanged ? <p className="run-hint" role="status">选择已改变，旧方案不代表当前选择。请点击生成解决方案。</p> : null}
      {resultUnavailable && <p className="role-alert">方案所用技术任务已不可用或来源无法核对；刷新来源后重新生成，不作为当前有效结果。</p>}
      {currentSolution && sourcesLoading && <p className="run-hint" role="status">正在核对已保存方案的技术来源…</p>}
      {currentSolution && !resultUnavailable && !sourcesLoading && <div className="frame-solution" aria-label="当前方案结果" aria-live="polite">
        <h4>{STATUS_LABEL[currentSolution.status] ?? currentSolution.status}</h4>
        <p className="run-hint">状态：{currentSolution.status}</p>
        {currentSolution.fixture_mode && <p className="role-alert">固定样本方案仅供演练，不是真实研究结果。</p>}
        {currentSolution.warnings.length > 0 && <ul className="frontier-records run-hint">{currentSolution.warnings.map((warning, index) => <li key={index}>{warning}</li>)}</ul>}
        <SourcePool title="方案所用技术证据池" pool={currentSolution.source_pools.technology} />
        <p className="run-hint">与领域来源重叠：{currentSolution.source_pools.overlap_source_ids.length ? currentSolution.source_pools.overlap_source_ids.join(" · ") : "无记录的重叠来源"}；重叠与否均不证明跨学科。</p>
        {currentSolution.technical_combinations.map((proposal) => <article className="frontier-candidate" key={proposal.proposal_id}>
          <h5>{proposal.proposal_id} · {proposal.components.join(" + ")}</h5>
          <dl><dt>作用机制</dt><dd>{proposal.mechanism}</dd>
            <dt>迁移适配</dt><dd>{proposal.adaptation}</dd>
            <dt>预期观察</dt><dd>{proposal.expected_observation}</dd>
            <dt>对照基线</dt><dd>{proposal.baselines.join(" / ")}</dd></dl>
          <b>实施步骤</b><ol>{proposal.implementation_steps.map((step, index) => <li key={index}>{step}</li>)}</ol>
          <EvidenceRefs label="问题证据引用" refs={proposal.problem_evidence_refs} />
          <EvidenceRefs label="技术证据引用" refs={proposal.technology_evidence_refs} />
        </article>)}
        {!currentSolution.technical_combinations.length && <p className="context-empty">本次未产出合格方案；请按状态和警告补模型或全文证据，不回退固定组合。</p>}
        <details className="frontier-assessments"><summary>方案来源绑定</summary>
          <p className="run-hint">问题框架 SHA：<code>{currentSolution.problem_frame_sha256}</code></p>
          <p className="run-hint">技术任务：{currentSolution.technology_job_id}</p>
          <p className="run-hint">技术文献 SHA：<code>{currentSolution.technology_literature_sha256}</code></p>
        </details>
        <p className="run-hint">{currentSolution.boundary}</p>
      </div>}
      <p className="run-hint">所有选择与方案都是研究草案，不是 G1 签核；机制与迁移效果仍需验证。</p>
      {frame?.boundary && <p className="run-hint">{frame.boundary}</p>}
    </section>
  </>;
}

/** Frontier/security frames remain readable; the generic generation API does not apply to them. */
function LegacyFrame({ frame, jobDir }: { frame: ResearchFrame; jobDir?: string }) {
  const ideas = frame.idea_candidates ?? [];
  const selectedIdea = ideas.find((idea) => idea.idea_id === frame.selected_idea_id) ?? ideas[0];
  return <>
    <section className="context-section">
      <div className="section-title"><span>既有前沿 / 安全研究框架</span><em>{frame.status}</em></div>
      <p className="run-hint">只读展示 · {frame.schema_version}。双来源生成接口仅适用于通用研究框架。</p>
      <p className="run-hint">{frame.domain} · {frame.question}</p>
      {frame.fixture_mode && <p className="role-alert">固定样本，仅供演练。</p>}
    </section>
    <section className="context-section"><div className="section-title"><span>信号空间</span></div>
      {!!frame.signal_space?.keywords?.length && <p className="run-hint">关键词：{frame.signal_space.keywords.join(" · ")}</p>}
      <ul className="frontier-records">{frame.signal_space?.signals?.map((signal) => <li key={signal.id}>
        <b>{signal.title}</b><p className="run-hint">{signal.year ?? "—"} {signal.venue} · {signal.evidence_ref}</p>
      </li>)}</ul>
    </section>
    <section className="context-section"><div className="section-title"><span>问题空间</span></div>
      <ul className="frontier-records">{frame.problem_space?.problems?.map((problem) => <li key={problem.id}>
        <b>{problem.id}</b><p>{problem.statement}</p><EvidenceRefs label="问题证据" refs={problem.evidence_refs} />
      </li>)}</ul>
    </section>
    <section className="context-section"><div className="section-title"><span>解空间 · 既有方案</span></div>
      {frame.solution_space?.technical_combinations?.map((proposal) => <article className="frontier-candidate" key={proposal.proposal_id}>
        <h5>{proposal.proposal_id} · {proposal.components.join(" + ")}</h5><p>{proposal.mechanism}</p>
        <p className="run-hint">预期观察：{proposal.expected_observation || "未记录"}</p>
        <p className="run-hint">基线：{proposal.baselines?.join(" / ") || "未记录"} · {proposal.status}</p>
      </article>)}
    </section>
    <section className="context-section"><div className="section-title"><span>候选 Idea</span><em>{ideas.length} 个 · G1 待人工</em></div>
      {ideas.map((idea) => <article className="frontier-candidate" key={idea.idea_id}>
        <h5>{idea.idea_id} · {idea.title}</h5><p><b>假设</b>　{idea.hypothesis}</p><p><b>否证</b>　{idea.falsification}</p>
        <p className="run-hint">基线：{idea.baselines?.join(" / ") || "未记录"} · 新颖性：{idea.novelty_status || "未核验"}</p>
      </article>)}
      {selectedIdea && <details className="frontier-assessments"><summary>下一步：人工收敛（G1）</summary>
        <p className="run-hint">网页不代签。核对后在终端执行。</p><pre>{g1DecisionCommand({ projectDir: jobDir }, selectedIdea.idea_id)}</pre>
      </details>}
      {frame.boundary && <p className="run-hint">{frame.boundary}</p>}
    </section>
  </>;
}
