import type { ResearchSession, StageId } from "../../adapters/researchFlowApi.ts";

const DECISION_FOR_STAGE: Partial<Record<StageId, { key: string; checkpoint: string; label: string }>> = {
  problem: { key: "problem", checkpoint: "H1", label: "问题与解决阶段" },
  radar: { key: "plan", checkpoint: "H2", label: "技术方案与执行配置" },
  method: { key: "plan", checkpoint: "M3", label: "Harness 机器验收" },
  experiment: { key: "rq", checkpoint: "H4", label: "RQ 频次表与实验安排" },
  paper: { key: "paper", checkpoint: "H5", label: "全篇占位稿" },
  results: { key: "paper", checkpoint: "M6", label: "正式执行与数据回填" }
};

function shortHash(value: unknown): string {
  const text = typeof value === "string" ? value : "";
  return text ? `${text.slice(0, 12)}…` : "尚未生成";
}

export function ConfirmationPanel({ session, viewedStage }: {
  session: ResearchSession;
  viewedStage: StageId;
}) {
  const decision = DECISION_FOR_STAGE[viewedStage];
  const record = decision ? session.decisions[decision.key] as Record<string, unknown> | undefined : undefined;
  if (!decision || !record) return null;
  const details = decision.checkpoint === "M3"
    ? { checkpoint: decision.checkpoint, harness_receipt_sha256: record.harness_receipt_sha256, harness_verified_at: record.harness_verified_at }
    : decision.checkpoint === "M6"
      ? { checkpoint: decision.checkpoint, result_receipt_sha256: record.result_receipt_sha256, result_verified_at: record.result_verified_at }
      : record;
  const receiptHash = decision.checkpoint === "M3" ? record.harness_receipt_sha256
    : decision.checkpoint === "M6" ? record.result_receipt_sha256 : undefined;
  if (["M3", "M6"].includes(decision.checkpoint) && !receiptHash) return null;
  const title = decision.checkpoint === "H2" ? "方案选择记录" : receiptHash ? "验收记录" : "确认记录";
  return <details className="rf-confirmation">
    <summary>{title} · {decision.checkpoint} {decision.label}</summary>
    <dl>
      <dt>对象</dt><dd>{String(record.object_id || record.problem_id || record.paper_sha256 || "—")}</dd>
      <dt>{receiptHash ? "回执哈希" : "内容哈希"}</dt><dd><code>{shortHash(receiptHash || record.content_sha256)}</code></dd>
      <dt>记录</dt><dd><pre>{JSON.stringify(details, null, 2)}</pre></dd>
    </dl>
  </details>;
}
