import { useState } from "react";
import type { ResearchBlueprint } from "../adapters/runtimeApi";
import { Icon } from "./Icon";

const STATUS_LABEL: Record<string, string> = {
  ready_for_g1: "可提交人工 G1",
  needs_evidence: "需要补证据",
  refused: "已拒答"
};

function list(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((item): item is string => typeof item === "string") : [];
}

export function ResearchBlueprintPanel({ blueprint, candidateTitle, evidenceLedger, allowedSteps, busy, onEvidenceLedger, onToggleStep, onRecompile, onDownload, onUseInRun }: {
  blueprint: ResearchBlueprint;
  candidateTitle: string;
  evidenceLedger: Record<string, unknown>;
  allowedSteps: string[];
  busy: boolean;
  onEvidenceLedger: (payload: Record<string, unknown>) => void;
  onToggleStep: (stepId: string) => void;
  onRecompile: () => void;
  onDownload: (blueprint: ResearchBlueprint) => void;
  onUseInRun: () => void;
}) {
  const [inputError, setInputError] = useState("");
  const contract = blueprint.method_contract ?? {};
  const plan = blueprint.evidence_generation_plan;
  const workflow = blueprint.workflow_plan ?? {};
  const writing = blueprint.writing_contract ?? {};
  const review = blueprint.review_scope ?? {};
  const nodes = Array.isArray(workflow.nodes) ? workflow.nodes : [];
  const waves = Array.isArray(workflow.waves) ? workflow.waves : [];
  const unsupported = Array.isArray(workflow.unsupported) ? workflow.unsupported : [];
  const sections = writing.sections && typeof writing.sections === "object"
    ? writing.sections as Record<string, unknown>
    : {};
  const preG1 = review.pre_g1 && typeof review.pre_g1 === "object" ? review.pre_g1 as Record<string, unknown> : {};
  const postG2 = review.post_g2 && typeof review.post_g2 === "object" ? review.post_g2 as Record<string, unknown> : {};
  const forms = evidenceLedger.forms && typeof evidenceLedger.forms === "object"
    ? evidenceLedger.forms as Record<string, unknown>
    : {};
  const loadEvidence = async (file?: File) => {
    if (!file) return;
    setInputError("");
    try {
      if (file.size > 256 * 1024) throw new Error("证据台账超过 256 KB，请缩小后重试。");
      const payload: unknown = JSON.parse((await file.text()).replace(/^\uFEFF/, ""));
      if (!payload || typeof payload !== "object" || Array.isArray(payload)) {
        throw new Error("证据台账必须是 JSON 对象。");
      }
      onEvidenceLedger(payload as Record<string, unknown>);
    } catch (problem) {
      setInputError(problem instanceof SyntaxError ? "证据台账不是合法 JSON。" : problem instanceof Error ? problem.message : String(problem));
    }
  };

  return (
    <section className="context-card research-blueprint-panel" aria-label="研究蓝图">
      <div className="card-label">
        <span>RESEARCH BLUEPRINT</span>
        <em className={`is-${blueprint.status}`}>{STATUS_LABEL[blueprint.status] ?? blueprint.status}</em>
      </div>
      <div className="blueprint-head">
        <div>
          <h4>{candidateTitle}</h4>
          <p>{blueprint.question}</p>
        </div>
        <div className="blueprint-actions">
          <button type="button" disabled={busy || blueprint.status === "refused"} onClick={onUseInRun}>
            <Icon name="play" size={12} />带入运行候选
          </button>
          <button type="button" onClick={() => onDownload(blueprint)}>
            <Icon name="download" size={12} />下载蓝图
          </button>
        </div>
      </div>
      <div className="blueprint-summary">
        <div><span>研究方法</span><b>{blueprint.method_id}</b></div>
        <div><span>目标主张</span><b>{blueprint.claim_strength}</b></div>
        <div><span>证据形态</span><b>{String(contract.canonical_evidence_form ?? "—")}</b></div>
        <div><span>独立单位</span><b>{String(contract.independence_key ?? "—")}</b></div>
        <div><span>活动 / 波次</span><b>{nodes.length} / {waves.length}</b></div>
        <div><span>未授权步骤</span><b>{plan.steps.filter((step) => !step.authorized).length}</b></div>
      </div>
      <details className="blueprint-evidence-input" open={blueprint.status !== "ready_for_g1"}>
        <summary>补充证据与授权步骤</summary>
        <div className="blueprint-evidence-form">
          <label>已有证据台账（JSON）
            <input type="file" accept=".json,application/json" disabled={busy}
              onChange={(event) => { void loadEvidence(event.target.files?.[0]); event.target.value = ""; }} />
          </label>
          <p>当前登记 {Object.keys(forms).length} 种证据形态；导入只更新蓝图编译输入，不自动生成 EA。</p>
          {inputError && <p role="alert" className="blueprint-input-error">{inputError}</p>}
          <fieldset disabled={busy}>
            <legend>显式授权证据步骤</legend>
            {plan.steps.map((step) => (
              <label key={step.step_id}>
                <input type="checkbox" checked={allowedSteps.includes(step.step_id)}
                  onChange={() => onToggleStep(step.step_id)} />
                <span>{step.step_id}</span>
                <small>{step.acquisition_mode}</small>
              </label>
            ))}
            {plan.steps.length === 0 && <p>当前没有可授权步骤。</p>}
          </fieldset>
          <button type="button" disabled={busy} onClick={onRecompile}>
            <Icon name="refresh" size={12} />{busy ? "正在重新编译…" : "按当前证据重新编译"}
          </button>
          <small>授权只表示允许编译进计划，不代表步骤已执行或证据已生成。</small>
        </div>
      </details>
      {blueprint.gaps.length > 0 && (
        <details className="blueprint-gaps" open={blueprint.status !== "ready_for_g1"}>
          <summary>{blueprint.gaps.length} 项缺口</summary>
          <ul>{blueprint.gaps.map((gap, index) => (
            <li key={`${gap.code}-${index}`}><b>{gap.code}</b><span>{gap.detail}</span></li>
          ))}</ul>
        </details>
      )}
      <div className="blueprint-section">
        <div className="blueprint-section-head"><b>证据生成计划</b><span>API 输出不直接成为 EA / Claim</span></div>
        <div className="blueprint-steps">
          {plan.steps.map((step) => (
            <article key={step.step_id} className={step.authorized ? "is-authorized" : "is-pending"}>
              <header><b>{step.step_id}</b><em>{step.authorized ? "已授权" : "待授权"}</em></header>
              <p><span>采集</span>{step.acquisition_mode} · {step.collector}</p>
              <p><span>原始产物</span>{step.raw_outputs.join(" · ") || "—"}</p>
              <p><span>来源要求</span>{step.required_provenance.join("、") || "无额外要求"}</p>
              {step.api_assistance.length > 0 && <div className="blueprint-api">
                <b>API 辅助</b>
                {step.api_assistance.map((assist) => (
                  <div key={`${step.step_id}-${assist.stage}`}>
                    <strong>{assist.stage}</strong>
                    <span>{assist.module} · {assist.purpose}</span>
                    <small>输入 {assist.input_refs.join("、") || "—"} · 输出 {assist.output_schema}</small>
                    <em>候选材料 · 不入库</em>
                  </div>
                ))}
              </div>}
              <p className="blueprint-promotion"><span>晋升规则</span>{step.promotion_rule}</p>
            </article>
          ))}
          {plan.steps.length === 0 && <p className="blueprint-empty">当前方法没有可编译的证据步骤。</p>}
        </div>
      </div>
      {(unsupported.length > 0 || plan.unplanned_steps.length > 0) && (
        <div className="blueprint-warning" role="status">
          <b>执行能力缺口</b>
          <span>{unsupported.length} 个工作流端口不支持 · {plan.unplanned_steps.length} 个证据步骤未计划</span>
        </div>
      )}
      <div className="blueprint-section">
        <div className="blueprint-section-head"><b>写作契约</b><span>{String(writing.research_question_id ?? "—")}</span></div>
        <p>{String(writing.research_question ?? blueprint.question)}</p>
        <div className="blueprint-writing-grid">
          {Object.entries(sections).map(([section, value]) => (
            <div key={section}><b>{section}</b><span>{list(value).join(" · ") || "—"}</span></div>
          ))}
        </div>
      </div>
      <details className="blueprint-review-scope">
        <summary>评审反馈边界</summary>
        <div>
          <p><b>G1 前</b> {String(preG1.mode ?? "—")} · {list(preG1.mutable_fields).join("、") || "—"}</p>
          <p><b>G2 后</b> {String(postG2.mode ?? "—")} · {list(postG2.frozen_fields).join("、") || "—"}</p>
          <small>{String(postG2.feedback_action ?? "")}</small>
        </div>
      </details>
      <details className="blueprint-hashes">
        <summary>蓝图与子计划哈希</summary>
        <dl>{Object.entries(blueprint.provenance ?? {}).map(([key, value]) => (
          <div key={key}><dt>{key}</dt><dd><code>{value}</code></dd></div>
        ))}</dl>
      </details>
      <p className="blueprint-boundary">{blueprint.boundary}</p>
    </section>
  );
}
