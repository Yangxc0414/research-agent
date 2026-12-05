import { useFlowDraft } from "./drafts";
import type { FlowAction, RepositoryReference, ResearchSession, SolutionStageCard, StageArtifacts } from "../../adapters/researchFlowApi";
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
  const recorded = session.decisions.problem as { problem_id?: string; problem_stage?: string } | undefined;
  const [draftId, setProblemId] = useFlowDraft(`${key}:selection`, "");
  const [draftStage, setProblemStage] = useFlowDraft(`${key}:stage`, "");
  const problemId = recorded?.problem_id ?? draftId;
  const problemStage = recorded?.problem_stage ?? draftStage;
  const problems = artifact.frame.problem_space?.problems ?? [];
  const selected = problems.find((problem) => problem.id === problemId);
  const excerpts = artifact.frame.problem_evidence?.filter((excerpt) => selected?.evidence_refs?.includes(excerpt.ref)) ?? [];
  const coverage = artifact.frame.reading_coverage;
  const reading = artifact.repository_reading;
  return <form onSubmit={(event) => { event.preventDefault(); void act("select_problem", { problem_id: problemId, problem_stage: problemStage.trim() }); }}>
    <fieldset disabled={disabled} className="rf-fields">
      <legend>选择问题与解决阶段</legend>
      <p className="rf-muted">领域来源 {artifact.literature_summary?.source_count ?? 0} 篇 · {artifact.literature_summary?.span_count ?? 0} 个可定位片段。解决阶段是被研究系统的环节，不是这六个步骤。</p>
      {!problems.length && <p className="rf-notice">尚无可选问题。请先补充全文或模型配置，再重试本步。</p>}
      {problems.map((problem) => <label className={`rf-choice${problem.id === problemId ? " is-selected" : ""}`} key={problem.id}>
        <input type="radio" name="research-problem" required checked={problem.id === problemId} onChange={() => { setProblemId(problem.id); setProblemStage(problem.problem_stage ?? ""); }} />
        <span><b>{problem.statement}</b><small>建议阶段：{problem.problem_stage || "请补充"}</small><small>领域证据：{problem.evidence_refs?.join(" · ") || "未提供"}</small></span>
      </label>)}
      {excerpts.length > 0 && <details className="rf-source" key={problemId} open>
        <summary>所选问题的原文依据（{excerpts.length}）</summary>
        {excerpts.map((excerpt) => {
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
      {!recorded && <button className="rf-primary" type="submit" disabled={!selected || !problemStage.trim()}>采用问题与阶段，搜索技术</button>}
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
  return <form onSubmit={(event) => { event.preventDefault(); void act("select_plan", { proposal_id: proposalId }); }}>
    <p className="rf-muted">对应问题 {artifact.problem_id} · 解决阶段：{artifact.problem_stage}。技术池独立于领域池。</p>
    {artifact.stage_card && <StageCardDetails card={artifact.stage_card} />}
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
          <small>预期观察（待验证）：{proposal.expected_observation}</small></span>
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
