import type { CSSProperties } from "react";
import { useWorkspaceStore } from "../../state/workspaceStore";
import { Icon } from "../../components/Icon";
import { FLOW_STEPS } from "./presentation.ts";
import "../../styles/research-flow.css";

const SAMPLE_ARTIFACTS: Record<string, string[]> = {
  problem: ["四层问题地图 · 介入阶段", "领域文献清单", "baseline 仓库线索"],
  radar: ["阶段索引", "改进计划方案", "跨域技术仓库"],
  method: ["Harness manifest", "validation receipt"],
  experiment: ["RQ 论文频次表", "experiment-plan"],
  paper: ["全篇占位稿", "结果槽位与表格", "图占位"],
  results: ["verified receipt", "未发表工作稿"]
};

export function ResearchFlowStatic() {
  const fontScale = useWorkspaceStore((state) => state.preferences.fontScale);
  return <div className="rf-app" style={{ "--font-scale": fontScale } as CSSProperties}>
    <header className="rf-topbar">
      <a className="rf-brand" href={import.meta.env.BASE_URL}>
        <Icon name="logo" size={20} /><b>Research Agent</b><span>研究工作台</span>
      </a>
      <nav aria-label="静态演示导航">
        <span className="rf-status">六阶段只读预览</span>
        <a href="?view=advanced">旧版九阶段演示</a>
      </nav>
    </header>
    <main className="rf-main rf-static" tabIndex={-1}>
      <section className="rf-sheet rf-new" aria-labelledby="static-flow-title">
        <p className="rf-kicker">静态演示 · 只读</p>
        <h1 id="static-flow-title">六阶段科研智能体主线</h1>
        <p className="rf-muted">这是会议定稿的只读流程预览。静态构建不连接本地 runtime、不调用模型、不执行实验；真实流程请在本地工作台运行。</p>
        <div className="rf-static-banner" role="status">
          旧版九阶段、四空间和签核弹窗仅作为教学演示保留。需要查看时请打开“旧版九阶段演示”，它不代表当前默认主线。
        </div>
      </section>
      <ol className="rf-static-steps" aria-label="六阶段流程预览">
        {FLOW_STEPS.map((step, index) => <li key={step.id} className="rf-static-step">
          <header>
            <span className="rf-step-number">{String(index + 1).padStart(2, "0")}</span>
            <h2>{step.label}</h2>
            <span className="rf-status">{step.checkpoint === "H2" ? "方案选择" : step.checkpoint}</span>
          </header>
          <p><b>输入</b>{step.input}</p>
          <p><b>输出</b>{step.output}</p>
          <p><b>下一步</b>{step.next}</p>
          <div className="rf-static-artifacts">
            <span>示例产物</span>
            {SAMPLE_ARTIFACTS[step.id].map((item) => <code key={item}>{item}</code>)}
          </div>
        </li>)}
      </ol>
      <section className="rf-notice" aria-label="静态边界">
        <b>边界说明</b>
        <p>四次研究确认分别对应研究领域、问题与介入阶段、RQ 与实验安排、全篇占位稿。方法验证和正式实验各自授权执行，由系统核验回执。</p>
      </section>
    </main>
  </div>;
}
