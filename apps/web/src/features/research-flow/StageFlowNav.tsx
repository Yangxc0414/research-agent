import type { ResearchSession, StageId } from "../../adapters/researchFlowApi.ts";
import { FLOW_STEPS, statusLabel } from "./presentation.ts";

function unlockReason(index: number, session: ResearchSession): string {
  if (index === 0) return session.domain ? "领域已提交" : "先确认研究领域";
  const previous = session.stages[index - 1];
  if (!previous) return "等待上游";
  if (previous.status === "completed") return "上游已完成";
  return `上游：${statusLabel(previous.status)}`;
}

function verificationLabel(id: StageId, session: ResearchSession): string {
  const record = id === "method" ? session.decisions.plan : id === "results" ? session.decisions.paper : undefined;
  const value = record && typeof record === "object" ? record as Record<string, unknown> : undefined;
  if (id === "method" && value?.harness_receipt_sha256) return "机器验收通过";
  if (id === "results" && value?.result_receipt_sha256) return "数据回填完成";
  return "";
}

export function StageFlowNav({ session, viewedStage, disabled, onView }: {
  session: ResearchSession;
  viewedStage: StageId;
  disabled: boolean;
  onView: (stage: StageId) => void;
}) {
  return <nav className="rf-steps" aria-label="研究六步骤">
    {FLOW_STEPS.map((step, index) => {
      const itemStage = session.stages.find((value) => value.id === step.id);
      return <button key={step.id} type="button" disabled={disabled}
        data-status={itemStage?.status ?? "pending"}
        aria-current={viewedStage === step.id ? "step" : undefined}
        onClick={() => onView(step.id)}>
        <span className="rf-step-number">{String(index + 1).padStart(2, "0")}</span>
        <span className="rf-step-copy">
          <b>{step.label}</b>
          <small>{statusLabel(itemStage?.status ?? "pending")}</small>
          <small className="rf-step-io" title={step.input}>输入：{step.input}</small>
          <small className="rf-step-io" title={step.output}>输出：{step.output}</small>
          {itemStage?.status === "pending" && <small className="rf-step-lock">{unlockReason(index, session)}</small>}
          {itemStage?.status === "completed" && verificationLabel(step.id, session) && <small className="rf-step-verify">{verificationLabel(step.id, session)}</small>}
        </span>
      </button>;
    })}
  </nav>;
}
