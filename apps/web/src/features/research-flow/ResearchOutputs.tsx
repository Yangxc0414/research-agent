import type { ReactNode } from "react";
import { Fragment, useState } from "react";
import { useFlowDraft } from "./drafts";
import type { DisplayTable, StageArtifacts, WorkingPaper } from "../../adapters/researchFlowApi";
import type { Act } from "./ProblemAndPlan";
import { splitList, statusLabel } from "./presentation";
const kindLabels = { overall: "总体效果", diagnostic: "机制诊断", ablation: "消融" };

function StyledTablesView({ tables }: { tables: DisplayTable[] }) {
  return <div className="rf-styled-tables">{tables.map((table) => {
    const groups = (table.metric_groups ?? []).filter(([label]) => label);
    let lastGroup: string | undefined;
    return <figure className="rf-styled-table" key={table.id}>
      <figcaption>{table.caption}</figcaption>
      <div className="rf-table-scroll" tabIndex={0} aria-label={table.caption}><table>
        {groups.length > 0 && <thead><tr className="rf-metric-groups">
          {Array.from({ length: table.label_columns }).map((_unused, index) => <th key={`label-${index}`} aria-hidden="true" />)}
          {groups.map(([label, span], index) => <th key={`group-${index}`} colSpan={span}>{label}</th>)}
        </tr></thead>}
        <thead><tr>{table.headers.map((header, index) =>
          <th key={header + index} scope="col" className={index >= table.label_columns ? "rf-cell-num" : undefined}
              data-primary={table.primary_columns?.includes(index) ? "true" : undefined}>{header}</th>)}</tr></thead>
        <tbody>{table.rows.map((row, rowIndex) => {
          const groupHeader = row.group !== undefined && row.group !== lastGroup
            ? <tr className="rf-row-group" key={`group-${rowIndex}`}><td colSpan={table.headers.length}>{row.group}</td></tr>
            : null;
          lastGroup = row.group;
          return <Fragment key={`row-${rowIndex}`}>{groupHeader}
            <tr>{row.values.map((value, cellIndex) =>
              <td key={cellIndex} className={cellIndex >= table.label_columns ? "rf-cell-num" : undefined}
                  data-pending={value === table.pending || value === "—" ? "true" : undefined}>{value}</td>)}</tr>
          </Fragment>;
        })}</tbody>
      </table></div>
      {table.note && <p className="rf-muted">{table.note}</p>}
    </figure>;
  })}</div>;
}

export function ExperimentStep({ artifact, sessionId, disabled, reviewOnly, act, questionOverrideAudit, setReview }: { artifact: StageArtifacts["experiment"]; sessionId: string; disabled: boolean; reviewOnly: boolean; act: Act; questionOverrideAudit?: Record<string, { revision_level: string; ok: boolean; issues: string[]; summary: string }>; setReview?: { coherent: boolean; affects_main_claim?: boolean; allowed_scope?: string; missing_comparison: string; summary: string; reviewed_rq_ids?: string[] } }) {
  const { matrix, plan_config: config } = artifact;
  const key = `${sessionId}:experiment`;
  const [selected, setSelected] = useFlowDraft(`${key}:selected`, () => matrix.dimensions.filter((row) => row.selected).map((row) => row.id));
  const [methods, setMethods] = useFlowDraft(`${key}:methods`, config.methods.join(", "));
  const [datasets, setDatasets] = useFlowDraft(`${key}:datasets`, config.datasets.join(", "));
  const [metrics, setMetrics] = useFlowDraft(`${key}:metrics`, config.metrics);
  const [seeds, setSeeds] = useFlowDraft(`${key}:seeds`, config.seeds.join(", "));
  const [budget, setBudget] = useFlowDraft(`${key}:budget`, config.budget_seconds);
  const [language, setLanguage] = useFlowDraft(`${key}:language`, "zh");
  const [editingRq, setEditingRq] = useState("");
  const [questionDrafts, setQuestionDrafts] = useState<Record<string, string>>(() =>
    Object.fromEntries(matrix.dimensions.map((row) => [row.id, row.question])));
  const [designDrafts, setDesignDrafts] = useState<Record<string, { methods: string; datasets: string; conditions: string; rationale: string }>>(() =>
    Object.fromEntries(matrix.dimensions.map((row) => [row.id, {
      methods: row.design?.methods.join(", ") ?? "", datasets: row.design?.datasets.join(", ") ?? "",
      conditions: row.design?.conditions.join(", ") ?? "", rationale: row.design?.rationale ?? ""
    }])));
  const seedValues = splitList(seeds).map(Number);
  const validSeeds = seedValues.length > 0 && seedValues.every(Number.isSafeInteger);
  const staleSelection = selected.some((id) => !matrix.dimensions.some((row) => row.id === id));
  const rqQuestions = Object.fromEntries(selected.map((rid) => {
    const original = matrix.dimensions.find((row) => row.id === rid)?.question ?? "";
    return [rid, questionDrafts[rid] ?? original];
  }).filter(([rid, question]) => question !== matrix.dimensions.find((row) => row.id === rid)?.question));
  const rqDesigns = selected.map((rid) => {
    const row = matrix.dimensions.find((item) => item.id === rid);
    const draft = designDrafts[rid];
    if (!row?.design || !draft) return null;
    const changed = draft.methods !== row.design.methods.join(", ") || draft.datasets !== row.design.datasets.join(", ")
      || draft.conditions !== row.design.conditions.join(", ") || draft.rationale !== row.design.rationale;
    if (!changed) return null;
    return { ...row.design, rq_id: rid, methods: splitList(draft.methods), datasets: splitList(draft.datasets),
      conditions: splitList(draft.conditions), rationale: draft.rationale };
  }).filter(Boolean);
  const editedDesignIds = new Set(rqDesigns.map((design) => design?.rq_id));
  const incompleteDesign = matrix.dimensions.some((row) => selected.includes(row.id)
    && row.design_status === "needs_design" && !editedDesignIds.has(row.id));
  return <form onSubmit={(event) => { event.preventDefault(); if (!validSeeds || reviewOnly) return; void act("confirm_rqs", {
    selected_ids: selected, config: { methods: splitList(methods), datasets: splitList(datasets), metrics, seeds: seedValues, budget_seconds: budget,
      rq_questions: rqQuestions, rq_designs: rqDesigns },
    layout: { language }
  }); }}><fieldset disabled={disabled} className="rf-fields"><legend>{reviewOnly ? "RQ 频次与设计依据" : "确认 RQ 频次表与实验安排"}</legend>
    <p className="rf-muted">{reviewOnly ? "下表保留生成时的频次与建议。实际实验范围见已确认的实验计划。" : "选择 1–3 条有证据且可回答的 RQ；类型由实际对照决定，不要求三类齐全。"}</p>
    {matrix.data_readiness && <div className="rf-source">
      <strong>数据准备状态</strong>
      <p>{matrix.data_readiness.impact}</p>
      <ul>{(matrix.data_readiness.datasets ?? []).map((dataset) => <li key={dataset.dataset_id}>
        {dataset.dataset_id} · {dataset.path} · {dataset.status} · 数据契约：{dataset.contract_status ?? "未声明"} · 字段/切分核对：{dataset.validation_status}
      </li>)}</ul>
    </div>}
    {artifact.rq_lab && <details className="rf-source" open>
      <summary>M4a 研究问题候选与筛选 · {artifact.rq_lab.candidate_pool?.length ?? 0} 个候选</summary>
      {artifact.rq_lab.shortfall_reason && <p className="rf-notice">{artifact.rq_lab.shortfall_reason}</p>}
      <ul>{(artifact.rq_lab.rq_brief ?? []).map((row, index) => <li key={String(row.candidate_id ?? index)}>
        <b>{String(row.question ?? "")}</b><small>类型 {String(row.candidate_type ?? "")} · H1 {String((row.h1_link as { coverage?: string } | undefined)?.coverage ?? "")}</small>
      </li>)}</ul>
      <details><summary>查看筛选理由</summary><ul>{(artifact.rq_lab.screening_report ?? []).map((row, index) => <li key={String(row.candidate_id ?? index)}>
        {String(row.candidate_id ?? "")} · {String(row.status ?? "")} · {String(row.weighted_score ?? "")}
        <small>{Array.isArray(row.reasons) ? row.reasons.join("；") : ""}</small>
      </li>)}</ul></details>
    </details>}
    {!!matrix.revision_conflicts?.length && <div className="rf-notice" role="alert">
      <strong>RQ 修订改变了研究目标，需人工确认</strong>
      <ul>{matrix.revision_conflicts.map((row, index) => <li key={`${row.rq_id}-${index}`}>
        <p>原问题：{row.original_question}</p><p>建议问题：{row.proposed_question}</p><small>{row.reason}</small>
      </li>)}</ul>
    </div>}
    {questionOverrideAudit && <div className="rf-source">
      <strong>H4 问题改写审阅</strong>
      <ul>{Object.entries(questionOverrideAudit).map(([rid, audit]) => <li key={rid}>
        {rid} · {audit.revision_level} · {audit.ok ? "可沿用设计" : "需要补充设计"}
        <small>{audit.issues.join("；") || audit.summary}</small>
      </li>)}</ul>
    </div>}
    {setReview && !setReview.coherent && <div className={setReview.affects_main_claim === false ? "rf-notice" : "rf-notice"} role="alert">
      <strong>{setReview.affects_main_claim === false ? "结论范围需要收窄" : "最终 RQ 集合需要调整"}</strong>
      <p>{setReview.missing_comparison || setReview.summary}</p>
    </div>}
    <div className="rf-table-scroll" tabIndex={0} aria-label="RQ 论文频次表"><table><thead><tr><th>{reviewOnly ? "研究问题" : "选择 / 研究问题"}</th><th>类型</th><th>篇数 / 分母</th><th>频次</th><th>论文与证据</th><th>实验设计</th></tr></thead><tbody>
      {matrix.dimensions.map((row) => <tr key={row.id} className={!reviewOnly && selected.includes(row.id) ? "is-selected" : ""}>
        <td>{reviewOnly ? <b>{row.question}</b> : <label className="rf-check"><input type="checkbox" checked={selected.includes(row.id)} onChange={(event) => setSelected((current) => event.target.checked ? [...current, row.id] : current.filter((id) => id !== row.id))} />{row.question}</label>}<small>{row.reason}</small></td>
        <td>{kindLabels[row.kind]}</td><td>{row.candidate_evidence_count ?? row.count} / {row.denominator}{row.unassessed_count ? ` · 未判定 ${row.unassessed_count}` : ""}</td><td>{row.frequency_scope === "candidate_evidence_only" ? `支持论文 ${row.candidate_evidence_count ?? row.count} 篇${row.unassessed_count ? `，另有 ${row.unassessed_count} 篇未判定` : ""}` : `${(row.domain_frequency ?? row.frequency) * 100}%`}</td>
        <td>{row.experiment_coverage && <details>
          <summary>做过相应实验 {row.experiment_coverage.present} / {row.experiment_coverage.assessed} 篇
            {row.experiment_coverage.frequency === null ? "（暂无可判定论文）" : `（${(row.experiment_coverage.frequency * 100).toFixed(1)}%）`}
          </summary>
          <small>另有 {row.experiment_coverage.unknown} 篇未判定，未计入分母</small>
          {row.experiment_coverage.papers.map(item => <small key={item.paper_id}>{item.paper_id} · {item.status} · {item.evidence_refs.join(" · ")}</small>)}
        </details>}
        <details><summary>{row.paper_ids.length} 篇论文</summary>{row.paper_ids.join(" · ")}<small>{row.evidence_refs.join(" · ")}</small></details></td>
        <td>{row.design && <details><summary>查看对照与测量</summary>
          <small>方法：{row.design.methods.join("、")}</small><small>数据集：{row.design.datasets.join("、")}</small>
          <small>条件：{row.design.conditions.join("、")}</small>
          <small>指标：{row.design.metrics.map((metric) => `${metric.id} (${metric.unit})`).join("、")}</small>
          <small>{row.design.rationale}</small>
          {row.design.answerability && <>
            <small>支持预期：{row.design.answerability.expected_observation}</small>
            <small>削弱预期：{row.design.answerability.disconfirming_observation}</small>
            <small>必需列：{row.design.answerability.required_columns.join("、")}</small>
            {row.design.answerability.result_table?.row_key && <small>行唯一键：{row.design.answerability.result_table.row_key.join("、")}</small>}
          </>}
        </details>}
          {!reviewOnly && selected.includes(row.id) && <button type="button" className="rf-secondary" onClick={() => setEditingRq(editingRq === row.id ? "" : row.id)}>
            {editingRq === row.id ? "收起修订" : "修改问题 / 补充设计"}
          </button>}
          {row.design_status === "needs_design" && <ul>{row.design_gaps?.map((gap, index) => <li key={`${gap.code}-${index}`}>{gap.detail}</li>)}</ul>}
        </td>
      </tr>)}
    </tbody></table></div>
    {!reviewOnly && editingRq && <section className="rf-source" aria-label="修订选中的研究问题">
      <strong>修订 {editingRq}</strong>
      <label>问题范围<textarea value={questionDrafts[editingRq] ?? ""} onChange={(event) => setQuestionDrafts((current) => ({ ...current, [editingRq]: event.target.value }))} /></label>
      <label>方法（逗号分隔）<input value={designDrafts[editingRq]?.methods ?? ""} onChange={(event) => setDesignDrafts((current) => ({ ...current, [editingRq]: { ...current[editingRq], methods: event.target.value } }))} /></label>
      <label>数据集（逗号分隔）<input value={designDrafts[editingRq]?.datasets ?? ""} onChange={(event) => setDesignDrafts((current) => ({ ...current, [editingRq]: { ...current[editingRq], datasets: event.target.value } }))} /></label>
      <label>条件（逗号分隔）<input value={designDrafts[editingRq]?.conditions ?? ""} onChange={(event) => setDesignDrafts((current) => ({ ...current, [editingRq]: { ...current[editingRq], conditions: event.target.value } }))} /></label>
      <label>对照与观测说明<textarea value={designDrafts[editingRq]?.rationale ?? ""} onChange={(event) => setDesignDrafts((current) => ({ ...current, [editingRq]: { ...current[editingRq], rationale: event.target.value } }))} /></label>
      <p className="rf-muted">保存草稿后点击下方确认；系统会重新核对问题、设计、数据契约与整组 RQ。</p>
    </section>}
    {!reviewOnly && <>
    <details className="rf-confirmation rf-inline-settings" onInvalid={(event) => { event.currentTarget.open = true; }}>
      <summary>调整实验参数与论文语言 <small>{config.seeds.length ? `${seedValues.length} 个种子 · ${budget} 秒` : ""} · {language === "zh" ? "中文" : "English"}</small></summary>
      <div className="rf-fields">
    <div className="rf-columns"><label>比较方法（逗号分隔）<input required value={methods} onChange={(event) => setMethods(event.target.value)} /></label>
      <label>数据集（逗号分隔）<input required value={datasets} onChange={(event) => setDatasets(event.target.value)} /></label></div>
    <div className="rf-fields"><b>指标与单位</b>{metrics.map((metric, index) => <div className="rf-metric" key={index}>
      <label>指标 {index + 1}<input required value={metric.id} onChange={(event) => setMetrics((items) => items.map((item, i) => i === index ? { ...item, id: event.target.value } : item))} /></label>
      <label>单位 {index + 1}<input required value={metric.unit} onChange={(event) => setMetrics((items) => items.map((item, i) => i === index ? { ...item, unit: event.target.value } : item))} /></label>
      <button type="button" disabled={metrics.length <= 1} onClick={() => setMetrics((items) => items.filter((_, i) => i !== index))} aria-label={`删除指标 ${index + 1}`}>删除</button>
    </div>)}<button type="button" onClick={() => setMetrics((items) => [...items, { id: "", unit: "" }])}>添加指标</button></div>
    <div className="rf-columns"><label>随机种子（逗号分隔）<input required value={seeds} onChange={(event) => setSeeds(event.target.value)} aria-invalid={!validSeeds} /></label>
      <label>正式实验预算（秒）<input type="number" required min={10} max={3600} value={budget} onChange={(event) => setBudget(Number(event.target.value))} /></label>
      <label>论文语言<select value={language} onChange={(event) => setLanguage(event.target.value)}><option value="zh">中文</option><option value="en">English</option></select></label></div>
    </div></details>
    {incompleteDesign && <p className="rf-notice">所选 RQ 有待补齐的实验设计。可改选有可执行设计的 RQ，或返回方法验证补齐 Harness。</p>}
    {staleSelection && <div className="rf-notice">草稿包含当前版本已移除的 RQ，其他编辑已保留。<button type="button" onClick={() => setSelected((current) => current.filter((id) => matrix.dimensions.some((row) => row.id === id)))}>移除已失效的选择</button></div>}
    <button className="rf-primary" type="submit" disabled={staleSelection || incompleteDesign || !selected.length || !validSeeds || !splitList(methods).length || !splitList(datasets).length}>确认 RQ 与安排，生成全篇占位稿</button>
    </>}
  </fieldset></form>;
}

const display = (value: unknown) => value === undefined || value === null ? "—" : typeof value === "object" ? JSON.stringify(value) : String(value);

export function PaperLayoutEditor({ paper, disabled, act }: { paper: WorkingPaper; disabled: boolean; act: Act }) {
  return <details className="rf-confirmation">
    <summary>调整篇幅预算</summary>
    <form className="rf-fields" onSubmit={(event) => {
      event.preventDefault();
      const fields = new FormData(event.currentTarget);
      const sectionBudgets: Record<string, { min: number; max: number }> = {};
      for (const section of paper.sections) {
        const min = fields.get(`${section.id}-min`);
        const max = fields.get(`${section.id}-max`);
        if (min || max) sectionBudgets[section.id] = {
          min: min ? Number(min) : section.budget_min, max: max ? Number(max) : section.budget_max
        };
      }
      const profileId = String(fields.get("profile"));
      void act("revise", { from_stage: "paper", layout: {
        target_pages: Number(fields.get("pages")),
        profile_id: profileId,
        section_budgets: sectionBudgets,
        ...(profileId === "icml_10p_en" ? { language: "en" } : {})
      } });
    }}>
      <fieldset disabled={disabled} className="rf-fields">
        <label>篇幅档案<select name="profile" defaultValue={String(paper.layout.profile_id ?? "meeting_6p")}
          onChange={(event) => {
            const pages = event.currentTarget.form?.elements.namedItem("pages");
            if (pages instanceof HTMLInputElement && event.target.value !== "default") {
              const defaults: Record<string, string> = { icml_10p_en: "10", meeting_8p: "8" };
              pages.value = defaults[event.target.value] ?? "6";
            }
          }}>
          <option value="icml_10p_en">十页英文 · ICML 风格双栏</option>
          <option value="meeting_8p">八页 · 扩展引言与动机</option>
          <option value="meeting_6p">六页 · 简明会议稿</option>
          <option value="default">通用章节比例</option>
        </select></label>
        <label>目标总页数<input name="pages" type="number" min={3} max={30} required defaultValue={Number(paper.layout.target_pages) || 8} /></label>
        <p className="rf-muted">章节留空时按默认比例重新分配。单独修改上限或下限时，另一项沿用本稿预算。</p>
        {paper.sections.map((section) => <div className="rf-columns" key={section.id}>
          <label>{section.title}最低字词数<input name={`${section.id}-min`} type="number" min={30} max={30000} placeholder={String(section.budget_min)} /></label>
          <label>{section.title}最高字词数<input name={`${section.id}-max`} type="number" min={30} max={30000} placeholder={String(section.budget_max)} /></label>
        </div>)}
        <button type="submit">按新预算重新生成占位稿</button>
      </fieldset>
    </form>
  </details>;
}

export function PaperPreview({ paper, downloads, canConfirm = false }: {
  paper: WorkingPaper; downloads?: ReactNode; canConfirm?: boolean;
}) {
  const filled = paper.status === "filled_unpublished";
  const styledByRq = new Map<string, DisplayTable[]>();
  if (paper.asset_rendering?.styled_tables === "v1") {
    for (const table of paper.display_tables ?? []) {
      styledByRq.set(table.rq_id, [...(styledByRq.get(table.rq_id) ?? []), table]);
    }
  }
  return <div className="rf-paper">
    <div className="rf-paper-heading"><h3>{filled ? "已填表，未发表" : "全篇预实验稿"}</h3><span className="rf-status" data-status={paper.status} title={paper.status}>{statusLabel(paper.status)}</span></div>
    <nav className="rf-paper-index" aria-label="稿件内导航">
      {filled && <a href="#rf-paper-tables">查看结果表</a>}
      <a href="#rf-paper-body">阅读全文</a>
      {!filled && <a href="#rf-paper-tables">检查表格与占位</a>}
      <a href="#rf-paper-budget">查看篇幅</a>
      {filled && paper.interpretation_audit && <section className="rf-source" role={paper.interpretation_status === "needs_input" ? "alert" : "status"}>
      <strong>结果解释审计 · {paper.interpretation_status === "needs_input" ? "需要人工修订" : "可供人工审阅"}</strong>
      {paper.interpretation_audit.status === "incomplete" ? <p>{paper.interpretation_audit.error || "解释审计未完成"}</p> : <>
        {paper.interpretation_audit.summary && <p>{paper.interpretation_audit.summary}</p>}
        <ul>{(paper.interpretation_audit.rqs ?? []).map((row) => <li key={row.rq_id}>
          <b>{row.rq_id} · {{ supported: "支持原主张", contradicted: "与注册判据冲突", inconclusive: "证据不足" }[row.status]}</b>
          {row.claim_revision_needed && <span> · 需要收窄或收回主张</span>}
          <p>{row.reason}</p><small>安全表述：{row.safe_statement}</small>
        </li>)}</ul>
      </>}
    </section>}
    {canConfirm && <a href="#rf-paper-confirm">前往确认区</a>}
    </nav>
    {downloads && <div className="rf-actions">{downloads}</div>}
    <p className="rf-muted">{filled ? "数字来自经校验的执行回执，正式科学主张与发布检查仍在高级工具中进行。" : "结果槽位等待正式实验数据；本稿不预先声称效果。"}</p>
    {filled && !!paper.answerability_pending?.length && <div className="rf-source" role="status">
      <strong>主表已填，{new Set(paper.answerability_pending.map((item) => item.rq_id)).size} 张专用表仍缺 {paper.answerability_pending.length} 项</strong>
      <ul>{paper.answerability_pending.map((item, index) => {
        const group = Object.entries(item.dimension_values ?? {}).map(([key, value]) => `${key}=${value}`).join("，");
        const seedCoverage = item.missing_seeds?.length ? ` · 种子 ${item.received_seeds?.length ?? 0}/${item.expected_seeds?.length ?? 0}，缺 ${item.missing_seeds.join("、")}` : "";
        const columnLabel = item.column === "*" ? (item.reason === "missing_group_seeds" ? "完整种子覆盖" : "整组") : item.column;
        return <li key={`${item.rq_id}-${item.column}-${index}`}>{item.rq_id} · {group || "未知组"} · 缺少 {columnLabel}{seedCoverage}</li>;
      })}</ul>
      <p className="rf-muted">专用表保留 xxx；补充对应分组数据后可重新摄取回执。</p>
    </div>}
    {paper.audit?.ok === false && <div className="rf-source" role="alert">
      <strong>稿件尚未通过确认审查</strong>
      <ul>
        {(paper.audit.readiness_blockers ?? []).map((blocker) => <li key={blocker}>{{
          section_budget_deviations: "存在章节篇幅预算偏差",
          missing_planned_citations_by_section: "存在分节计划引用缺失",
          semantic_audit_incomplete: "部分语义审阅项未评估",
        }[blocker] ?? blocker}</li>)}
        {Object.entries(paper.audit.citation_coverage?.missing_planned_by_section ?? {}).map(([section, refs]) =>
          <li key={section}>{paper.sections.find((item) => item.id === section)?.title ?? section}：缺少计划引用 {refs.join("、")}</li>)}
      </ul>
      <p className="rf-muted">草稿已保留；修正上述阻断项后才能确认论文与实验安排。</p>
    </div>}
    <div id="rf-paper-budget" className="rf-table-scroll" tabIndex={0} aria-label="章节篇幅预算"><table><thead><tr><th>章节</th><th>实际字词数</th><th>预算区间</th></tr></thead><tbody>{paper.sections.map((section) => <tr key={section.id}><td>{section.title}</td><td>{section.word_count}</td><td>{section.budget_min}–{section.budget_max}</td></tr>)}</tbody></table></div>
    {typeof paper.layout.profile_note === "string" && paper.layout.profile_note && <p className="rf-muted">{paper.layout.profile_note}</p>}
    {paper.writing_inputs?.method_facts.data_readiness && <div className="rf-source">
      <strong>数据准备状态</strong>
      <p>{paper.writing_inputs.method_facts.data_readiness.impact}</p>
      <ul>{(paper.writing_inputs.method_facts.data_readiness.datasets ?? []).map((dataset) => <li key={dataset.dataset_id}>
        {dataset.dataset_id} · {dataset.path} · {dataset.status} · 数据契约：{dataset.contract_status ?? "未声明"} · 字段/切分核对：{dataset.validation_status}
      </li>)}</ul>
    </div>}
    {paper.writing_inputs && <details className="rf-source">
      <summary>写作依据与提纲</summary>
      <p>跨域参考 {paper.writing_inputs.technology_reference_ids.join("、") || "当前方案无可引用材料"}</p>
      {paper.writing_inputs.method_facts.data_notes && <p>实验输入说明：{paper.writing_inputs.method_facts.data_notes}</p>}
      {!!paper.writing_inputs.code_excerpts.length && <ul aria-label="已读取的代码范围">
        {paper.writing_inputs.code_excerpts.map((item, index) =>
          <li key={index}><code>{item.path}</code> · 第 {item.start_line}–{item.end_line} 行</li>)}
      </ul>}
      <dl>{paper.sections.filter((section) => paper.writing_inputs?.outline[section.id]).map((section) =>
        <div key={section.id}><dt>{section.title}</dt><dd>{paper.writing_inputs?.outline[section.id]}</dd></div>)}</dl>
      {paper.writing_inputs.warnings.map((warning, index) => <p key={index} className="rf-muted">{warning}</p>)}
    </details>}
    {!!(paper.audit?.budget_deviations?.length || paper.audit?.editorial_suggestions?.length || Object.keys(paper.audit.citation_coverage?.missing_planned_by_section ?? {}).length) && <details className="rf-source">
      <summary>篇幅提示与可选润色</summary>
      <ul>{paper.audit.budget_deviations?.map((item) => <li key={item.section_id}>
        {paper.sections.find((section) => section.id === item.section_id)?.title ?? item.section_id}
        {" · 实际 "}{item.actual}{"，目标 "}{item.min}–{item.max}
      </li>)}
      {paper.audit.editorial_suggestions?.map((text, index) => <li key={index}>{text}</li>)}
      {Object.entries(paper.audit.citation_coverage?.missing_planned_by_section ?? {}).map(([section, refs]) =>
        <li key={section}>{paper.sections.find((item) => item.id === section)?.title ?? section}：计划引用 {refs.join("、")} 尚未在该节出现（编辑提示）</li>)}
      </ul>
    </details>}
    <details><summary>篇幅与审计详情 · {paper.audit?.ok ? "通过" : "未通过"}</summary><pre>{JSON.stringify({ layout: paper.layout, audit: paper.audit }, null, 2)}</pre></details>
    <article id="rf-paper-body" tabIndex={-1} aria-label="整稿预览" className="rf-manuscript">{paper.sections.map((section) => <section key={section.id}>
      <h3>{section.title}</h3>
      {section.id === "related_work" && !!paper.comparison_rows?.length && <div className="rf-table-scroll" tabIndex={0} aria-label="相关工作对比">
        <table><thead><tr><th>工作</th><th>方法</th><th>动机</th></tr></thead>
          <tbody>{paper.comparison_rows.map((row) => <tr key={row.reference_id || "this-work"}>
            <td>{row.reference_id || "本文"}</td><td>{row.approach}</td><td>{row.gap}</td>
          </tr>)}</tbody></table>
      </div>}
      <p>{section.text}</p>
      {paper.result_notes?.[section.id] && <p>{paper.result_notes[section.id]}</p>}
      {section.id === "introduction" && !!paper.contributions?.length && <ol aria-label="贡献">
        {paper.contributions.map((contribution, i) => <li key={i}>{contribution}</li>)}
      </ol>}
    </section>)}</article>
    <h3 id="rf-paper-tables" tabIndex={-1}>{filled ? "实验结果表" : "表格与结果槽位"}</h3>
    {styledByRq.size > 0 && paper.table_design?.references?.length ? <p className="rf-muted">
      范表来源：{paper.table_design.references.map((reference) =>
        `${reference.id}${reference.borrow ? `（${reference.borrow}）` : ""}`).join("、")} · 只借鉴版式；数值与槽位未变。
    </p> : null}
    {paper.experiment_settings && <section aria-label="实验设定">
      <h4>实验设定</h4>
      <p>随机种子 {paper.experiment_settings.seeds.join("、")} · 运行预算 {paper.experiment_settings.budget_seconds} 秒</p>
      <div className="rf-table-scroll" tabIndex={0}>
        <table><thead><tr><th>RQ</th><th>方法</th><th>数据集</th><th>条件 / 切分</th><th>指标</th></tr></thead>
          <tbody>{paper.experiment_settings.rq_designs.map((design) => <tr key={design.rq_id}>
            <td>{design.rq_id}</td><td>{design.methods.join("、")}</td><td>{design.datasets.join("、")}</td>
            <td>{design.conditions.join("、")} / {design.splits.join("、")}</td>
            <td>{design.metrics.map((metric) => `${metric.id} (${metric.unit})`).join("、")}</td>
          </tr>)}</tbody>
        </table>
      </div>
    </section>}
    {paper.tables?.map((table, index) => {
      const rq = typeof table.rq_id === "string" ? table.rq_id : "";
      const detail = paper.rq_details?.[rq];
      const styledTables = styledByRq.get(rq);
      return <details key={index} open={Boolean(styledTables)}><summary>{detail ? rq + " " + detail.question : display(table.table_id ?? table.title ?? `表 ${index + 1}`)}</summary>
        {detail && <p>{detail.rationale}</p>}
        {styledTables
          ? <StyledTablesView tables={styledTables} />
          : <pre>{display(table.markdown ?? table).replace(/ <!-- [^\n]+? -->/g, "")}</pre>}
        {paper.result_notes?.[rq] && <p>{paper.result_notes[rq]}</p>}
      </details>;
    })}
    {paper.answerability_tables?.map((table) => <details key={table.table_id} open>
      <summary>{table.caption}</summary>
      <p className="rf-muted">行唯一键：{(table.row_key ?? table.columns.filter((column) => column.role === "dimension").map((column) => column.key)).join("、")}</p>
      {table.expected_coverage && <p className="rf-muted">预期覆盖：种子 {table.expected_coverage.seeds}；{table.expected_coverage.groups.length ? `预期组 ${table.expected_coverage.groups.join("、")}` : "组由数据产生"}</p>}
      <pre>{table.markdown}</pre>
    </details>)}
    <div className="rf-table-scroll" tabIndex={0} aria-label={filled ? "真实回填结果表" : "登记结果槽位表"}><table><thead><tr><th>RQ / 槽位</th><th>方法 / 数据集</th><th>条件</th><th>指标 / 单位</th><th>结果</th></tr></thead><tbody>
      {paper.slots?.map((slot) => <tr key={slot.slot_id}><td>{display(slot.rq_id)}<small>{slot.slot_id}</small></td><td>{display(slot.method)} / {display(slot.dataset)}</td><td>{display(slot.condition)}</td><td>{slot.metric} / {display(slot.unit)}</td><td><code>{display(slot.display ?? "xxx")}</code></td></tr>)}
    </tbody></table></div>
    {paper.figures?.map((figure) => <figure key={figure.figure_id}>
      {figure.svg ? <img src={`data:image/svg+xml;charset=utf-8,${encodeURIComponent(figure.svg)}`} alt={figure.caption || figure.figure_id} /> : <div className="rf-figure-placeholder">结果图槽位 · 等待绑定数据</div>}
      <figcaption>{figure.caption} · {figure.kind}
        {figure.publication_asset ? " · 工作流成品图（矢量）" : ""}
        {figure.drawing_status === "needs_review" ? " · 待人工复核" : ""}
        {figure.drawing_status === "ready" ? " · 看图审阅通过" : ""}</figcaption>
    </figure>)}
    {!!paper.references?.length && <section><h3>参考文献</h3><ul>{paper.references.map((reference) => <li key={reference.reference_id}>[{reference.reference_id}] {reference.title}<small>{reference.paper_id}</small></li>)}</ul></section>}
    {!!paper.bindings && <details open><summary>结果绑定摘要</summary><pre>{JSON.stringify(paper.bindings, null, 2)}</pre></details>}
    <details><summary>完整 Markdown（纯文本，不执行 HTML）</summary><pre>{paper.markdown}</pre></details>
    {paper.latex && <details><summary>LaTeX 源稿（可在输出区下载）</summary><pre>{paper.latex}</pre></details>}
    <p className="rf-hash">稿件 SHA-256：{paper.paper_sha256}</p>
  </div>;
}
