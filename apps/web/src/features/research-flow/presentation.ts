import type { BrokerPlan, BrokerReceipt } from "../../adapters/localBrokerApi.ts";
import type { ExecutionPlan, ResearchSession, StageId } from "../../adapters/researchFlowApi.ts";

export function activeStageArtifacts(session: ResearchSession, stageId: StageId) {
  const stage = session.stages.find((item) => item.id === stageId);
  return stage?.artifact ? session.artifacts.filter((item) =>
    item.stage === stageId && item.id.startsWith(`${stageId}-${stage.attempt}-`)) : [];
}

export const FLOW_STEPS: Array<{ id: StageId; label: string; input: string; output: string; checkpoint: string; next: string }> = [
  { id: "problem", label: "问题空间", input: "已确认领域与领域全文", output: "问题卡 + 解决阶段 + 文献 + 仓库线索", checkpoint: "H1", next: "选择问题并确认要改进的解决阶段。" },
  { id: "radar", label: "跨域技术", input: "选定的问题、解决阶段与独立技术来源", output: "阶段索引 + 改进方案 + 跨域仓库", checkpoint: "H2", next: "核对技术出处和迁移思路，选择一套改进方案。" },
  { id: "method", label: "方法准备", input: "技术方案、仓库工作副本与执行配置", output: "改进代码、Harness 与静态验收回执", checkpoint: "M3", next: "授权在工作副本中准备代码并静态检查实验入口。" },
  { id: "experiment", label: "RQ 与实验", input: "已验收的方法、Harness 与文献实验章节", output: "研究问题词频统计表 + 实验计划", checkpoint: "H4", next: "核对论文级频次表与实验安排。" },
  { id: "paper", label: "全篇占位稿", input: "确认后的 RQ、实验矩阵与篇幅预算", output: "带结果槽位的全篇论文 + 图表占位", checkpoint: "H5", next: "审阅整稿、表格槽位与图，再确认实验安排。" },
  { id: "results", label: "执行与填表", input: "已确认论文、固定代码与正式实验计划", output: "经验证数据填入的未发表工作稿", checkpoint: "M6", next: "授权正式执行；仅经验证的数据自动填入未发表稿。" }
];
export const statusLabel = (status: string) => ({
  pending: "等待上游", running: "处理中", waiting: "等待当前步骤", needs_environment: "等待执行环境", needs_input: "需要补充", needs_model: "等待模型",
  needs_execution: "等待执行授权", awaiting_confirmation: "待你确认", ready: "已就绪",
  prepared: "已生成，可授权执行", failed: "本步失败", completed: "已完成", filled_unpublished: "已填表，未发表", ready_for_confirmation: "待你确认",
  pending_host_model: "等待宿主模型", pending_host_turn: "等待宿主模型", stale: "已过期"
}[status] || status);
export const errorText = (error: unknown) => error instanceof Error ? error.message : String(error);
export const isConflict = (error: unknown) => /^409\b/.test(errorText(error));
export const splitList = (value: string) => value.split(/[,，\n]/).map((item) => item.trim()).filter(Boolean);

/** Bind the single visible authorization to the exact command the user reviewed. */
export function assertBrokerPlan(plan: BrokerPlan, requested: ExecutionPlan["broker_command"]): void {
  const payload = plan.payload;
  if (plan.kind !== "command" || !plan.plan_id || !/^[a-f0-9]{64}$/i.test(plan.plan_sha256)
    || !Number.isFinite(plan.expires_in_sec) || plan.expires_in_sec <= 0 || JSON.stringify(payload.argv) !== JSON.stringify(requested.argv)
    || payload.cwd !== requested.cwd || payload.timeout_sec !== requested.timeout_sec) {
    throw new Error("broker 返回的命令计划与授权内容不一致或已过期；未执行。请刷新计划后重新授权。");
  }
}
export function assertBrokerReceipt(receipt: BrokerReceipt, plan: BrokerPlan): void {
  if (receipt.plan_id !== plan.plan_id || receipt.plan_sha256 !== plan.plan_sha256) {
    throw new Error("执行回执与授权计划不匹配；未导入结果。");
  }
  if (receipt.status !== "completed" || receipt.returncode !== 0) {
    let detail = receipt.stderr?.text?.trim();
    if (receipt.stdout?.text && !receipt.stdout.truncated) {
      try {
        const report = JSON.parse(receipt.stdout.text);
        if (report?.verified === false && typeof report.error === "string" && report.error) detail = report.error;
      } catch {
        detail ||= receipt.stdout.text.trim().slice(-1200);
      }
    }
    throw new Error(`执行未成功（${receipt.status}，退出码 ${receipt.returncode ?? "未知"}）。${detail || "请检查执行环境与日志后重试当前步骤。"}`);
  }
}
