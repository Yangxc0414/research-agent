import { useEffect, useState } from "react";
import { activeTranscript } from "../domain/runtimeHistory";
import { AUTO_STAGE_CATALOG } from "../domain/catalog";
import { demoStagePlan, stageLabel } from "../domain/demoPlayer";
import { loadMethodRegistry, methodForTask, type MethodRegistryData } from "../domain/methodModel";
import { buildMethodFlow } from "../domain/stagePlan";
import { humanTurns, turnsForStage } from "../domain/humanTurns";
import { useWorkspaceStore } from "../state/workspaceStore";
import { MethodPlanFlow } from "./MethodPlanFlow";
import { StageContract } from "./StageContract";


/**
 * Front-end walkthrough of the whole research flow, S1 survey -> META.
 *
 * Two modes:
 *  - SESSION PATH / METHOD PLAN: the stage list is derived from the session's
 *    own messages and the task's declared research method. Nodes jump to real
 *    thread messages; method wiring remains a read-only advisory plan.
 *  - METHOD REQUIRED: when neither exists, the user chooses a method. There is
 *    no fixed nine-stage fallback and no browser-only simulated signature.
 */

/** Which human gate sits inside a stage, for the session-path badges. */
const GATE_FOR_STAGE: Record<string, string> = {
  "S2–S3": "G1",
  S4: "G2",
  S5b: "S5b",
  "S13–S16": "G5"
};

/**
 * The backend contract that owns this stage — moved to StageContract.tsx so the
 * method-plan view (design/169) and the generic template share one copy.
 */

export function FlowDemo({
  selectedMethodId = "",
  onMethodSelect
}: {
  selectedMethodId?: string;
  onMethodSelect?: (methodId: string) => void;
} = {}) {
  const [localOpen, setOpen] = useState<number | null>(0);
  const [foldedStage, setFoldedStage] = useState<string | null>(null);
  const actions = useWorkspaceStore((state) => state.actions);
  const selectedTask = useWorkspaceStore((state) =>
    state.tasks.find((t) => t.id === state.selectedTaskId)
  );
  const currentMessages = selectedTask ? activeTranscript(selectedTask) : [];
  const selectedTaskId = useWorkspaceStore((state) => state.selectedTaskId);
  const demoPlayer = useWorkspaceStore((state) => state.ui.demoPlayer);
  const allTurns = humanTurns(currentMessages);

  // SESSION PATH: stage tags on this transcript define the list, so the panel
  // tells THIS session's story and every node has a real jump target. When the
  // task declares a research method, the list instead follows that method's
  // composition wiring (design/169) and the session tags are compared to it.
  const sessionStageIds = demoStagePlan(currentMessages);
  const sessionMode = sessionStageIds.length > 0;
  const playerActive = Boolean(
    demoPlayer && demoPlayer.taskId === selectedTaskId && !demoPlayer.finished
  );
  const playerStageId = playerActive ? (demoPlayer?.stageId ?? null) : null;
  // Which method profile this session declares (task field, then seeded fallback).
  const [registry, setRegistry] = useState<MethodRegistryData | null>(null);
  useEffect(() => {
    let cancelled = false;
    void loadMethodRegistry().then((data) => {
      if (!cancelled) setRegistry(data);
    });
    return () => {
      cancelled = true;
    };
  }, []);
  const sessionMethod = methodForTask(selectedTask, registry);
  const effectiveMethod = sessionMethod || (registry?.methods.find((item) => item.id === selectedMethodId) ?? null);
  const methodFlow =
    effectiveMethod && registry ? buildMethodFlow(effectiveMethod, registry, currentMessages) : null;

  if (methodFlow) {
    return (
      <div className="context-stack flow-demo">
        <div className="flow-banner">
          <div className="flow-banner-title">
            <span className="flow-dot" /> 研究编排 · METHOD PLAN
          </div>
          <p>这条任务声明的研究方法决定计划；会话条数只表示出现过。动态路径执行 DAG，经典路径报告顺序差异。</p>
        </div>

        <div className="flow-controls is-player">
          <span className={`flow-state ${playerActive && playerStageId ? "" : "is-hint"}`}>
            {playerActive && playerStageId
              ? `播放中 · 当前 ${playerStageId} ${stageLabel(playerStageId)}`
              : sessionStageIds.length
                ? `${sessionStageIds.length} 个会话阶段 · 用定位箭头查看对应消息`
                : "本会话还没有阶段记录 · 下面是计划，不是已发生的事实"}
          </span>
        </div>

        <MethodPlanFlow
          flow={methodFlow}
          turns={allTurns}
          playerStageId={playerStageId}
          onFocusStage={actions.focusStage}
          onFocusMessage={actions.focusMessage}
        />

        <div className="flow-boundary"><b>边界：</b>①方法计划 · ②治理固定 · ③会话实际；状态以产物、事件与人签为准。</div>
      </div>
    );
  }

  if (sessionMode) {
    return (
      <div className="context-stack flow-demo">
        <div className="flow-banner">
          <div className="flow-banner-title">
            <span className="flow-dot" /> 会话阶段路径 · SESSION PATH
          </div>
          <p>按当前会话记录排列，点阶段查看详情，点箭头定位消息。</p>
          <p className="flow-banner-hint is-warn">
            {sessionMethod ? (
              <>
                这条任务声明了方法「{sessionMethod.name_zh}」，但方法注册表里<b>没有可用的组合接线</b>
                （缺 composition_id 或 slot_map）：投影不出阶段顺序，只能退回会话标签。
              </>
            ) : (
              <>
                这条任务<b>没有声明研究方法</b>（或注册表快照未加载）：所以这里只有会话标签，没有方法
                编排可比对。方法一栏见 设置 → 方法模型。
              </>
            )}
          </p>
        </div>

        <div className="flow-controls is-player">
          <span className={`flow-state ${playerActive && playerStageId ? "" : "is-hint"}`}>
            {playerActive && playerStageId
              ? `播放中 · 当前 ${playerStageId} ${stageLabel(playerStageId)}`
              : `${sessionStageIds.length} 个阶段`}
          </span>
          {sessionMethod && (
            <span className="flow-state is-method" title={`该方法的方法学协议字段与能力边界见 设置 → 方法模型`}>
              方法 · {sessionMethod.name_zh}
            </span>
          )}
        </div>

        <section className="context-card">
          <div className="card-label">
            <span>RESEARCH FLOW</span>
            <em>SESSION PATH · {sessionStageIds.length} 阶段</em>
          </div>
          <ol className="flow-stages">
            {sessionStageIds.map((stageId, i) => {
              const meta = AUTO_STAGE_CATALOG.find((item) => item.id === stageId);
              const gate = GATE_FOR_STAGE[stageId];
              const isCurrent = playerStageId === stageId;
              const expanded = localOpen === i || (isCurrent && foldedStage !== stageId);
              const stageTurns = turnsForStage(allTurns, stageId);
              return (
                <li
                  key={stageId}
                  className={`flow-stage is-seen${expanded ? " is-open" : ""}${gate ? " is-human" : ""}${isCurrent ? " is-current" : ""}`}
                >
                  <div className="flow-stage-controls">
                    <button
                      type="button"
                      className="flow-stage-head"
                      onClick={() => {
                        setOpen(expanded ? null : i);
                        if (isCurrent) setFoldedStage(expanded ? stageId : null);
                      }}
                      aria-expanded={expanded}
                      title="展开或折叠阶段详情"
                    >
                      <span className="flow-stage-mark">•</span>
                      <span className="flow-stage-id">{stageId}</span>
                      <span className="flow-stage-label">{stageLabel(stageId)}</span>
                      {stageTurns.length > 0 && <span className="flow-plan-count">{stageTurns.length} 条</span>}
                      {gate ? <span className="flow-stage-gate">{gate}</span> : null}
                    </button>
                    <button
                      className="flow-stage-jump"
                      type="button"
                      title="跳到会话中对应消息"
                      aria-label={`跳到会话中 ${stageId} ${stageLabel(stageId)} 对应的消息`}
                      onClick={() => actions.focusStage(stageId)}
                    >
                      ↗
                    </button>
                  </div>
                  {expanded ? (
                    <div className="flow-stage-body">
                      {stageTurns.length > 0 && (
                        <div className="flow-human-turns">
                          <span>人的表述</span>
                          {stageTurns.map((turn) => (
                            <button
                              type="button"
                              key={turn.id}
                              className="flow-human-turn"
                              onClick={() => actions.focusMessage(turn.id)}
                              title="定位到会话中这条发言"
                            >
                              <i>{turn.at}</i>
                              {turn.text.length > 80 ? `${turn.text.slice(0, 80)}…` : turn.text}
                            </button>
                          ))}
                        </div>
                      )}
                      {meta?.cmd && (
                        <div className="flow-kv">
                          <span>命令</span>
                          <code>{meta.cmd}</code>
                        </div>
                      )}
                      <StageContract stageId={stageId} />
                    </div>
                  ) : null}
                </li>
              );
            })}
          </ol>
        </section>

        <div className="flow-boundary">
          <b>边界：</b>会话路径只描述这条任务的叙事走过了哪些阶段（含如实呈现的未产出/locked 段）；
          各阶段的治理状态——门禁、证据、签署——以 BRIEF / RUN / EVIDENCE 面板与左侧会话为准。
        </div>
      </div>
    );
  }

  // No method and no session path: do not invent a fixed research pipeline.
  // The user chooses a method first; the same method-plan projection then drives
  // the flow. This removes the old browser-only "simulated signature" path.
  return (
    <div className="context-stack flow-demo">
      <div className="flow-banner">
        <div className="flow-banner-title">
          <span className="flow-dot" /> 先确定研究方法 · 再生成编排
        </div>
        <p>
          研究阶段不是通用九步模板。先选择研究方法，系统才会从元模型端口推导
          「覆盖哪些阶段、按什么顺序、每一步做什么」。这里只读展示计划，不执行实验、不代签。
        </p>
      </div>
      <section className="context-card">
        <div className="card-label">
          <span>METHOD REQUIRED</span>
          <em>ADVISORY · 不改门禁</em>
        </div>
        {registry ? (
          <div className="flow-method-picker">
            <label htmlFor="flow-method-select">这条研究使用的方法</label>
            <select
              id="flow-method-select"
              value={selectedMethodId}
              onChange={(event) => onMethodSelect?.(event.target.value)}
            >
              <option value="">请选择研究方法</option>
              {registry.methods.map((method) => (
                <option key={method.id} value={method.id}>
                  {method.name_zh} · {method.name_en}
                </option>
              ))}
            </select>
            <p>
              方法推荐可参考设置 → 方法模型，或在本页直接选择。选择后只生成编排投影；
              真实执行与 G1/G2/S5b/G5 签署仍在本地 CLI / runtime。
            </p>
          </div>
        ) : (
          <p className="context-note">方法注册表快照尚未加载；加载成功后才能推导编排。</p>
        )}
      </section>
      <div className="flow-boundary">
        <b>边界：</b>没有方法时不再回退固定阶段或提供浏览器签署。会话路径只描述真实发生的阶段；
        方法路径描述该方法应怎样编排，两者分开。
      </div>
    </div>
  );

}
