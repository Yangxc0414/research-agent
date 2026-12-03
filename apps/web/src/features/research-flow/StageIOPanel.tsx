import type { ResearchSession, StageId } from "../../adapters/researchFlowApi.ts";
import { activeStageArtifacts, FLOW_STEPS } from "./presentation.ts";

export function StageIOPanel({ session, viewedStage }: { session: ResearchSession; viewedStage: StageId }) {
  const step = FLOW_STEPS.find((item) => item.id === viewedStage);
  if (!step) return null;
  const upstream = FLOW_STEPS.slice(0, FLOW_STEPS.findIndex((item) => item.id === viewedStage))
    .flatMap((item) => {
      const stage = session.stages.find((value) => value.id === item.id);
      if (stage?.status !== "completed") return [];
      const artifacts = activeStageArtifacts(session, item.id);
      return artifacts.length ? [{ label: item.label, artifacts }] : [];
    });
  return <section className="rf-io" aria-label="本阶段输入输出">
    <div><span>本阶段输入</span><p>{step.input}</p></div>
    <div><span>本阶段输出</span><p>{step.output}</p></div>
    <div><span>推进方式</span><p>{step.checkpoint === "H2" ? "选择方案" : step.checkpoint === "M3" ? "配置执行环境，准备代码并静态验收" : step.checkpoint === "M6" ? "授权正式执行，自动验收" : "人工审阅确认"}</p></div>
    {upstream.length > 0 && <details className="rf-io-upstream"><summary>本次使用的上游产物</summary><ul>{upstream.map((item) => <li key={item.label}>
      <b>{item.label}</b>
      {item.artifacts.map((artifact) => <code key={artifact.id}>{artifact.name}</code>)}
    </li>)}</ul></details>}
  </section>;
}
