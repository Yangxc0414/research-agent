import { memo, useEffect, useRef, useState } from "react";
import { ACCESS_META, MODE_META, modelProfile, thinkingLabel } from "../domain/catalog";
import { canUseTeachingControls } from "../domain/capabilities";
import type { Card, HistoryOrigin, Message } from "../domain/types";
import { draftResearchBrief, runtimeRunState } from "../domain/runtimeSnapshot";
import { selectCurrentTask, useWorkspaceStore } from "../state/workspaceStore";
import { ArtifactCard } from "./ArtifactCard";
import { Composer } from "./Composer";
import { DemoPlayerBar } from "./DemoPlayerBar";
import { FrontierReferences, FrontierWorkbench } from "./FrontierWorkbench";
import { Icon } from "./Icon";
import { RichText } from "./RichText";
import { siteHref } from "../domain/links";

function TaskHeader() {
  const task = useWorkspaceStore(selectCurrentTask);
  const workspaces = useWorkspaceStore((state) => state.workspaces);
  const demoPlayer = useWorkspaceStore((state) => state.ui.demoPlayer);
  const actions = useWorkspaceStore((state) => state.actions);
  if (!task) return null;
  const workspace = workspaces.find((item) => item.id === task.workspaceId);
  const meta = MODE_META[task.mode];
  const profile = modelProfile(task.model);
  const access = ACCESS_META[task.access];
  const pendingTool = canUseTeachingControls(task)
    ? task.toolCalls.filter((call) => call.status === "proposed").length : 0;
  const runtimeCard = [...task.messages]
    .reverse()
    .find((entry) => entry.card?.type === "runtime-run")?.card as Extract<Card, { type: "runtime-run" }> | undefined;
  const runtimeLabel = runtimeCard ? runtimeRunState(runtimeCard) : "";
  const draftOnly = task.conversationDraft && !runtimeCard && !task.runtime;
  const completedCount = runtimeCard
    ? Math.max(
        task.completedStages.length,
        new Set(
          (runtimeCard.eventLog ?? [])
            .filter((event) => ["step_end", "stage_end", "stage_complete", "stage_reused"].includes(event.type) && event.stage)
            .map((event) => event.stage)
        ).size
      )
    : task.completedStages.length;
  // A blocked task has not reached the stage task.stage points at: the full-chain
  // seed has stage=META while G5 is still blocked at the signing gate, so saying
  // "META · 自进化提案" claims a closure that has not happened. When blocked, name
  // the gate instead of a stage we never actually cleared.
  const currentStage = task.autoStages[Math.min(task.stage, task.autoStages.length - 1)];
  const kickerRoot = meta.kicker.split(" / ")[0];
  const stageKicker = task.status === "blocked"
    ? `${kickerRoot} · ${runtimeLabel === "NEEDS EVIDENCE" ? "待补证据" : "查看当前停点"}`
    : completedCount > 1 && currentStage
      ? `${kickerRoot} / ${currentStage.id} · ${currentStage.label}`
      : meta.kicker;
  const statusLabel = runtimeCard
    ? runtimeLabel
    : draftOnly ? "待运行" : task.auto.running
      ? task.auto.paused
        ? "PAUSED"
        : "RUNNING"
      : task.status === "blocked"
        ? "HUMAN GATE"
        : "READY";
  const taskChip: { label: string; tone: string } = runtimeCard
    ? {
        label: runtimeLabel.toLowerCase(),
        tone: runtimeLabel === "RUNNING" || runtimeLabel === "QUEUED"
          ? "teal"
          : runtimeLabel === "FAILED" || runtimeLabel === "BLOCKED"
            ? "red"
            : runtimeLabel === "NEEDS HUMAN" || runtimeLabel === "NEEDS EVIDENCE" ? "amber" : ""
      }
    : draftOnly ? { label: "草稿", tone: "" } : task.auto.running
      ? task.auto.paused
        ? { label: task.auto.gate === "claim" ? "gate pending" : "paused", tone: task.auto.gate === "claim" ? "red" : "amber" }
        : { label: "running", tone: "teal" }
      : task.status === "blocked"
        ? { label: "gate pending", tone: "red" }
        : { label: "active", tone: "" };

  return (
    <header className="task-head">
      <div className="task-head-main">
        <div className="task-kicker">
          <span>{workspace?.name ?? "WORKSPACE"}</span>
          <i>/</i>
          <span>{draftOnly ? "待开始研究" : stageKicker}</span>
          <span className={`run-led ${task.auto.running && !task.auto.paused ? "is-live" : ""}`} />
          {/* Blocked tasks already say 人签门待人签 in the kicker and gate pending
              in the chips — a third "HUMAN GATE" here is pure repetition. */}
          {!draftOnly && !(task.status === "blocked" && !runtimeCard && !task.auto.running) && <span>{statusLabel}</span>}
        </div>
        <div className="task-title-line">
          {!draftOnly && <span className="task-tag">TASK</span>}
          <h1>{draftOnly ? "研究对话" : task.name}</h1>
        </div>
        {!draftOnly && <p className="task-goal">{task.goal}</p>}
      </div>

      <div className="task-head-side">
        <div className="task-chips">
          <span className="chip blue">{meta.label}</span>
          {!draftOnly && <span
            className="chip"
            title={
              runtimeCard
                ? "本地 runtime 运行进度：来自事件链与阶段产物，不是教学回放"
                : demoPlayer
                  ? "正在回放的完整转录：消息逐步揭示中；右侧 RESEARCH FLOW 由演示播放器驱动，进度与会话一致"
                  : "这是已录完的回放进度；右侧 RESEARCH FLOW 是从第 0 步开始的教学重演，两者口径不同"
            }
          >
            {runtimeCard ? "运行" : "回放"} {completedCount}/{task.autoStages.length} stages
          </span>}
          <span className={`chip${taskChip.tone ? ` ${taskChip.tone}` : ""}`}>
            {taskChip.label}
          </span>
          <span className={`chip access-chip is-${access.tone}`} title={`${access.label} · ${access.hint}`}>
            {access.short}
          </span>
          <span className="chip">
            {runtimeCard
              ? `runtime · ${runtimeCard.route ?? runtimeCard.taskType ?? "auto"}`
              : `${profile.short} · ${thinkingLabel(task.model)}`}
          </span>
        </div>
        {!draftOnly && <div className="task-brief">
          <span className="brief-label">EVIDENCE</span>
          <span>
            <b>{task.coverage.spans}</b> spans · <b>{task.coverage.gaps}</b> gaps
          </span>
          <button type="button" onClick={() => actions.setContextTab("evidence")}>
            查看
            <Icon name="arrow" size={12} />
          </button>
        </div>}
        {pendingTool > 0 && (
          <button
            type="button"
            className="task-alert"
            onClick={() => actions.openOverlay("pluginsOpen")}
          >
            <Icon name="terminal" size={12} />
            {pendingTool} 条教学提议待核对
          </button>
        )}
      </div>
    </header>
  );
}

// Message content is immutable once appended; memo keeps the runtime poll (which
// rewrites only the last message's card) from re-rendering the whole transcript.
const MessageView = memo(function MessageView({
  item,
  isCurrent = false,
  readOnly = false,
  origin
}: {
  item: Message;
  /** Newest message of an active demo replay — gets the "just revealed" highlight. */
  isCurrent?: boolean;
  readOnly?: boolean;
  origin?: HistoryOrigin;
}) {
  if (item.role === "system") {
    return (
      <div className={`system-line${isCurrent ? " is-demo-current" : ""}`} data-mid={item.id} data-stage={item.stage} tabIndex={-1}>
        <span className="system-dot" />
        <span>{item.text}</span>
      </div>
    );
  }

  const isUser = item.role === "user";
  return (
    <div
      className={`message${isUser ? " is-user" : ""}${isCurrent ? " is-demo-current" : ""}`}
      data-stage={item.stage}
      data-mid={item.id}
      tabIndex={-1}
    >
      <div className="avatar" aria-hidden="true">
        {isUser ? "YOU" : <Icon name="logo" size={14} />}
      </div>
      <div className="message-body">
        <div className="message-head">
          {/* The user avatar already reads "YOU"; repeating it as "你" here
              showed the same identity twice. Own messages conventionally show
              only a timestamp; the agent keeps its name as the source label. */}
          {!isUser && <b>Research Agent</b>}
          {item.stage && <span className="message-stage">{item.stage}</span>}
          {origin === "live_run" && <span className="message-origin">LIVE</span>}
          {origin === "recorded_run" && <span className="message-origin">RECORDED</span>}
          <span>{item.at}</span>
        </div>
        <div className={`bubble${isUser ? " is-user-bubble" : " is-agent-bubble"}`}>
          {isUser ? <p>{item.text}</p> : <RichText text={item.text} />}
        </div>
        {item.card && (readOnly
          ? <span className="history-card-label">历史产物 · {item.card.type}</span>
          : <ArtifactCard card={item.card} />)}
      </div>
    </div>
  );
});

function RunIndicator() {
  const task = useWorkspaceStore(selectCurrentTask);
  if (!task?.auto.running) return null;
  const stage = task.autoStages[task.auto.index];
  const paused = task.auto.paused;
  return (
    <div className={`run-indicator${paused ? " is-paused" : ""}`}>
      <span className="indicator-dots" aria-hidden="true">
        <i />
        <i />
        <i />
      </span>
      <span>
        {paused
          ? task.auto.gate === "claim"
            ? "停在 claim 人工门 · 需要作者签署"
            : "运行已暂停 · 点击继续或单步"
          : `正在执行 ${stage?.id ?? "META"} ${stage?.label ?? ""}`}
      </span>
      <em>{task.auto.cycle ? `CYCLE ${task.auto.cycle}` : "演示数据"}</em>
    </div>
  );
}

export function Conversation() {
  const task = useWorkspaceStore(selectCurrentTask);
  const demoPlayer = useWorkspaceStore((state) => state.ui.demoPlayer);
  const autoScroll = useWorkspaceStore((state) => state.preferences.autoScroll);
  const reduceMotion = useWorkspaceStore((state) => state.preferences.reduceMotion);
  const focusStage = useWorkspaceStore((state) => state.ui.focusStage);
  const focusMessage = useWorkspaceStore((state) => state.ui.focusMessage);
  const focus = focusMessage ?? focusStage;
  const openRunSettings = useWorkspaceStore((state) => state.actions.setContextTab);
  const referenceCandidate = useWorkspaceStore((state) => state.actions.referenceFrontierCandidate);
  const removeReference = useWorkspaceStore((state) => state.actions.removeFrontierReference);
  const [candidateDraft, setCandidateDraft] = useState<{ taskId: string; text: string } | null>(null);
  const threadRef = useRef<HTMLDivElement>(null);
  // Demo replay reveals the transcript progressively; without the player the
  // full transcript renders unchanged.
  const allMessages = task?.messages ?? [];
  const originFor = (item: Message): HistoryOrigin => {
    if (item.origin) return item.origin;
    if (item.card?.type === "tool" || item.card?.type === "evolution"
      || (item.role === "agent" && item.text.startsWith("工具结果已批准进入会话（演示数据）"))) return "teaching";
    return task?.runtime ? "live_run" : task?.replay?.basis === "real" || task?.replay?.basis === "fixture" ? "recorded_run" : "teaching";
  };
  const liveHistory = Boolean(task?.runtime) || allMessages.some((item) => originFor(item) === "live_run");
  const belongsToConversation = (item: Message) =>
    originFor(item) === "live_run" || (task?.conversationDraft && item.role === "user");
  const activeMessages = liveHistory ? allMessages.filter(belongsToConversation) : allMessages;
  const priorMessages = liveHistory ? allMessages.filter((item) => !belongsToConversation(item)) : [];
  const drafting = Boolean(task?.conversationDraft && !liveHistory && !demoPlayer);
  const demoClaimPreview = Boolean(task?.evidence.some((item) => item.kind === "claim" && item.origin === "demo"));
  const visibleMessages = demoPlayer && task ? activeMessages.slice(0, demoPlayer.revealCount)
    : drafting ? activeMessages.filter((item) => item.role !== "system" || !item.text.startsWith("会话草稿 ·"))
    : activeMessages;
  const firstQuestion = visibleMessages.find((item) => item.role === "user")?.text;
  const briefUpdated = drafting && task && draftResearchBrief(task) !== firstQuestion;
  const messageCount = visibleMessages.length;
  const autoIndex = task?.auto.index ?? 0;

  // A static replay is a recorded walkthrough: start at the top so a demo
  // presenter can tell the story from the first question, not land on the
  // closing message. A live chat still follows the newest message.
  const isReplay = !task?.runtime && Boolean(
    task?.messages.some(
      (item) => item.role === "system" && item.text.startsWith("STATIC ")
    )
  );
  const taskId = task?.id;
  const playbackActive = Boolean(demoPlayer);
  const replayStart = useRef<{ taskId: string | undefined; messageCount: number } | null>(null);
  const appliedFocus = useRef<typeof focus>(null);
  useEffect(() => {
    const thread = threadRef.current;
    if (!thread) return;
    if (!replayStart.current || replayStart.current.taskId !== taskId) {
      replayStart.current = { taskId, messageCount };
    }
    if (focus && appliedFocus.current !== focus) return;
    if (isReplay && !playbackActive && messageCount <= replayStart.current.messageCount) {
      thread.scrollTo({ top: 0, behavior: "instant" });
      return;
    }
    if (!autoScroll) return;
    thread.scrollTo({
      top: thread.scrollHeight,
      behavior: reduceMotion ? "instant" : "smooth"
    });
  }, [messageCount, autoIndex, autoScroll, reduceMotion, isReplay, playbackActive, focus, taskId]);

  // Keep the app shell fixed when the target has a card taller than the thread.
  // Align the start of the message so its text is visible even on a phone.
  useEffect(() => {
    const thread = threadRef.current;
    if (!focus || !thread) return;
    const target = thread.querySelector<HTMLElement>(
      `[${focusMessage ? "data-mid" : "data-stage"}="${CSS.escape(focus.id)}"]`
    );
    if (!target) return;
    appliedFocus.current = focus;
    const top = target.getBoundingClientRect().top - thread.getBoundingClientRect().top + thread.scrollTop - 12;
    thread.scrollTo({ top, behavior: "instant" });
    target.focus({ preventScroll: true });
    target.classList.add("is-stage-focused");
    const timer = window.setTimeout(() => target.classList.remove("is-stage-focused"), 2200);
    return () => {
      window.clearTimeout(timer);
      target.classList.remove("is-stage-focused");
    };
  }, [focus, focusMessage]);

  const historyBasis = task?.runtime
    ? { origin: "live_run" as const, label: "本地运行历史", detail: "本次 job 事件与产物；模型正文默认不保存。" }
    : task?.conversationDraft
      ? { origin: "draft" as const, label: "研究对话", detail: "待开始研究" }
      : task?.replay?.basis === "real" || task?.replay?.basis === "fixture"
      ? { origin: "recorded_run" as const, label: "真实运行产物回放", detail: "状态来自盘上产物；问句与总结为整理。" }
      : { origin: "teaching" as const, label: "教学演示历史", detail: "固定样例，非真实模型输出。" };

  return (
    <main className="conversation">
      <TaskHeader />
      {demoClaimPreview && (
        <div className="demo-preview-banner" role="status">
          <b>DEMO 预览 · 非真实签署</b>
          <span>当前 claim 仅用于演示界面；G5 与导出仍阻断，不构成研究证据。</span>
        </div>
      )}
      {demoPlayer && <DemoPlayerBar />}
      {task && !drafting && (
        <div className="history-basis" data-origin={historyBasis.origin}>
          <b>{historyBasis.label}</b>
          <span>{historyBasis.detail}</span>
          {historyBasis.origin === "recorded_run" && (
            <a href={siteHref(task.id === "ese-ms-20261118-03" ? "demo/ese-ms-03/" : "demo/")}>
              查看产物回放
            </a>
          )}
        </div>
      )}
      {priorMessages.length > 0 && (
        <details className="prior-history">
          <summary>此前任务记录 · {priorMessages.length} 条（与本次运行分开保存）</summary>
          <div className="prior-history-list">
            {priorMessages.map((item) => (
              <MessageView key={item.id} item={item} origin={originFor(item)} readOnly />
            ))}
          </div>
        </details>
      )}
      <div className="thread" id="thread" ref={threadRef} role="log" aria-live="polite" aria-label="Agent 会话">
        <div className="thread-inner">
          {visibleMessages.map((item, index) => (
            <MessageView
              key={item.id}
              item={item}
              isCurrent={Boolean(demoPlayer && index === demoPlayer.revealCount - 1)}
              origin={originFor(item)}
            />
          ))}
          {drafting && task && (
            <div className="message research-draft-guide">
              <div className="avatar" aria-hidden="true"><Icon name="logo" size={14} /></div>
              <div className="message-body">
                <div className="message-head"><b>Research Agent</b><span>工作台引导</span></div>
                <div className="bubble is-agent-bubble">
                  <p>{briefUpdated
                    ? "研究说明已更新。可以继续补充，也可以先核对本次要提交的问题和资料来源。"
                    : "要从前沿方法选题，可以先搜一条有出处的线索，带回来讨论它能解决什么问题。也可以继续补充你的研究想法。"}</p>
                  <button className="research-start" type="button" onClick={() => {
                    openRunSettings("run");
                    requestAnimationFrame(() => document.getElementById("draft-research-brief")?.focus());
                  }}>核对研究说明并选择来源</button>
                </div>
                <FrontierWorkbench key={task.id} contextText={draftResearchBrief(task)} onDraft={(text, reference) => {
                  if (reference) referenceCandidate(task.id, reference);
                  setCandidateDraft({ taskId: task.id, text });
                }} />
              </div>
            </div>
          )}
          {task && <FrontierReferences key={`references-${task.id}`} references={task.frontierReferences}
            onRemove={(key) => removeReference(task.id, key)} />}
          <RunIndicator />
        </div>
      </div>
      {!playbackActive && <Composer key={task?.id}
        suggestedReply={candidateDraft && candidateDraft.taskId === task?.id ? candidateDraft : undefined} />}
    </main>
  );
}
