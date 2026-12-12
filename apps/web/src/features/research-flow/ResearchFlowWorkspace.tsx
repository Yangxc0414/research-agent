import { lazy, Suspense, useCallback, useEffect, useRef, useState } from "react";
import type { CSSProperties } from "react";
import { artifactFor, researchFlowApi } from "../../adapters/researchFlowApi";
import type { CreateFlow, FlowAction, FlowArtifact, FlowIndex, ResearchSession, StageId } from "../../adapters/researchFlowApi";
import { useWorkspaceStore } from "../../state/workspaceStore";
import { Icon } from "../../components/Icon";
import { HostModelPanel } from "../../components/HostModelPanel";
import { NewResearch } from "./NewResearch";
import { PlanStep, ProblemStep } from "./ProblemAndPlan";
import { ExperimentStep, PaperLayoutEditor, PaperPreview } from "./ResearchOutputs";
import { PaperAssetJobsPanel } from "./AssetOptimization";
import { ExecutionStep } from "./ExecutionStep";
import { MethodSetup } from "./MethodSetup";
import { StageFlowNav } from "./StageFlowNav";
import { StageIOPanel } from "./StageIOPanel";
import { ConfirmationPanel } from "./ConfirmationPanel";
import { FlowDraftProvider } from "./drafts";
import { activeStageArtifacts, errorText, FLOW_STEPS, isConflict, statusLabel } from "./presentation";
import { anyAssetJobActive, nextPollDelay } from "./assetJobs";
import "../../styles/research-flow.css";
import { RadarProgress } from "./RadarProgress";
const SettingsPage = lazy(() => import("../../components/settings/SettingsPage").then((module) => ({ default: module.SettingsPage })));
const SESSION_KEY = "researchAgent.researchFlow.sessionId";
const CONFIRM_ACTIONS = new Set<FlowAction>(["select_problem", "confirm_rqs", "confirm_paper"]);
function savedSession(): string { try { return localStorage.getItem(SESSION_KEY) || ""; } catch { return ""; } }
function remember(id: string): void { try { if (id) localStorage.setItem(SESSION_KEY, id); else localStorage.removeItem(SESSION_KEY); } catch { /* server history remains available */ } }

export function ResearchFlowWorkspace() {
  const [index, setIndex] = useState<FlowIndex | null>(null);
  const [indexError, setIndexError] = useState("");
  const [indexRefresh, setIndexRefresh] = useState(0);
  const [selectedId, setSelectedId] = useState(savedSession);
  const [session, setSession] = useState<ResearchSession | null>(null);
  const [viewedStage, setViewedStage] = useState<StageId>("problem");
  const [loading, setLoading] = useState(false);
  const [busy, setBusy] = useState(false);
  const [executionBusy, setExecutionBusy] = useState(false);
  const [error, setError] = useState("");
  const [readError, setReadError] = useState(false);
  const [pollNote, setPollNote] = useState("");
  const [pollRestart, setPollRestart] = useState(0);
  const [reviseStage, setReviseStage] = useState<StageId | "">("");
  const [revisedDomain, setRevisedDomain] = useState("");
  const [revisionFeedback, setRevisionFeedback] = useState("");
  const [rewriteSections, setRewriteSections] = useState<string[]>([]);
  const [confirmationReason, setConfirmationReason] = useState("");
  const [hostOpen, setHostOpen] = useState(false);
  const actions = useWorkspaceStore((state) => state.actions);
  const settingsOpen = useWorkspaceStore((state) => state.ui.settingsOpen);
  const fontScale = useWorkspaceStore((state) => state.preferences.fontScale);
  useEffect(() => {
    if (!settingsOpen) return;
    const close = (event: KeyboardEvent) => { if (event.key === "Escape") actions.closeSettings(); };
    window.addEventListener("keydown", close);
    return () => window.removeEventListener("keydown", close);
  }, [settingsOpen, actions]);
  const stageHeading = useRef<HTMLHeadingElement>(null);
  const errorNotice = useRef<HTMLParagraphElement>(null);
  useEffect(() => {
    if (error && !useWorkspaceStore.getState().ui.settingsOpen) {
      errorNotice.current?.focus({ preventScroll: true });
      errorNotice.current?.scrollIntoView({ block: "nearest" });
    }
  }, [error]);
  const lastViewedStage = useRef(viewedStage);
  const viewedStageRef = useRef(viewedStage);
  viewedStageRef.current = viewedStage;
  useEffect(() => {
    // A background session response must not steal focus from the settings dialog or its opener.
    const changedStage = lastViewedStage.current !== viewedStage;
    lastViewedStage.current = viewedStage;
    if (!useWorkspaceStore.getState().ui.settingsOpen) {
      stageHeading.current?.focus({ preventScroll: true });
      if (changedStage) stageHeading.current?.scrollIntoView({ block: "nearest" });
    }
  }, [viewedStage, session?.session_id]);
  const operation = useRef(false);
  const activeId = useRef(selectedId);
  activeId.current = selectedId;
  const latest = useRef(session);
  latest.current = session;
  const mounted = useRef(true);
  useEffect(() => { mounted.current = true; return () => { mounted.current = false; }; }, []);

  const accept = useCallback((value: ResearchSession, follow = false) => {
    if (!mounted.current) return;
    if (follow) setViewedStage(value.current_stage);
    latest.current = value;
    setSession(value);
    setIndex((current) => current ? { ...current, sessions: [value, ...current.sessions.filter((item) => item.session_id !== value.session_id)] } : current);
  }, []);
  useEffect(() => {
    let cancelled = false;
    setIndexError("");
    void researchFlowApi.list().then((value) => { if (!cancelled) setIndex(value); })
      .catch((caught) => { if (!cancelled) setIndexError(errorText(caught)); });
    return () => { cancelled = true; };
  }, [indexRefresh]);
  useEffect(() => {
    if (!selectedId) { setSession(null); latest.current = null; return; }
    if (latest.current?.session_id === selectedId) return; // POST already returned the authoritative snapshot.
    let cancelled = false;
    setLoading(true); setReadError(false); setError(""); setSession(null); latest.current = null;
    void researchFlowApi.get(selectedId).then((value) => { if (!cancelled) accept(value, true); })
      .catch((caught) => { if (!cancelled) { setError(`研究读取失败：${errorText(caught)}`); setReadError(true); } })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [selectedId, accept]);

  const refresh = useCallback(async () => {
    const id = activeId.current;
    if (!id) return;
    setLoading(true);
    try {
      const value = await researchFlowApi.get(id);
      if (mounted.current && activeId.current === id) { accept(value); setReadError(false); setError(""); setPollRestart((count) => count + 1); }
    } catch (caught) {
      if (mounted.current && activeId.current === id) { setError(`刷新失败：${errorText(caught)}。原有草稿已保留。`); setReadError(true); }
    } finally { if (mounted.current && activeId.current === id) setLoading(false); }
  }, [accept]);

  const running = Boolean(session && !session.interrupted && (session.status === "running" || session.stages.some((stage) => stage.status === "running")));
  const assetJobsActive = anyAssetJobActive(session?.paper_asset_jobs);
  useEffect(() => {
    setPollNote("");
    if (!selectedId || (!running && !assetJobsActive)) return;
    let cancelled = false;
    let timer = 0;
    let attempts = 0;
    let detachVisibility = () => {};
    const schedule = (delay: number) => {
      if (document.hidden) {
        // Pause polling while the tab is hidden; refresh immediately on return (design/197 §3.3).
        const resume = () => { if (!cancelled) void poll(); };
        document.addEventListener("visibilitychange", resume, { once: true });
        detachVisibility = () => document.removeEventListener("visibilitychange", resume);
        return;
      }
      timer = window.setTimeout(() => void poll(), delay);
    };
    const poll = async () => {
      try {
        const value = await researchFlowApi.get(selectedId);
        if (cancelled) return;
        const previousStage = latest.current?.current_stage;
        accept(value, viewedStageRef.current === previousStage && previousStage !== value.current_stage);
        const jobs = value.paper_asset_jobs;
        const assetStill = anyAssetJobActive(jobs);
        if (value.interrupted || (!assetStill && value.status !== "running" && !value.stages.some((stage) => stage.status === "running"))) return;
        attempts += 1;
        if (!assetStill && attempts >= 60) { setPollNote("自动刷新已暂停（达到本轮上限）。任务可能仍在运行；可手动刷新，不要重复提交。"); return; }
        schedule(nextPollDelay(attempts, assetStill));
      } catch (caught) {
        if (!cancelled) { setPollNote(`自动刷新已停止：${errorText(caught)}。请恢复连接后手动刷新。`); setReadError(true); }
      }
    };
    timer = window.setTimeout(() => void poll(), 1500);
    return () => { cancelled = true; window.clearTimeout(timer); detachVisibility(); };
  }, [selectedId, running, assetJobsActive, pollRestart, accept]);

  const act = async (action: FlowAction, payload: Record<string, unknown> = {}): Promise<ResearchSession | null> => {
    const current = latest.current;
    if (!current || operation.current || readError) return null;
    operation.current = true; setBusy(true); setError("");
    try {
      const reason = confirmationReason.trim();
      const nextPayload = CONFIRM_ACTIONS.has(action) && reason ? { ...payload, human_reason: reason } : payload;
      const value = await researchFlowApi.act(current.session_id, current.revision, action, nextPayload);
      if (mounted.current && activeId.current === current.session_id) {
        accept(value, true); setReviseStage(""); setHostOpen(false);
        if (reason) setConfirmationReason("");
      }
      return value;
    } catch (caught) {
      if (!mounted.current || activeId.current !== current.session_id) return null;
      if (isConflict(caught)) {
        try { accept(await researchFlowApi.get(current.session_id)); setError("研究版本已变化（409），已刷新服务端状态。你的表单草稿已保留；请核对后重新提交，不会自动重试。"); }
        catch (refreshError) { setReadError(true); setError(`研究版本冲突，刷新失败：${errorText(refreshError)}。草稿保留，请手动刷新。`); }
      } else setError(`本步未完成：${errorText(caught)}。请检查后重试；没有推进到下一步。`);
      return null;
    } finally { operation.current = false; if (mounted.current) setBusy(false); }
  };
  const create = async (input: CreateFlow) => {
    if (operation.current) return;
    operation.current = true; setBusy(true); setError("");
    try {
      const value = await researchFlowApi.create(input);
      if (mounted.current) { remember(value.session_id); setSelectedId(value.session_id); activeId.current = value.session_id; accept(value, true); setConfirmationReason(""); }
    } catch (caught) { if (mounted.current) setError(`无法开始研究：${errorText(caught)}。领域和来源选择已保留；请核对历史研究后再重试。`); }
    finally { operation.current = false; if (mounted.current) setBusy(false); }
  };
  const locked = busy || executionBusy || loading;
  const choose = (id: string) => { if (locked) return; remember(id); setSelectedId(id); setError(""); setReadError(false); setReviseStage(""); setConfirmationReason(""); setHostOpen(false); };
  const stage = session?.stages.find((item) => item.id === viewedStage);
  const step = FLOW_STEPS.find((item) => item.id === viewedStage)!;
  const viewStage = (id: StageId) => { setViewedStage(id); setReviseStage(""); };
  const download = (item: FlowArtifact) => {
    if (session) void researchFlowApi.download(session.session_id, item).catch((caught) => setError(errorText(caught)));
  };
  const currentArtifacts = session ? activeStageArtifacts(session, viewedStage) : [];
  const draftKinds = ["pdf", "latex", "markdown"];
  const draftLabels: Record<string, string> = { pdf: "PDF", latex: "LaTeX", markdown: "Markdown" };
  const draftDownloads = currentArtifacts.filter((item) =>
    draftKinds.includes(item.kind) && /^(?:pre-experiment-paper|working-paper)\.(?:pdf|tex|md)$/.test(item.name))
    .sort((a, b) => draftKinds.indexOf(a.kind) - draftKinds.indexOf(b.kind));
  const compileFailure = !draftDownloads.some((item) => item.kind === "pdf") &&
    currentArtifacts.find((item) => /^(?:pre-experiment-paper|working-paper)-compile\.json$/.test(item.name));
  const draftActions = draftDownloads.length ? <>
    {draftDownloads.map((item) => <button key={item.id} type="button" onClick={() => download(item)}>
      下载当前 {draftLabels[item.kind]} 稿
    </button>)}
    {compileFailure && <button type="button" onClick={() => download(compileFailure)}>查看 PDF 编译失败记录</button>}
  </> : undefined;
  const confirmedPlan = currentArtifacts.find((item) => item.name === "experiment-plan.json");
  const disabled = locked || readError || stage?.id !== session?.current_stage || stage?.status === "running" || stage?.status === "completed" || stage?.status === "pending";
  const problem = session ? artifactFor(session, "problem") : null;
  const radar = session ? artifactFor(session, "radar") : null;
  const method = session ? artifactFor(session, "method") : null;
  const experiment = session ? artifactFor(session, "experiment") : null;
  const paper = session ? artifactFor(session, "paper") : null;
  const results = session ? artifactFor(session, "results") : null;
  const pendingModel = stage?.pending_host_model || (viewedStage === session?.current_stage ? session.pending_host_model || session.pending_turn : undefined);
  const serverNextAction = stage?.next_action ?? (viewedStage === session?.current_stage ? session.next_action : undefined);
  const needsModel = stage?.status === "needs_model" || Boolean(pendingModel);
  const offerNote = !disabled && stage?.status === "awaiting_confirmation" && ["problem", "experiment", "paper"].includes(viewedStage);
  const confirmationNote = offerNote ? <details className="rf-confirmation"><summary>添加确认备注（可选）</summary>
    <label>本次确认备注<textarea rows={2} maxLength={1000} value={confirmationReason}
      onChange={(event) => setConfirmationReason(event.target.value)} /></label>
  </details> : null;
  return <div className="rf-app" style={{ "--font-scale": fontScale } as CSSProperties}>
    <a className="skip-link" href="#research-main">跳到当前研究</a>
    <header className="rf-topbar"><a className="rf-brand" href={import.meta.env.BASE_URL}><Icon name="logo" size={20} /><b>Research Agent</b><span>研究工作台</span></a>
      <nav aria-label="工作台导航"><button type="button" onClick={() => actions.openSettings("model")}>模型与环境设置</button><a href="?view=advanced">高级工具</a></nav></header>
    <FlowDraftProvider><div className="rf-scroll"><main id="research-main" tabIndex={-1} className="rf-main">
      <div className="rf-toolbar"><span className="rf-kicker">{index?.capabilities.project_label || "本地研究项目"}</span>
        <div className="rf-actions"><label className="rf-history">历史研究<select aria-label="历史研究" value={selectedId} disabled={locked} onChange={(event) => choose(event.target.value)}><option value="">新建研究</option>
          {selectedId && !index?.sessions.some((item) => item.session_id === selectedId) && <option value={selectedId}>{selectedId}</option>}
          {index?.sessions.map((item) => <option key={item.session_id} value={item.session_id}>{item.domain} · {statusLabel(item.status)}</option>)}</select></label>
          <button type="button" disabled={locked} onClick={() => choose("")}>新建研究</button>
          <button type="button" disabled={locked} onClick={() => { setIndexRefresh((value) => value + 1); void refresh(); }}>刷新状态</button></div>
      </div>
      {indexError && <section className="rf-error" role="alert"><b>研究服务未连接或不可用</b><p>{indexError}</p><p>请检查本地 runtime、访问凭据和来源配置。不会切换成模拟流程。</p><button type="button" onClick={() => setIndexRefresh((value) => value + 1)}>重新连接研究服务</button></section>}
      {error && !session && <p className="rf-error" role="alert" tabIndex={-1} ref={errorNotice}>{error}</p>}
      {loading && <p role="status">正在读取研究状态…</p>}
      {!selectedId && index && <NewResearch capabilities={index.capabilities} busy={busy} onCreate={(input) => void create(input)} />}
      {!index && !indexError && <p role="status">正在连接研究服务…</p>}
      {session && <>
        <div className="rf-title"><div><p className="rf-kicker">当前研究 · v{session.revision}</p><h1>{session.domain}</h1></div><span className="rf-status" data-status={session.status}>{statusLabel(session.status)}</span></div>
        {(session.config.source === "fixture" || session.config.technology_source === "fixture") && <p className="rf-notice">fixture 演练 · 非真实科研结果</p>}
        <div className="rf-review-grid">
          <StageFlowNav session={session} viewedStage={viewedStage} disabled={locked} onView={viewStage} />
          <div className="rf-review-stage">
        <StageIOPanel session={session} viewedStage={viewedStage} />
        <ConfirmationPanel session={session} viewedStage={viewedStage} />
        <section className="rf-sheet" aria-labelledby="stage-title">
          <div className="rf-stage-heading"><div><p className="rf-kicker">第 {FLOW_STEPS.findIndex((item) => item.id === viewedStage) + 1} 步 / 共 6 步{stage && stage.attempt > 1 ? ` · 第 ${stage.attempt} 次尝试` : ""}</p><h2 id="stage-title" tabIndex={-1} ref={stageHeading}>{stage?.label || step.label}</h2></div><span className="rf-status" data-status={stage?.status}>{statusLabel(stage?.status ?? "pending")}</span></div>
          {viewedStage !== session.current_stage && <div className="rf-actions rf-return-step">
            <button type="button" disabled={locked} onClick={() => viewStage(session.current_stage)}>返回当前步骤</button>
          </div>}
          <p className="rf-next">下一步：{stage?.status === "pending" ? "先完成上游任务；本步尚未开始。" : stage?.status === "completed" ? viewedStage === "results" ? "工作稿已填表，未发表。可以下载输出；正式发布仍需高级工具中的检查。" : "本步已完成。可查看输出，或选择当前未完成的步骤继续。" : step.next}</p>
          {error && <p className="rf-error" role="alert" tabIndex={-1} ref={errorNotice}>{error}</p>}
          {serverNextAction !== undefined && <pre className="rf-next">{typeof serverNextAction === "string" ? serverNextAction : JSON.stringify(serverNextAction, null, 2)}</pre>}
          {stage?.error && <p role="alert" className="rf-error">{stage.error}</p>}
          {pollNote && <p className="rf-notice" role="status">{pollNote}</p>}
          {viewedStage === "radar" && !!stage?.activity?.length && <RadarProgress attempts={stage.activity}
            current={stage.attempt} running={stage.status === "running" && !session.interrupted} />}
          {stage?.status === "running" && (viewedStage !== "radar" || !stage.activity?.some(item => item.attempt === stage.attempt) || session.interrupted) && <p role="status">
            {session.interrupted ? "上次处理已中断，可以从当前步骤重试。" : viewedStage === "radar" ? "正在启动技术雷达…" : "服务端正在处理；完成后自动更新。无需再次确认或提交。"}
          </p>}
          {needsModel && <div className="rf-notice">
            <p>请在模型与环境设置中检查当前阶段的模型绑定与连接，再重试本步。</p>
            {Boolean(pendingModel) && <>
              <pre>{JSON.stringify(pendingModel, null, 2)}</pre>
              <button type="button" onClick={() => setHostOpen((value) => !value)}>{hostOpen ? "收起宿主模型答卷" : "打开宿主模型答卷"}</button>
              {hostOpen && <HostModelPanel />}
            </>}
          </div>}
          {viewedStage === "method" && stage?.id === session.current_stage && stage.status !== "completed" && stage.status !== "running" &&
            <MethodSetup session={session} plan={method?.execution_plan} repositories={problem?.repositories ?? []} disabled={disabled} act={act}
              settingsOpen={settingsOpen} openSettings={() => actions.openSettings("model")} />}
          {stage?.artifact && <div key={`${session.session_id}-${viewedStage}`} className="rf-stage-content">
            {viewedStage !== "paper" && confirmationNote}
            {viewedStage === "problem" && problem && <ProblemStep artifact={problem} session={session} disabled={disabled} act={act} />}
            {viewedStage === "radar" && radar && <PlanStep artifact={radar} session={session} disabled={disabled} act={act} />}
            {viewedStage === "method" && method && (stage.status === "completed"
              ? <><p className="rf-notice">{method.receipt?.validation_mode === "static" ? "改进代码与实验入口已通过静态验收。" : "此阶段已有验收回执。"} 正式实验安排可在后续阶段查看。</p>
                {method.contrast_contract && <details className="rf-source" open>
                  <summary>M3 科学对照契约 · {method.scientific_readiness ?? "unknown"}</summary>
                  <p><b>实际差异：</b>{method.contrast_contract.actual_differences?.join("；") || method.contrast_contract.error}</p>
                  <p><b>保持条件：</b>{method.contrast_contract.held_constant?.join("；")}</p>
                  <p><b>决策时可见：</b>{method.contrast_contract.decision_time_inputs?.join("；")}</p>
                  <p><b>仅评估可见：</b>{method.contrast_contract.evaluation_only_inputs?.join("；")}</p>
                  <p><b>支持主张：</b>{method.contrast_contract.supported_claims?.join("；")}</p>
                  <p><b>不支持主张：</b>{method.contrast_contract.unsupported_claims?.join("；")}</p>
                  {!!method.contrast_contract.mock_limitations?.length && <p><b>Mock 限制：</b>{method.contrast_contract.mock_limitations.join("；")}</p>}
                  {method.contrast_contract.implementation_evidence && <small>代码证据：{method.contrast_contract.implementation_evidence.path} · {method.contrast_contract.implementation_evidence.file_sha256.slice(0, 12)}</small>}
                </details>}</>
              : <ExecutionStep plan={method.execution_plan} session={session} purpose="validation" disabled={disabled} act={act} onBusy={setExecutionBusy} refresh={refresh} />)}
            {viewedStage === "experiment" && experiment && <>
              {stage.status === "completed" && confirmedPlan && <button type="button" onClick={() => download(confirmedPlan)}>下载已确认的实验计划</button>}
              <ExperimentStep artifact={experiment} sessionId={session.session_id} disabled={disabled} reviewOnly={stage.status === "completed"} act={act}
                questionOverrideAudit={session.config.rq_question_override_audit} setReview={session.config.rq_set_review} />
            </>}
            {viewedStage === "paper" && paper && <><PaperPreview paper={paper} downloads={draftActions} canConfirm={stage.id === session.current_stage && stage.status === "awaiting_confirmation"} />
              {stage.id === session.current_stage && stage.status === "awaiting_confirmation" && <div id="rf-paper-confirm" tabIndex={-1} className="rf-paper-confirm">
                <PaperLayoutEditor key={paper.paper_sha256} paper={paper} disabled={disabled || assetJobsActive} act={act} />
                <PaperAssetJobsPanel session={session} paper={paper} disabled={busy || readError} act={act} />
                {confirmationNote}
                <div className="rf-actions"><button type="button" className="rf-primary" disabled={disabled || assetJobsActive || !paper.audit?.ok || !paper.paper_sha256} onClick={() => void act("confirm_paper", { paper_sha256: paper.paper_sha256 })}>确认论文与实验安排</button>
                  {assetJobsActive
                    ? <span className="rf-muted">图表优化正在运行；结束后才能确认论文或调整篇幅。</span>
                    : <span className="rf-muted">下一步核对正式实验命令并授权执行。</span>}</div>
              </div>}</>}
            {viewedStage === "results" && results && (results.paper?.status === "filled_unpublished" ? <PaperPreview paper={results.paper} downloads={draftActions} /> : <ExecutionStep plan={results.execution_plan} session={session} purpose="confirmatory" disabled={disabled} act={act} onBusy={setExecutionBusy} refresh={refresh} />)}
          </div>}
          {stage?.status !== "pending" && <div className="rf-recovery">
            {viewedStage === "results" && session.current_stage === "results" && paper &&
              (stage?.status === "needs_execution" || (stage?.status === "needs_input" && results?.execution_plan?.data_input)) &&
              <button type="button" disabled={disabled || assetJobsActive} onClick={() => {
                if (window.confirm("保留当前论文、图表和实验设计，撤销本次论文确认与正式实验计划。重新确认论文后将准备新计划。继续返回？")) {
                  void act("reopen_paper");
                }
              }}>返回论文并保留当前稿</button>}
            {stage?.id === session.current_stage && (session.interrupted || (viewedStage !== "method" && ["failed", "needs_model", "needs_input", "needs_execution"].includes(stage?.status ?? ""))) && <button type="button" disabled={locked || readError || assetJobsActive} onClick={() => void act("retry")}>重试当前步骤</button>}
            {viewedStage === "method" && ["failed", "needs_input"].includes(stage?.status ?? "") && method?.execution_plan &&
              <button type="button" disabled={locked || readError} onClick={() => void act("retry", { reuse_workspace: true })}>复用已生成工作副本重验</button>}
            <button type="button" disabled={locked || running || assetJobsActive} onClick={() => { setReviseStage(viewedStage); setRevisedDomain(session.domain); setRevisionFeedback(""); setRewriteSections([]); }}>返回修改此步</button>
            {reviseStage && <form className="rf-notice rf-fields" onSubmit={(event) => {
              event.preventDefault();
              const changes = reviseStage === "problem" ? { domain: revisedDomain.trim(), feedback: revisionFeedback } :
                ["radar", "method"].includes(reviseStage) ? { feedback: revisionFeedback } :
                reviseStage === "paper" ? { feedback: revisionFeedback, sections: rewriteSections } : {};
              void act("revise", { from_stage: reviseStage, ...changes });
            }}>
              <p>重新运行「{step.label}」会使本步和下游的确认失效，历史产物仍可下载。</p>
              {reviseStage === "problem" && <label>研究领域<input required minLength={2} maxLength={500} value={revisedDomain} onChange={(event) => setRevisedDomain(event.target.value)} /></label>}
              {["problem", "radar", "method", "paper"].includes(reviseStage) && <label>修改意见（可选）<textarea rows={2} maxLength={4000} value={revisionFeedback} onChange={(event) => setRevisionFeedback(event.target.value)} /></label>}
              {reviseStage === "paper" && <fieldset className="rf-fields"><legend>只重写以下章节（不选则整稿重写）</legend>
                {paper?.sections.map((section) => <label key={section.id} className="rf-check"><input type="checkbox"
                  checked={rewriteSections.includes(section.id)}
                  onChange={(event) => setRewriteSections((current) => event.target.checked ? [...current, section.id] : current.filter((id) => id !== section.id))} />
                  {section.title}</label>)}
              </fieldset>}
              <div className="rf-actions"><button type="submit" disabled={locked || readError || (reviseStage === "problem" && revisedDomain.trim().length < 2)}>按修改重新运行</button><button type="button" onClick={() => setReviseStage("")}>取消修改</button></div>
            </form>}
          </div>}
        </section>
          </div>
        </div>
        <section className="rf-deliverables" aria-label="研究输出"><h2>输出与历史产物</h2>
          {!session.artifacts.length ? <p className="rf-muted">本研究还没有登记产物；阶段处理后会在这里出现。</p> : <ul>{session.artifacts.map((item) => <li key={item.id}><span><b>{item.name}</b><small>{FLOW_STEPS.find((value) => value.id === item.stage)?.label || item.stage} · {item.kind}</small></span><button type="button" onClick={() => download(item)}>下载 {item.name}</button></li>)}</ul>}
        </section>
        {!!session.warnings.length && <details className="rf-notice"><summary>运行提醒（{session.warnings.length}）</summary><ul>{session.warnings.map((warning, i) => <li key={i}>{warning}</li>)}</ul></details>}
        <p className="rf-footer">{session.session_id} · 更新于 {session.updated_at} · 正式 Claim / closure 与发布检查在<a href="?view=advanced">高级工具</a>中保留。</p>
      </>}
    </main></div></FlowDraftProvider>
    <Suspense fallback={<div role="status">正在载入设置…</div>}>{settingsOpen && <SettingsPage />}</Suspense>
  </div>;
}
