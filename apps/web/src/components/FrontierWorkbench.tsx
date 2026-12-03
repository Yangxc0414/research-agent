import { useEffect, useRef, useState } from "react";
import type { FormEvent } from "react";
import sampleLedger from "../../../../demo/autoresearch/ledger.json";
import { requestFrontierPlan, requestResearchBlueprint, searchFrontierSignals } from "../adapters/runtimeApi";
import type { FrontierPlan, FrontierSearchLedger, FrontierTechnicalCombination, ResearchBlueprint } from "../adapters/runtimeApi";
import { describeRuntimeError, runtimeAvailable } from "../domain/capabilities";
import { siteHref } from "../domain/links";
import { frontierReferenceKey } from "../domain/frontierReferences";
import {
  EMPTY_FRONTIER_LEDGER,
  ledgerReadiness,
  normaliseProblemsForScope,
  seedCompletionRows
} from "../domain/frontierLedger";
import type { FrontierReference } from "../domain/types";
import { FrontierLedgerEditor } from "./FrontierLedgerEditor";
import { ResearchBlueprintPanel } from "./ResearchBlueprintPanel";

const REFUSALS: Record<string, string> = {
  insufficient_evidence: "已导入的资料里没有匹配当前年份和关键词的前沿信号。请调整范围，或补充带出处的资料。",
  no_verified_frontier_opportunity: "信号覆盖、独立来源或已有方案台账尚未支持候选。先看概念评估里的具体原因。",
  missing_composition_links: "已有机会线索。补上概念与问题的连接，写清作用机制、预期观察和两边出处。",
  no_method_for_claim_strength: "当前方法支持不了目标结论强度。请调整研究问题、主张范围或可用方法。",
  no_qualified_composition: "当前连接没有满足范围或排序要求。检查领域、信号所处年份及连接出处。",
  technical_combinations_not_ready: "目前没有可进入方法预审的组合。逐条查看解空间的停点。"
};

const ASSESSMENT_STATUS: Record<string, string> = {
  opportunity_candidate: "待查新",
  insufficient_evidence: "需补来源或方案",
  saturated: "已有方案较多"
};

type Candidate = FrontierPlan["candidates"][number];

const SPACE_LABELS = ["信号空间", "问题空间", "解空间", "产物空间"];
const PROPOSAL_STATES: Record<string, string> = {
  ready_for_method_review: "通过台账预审",
  outside_domain: "题目超出本次领域",
  missing_scoped_signal: "需补本轮范围内的方法出处",
  nearest_work_covers: "已覆盖 · 淘汰",
  needs_nearest_work: "待补近邻工作与差异依据"
};

function EvidenceRefs({ refs }: { refs: string[] }) {
  return <ul className="frontier-refs">{refs.map((ref) => (
    <li key={ref}>{/^https:\/\//i.test(ref) ? <a href={ref} target="_blank" rel="noreferrer">{ref}</a> : <code>{ref}</code>}</li>
  ))}</ul>;
}

export function FrontierReferences({ references, onRemove }: {
  references: FrontierReference[] | undefined;
  onRemove: (key: string) => void;
}) {
  if (!references?.length) return null;
  return <details className="frontier-references">
    <summary>已引用的选题 · {references.length} 条</summary>
    <p className="frontier-note">提交运行前，可以在「运行」里核对研究说明。</p>
    {references.map((reference) => {
      const key = frontierReferenceKey(reference);
      return <article key={key} className="frontier-candidate">
        <h5>{reference.title} · {reference.fixture ? "固定样本演练" : "待查证"}</h5>
        <p className="frontier-note">{reference.scope}</p>
        <dl>
          <dt>拟解决的问题</dt><dd>{reference.problem}</dd>
          <dt>组合依据</dt><dd>{reference.mechanism}</dd>
          <dt>预期观察</dt><dd>{reference.observation}</dd>
          <dt>拟用方法</dt><dd>{reference.method}</dd>
          {!!reference.baselines.length && <><dt>实验对照</dt><dd>{reference.baselines.join(" · ")}</dd></>}
          <dt>方法来源</dt><dd><EvidenceRefs refs={reference.signalRefs} /></dd>
          <dt>问题出处</dt><dd><EvidenceRefs refs={[reference.problemRef]} /></dd>
          {!!reference.nearestRefs.length && <><dt>近邻工作出处</dt><dd><EvidenceRefs refs={reference.nearestRefs} /></dd></>}
          <dt>评估版本</dt><dd>{reference.candidateId} · <code>{reference.planSha256}</code></dd>
        </dl>
        <button type="button" onClick={() => onRemove(key)} aria-label={`移除候选卡 ${reference.title}`}>移除候选卡</button>
      </article>;
    })}
  </details>;
}

function TechnicalDetails({ proposal }: { proposal: FrontierTechnicalCombination }) {
  return <>
    <p>{proposal.mechanism}</p>
    <ol className="frontier-components">
      {proposal.components.map((part) => <li key={part.concept}>
        <b>{part.concept}</b>
        <p>输入 {part.input} · 输出 {part.output}</p>
        {part.handoff && <p>交接 {part.handoff}</p>}
        <EvidenceRefs refs={[part.signal_ref]} />
      </li>)}
    </ol>
    <p><b>预期观察</b> {proposal.expected_observation}</p>
    <p><b>对照</b> {proposal.baselines.join(" · ")}</p>
  </>;
}

function downloadReceipt(data: unknown, filename: string) {
  const url = URL.createObjectURL(new Blob([JSON.stringify(data, null, 2)], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
}

function FrontierSearch({ contextText, onUse, onQuote }: {
  contextText: string; onUse: (ledger: FrontierSearchLedger) => void; onQuote: (text: string) => void;
}) {
  const [editedYear, setYear] = useState<string | null>(null);
  const [editedQuery, setQuery] = useState<string | null>(null);
  const years = [...new Set(contextText.match(/\b20\d{2}\b/g) ?? [])];
  const year = editedYear ?? (years.length === 1 ? years[0] : String(new Date().getFullYear()));
  const query = editedQuery ?? (contextText.match(/关键词\s*[：:]\s*([^\n。；;！？]{1,300})/)?.[1].trim() ?? "");
  const [ledger, setLedger] = useState<FrontierSearchLedger | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const terms = query.split(/[、，,;；\n]/).map((term) => term.trim()).filter(Boolean);
  const search = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy) return;
    setError("");
    setLedger(null);
    if (!terms.length || terms.length > 8 || terms.some((term) => term.length > 80)) {
      setError("请输入 1–8 个关键词，每个最长 80 字符。");
      return;
    }
    setYear(year);
    setQuery(query);
    setBusy(true);
    try { setLedger(await searchFrontierSignals(Number(year), terms)); }
    catch (problem) { setError(describeRuntimeError(problem, "检索技术动态失败")); }
    finally { setBusy(false); }
  };
  return <div className="frontier-feed-search">
    <p className="frontier-note">按标题和栏目标签查找 GitHub Engineering、AWS Machine Learning 的近期英文动态。</p>
    <form onSubmit={search}>
      <fieldset className="frontier-fields" disabled={busy}>
        <label>检索年份<input type="number" required min={2000} max={2100} value={year}
          onChange={(event) => { setYear(event.target.value); setLedger(null); setError(""); }} /></label>
        <label>检索关键词<input required maxLength={300} placeholder="如 agent、code review" value={query}
          onChange={(event) => { setQuery(event.target.value); setLedger(null); setError(""); }} /></label>
      </fieldset>
      <button className="frontier-submit" disabled={busy || !query.trim()}>{busy ? "正在检索…" : "联网检索技术动态"}</button>
    </form>
    {error && <p role="alert" className="frontier-error">{error}</p>}
    {ledger && <div className="frontier-result">
      <div role="status"><h3>{ledger.coverage.every((source) => source.status === "error")
        ? "本次来源均未能读取" : `找到 ${ledger.signals.length} 条前沿线索`}</h3></div>
      <ul className="frontier-records">{ledger.coverage.map((source) => <li key={source.url}>
        <b>{source.publisher}</b> · {source.status === "error" ? `读取失败（${source.error}），可稍后重试`
          : source.entries ? `${source.earliest} 至 ${source.latest} · ${source.entries} 条中命中 ${source.matched} 条`
          : "当前订阅窗口为空"}
      </li>)}</ul>
      <div className="frontier-actions">
        {ledger.signals.length > 0 && <button className="frontier-submit" type="button" onClick={() => onUse(ledger)}>带入线索，补齐问题卡</button>}
        <button type="button" className="frontier-secondary" onClick={() => downloadReceipt(ledger, `frontier-signals-${ledger.year}.json`)}>保存检索台账</button>
      </div>
      {ledger.signals.length ? <>
        <ul className="frontier-records">{ledger.signals.map((signal) => <li key={signal.id}>
          <a href={signal.evidence_ref} target="_blank" rel="noreferrer">{signal.title}</a>
          <p>{signal.metadata.published} · {signal.concepts.join(" · ")}</p>
          <button type="button" className="frontier-secondary" onClick={() => onQuote(
            `请读一读《${signal.title}》里介绍的方法，看看它能和哪些方法组合、解决什么具体问题。请给出最接近的已有工作。\n来源（${signal.metadata.published}） ${signal.evidence_ref}`
          )}>引用这条线索</button>
        </li>)}</ul>
      </> : ledger.coverage.some((source) => source.status === "ok") && <p>可调整年份或改用英文同义词，也可以导入其他来源。</p>}
    </div>}
  </div>;
}

export function FrontierWorkbench({ contextText, onDraft, autoLoadSample = false }: {
  contextText: string; onDraft: (text: string, reference?: FrontierReference) => void; autoLoadSample?: boolean;
}) {
  const [year, setYear] = useState(() => String(new Date().getFullYear()));
  const [keywords, setKeywords] = useState("");
  const [domain, setDomain] = useState("");
  const [ledger, setLedger] = useState<{ name: string; payload: Record<string, unknown> } | null>(null);
  const [busy, setBusy] = useState(false);
  const [evaluation, setEvaluation] = useState<{ plan: FrontierPlan; input: Record<string, unknown> } | null>(null);
  const [blueprint, setBlueprint] = useState<ResearchBlueprint | null>(null);
  const [blueprintCandidateId, setBlueprintCandidateId] = useState("");
  const [blueprintBusyId, setBlueprintBusyId] = useState("");
  const [blueprintError, setBlueprintError] = useState("");
  const [blueprintEvidence, setBlueprintEvidence] = useState<Record<string, unknown>>({});
  const [blueprintAllowedSteps, setBlueprintAllowedSteps] = useState<string[]>([]);
  const [ledgerEditorOpen, setLedgerEditorOpen] = useState(false);
  const result = evaluation?.plan;
  const readiness = ledger ? ledgerReadiness(ledger.payload, domain.trim()) : [];
  const missingCount = readiness.filter((item) => !item.ready).length;
  const candidateByProposal = new Map(
    (result?.candidates ?? []).map((candidate) => [candidate.technical_combination?.proposal_id ?? candidate.concept, candidate])
  );
  const blueprintCandidate = result?.candidates.find((candidate) => candidate.candidate_id === blueprintCandidateId);
  const [error, setError] = useState("");
  const sampleLoaded = useRef(false);

  const clearResult = () => {
    setEvaluation(null);
    setBlueprint(null);
    setBlueprintCandidateId("");
    setBlueprintBusyId("");
    setBlueprintError("");
    setBlueprintEvidence({});
    setBlueprintAllowedSteps([]);
    setError("");
  };

  const applyLedger = (name: string, data: Record<string, unknown>) => {
    clearResult();
    setLedger({ name, payload: data });
    setLedgerEditorOpen(false);
    if (typeof data.year === "number" && Number.isInteger(data.year)) setYear(String(data.year));
    if (Array.isArray(data.keywords)) {
      setKeywords(data.keywords.filter((item): item is string => typeof item === "string").join("、"));
    }
    if (typeof data.domain === "string") setDomain(data.domain);
  };

  useEffect(() => {
    if (!autoLoadSample || sampleLoaded.current) return;
    sampleLoaded.current = true;
    applyLedger("Python 测试演化 · 固定示例", sampleLedger);
  }, [autoLoadSample]);

  if (!runtimeAvailable) {
    return autoLoadSample ? (
      <section className="context-card" aria-label="静态前沿示例">
        <div className="card-label"><span>FRONTIER / STATIC</span><em>固定示例</em></div>
        <p>静态演示不调用选题评估服务。可查看 AutoResearch 示例台账；年份、关键词与真实候选评估请使用本地工作台。</p>
        <a href={siteHref("demo/autoresearch/")}>查看 AutoResearch 示例</a>
      </section>
    ) : null;
  }

  const loadLedger = async (file?: File) => {
    if (!file) return;
    clearResult();
    setLedger(null);
    setBusy(true);
    try {
      if (file.size > 512 * 1024) throw new Error("文件超过 512 KB，请缩小这次评估的资料范围。");
      const payload: unknown = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
      if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
        throw new Error("台账须为一个 JSON 对象。");
      }
      applyLedger(file.name, payload as Record<string, unknown>);
    } catch (problem) {
      setError(problem instanceof SyntaxError ? "无法读取 JSON 台账，请检查文件格式。" : describeRuntimeError(problem, "读取台账失败"));
    } finally {
      setBusy(false);
    }
  };

  const run = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (busy || !ledger) return;
    clearResult();
    const terms = keywords.split(/[、，,;；\n]/).map((term) => term.trim()).filter(Boolean);
    if (!terms.length || !domain.trim()) {
      setError("请填写至少一个关键词与目标领域。");
      return;
    }
    if (missingCount > 0) {
      setError("材料还不完整：请先补齐信号、问题卡、已有方案台账和概念—问题连接。");
      return;
    }
    setBusy(true);
    try {
      const inputKeys = ["signals", "problems", "existing_solutions", "saturation_evidence_complete",
        "technical_combinations", "allowed_methods", "claim_strength", "composition_links"];
      const scopedLedger = normaliseProblemsForScope(ledger.payload, domain.trim());
      const input = {
        ...EMPTY_FRONTIER_LEDGER,
        ...Object.fromEntries(Object.entries(scopedLedger).filter(([key]) => inputKeys.includes(key))),
        year: Number(year),
        keywords: terms,
        domain: domain.trim().toLowerCase()
      };
      setEvaluation({ plan: await requestFrontierPlan(input), input });
    } catch (problem) {
      setError(describeRuntimeError(problem, "选题评估失败，请检查本地运行服务和台账"));
    } finally {
      setBusy(false);
    }
  };

  const generateBlueprint = async (
    candidate: Candidate,
    evidenceLedger: Record<string, unknown> = {},
    allowedSteps: string[] = []
  ) => {
    if (!evaluation || blueprintBusyId) return;
    setBlueprintError("");
    setBlueprint(null);
    setBlueprintCandidateId(candidate.candidate_id);
    setBlueprintBusyId(candidate.candidate_id);
    setBlueprintEvidence(evidenceLedger);
    setBlueprintAllowedSteps(allowedSteps);
    try {
      const payload = {
        frontier_ledger: evaluation.input,
        candidate_id: candidate.candidate_id,
        brief: {
          question: candidate.problem_statement,
          claim_strength: candidate.claim_strength,
          domain: domain.trim()
        },
        evidence_ledger: evidenceLedger,
        evidence_state: {},
        budget: 10,
        allowed_steps: allowedSteps
      };
      setBlueprint(await requestResearchBlueprint(payload));
    } catch (problem) {
      setBlueprintError(describeRuntimeError(problem, "研究蓝图编译失败，请检查本地运行服务"));
    } finally {
      setBlueprintBusyId("");
    }
  };

  const draftCandidate = (candidate: Candidate, candidateBlueprint?: ResearchBlueprint) => {
    if (!evaluation || !result) return;
    const link = candidate.composition_link;
    const combination = candidate.technical_combination;
    const reference: FrontierReference = {
      candidateId: candidate.candidate_id,
      planSha256: result.plan_sha256,
      fixture: result.fixture_mode,
      scope: `${year} 年 · ${domain.trim()} · ${keywords.trim()}`,
      title: combination?.proposal_id ?? candidate.concept,
      problem: candidate.problem_statement,
      method: candidate.method_id,
      mechanism: link.mechanism,
      observation: link.expected_observation,
      baselines: combination?.baselines ?? [],
      signalRefs: [...new Set([link.signal_ref, ...(combination?.components.map((part) => part.signal_ref) ?? [])])],
      problemRef: link.problem_ref,
      nearestRefs: [...new Set(combination?.nearest_work.flatMap((work) => work.evidence_refs) ?? [])],
      planInput: evaluation.input,
      blueprint: candidateBlueprint ? { ...candidateBlueprint } : undefined,
      blueprintSha256: candidateBlueprint?.blueprint_sha256,
      blueprintStatus: candidateBlueprint?.status
    };
    onDraft([
      `请帮我查证「${reference.title}」${reference.fixture ? "这条演练选题" : "这条选题"}。找出最接近的工作，并说说怎么检验这个组合。`,
      reference.problem,
      `我想试试下面的组合。${reference.mechanism}`
    ].join("\n\n"), reference);
  };

  return (
    <details id="frontier-workbench-disclosure" className="frontier-workbench" open={autoLoadSample || undefined}>
      <summary>查找与评估前沿资料</summary>
      {!ledger && <FrontierSearch contextText={contextText} onQuote={onDraft} onUse={(found) => {
        const seeded = seedCompletionRows(found, domain.trim(), keywords.trim());
        applyLedger(`官方订阅 · ${found.signals.length} 条线索`, seeded.payload);
        setLedgerEditorOpen(true);
        requestAnimationFrame(() => {
          const target = domain.trim()
            ? document.getElementById("frontier-editor-problem-statement")
            : document.getElementById("frontier-target-domain");
          target?.focus();
        });
      }} />}
      <form onSubmit={run}>
        <div className="frontier-actions">
          <label className="frontier-file">导入资料清单（JSON）
            <input type="file" accept=".json,application/json" disabled={busy} onChange={(event) => {
              void loadLedger(event.target.files?.[0]);
              event.target.value = "";
            }} />
          </label>
          {!ledger && <button type="button" className="frontier-secondary" disabled={busy}
            onClick={() => applyLedger("Python 测试演化 · 固定示例", sampleLedger)}>载入示例</button>}
          {ledger && <span className="frontier-filename">{ledger.name}
            <button type="button" disabled={busy} onClick={() => { setLedger(null); clearResult(); }}>移除</button>
          </span>}
        </div>
        {ledger && <fieldset disabled={busy} className="frontier-fields">
          <label>年份
            <input type="number" min={2000} max={2100} step={1} required value={year}
              onChange={(event) => { setYear(event.target.value); clearResult(); }} />
          </label>
          <label>关键词
            <input required maxLength={300} placeholder="代码审查、测试演化" value={keywords}
              onChange={(event) => { setKeywords(event.target.value); clearResult(); }} />
          </label>
          <label>目标领域
            <input id="frontier-target-domain" required maxLength={120} placeholder="经验软件工程" value={domain}
              onChange={(event) => {
                const nextDomain = event.target.value;
                setDomain(nextDomain);
                clearResult();
                setLedger((current) => current ? {
                  ...current,
                  payload: normaliseProblemsForScope(current.payload, nextDomain)
                } : current);
              }} />
          </label>
        </fieldset>}
        {ledger && <div className="frontier-readiness" aria-live="polite">
          <b>{missingCount ? `还缺 ${missingCount} 项材料` : "材料完整，可以评估"}</b>
          <ul>{readiness.map((item) => <li key={item.key} className={item.ready ? "is-ready" : "is-missing"}>
            <span>{item.ready ? "✓" : "○"}</span>{item.label}
          </li>)}</ul>
          {missingCount > 0 && <>
            <p>技术动态只提供信号线索，不会自动编造问题卡、最近工作或组合机制。可点击“补齐材料”直接填写，或导入完整 JSON 台账。</p>
            <button type="button" className="frontier-submit" onClick={() => {
              const seeded = seedCompletionRows(ledger.payload, domain.trim(), keywords.trim());
              setLedger((current) => current ? { ...current, payload: seeded.payload } : current);
              setLedgerEditorOpen(true);
              clearResult();
              requestAnimationFrame(() => document.getElementById("frontier-editor-problem-statement")?.focus());
            }}>补齐材料</button>
          </>}
        </div>}
        {ledger && <FrontierLedgerEditor
          payload={ledger.payload}
          domain={domain}
          keywords={keywords}
          open={ledgerEditorOpen}
          onOpenChange={setLedgerEditorOpen}
          onChange={(payload) => {
            setLedger((current) => current ? { ...current, payload } : current);
            clearResult();
          }}
        />}
        {ledger && <button type="submit" className="frontier-submit" disabled={busy || missingCount > 0}>
          {busy ? "正在评估…" : missingCount > 0 ? `还缺 ${missingCount} 项材料` : "评估选题"}
        </button>}
      </form>
      {error && <p role="alert" className="frontier-error">{error}</p>}
      {result && (
        <div className="frontier-result">
          <div className="frontier-plan-head">
            <div role="status">
              <h3>{result.status === "composed" ? `${result.candidates.length} 条待审候选` : "需补充选题输入"}</h3>
              {result.fixture_mode && <p className="frontier-note">固定样本演练，供核对流程。</p>}
              {result.refusal && <p>{REFUSALS[result.refusal.reason] ?? result.refusal.detail}</p>}
            </div>
            <button type="button" onClick={() => downloadReceipt(result, `frontier-plan-${result.plan_sha256.slice(0, 12)}.json`)}>保存评估回执</button>
          </div>
          {blueprintError && <p role="alert" className="frontier-error">{blueprintError}</p>}
          <nav className="frontier-space-nav" aria-label="前沿选题四空间">
            {SPACE_LABELS.map((label, index) => <a key={label} href={`#frontier-space-${index + 1}`}>{label}</a>)}
          </nav>
          <section id="frontier-space-1" className="frontier-space">
            <h4>信号空间</h4>
            {result.review?.signals.length ? <ul className="frontier-records">
              {result.review.signals.map((signal) => <li key={`${signal.id}/${signal.evidence_ref}`}>
                <b>{signal.title}</b>{signal.fixture && " · 固定样本"}
                <EvidenceRefs refs={[signal.evidence_ref]} />
              </li>)}
            </ul> : <p>当前台账未显示符合年份与关键词的来源。</p>}
            {result.assessments.length > 0 && <details className="frontier-assessments">
              <summary>查看概念评估</summary>
              <ul>{result.assessments.map((assessment) => (
                <li key={assessment.concept}>
                  <b>{assessment.concept}</b> · {ASSESSMENT_STATUS[assessment.status] ?? assessment.status}
                  <p>独立来源 {assessment.independent_sources} · 热度 {assessment.heat_score.toFixed(2)}</p>
                  <p>{assessment.reasons.join(" ")}</p>
                </li>
              ))}</ul>
            </details>}
          </section>
          <section id="frontier-space-2" className="frontier-space">
            <h4>问题空间</h4>
            {result.review?.problems.length ? <ul className="frontier-records">
              {result.review.problems.map((problem) => <li key={problem.id} id={`frontier-problem-${encodeURIComponent(problem.id)}`}>
                <b>{problem.id}</b> · {problem.statement}<EvidenceRefs refs={problem.evidence_refs} />
              </li>)}
            </ul> : <p>当前台账未提供目标领域的问题卡。</p>}
            {result.review?.technical_combinations.map(({ proposal }) => proposal.nearest_work.length > 0 && (
              <details key={proposal.proposal_id}>
                <summary>{proposal.proposal_id} · 近邻对照</summary>
                <ul className="frontier-records">{proposal.nearest_work.map((work) => <li key={work.solution_id}>
                  <b>{work.solution_id}</b> · {work.relation === "covers" ? "已覆盖" : "相近工作"}
                  <p>{work.difference}</p><EvidenceRefs refs={work.evidence_refs} />
                </li>)}</ul>
              </details>
            ))}
          </section>
          <section id="frontier-space-3" className="frontier-space">
            <h4>解空间</h4>
            {result.review?.technical_combinations.map(({ proposal, status }) => {
              const candidate = candidateByProposal.get(proposal.proposal_id);
              const nearest = proposal.nearest_work[0];
              const reason = status === "nearest_work_covers"
                ? nearest?.difference ?? "最近工作已覆盖当前任务与方案。"
                : status === "needs_nearest_work"
                  ? "缺少最近工作与差异依据，先补查新。"
                  : status === "missing_scoped_signal"
                    ? "至少一个部件没有本轮范围内的来源。"
                    : status === "outside_domain"
                      ? "问题不属于当前目标领域。"
                      : "引用、部件交接与对照通过台账预审，等待方法许可与人工选择。";
              return <article key={proposal.proposal_id} className={`frontier-proposal is-${status}`}>
                <header>
                  <div><h5>{proposal.proposal_id}</h5><p>{reason}</p></div>
                  <span className="frontier-proposal-status">{PROPOSAL_STATES[status] ?? status}</span>
                </header>
                <details open={status === "ready_for_method_review"}>
                  <summary>机制、对照与最近工作</summary>
                  <TechnicalDetails proposal={proposal} />
                  {!!proposal.nearest_work.length && <div className="frontier-nearest">
                    <b>最近工作</b>
                    <ul className="frontier-records">{proposal.nearest_work.map((work) => <li key={work.solution_id}>
                      <b>{work.solution_id}</b> · {work.relation === "covers" ? "已覆盖" : "相近工作"}
                      <p>{work.difference}</p><EvidenceRefs refs={work.evidence_refs} />
                    </li>)}</ul>
                  </div>}
                </details>
                {candidate ? <div className="frontier-candidate-actions">
                  <p><b>拟用方法</b> {candidate.method_id} · <b>证据形态</b> {candidate.required_evidence.canonical_evidence_form}</p>
                  <p><b>还缺</b> {candidate.required_evidence.required_provenance.join("、") || "无额外来源要求"}；运行结果尚未产生。</p>
                  <div className="frontier-candidate-buttons">
                    <button type="button" onClick={() => draftCandidate(candidate)}>引用到输入框</button>
                    <button type="button" className="frontier-blueprint-trigger" disabled={Boolean(blueprintBusyId)}
                      onClick={() => void generateBlueprint(candidate)}>
                      {blueprintBusyId === candidate.candidate_id ? "正在编译蓝图…" : "生成研究蓝图"}
                    </button>
                  </div>
                </div> : <p className="frontier-next">
                  {status === "needs_nearest_work" ? "下一步：补两篇独立近邻与覆盖关系。" : status === "nearest_work_covers" ? "下一步：除非改任务或机制，否则淘汰。" : "下一步：先补齐对应材料，再重新评估。"}
                </p>}
              </article>;
            })}
            {!result.candidates.length && <p>待审候选为空；上方保留每个方案的决定和原因。</p>}
          </section>
          <section id="frontier-space-4" className="frontier-space">
            <h4>产物空间</h4>
            <p>当前产物是前沿评估回执。每个研究问题先对应候选、方法、指标和缺口，再进入稿件。</p>
            {(result.review?.problems ?? []).filter((problem) => result.candidates.some((candidate) => candidate.problem_id === problem.id)).map((problem) => {
              const candidates = result.candidates.filter((candidate) => candidate.problem_id === problem.id);
              return <article key={problem.id} className="frontier-rq-card">
                <header><b>{problem.id}</b><h5>{problem.statement}</h5></header>
                {candidates.map((candidate) => <div key={candidate.candidate_id} className="frontier-rq-grid">
                  <div><span>候选 / 方法</span><b>{candidate.technical_combination?.proposal_id ?? candidate.concept}</b><p>{candidate.method_id}</p></div>
                  <div><span>对照与判据</span><b>{(candidate.technical_combination?.baselines ?? []).join(" · ") || candidate.composition_link.expected_observation}</b><p>结果尚未运行，不填数字。</p></div>
                  <div><span>证据状态</span><b className="is-missing">缺 {candidate.required_evidence.required_provenance.join("、") || "运行结果"}</b><p>需要 {candidate.required_evidence.canonical_evidence_form} · {candidate.required_evidence.independence_key}</p></div>
                  <div><span>稿件位置</span><b>引言 → 方法 → 实验</b><p>讨论等待消融、反例与适用范围。</p></div>
                </div>)}
              </article>;
            })}
          </section>
          {blueprint && blueprintCandidate && <ResearchBlueprintPanel
            blueprint={blueprint}
            candidateTitle={blueprintCandidate.technical_combination?.proposal_id ?? blueprintCandidate.concept}
            evidenceLedger={blueprintEvidence}
            allowedSteps={blueprintAllowedSteps}
            busy={Boolean(blueprintBusyId)}
            onEvidenceLedger={setBlueprintEvidence}
            onToggleStep={(stepId) => setBlueprintAllowedSteps((current) => current.includes(stepId)
              ? current.filter((item) => item !== stepId) : [...current, stepId])}
            onRecompile={() => void generateBlueprint(blueprintCandidate, blueprintEvidence, blueprintAllowedSteps)}
            onDownload={(data) => downloadReceipt(data, `research-blueprint-${data.blueprint_sha256?.slice(0, 12) ?? data.candidate_id}.json`)}
            onUseInRun={() => draftCandidate(blueprintCandidate, blueprint)}
          />}
        </div>
      )}
    </details>
  );
}
