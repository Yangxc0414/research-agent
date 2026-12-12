import { useFlowDraft } from "./drafts";
import type { FlowAction, ProblemMap, ProblemMapEvidence, ProblemMapIntervention, ProblemMapInterventionStage,
  ProblemMapPipelineStage, RepositoryReference, ResearchSession, SolutionStageCard, StageArtifacts } from "../../adapters/researchFlowApi";
import type { FrameSourcePool } from "../../adapters/runtimeApi";
export type Act = (action: FlowAction, payload?: Record<string, unknown>) => Promise<ResearchSession | null>;

function StageCardDetails({ card }: { card: SolutionStageCard }) {
  if (card.status !== "defined") return <p className="rf-muted">当前交接含环节名称和问题依据。</p>;
  return <details className="rf-source" open>
    <summary>解决阶段卡</summary>
    <p>{card.purpose}</p>
    <div className="rf-columns"><div><b>输入</b><p>{card.inputs.join("、")}</p></div>
      <div><b>输出</b><p>{card.outputs.join("、")}</p></div></div>
    {!!card.constraints.length && <p>约束：{card.constraints.join("、")}</p>}
  </details>;
}

type ProblemExcerpt = NonNullable<StageArtifacts["problem"]["frame"]["problem_evidence"]>[number];
const evidenceRoleLabels: Record<ProblemMapEvidence["role"], string> = {
  supporting: "支持证据", limitation: "局限证据", counter: "反证"
};
const mapStatusLabels: Record<ProblemMapInterventionStage["status"], string> = {
  paper_implemented: "论文已实现", reported_limitation: "文献报告局限", inferred_intervention: "推测介入位置"
};
const mapBasisLabels: Record<NonNullable<ProblemMapIntervention["basis"]>, string> = {
  paper_reported: "论文报告", model_inferred: "模型推测"
};

function excerptForEvidence(excerpts: ProblemExcerpt[] | undefined, spanId: string) {
  return excerpts?.find((excerpt) => excerpt.ref === spanId || excerpt.ref === `P:${spanId}`);
}
function ProblemMapEvidenceList({ title, evidence, excerpts, open }: {
  title: string; evidence: ProblemMapEvidence[]; excerpts?: ProblemExcerpt[]; open?: boolean;
}) {
  if (!evidence.length) return null;
  return <details className="rf-source" open={open}>
    <summary>{title}（{evidence.length}）</summary>
    <ul>{evidence.map((item, index) => {
      const excerpt = excerptForEvidence(excerpts, item.span_id);
      return <li key={`${item.span_id}:${item.role}:${index}`}>
        <b>{evidenceRoleLabels[item.role]} · <code>{item.span_id}</code></b>
        <p>{item.rationale}</p>
        {excerpt && <figure>
          <blockquote>{excerpt.text}</blockquote>
          <figcaption>{[excerpt.source_id === "OBS-USER" ? "用户观察 · 待核实" : excerpt.source_id,
            excerpt.section, excerpt.page == null ? "" : `第 ${excerpt.page} 页`, excerpt.ref,
            excerpt.truncated ? "节选" : ""].filter(Boolean).join(" · ")}</figcaption>
        </figure>}
      </li>;
    })}</ul>
  </details>;
}
function ProblemMapStageDetails({ stage, relation, pipelineStages, excerpts, selected = false }: {
  stage: ProblemMapInterventionStage; relation?: ProblemMapIntervention; pipelineStages: ProblemMapPipelineStage[];
  excerpts?: ProblemExcerpt[]; selected?: boolean;
}) {
  const linkedStages = stage.pipeline_stage_ids.map((id) => pipelineStages.find((item) => item.id === id))
    .filter((item): item is ProblemMapPipelineStage => Boolean(item));
  return <details className="rf-source" open={selected || undefined}>
    <summary>阶段卡与关系依据 · {stage.label} · {mapStatusLabels[stage.status] || stage.status}</summary>
    <p><b>原领域中的位置：</b>{stage.domain_description}</p>
    <p><b>跨域功能：</b>{stage.cross_domain_function}</p>
    <div className="rf-io">
      <div><span>输入</span><p>{stage.inputs.join("、") || "未提供"}</p></div>
      <div><span>输出</span><p>{stage.outputs.join("、") || "未提供"}</p></div>
      <div><span>约束</span><p>{stage.constraints.join("、") || "未提供额外约束"}</p></div>
    </div>
    {!!linkedStages.length && <div>
      <b>原论文流程阶段</b>
      <ul>{linkedStages.map((pipelineStage) => <li key={pipelineStage.id}>
        <b>{pipelineStage.label}</b><span className="rf-status">{mapStatusLabels[pipelineStage.status] || pipelineStage.status}</span>
        <p>{pipelineStage.description}</p>
        {!!pipelineStage.repository_refs?.length && <small>仓库定位：{pipelineStage.repository_refs.join("、")}</small>}
      </li>)}</ul>
    </div>}
    {relation ? <>
      <p><b>介入理由：</b>{relation.intervention_reason}</p>
      <p><b>预期观察（待验证）：</b>{relation.expected_observation}</p>
      {(relation.confidence || relation.basis) && <small>关系置信度：{relation.confidence || "未提供"}
        {relation.basis ? ` · 依据：${mapBasisLabels[relation.basis]}` : ""}</small>}
      <ProblemMapEvidenceList title="选择证据" evidence={relation.selection_evidence} excerpts={excerpts}
        open={selected || undefined} />
    </> : <p className="rf-muted">该阶段尚未与具体问题建立关系，保留供审阅但不能确认。</p>}
    <ProblemMapEvidenceList title="阶段证据" evidence={stage.evidence} excerpts={excerpts} />
  </details>;
}
function problemRoutes(map: ProblemMap, problemId: string) {
  const stages = new Map(map.intervention_stages.map((stage) => [stage.id, stage]));
  const seen = new Set<string>();
  const routes: Array<{ stage: ProblemMapInterventionStage; relation: ProblemMapIntervention }> = [];
  for (const relation of map.interventions) {
    if (relation.problem_id !== problemId || seen.has(relation.stage_id)) continue;
    const stage = stages.get(relation.stage_id);
    if (!stage) continue;
    seen.add(stage.id);
    routes.push({ stage, relation });
  }
  return routes;
}
function evidenceSourceIds(evidence: ProblemMapEvidence[], excerpts?: ProblemExcerpt[]) {
  const ids = new Set<string>();
  for (const item of evidence) {
    const excerpt = excerptForEvidence(excerpts, item.span_id);
    if (excerpt && excerpt.source_id !== "OBS-USER") ids.add(excerpt.source_id);
  }
  return ids;
}
function selectedRouteSummary(map: ProblemMap, problemId: string, stageId: string, excerpts?: ProblemExcerpt[]) {
  const problem = map.problems.find((item) => item.id === problemId);
  const stage = map.intervention_stages.find((item) => item.id === stageId);
  const relation = map.interventions.find((item) => item.problem_id === problemId && item.stage_id === stageId);
  if (!problem || !stage || !relation) return null;
  const supportEvidence = [...problem.evidence, ...stage.evidence, ...relation.selection_evidence.filter((item) => item.role !== "counter")];
  const counterEvidence = [...(problem.counter_evidence ?? []), ...relation.selection_evidence.filter((item) => item.role === "counter")];
  const supportSources = evidenceSourceIds(supportEvidence, excerpts);
  const counterSources = evidenceSourceIds(counterEvidence, excerpts);
  const direction = map.directions.find((item) => item.id === problem.direction_id);
  const inferred = stage.status === "inferred_intervention" || relation.basis === "model_inferred" || problem.origin === "model_inferred";
  return { problem, stage, relation, direction, supportSources, counterSources, inferred };
}
function ProblemMapRoutes({ map, problemId, stageId, excerpts, onProblem, onRoute }: {
  map: ProblemMap; problemId: string; stageId: string; excerpts?: ProblemExcerpt[];
  onProblem: (id: string) => void; onRoute: (problemId: string, stageId: string) => void;
}) {
  const linkedStageIds = new Set(map.interventions.map((relation) => relation.stage_id));
  const orphanStages = map.intervention_stages.filter((stage) => !linkedStageIds.has(stage.id));
  const routeSummary = selectedRouteSummary(map, problemId, stageId, excerpts);
  return <>
    <section aria-label="研究领域">
      <p className="rf-kicker">研究领域</p>
      <h3>{map.domain}</h3>
      <p className="rf-muted">按方向、具体问题和介入阶段审阅问题地图。未选路线会保留；本次只推进一条主线。</p>
      <small>地图指纹 <code>{map.sha256}</code></small>
    </section>
    {routeSummary && <section className="rf-notice" aria-label="所选路线证据摘要">
      <h4>所选路线证据摘要</h4>
      <p><b>{routeSummary.problem.id} → {routeSummary.stage.id}</b> · {routeSummary.stage.label}</p>
      <p>可定位支持论文：<b>{routeSummary.supportSources.size}</b> 篇
        {routeSummary.supportSources.size ? `（${Array.from(routeSummary.supportSources).join("、")}）` : ""}</p>
      <p>可定位反证论文：{routeSummary.counterSources.size} 篇
        {routeSummary.counterSources.size ? `（${Array.from(routeSummary.counterSources).join("、")}）` : ""}</p>
      {routeSummary.direction?.deduplicated_source_count != null && <p>所属方向去重来源：{routeSummary.direction.deduplicated_source_count} 篇</p>}
      {routeSummary.inferred && <p><b>包含模型推测：</b>介入位置或问题来源不是论文直接报告，确认前请重点核对选择证据。</p>}
      {routeSummary.supportSources.size === 1 && <p>覆盖提醒：该路线目前仅由 1 篇可定位论文支持，不能视为跨论文复现。</p>}
      {routeSummary.direction?.coverage_note && <p>覆盖说明：{routeSummary.direction.coverage_note}</p>}
    </section>}
    {!map.directions.length && <p className="rf-notice">尚无可选问题方向。请先补充全文或模型配置，再重试本步。</p>}
    {map.directions.map((direction) => {
      const directionProblems = direction.problem_ids.flatMap((id) => {
        const problem = map.problems.find((item) => item.id === id);
        return problem ? [problem] : [];
      });
      return <section key={direction.id} aria-label={`问题方向：${direction.title}`}>
        <h3>{direction.title}</h3>
        <p>{direction.summary}</p>
        <p className="rf-muted">去重来源 {direction.deduplicated_source_count ?? "未记录"} 篇 · {directionProblems.length} 个具体问题</p>
        {direction.deduplicated_source_count === 1 && <p className="rf-notice">
          覆盖提醒：该方向目前仅来自 1 篇论文，不能视为跨论文复现或独立验证。
        </p>}
        {direction.coverage_note && <p>覆盖说明：{direction.coverage_note}</p>}
        {direction.confidence && <small>方向置信度：{direction.confidence}</small>}
        <ProblemMapEvidenceList title="方向证据" evidence={direction.evidence} excerpts={excerpts} />
        {directionProblems.length ? directionProblems.map((problem) => {
          const routes = problemRoutes(map, problem.id);
          return <section key={problem.id} aria-label={`具体问题：${problem.statement}`}>
            <p className="rf-kicker">具体问题</p>
            <label className={`rf-choice${problem.id === problemId ? " is-selected" : ""}`}>
              <input type="radio" name="research-map-problem" required checked={problem.id === problemId}
                onChange={() => onProblem(problem.id)} />
              <span><b>{problem.statement}</b>
                {problem.research_need && <p>研究需求：{problem.research_need}</p>}
                {problem.minimum_validation && <p>最低验证：{problem.minimum_validation}</p>}
                <small>问题 {problem.id}{problem.confidence ? ` · 置信度：${problem.confidence}` : ""}
                  {problem.origin ? ` · 来源：${problem.origin}` : ""}</small>
              </span>
            </label>
            <ProblemMapEvidenceList title="问题支持证据" evidence={problem.evidence} excerpts={excerpts} />
            <ProblemMapEvidenceList title="问题反证" evidence={problem.counter_evidence ?? []} excerpts={excerpts} />
            <p className="rf-muted">介入阶段</p>
            {routes.length ? routes.map(({ stage, relation }) => {
              const selected = problem.id === problemId && stage.id === stageId;
              return <div key={stage.id}>
                <label className={`rf-choice${selected ? " is-selected" : ""}`}>
                  <input type="radio" name="research-map-stage" required checked={selected}
                    onChange={() => onRoute(problem.id, stage.id)} />
                  <span><b>{stage.label}</b><span className="rf-status">{mapStatusLabels[stage.status] || stage.status}</span>
                    <small>{stage.cross_domain_function}</small>
                    <small>介入理由：{relation.intervention_reason}</small>
                  </span>
                </label>
                <ProblemMapStageDetails stage={stage} relation={relation} pipelineStages={map.pipeline_stages}
                  excerpts={excerpts} selected={selected} />
              </div>;
            }) : <p className="rf-notice">该问题尚未关联可介入阶段，暂不能确认。</p>}
          </section>;
        }) : <p className="rf-muted">这个方向暂时没有通过证据校验的具体问题。</p>}
      </section>;
    })}
    {!!orphanStages.length && <section aria-label="未关联问题的介入阶段">
      <h3>未关联问题的介入阶段</h3>
      <p className="rf-muted">以下阶段保留在地图中，尚未与具体问题建立关系。</p>
      {orphanStages.map((stage) => <ProblemMapStageDetails key={stage.id} stage={stage}
        pipelineStages={map.pipeline_stages} excerpts={excerpts} />)}
    </section>}
  </>;
}

export function SourcePool({ title, pool }: { title: string; pool?: FrameSourcePool }) {
  return <details className="rf-source"><summary>{title} · {pool?.source_count ?? 0} 篇 / {pool?.span_count ?? 0} 个全文片段</summary>
    {pool ? <><p>检索：{pool.query}</p><ul>{pool.sources?.map((source) => <li key={source.source_id}><b>{source.title}</b><small>{source.source_id} · {source.year ?? "年份未记录"} · {source.sections?.join(" / ")}</small></li>)}</ul></> : <p>尚未返回来源池。</p>}
  </details>;
}
function LocalRetrievalDetails({ receipt }: { receipt?: StageArtifacts["problem"]["local_retrieval"] }) {
  if (!receipt) return null;
  return <details className="rf-source">
    <summary>检索与下载 · {receipt.candidate_count} 篇去重候选 · {receipt.downloaded_count} 篇本地 PDF</summary>
    <p>本轮目录 <code>{receipt.corpus_path}</code></p>
    <ul>{receipt.routes.map((route) => <li key={route.query_id}>
      <b>{route.query || route.search_query}</b>
      {route.purpose && <p>{route.purpose}</p>}
      <small>{route.status === "failed" ? "检索失败" : `命中 ${route.hits ?? 0} 条 · 归属本路下载 ${route.downloaded} 篇`}</small>
    </li>)}</ul>
  </details>;
}
function RepositorySources({ title, repositories }: { title: string; repositories: RepositoryReference[] }) {
  return <details className="rf-source"><summary>{title}（{repositories.length}）</summary>
    {repositories.length ? <ul>{repositories.map((repo) => <li key={`${repo.url}-${repo.source_ref}`}>
      <b>{repo.url}</b><small>{repo.source_ref === "user_supplied" ? "用户提供" : repo.source_ref}</small>
    </li>)}</ul> : <p>在当前材料中没有找到对应仓库线索。</p>}
  </details>;
}
export function ProblemStep({ artifact, session, disabled, act }: { artifact: StageArtifacts["problem"]; session: ResearchSession; disabled: boolean; act: Act }) {
  const key = `${session.session_id}:problem`;
  const recorded = session.decisions.problem as { problem_id?: string; problem_stage?: string; stage_id?: string } | undefined;
  const [draftId, setProblemId] = useFlowDraft(`${key}:selection`, "");
  const [draftStage, setProblemStage] = useFlowDraft(`${key}:stage`, "");
  const [draftMapProblemId, setMapProblemId] = useFlowDraft(`${key}:map-selection`, "");
  const [draftMapStageId, setMapStageId] = useFlowDraft(`${key}:map-stage`, "");
  const problemMap = artifact.frame.problem_map;
  const problemId = recorded?.problem_id ?? draftId;
  const problemStage = recorded?.problem_stage ?? draftStage;
  const problems = artifact.frame.problem_space?.problems ?? [];
  const selected = problems.find((problem) => problem.id === problemId);
  const excerpts = artifact.frame.problem_evidence ?? [];
  const validation = artifact.frame.m1_validation;
  const validationErrors = (validation?.issues ?? []).filter((issue) => issue.severity === "error");
  const validationWarnings = validation?.warnings ?? [];
  const researchJudgment = (session.decisions.problem as { research_judgment?: Record<string, unknown> } | undefined)?.research_judgment;
  const legacyExcerpts = excerpts.filter((excerpt) => selected?.evidence_refs?.includes(excerpt.ref));
  const recordedMapStageId = recorded?.stage_id ?? (recorded?.problem_stage
    ? problemMap?.intervention_stages.find((stage) => stage.label === recorded.problem_stage)?.id : undefined);
  const mapProblemId = recorded?.problem_id ?? draftMapProblemId;
  const mapStageId = recordedMapStageId ?? draftMapStageId;
  const selectedMapProblem = problemMap?.problems.find((problem) => problem.id === mapProblemId);
  const selectedMapStage = problemMap?.intervention_stages.find((stage) => stage.id === mapStageId);
  const selectedMapRelation = problemMap?.interventions.find((relation) =>
    relation.problem_id === mapProblemId && relation.stage_id === mapStageId);
  const chooseMapProblem = (id: string) => {
    setMapProblemId(id);
    if (!problemMap) return;
    const keepStage = problemMap.interventions.some((relation) => relation.problem_id === id && relation.stage_id === mapStageId);
    if (!keepStage) setMapStageId(problemMap.interventions.find((relation) => relation.problem_id === id)?.stage_id ?? "");
  };
  const chooseMapRoute = (nextProblemId: string, nextStageId: string) => {
    setMapProblemId(nextProblemId);
    setMapStageId(nextStageId);
  };
  const coverage = artifact.frame.reading_coverage;
  const reading = artifact.repository_reading;
  return <form onSubmit={(event) => {
    event.preventDefault();
    if (problemMap) {
      if (!selectedMapProblem || !selectedMapStage || !selectedMapRelation) return;
      void act("select_problem", { problem_id: mapProblemId, stage_id: mapStageId });
      return;
    }
    if (!selected || !problemStage.trim()) return;
    void act("select_problem", { problem_id: problemId, problem_stage: problemStage.trim() });
  }}>
    <fieldset disabled={disabled} className="rf-fields">
      <legend>{problemMap ? "选择问题与介入阶段" : "选择问题与解决阶段"}</legend>
      <p className="rf-muted">领域来源 {artifact.literature_summary?.source_count ?? 0} 篇 · {artifact.literature_summary?.span_count ?? 0} 个可定位片段。{problemMap
        ? "介入阶段是被研究系统中的可改进环节，不是这六个步骤。"
        : "解决阶段是被研究系统的环节，不是这六个步骤。"}</p>
      {!!validationErrors.length && <div className="rf-source" role="alert">
        <strong>M1 证据校验未通过，H1 不可确认</strong>
        <ul>{validationErrors.map((issue, index) => <li key={`${issue.path}-${index}`}>{issue.path}：{issue.reason}</li>)}</ul>
      </div>}
      {!!validationWarnings.length && <details className="rf-source">
        <summary>M1 质量警告（不阻断）</summary>
        <ul>{validationWarnings.map((warning, index) => <li key={`${warning.path}-${index}`}>{warning.path}：{warning.message}</li>)}</ul>
      </details>}
      {!!artifact.frame.paper_reading_plan?.length && <details className="rf-source">
        <summary>论文阅读计划与笔记 · {artifact.frame.paper_reading_plan.length} 篇</summary>
        <ul>{artifact.frame.paper_reading_plan.map((row) => {
          const note = artifact.frame.paper_reading_notes?.find((item) => item.paper_id === row.paper_id);
          return <li key={row.paper_id}>
            <b>{row.title || row.paper_id}</b> · {row.reading_tier} · {note?.status ?? "pending"}
            {row.omitted_sections.length > 0 && <small> · 未读章节 {row.omitted_sections.length}</small>}
            {note?.research_question && <p>研究问题：{note.research_question}</p>}
            {note?.reading_questions && <details><summary>13 项阅读思考</summary>
              <ul>{Object.entries(note.reading_questions).map(([key, value]) => <li key={key}>
                <b>{key}</b>：{value.answer || "未涉及"}
                {value.evidence_refs.length > 0 && <small> · {value.evidence_refs.join("、")}</small>}
              </li>)}</ul>
            </details>}
            {note?.evaluation?.reported_limitations?.length ? <p>作者局限：{note.evaluation.reported_limitations.join("；")}</p> : null}
            {note?.problem_candidates?.length ? <details><summary>问题候选 {note.problem_candidates.length}</summary>
              <ul>{note.problem_candidates.map((candidate, index) => <li key={index}>{candidate.statement}
                <small>{candidate.evidence_refs.join("、")} · {candidate.author_reported ? "作者报告" : "模型推测"}</small>
              </li>)}</ul>
            </details> : null}
            {note?.error && <p className="rf-notice">{note.error}</p>}
          </li>;
        })}</ul>
      </details>}
      {researchJudgment && <details className="rf-source" open>
        <summary>H1 研究判断</summary>
        <p><b>现象：</b>{String(researchJudgment.phenomenon ?? "")}</p>
        <p><b>适用条件：</b>{String(researchJudgment.context ?? "")}</p>
        <p><b>需要区分的解释：</b></p>
        <ul>{Array.isArray(researchJudgment.alternative_explanations) && researchJudgment.alternative_explanations.map((row, index) => {
          const item = row as { explanation?: string; design_implication?: string };
          return <li key={index}>{item.explanation} → {item.design_implication}</li>;
        })}</ul>
        <p><b>影响的设计决策：</b>{String(researchJudgment.decision_affected ?? "")}</p>
        <p><b>最小区分观察：</b>{String(researchJudgment.minimum_distinguishing_observation ?? "")}</p>
      </details>}
      {problemMap ? <>
        <ProblemMapRoutes map={problemMap} problemId={mapProblemId} stageId={mapStageId} excerpts={excerpts}
          onProblem={chooseMapProblem} onRoute={chooseMapRoute} />
        {mapProblemId && !problemMap.problems.some((problem) => problem.id === mapProblemId) && <p className="rf-notice">原问题选择已不在当前问题地图中，请重新选择。</p>}
        {mapStageId && !problemMap.interventions.some((relation) => relation.problem_id === mapProblemId && relation.stage_id === mapStageId) &&
          <p className="rf-notice">原介入阶段选择已不在当前问题地图中，请重新选择问题与阶段。</p>}
        {!recorded && <button className="rf-primary" type="submit"
          disabled={!!validationErrors.length || !selectedMapProblem || !selectedMapStage || !selectedMapRelation}>采用问题与介入阶段，搜索技术</button>}
      </> : <>
        {!problems.length && <p className="rf-notice">尚无可选问题。请先补充全文或模型配置，再重试本步。</p>}
        {problems.map((problem) => <label className={`rf-choice${problem.id === problemId ? " is-selected" : ""}`} key={problem.id}>
          <input type="radio" name="research-problem" required checked={problem.id === problemId} onChange={() => { setProblemId(problem.id); setProblemStage(problem.problem_stage ?? ""); }} />
          <span><b>{problem.statement}</b><small>建议阶段：{problem.problem_stage || "请补充"}</small><small>领域证据：{problem.evidence_refs?.join(" · ") || "未提供"}</small></span>
        </label>)}
        {legacyExcerpts.length > 0 && <details className="rf-source" key={problemId} open>
          <summary>所选问题的原文依据（{legacyExcerpts.length}）</summary>
          {legacyExcerpts.map((excerpt) => {
            const title = artifact.frame.source_pools?.problem.sources.find((source) => source.source_id === excerpt.source_id)?.title;
            return <figure key={excerpt.ref}>
              <blockquote>{excerpt.text}</blockquote>
              <figcaption>{[excerpt.source_id === "OBS-USER" ? "用户观察 · 待核实" : title || excerpt.source_id,
                excerpt.section, excerpt.page == null ? "" : `第 ${excerpt.page} 页`, excerpt.ref,
                excerpt.truncated ? "节选" : ""].filter(Boolean).join(" · ")}</figcaption>
            </figure>;
          })}
        </details>}
        <label>问题解决阶段<input required value={problemStage} onChange={(event) => setProblemStage(event.target.value)} placeholder="选择问题后可修改其解决环节" /></label>
        {selected?.stage_card && <StageCardDetails card={selected.stage_card} />}
        {problemId && !problems.some((problem) => problem.id === problemId) && <p className="rf-notice">原问题选择已不在当前版本中。阶段草稿已保留，请重新选择问题。</p>}
        {!recorded && <button className="rf-primary" type="submit" disabled={!!validationErrors.length || !selected || !problemStage.trim()}>采用问题与阶段，搜索技术</button>}
      </>}
    </fieldset>
    {artifact.validation && <details className="rf-source">
      <summary>DeepSeek 审阅意见</summary>
      {typeof artifact.validation.summary === "string" && <p>{artifact.validation.summary}</p>}
      <ul>{Array.isArray(artifact.validation.issues) && artifact.validation.issues.map((item, index) =>
        item && typeof item.reason === "string" ? <li key={index}>{item.reason}</li> : null)}</ul>
      <ul>{Array.isArray(artifact.validation.warnings) && artifact.validation.warnings.map((item, index) =>
        item && typeof item.message === "string" ? <li key={index}>{item.message}</li> : null)}</ul>
    </details>}
    <LocalRetrievalDetails receipt={artifact.local_retrieval} />
    {artifact.corpus_screening && <details className="rf-source" open>
      <summary>语料筛选与覆盖（{artifact.corpus_screening.papers.length} 篇）</summary>
      {artifact.corpus_screening.coverage_gap.missing && <p>覆盖缺口：{artifact.corpus_screening.coverage_gap.missing}</p>}
      {artifact.corpus_screening.coverage_gap.query && <p>建议补查：{artifact.corpus_screening.coverage_gap.query}</p>}
      <div className="rf-table-scroll" tabIndex={0}><table>
        <thead><tr><th>论文</th><th>筛选与理由</th><th>阅读覆盖</th><th>发表核验</th><th>仓库线索</th></tr></thead>
        <tbody>{artifact.corpus_screening.papers.map((paper) => <tr key={paper.source_id}>
          <td>{paper.title}</td>
          <td>{({ include: "纳入", exclude: "排除", undecided: "待核查" })[paper.decision]} · {paper.reason}</td>
          <td>{({ full: "全文", partial: "部分正文", omitted: "未纳入阅读预算", unavailable: "无可用正文" })[paper.reading]}
            {paper.pages.length > 0 && <small>页 {paper.pages.join("、")}</small>}</td>
          <td>{paper.publication.status === "verified_ccf_a" ? "CCF-A 已核验" : "未核验为 CCF-A"}
            <small>{paper.publication.venue ?? paper.publication.status}</small></td>
          <td>{paper.repositories.length ? paper.repositories.map((repo) => <a key={repo.url} href={repo.url} target="_blank" rel="noreferrer">{repo.url}</a>) : "未发现"}</td>
        </tr>)}</tbody>
      </table></div>
      <p className="rf-muted">仓库链接来自已读正文，实际可访问性和代码对应关系仍需核对。</p>
    </details>}
    <SourcePool title="领域来源" pool={artifact.frame.source_pools?.problem} />
    {!!artifact.publications?.length && <details className="rf-source">
      <summary>发表来源核对（{artifact.publications.filter((paper) => paper.status === "verified_ccf_a").length} 篇已核验 A 类）</summary>
      <ul>{artifact.publications.map((paper, index) => <li key={index}>
        <b>{paper.title}</b>
        <small>{paper.status === "verified_ccf_a" ? "已核验 CCF A 类" : paper.status === "ccf_a_track_unverified" ? "A 类会议，论文类型待核实" : "补充文献"}
          {paper.venue ? ` · ${paper.venue}` : ""}{paper.doi ? ` · DOI ${paper.doi}` : ""}</small>
      </li>)}</ul>
    </details>}
    {coverage && (!!coverage.omitted_refs.length || !!coverage.incomplete_refs?.length) && <p className="rf-notice">
      {coverage.omitted_refs.length} 篇未纳入本轮阅读预算，{coverage.incomplete_refs?.length ?? 0} 篇仅有可用片段。
    </p>}
    {!!coverage?.rejected_problem_citations && <p className="rf-notice">
      {coverage.rejected_problem_citations} 张模型生成的问题卡因引文校验未通过而省略。
    </p>}
    <RepositorySources title="领域仓库线索" repositories={artifact.repositories ?? []} />
    {reading && reading.status !== "no_local_repository" && <details className="rf-source">
      <summary>论文与代码核对（{reading.files.length} 个文件）</summary>
      {reading.files.length ? <ul>{reading.files.map((file) => <li key={file.path + ":" + file.start_line + ":" + file.end_line}>
        {file.path}{file.start_line ? ` · 第 ${file.start_line}–${file.end_line} 行` : ""}
      </li>)}</ul> :
        <p>没有找到可供核对的代码文本。</p>}
      {reading.matches.map((match, index) => <p key={index}>{match.detail}<small>{match.paper_ref} · {match.path}:{match.line}</small></p>)}
      {!!reading.omitted_paths?.length && <p>未读取的选中文件：{reading.omitted_paths.join("、")}</p>}
      {reading.file_list_limited && <p>候选文件清单已达到本轮预算。</p>}
      {!!reading.read_trace?.some((entry) => entry.op === "paper") && <p>本轮从代码回查了论文原文。</p>}
      {reading.budget_reached && <p>本轮已达到阅读预算，以上为已经核对的范围。</p>}
    </details>}
    {!!artifact.frame.warnings?.length && <p className="rf-notice">{artifact.frame.warnings.join("；")}</p>}
  </form>;
}
export function PlanStep({ artifact, session, disabled, act }: { artifact: StageArtifacts["radar"]; session: ResearchSession; disabled: boolean; act: Act }) {
  const key = `${session.session_id}:radar`;
  const recorded = session.decisions.plan as { proposal_id?: string } | undefined;
  const [draftId, setProposalId] = useFlowDraft(`${key}:selection`, "");
  const proposalId = recorded?.proposal_id ?? draftId;
  const mainRq = (session.decisions.plan as { main_rq_draft?: Record<string, unknown>; scope_contract?: Record<string, unknown> } | undefined)?.main_rq_draft;
  const scopeContract = (session.decisions.plan as { scope_contract?: Record<string, unknown> } | undefined)?.scope_contract;
  return <form onSubmit={(event) => { event.preventDefault(); void act("select_plan", { proposal_id: proposalId }); }}>
    <p className="rf-muted">对应问题 {artifact.problem_id} · 解决阶段：{artifact.problem_stage}。技术池独立于领域池。</p>
    {artifact.stage_card && <StageCardDetails card={artifact.stage_card} />}
    {mainRq && <details className="rf-source" open>
      <summary>H2 主研究问题草案</summary>
      <p><b>主问题：</b>{String(mainRq.main_rq_draft ?? "")}</p>
      <p><b>机制假设：</b>{String(mainRq.mechanism_hypothesis ?? "")}</p>
      <p><b>最强简单替代：</b>{String(mainRq.strongest_simple_alternative ?? "")}</p>
      <p><b>失效条件：</b>{Array.isArray(mainRq.failure_conditions) ? mainRq.failure_conditions.join("；") : ""}</p>
      <p><b>削弱解释的结果：</b>{String(mainRq.disconfirming_result ?? "")}</p>
    </details>}
    {scopeContract && <details className="rf-source" open>
      <summary>H2 研究范围契约</summary>
      <p><b>子问题：</b>{String(scopeContract.subproblem ?? "")}</p>
      <p><b>领域挑战：</b>{String(scopeContract.domain_challenge ?? scopeContract.agent_memory_challenge ?? "")}</p>
      <p><b>预期贡献：</b>{String(scopeContract.expected_contribution ?? "")}</p>
      <p><b>不做什么：</b>{Array.isArray(scopeContract.non_goals) ? scopeContract.non_goals.join("；") : ""}</p>
    </details>}
    {artifact.retrieval_trace && <details className="rf-source">
      <summary>本轮技术检索 · 复用 {artifact.retrieval_trace.reused.length} 份索引{artifact.retrieval_trace.supplement ? " · 已补查" : ""}</summary>
      {!!artifact.retrieval_trace.reused.length && <ul>{artifact.retrieval_trace.reused.map((item) =>
        <li key={item.run_id}><code>{item.run_id}</code></li>)}</ul>}
      {artifact.retrieval_trace.query && <p>补查：{artifact.retrieval_trace.query}</p>}
      {artifact.retrieval_trace.gap && <p>补查原因：{artifact.retrieval_trace.gap}</p>}
    </details>}
    <LocalRetrievalDetails receipt={artifact.local_retrieval} />
    {!!artifact.stage_index?.length && <details className="rf-source">
      <summary>阶段技术索引（{artifact.stage_index.length}）</summary>
      <ul>{artifact.stage_index.map((technique) => <li key={technique.id}>
        <b>{technique.name}</b>{technique.source_domain && <small>{technique.source_domain}</small>}<p>{technique.mechanism}</p>
        <small>输入 {technique.input} · 输出 {technique.output}</small>
        {technique.prerequisites && <p>适配前提：{technique.prerequisites}</p>}
        {technique.change_point && <p>改动点：{technique.change_point}</p>}
        {technique.required_data && <p>所需数据：{technique.required_data}</p>}
        {technique.minimum_validation && <p>最低验证：{technique.minimum_validation}</p>}
        {technique.source_claim && <p><b>原文结论：</b>{technique.source_claim}</p>}
        {technique.transfer_hypothesis && <p><b>迁移假设：</b>{technique.transfer_hypothesis}</p>}
        {technique.required_assumptions?.length ? <p><b>迁移前提：</b>{technique.required_assumptions.join("；")}</p> : null}
        {technique.minimum_transfer_test && <p><b>最小迁移测试：</b>{technique.minimum_transfer_test}</p>}
        {technique.transfer_failure_conditions?.length ? <p><b>迁移失效条件：</b>{technique.transfer_failure_conditions.join("；")}</p> : null}
        <small>{technique.evidence_refs.join(" · ")}</small>
      </li>)}</ul>
    </details>}
    {artifact.baseline_repository_clues && <section aria-label="基线仓库">
      <h3>基线仓库</h3>
      {artifact.baseline_local_path ? <p>已提供本地路径：{artifact.baseline_local_path}</p> :
        <p className="rf-muted">{artifact.baseline_repository_clues.length ? "已找到所选问题的仓库链接线索，仍需核对权限和代码对应关系。" : "所选问题目前没有可核对的基线仓库线索，方法准备时需补充。"}</p>}
      {!!artifact.baseline_repository_clues.length && <RepositorySources title="所选问题的仓库线索" repositories={artifact.baseline_repository_clues} />}
    </section>}
    <fieldset disabled={disabled} className="rf-fields"><legend>选择改进方案</legend>
      {artifact.technical_combinations?.map((proposal) => <label className={`rf-choice${proposalId === proposal.proposal_id ? " is-selected" : ""}`} key={proposal.proposal_id}>
        <input type="radio" name="research-proposal" required checked={proposalId === proposal.proposal_id} onChange={() => setProposalId(proposal.proposal_id)} />
        <span><b>{proposal.components.join(" / ")}</b><p>{proposal.mechanism}</p><p>跨域适配：{proposal.adaptation}</p>
          <ol>{proposal.implementation_steps.map((step, index) => <li key={index}>{step}</li>)}</ol>
          <small>领域证据：{proposal.problem_evidence_refs.join(" · ")}</small><small>技术证据：{proposal.technology_evidence_refs.join(" · ")}</small>
          <small>预期观察（待验证）：{proposal.expected_observation}</small>
          {proposal.simple_alternative && <p><b>最强简单替代：</b>{proposal.simple_alternative}</p>}
          {proposal.transfer_assumptions?.length ? <p><b>迁移前提：</b>{proposal.transfer_assumptions.join("；")}</p> : null}
          {proposal.validation_status && <p><b>验证状态：</b>{proposal.validation_status}</p>}
          {proposal.complexity_cost && <p><b>复杂度代价：</b>{proposal.complexity_cost}</p>}
          {proposal.abandoned_requirements?.length ? <p><b>暂不覆盖的需求：</b>{proposal.abandoned_requirements.join("；")}</p> : null}
          {proposal.failure_conditions?.length ? <p><b>失效条件：</b>{proposal.failure_conditions.join("；")}</p> : null}
          {proposal.blocking_gaps?.length ? <p className="rf-notice"><b>阻断缺口：</b>{proposal.blocking_gaps.join("；")}</p> : null}</span>
      </label>)}
      {!artifact.technical_combinations?.length && <p className="rf-notice">没有可采用的技术方案；请检查来源与模型后重试。</p>}
      {proposalId && !artifact.technical_combinations?.some((proposal) => proposal.proposal_id === proposalId) && <p className="rf-notice">原方案选择已失效，请从当前结果重新选择。</p>}
      {!recorded && <button className="rf-primary" type="submit" disabled={!artifact.technical_combinations?.some((proposal) => proposal.proposal_id === proposalId)}>采用方案，进入方法准备</button>}
    </fieldset>
    <div className="rf-columns"><SourcePool title="领域来源" pool={artifact.source_pools?.problem} /><SourcePool title="技术来源" pool={artifact.source_pools?.technology} /></div>
    <RepositorySources title="跨域参考仓库" repositories={(artifact.repositories ?? []).filter((repo) => repo.role === "transfer_source")} />
    <p className="rf-muted">双来源重叠：{artifact.source_pools?.overlap_source_ids?.join(" · ") || "无"}</p>
    {!!artifact.warnings?.length && <p className="rf-notice">{artifact.warnings.join("；")}</p>}
  </form>;
}
