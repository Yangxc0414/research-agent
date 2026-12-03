import { useEffect, useRef, useState } from "react";
import { clampModel, modelSettingsForProfile } from "../domain/catalog";
import { currentGreeting } from "../domain/greeting";
import { addFrontierReference, frontierReferenceKey } from "../domain/frontierReferences";
import type { ContextAttachment, FrontierReference } from "../domain/types";
import { formatBytes } from "../domain/utils";
import { useWorkspaceStore } from "../state/workspaceStore";
import { AccessPicker } from "./AccessPicker";
import { ContextPlus } from "./ContextPlus";
import { FrontierReferences, FrontierWorkbench } from "./FrontierWorkbench";
import type { IconName } from "./Icon";
import { Icon } from "./Icon";
import { ModelPicker } from "./ModelPicker";
import { WorkspacePicker } from "./WorkspacePicker";

const PROMPTS: Array<{ icon: IconName; title: string; hint: string; text: string; replayOnly?: boolean }> = [
  {
    icon: "search",
    title: "找研究方向",
    hint: "先看前沿方法，再找能验证的组合",
    text: `我想从 ${new Date().getFullYear()} 年的代码评审和测试演化找研究方向。先梳理有哪些新方法，再看看它们能组合起来解决什么问题。把最接近的工作和需要验证的假设一并列出。`
  },
  {
    icon: "search",
    title: "文献调研",
    hint: "来源 → span → gap",
    text: "帮我做一轮文献调研，先盘点来源、可定位 span 与证据缺口。主题是：界面钝化与湿热稳定性"
  },
  {
    icon: "shield",
    title: "实验设计",
    hint: "baseline / 指标 / seeds",
    text: "把一个研究问题转成可复现实验，先给出 baseline、主指标、对照与 seeds。问题是：钝化层能否延长钙钛矿器件的 T80"
  },
  {
    icon: "book",
    title: "理清论文结构",
    hint: "挑战、方法、对照与证据",
    text: "帮我理清论文结构，把研究挑战、方法模块、实验对照和已有证据一一对应。主题是：钝化层湿热稳定性。"
  },
  {
    icon: "evolution",
    replayOnly: true,
    title: "自进化检查",
    hint: "候选 / 租约 / 不可写面",
    text: "检查当前自进化候选是否只改策略层，并给出准入前检查清单。"
  },
  {
    icon: "spark",
    replayOnly: true,
    title: "创建技能",
    hint: "对话生成 SKILL 草稿",
    text: "帮我创建一个技能，名称：引用完整性检查，描述：检查 claim 引用是否都能回到可定位 span，指令：逐条核对 refs、source 与 claim scope，工具：evidence.inspect。"
  }
];

export function WelcomeHome() {
  const activeWorkspaceId = useWorkspaceStore((state) => state.activeWorkspaceId);
  const workspaces = useWorkspaceStore((state) => state.workspaces);
  const draftAccess = useWorkspaceStore((state) => state.ui.draftAccess);
  const draftProfileId = useWorkspaceStore((state) => state.ui.draftProfileId);
  const [draftThinkingStop, setDraftThinkingStop] = useState<string | number | null>(
    () => modelSettingsForProfile(draftProfileId).thinkingStop
  );
  const [attachments, setAttachments] = useState<ContextAttachment[]>([]);
  const [frontierReferences, setFrontierReferences] = useState<FrontierReference[]>([]);
  const [greeting, setGreeting] = useState(() => currentGreeting());
  const draftModel = clampModel({
    ...modelSettingsForProfile(draftProfileId),
    thinkingStop: draftThinkingStop
  });
  const focusTick = useWorkspaceStore((state) => state.ui.focusComposerTick);
  const skills = useWorkspaceStore((state) => state.skills);
  const actions = useWorkspaceStore((state) => state.actions);
  const [value, setValue] = useState("");
  const inputRef = useRef<HTMLTextAreaElement>(null);
  const availableSkills = skills.filter((skill) => skill.activation !== "off").length;
  const activeWorkspace = workspaces.find((workspace) => workspace.id === activeWorkspaceId);

  useEffect(() => {
    if (focusTick > 0) inputRef.current?.focus();
  }, [focusTick]);

  useEffect(() => {
    const timer = window.setInterval(() => setGreeting(currentGreeting()), 60_000);
    return () => window.clearInterval(timer);
  }, []);

  const submit = () => {
    const text = value.trim();
    if (!text) return;
    actions.startSession({
      text,
      workspaceId: activeWorkspaceId,
      access: draftAccess,
      thinkingStop: draftThinkingStop,
      attachments,
      frontierReferences
    });
    setValue("");
    setAttachments([]);
    setFrontierReferences([]);
  };

  const addAttachments = (items: ContextAttachment[]) => {
    setAttachments((current) => {
      const seen = new Set(current.map((item) => `${item.kind}:${item.name}:${item.bytes}`));
      const fresh = items.filter((item) => !seen.has(`${item.kind}:${item.name}:${item.bytes}`));
      return [...current, ...fresh].slice(0, 12);
    });
  };

  const removeAttachment = (id: string) => {
    setAttachments((current) => current.filter((item) => item.id !== id));
  };

  const fillPrompt = (text: string, append = false) => {
    setValue((current) => {
      if (!append) return text;
      return current.includes(text) ? current : [current.trim(), text].filter(Boolean).join("\n\n");
    });
    requestAnimationFrame(() => inputRef.current?.focus());
  };

  return (
    <main className="welcome">
      {__STATIC_ONLY__ && <div className="welcome-watermark" aria-hidden="true">
        <span>WELLSPRING</span>
        <em>AGENT</em>
      </div>}
      <div className="welcome-inner">
        {__STATIC_ONLY__ && <div className="welcome-art" aria-hidden="true">
          <svg className="welcome-art-lines" viewBox="0 0 460 230" fill="none">
            <path d="M38 190 154 40 386 40 270 190Z" stroke="currentColor" strokeWidth="1" />
            <path d="M82 190 198 40 426 40 310 190Z" stroke="currentColor" strokeWidth="0.8" opacity="0.65" />
            <path d="M154 40 270 190M198 40 310 190" stroke="currentColor" strokeWidth="0.7" opacity="0.4" />
            <circle cx="282" cy="36" r="3" fill="currentColor" opacity="0.55" />
          </svg>
          <span className="welcome-art-monogram">WA</span>
          <span className="welcome-art-word">WELLSPRING</span>
          <span className="welcome-art-sub">AGENT · RESEARCH WORKSPACE</span>
        </div>}

        <div className={`welcome-head${__STATIC_ONLY__ ? "" : " welcome-head-chat"}`}>
          {__STATIC_ONLY__ && <span className="eyebrow">WELLSPRING AGENT · {greeting}</span>}
          {__STATIC_ONLY__ ? <h1>科研智能体工作台</h1> : <h1>你想研究什么？</h1>}
          <p>{__STATIC_ONLY__
            ? "通过教学和历史回放查看选题、证据与人工签核。"
            : "用一句话说说你想找的前沿方法、手上的研究问题，或者目前卡住的地方。"}</p>
        </div>

        <div className="welcome-composer">
          <div className="welcome-context-row">
            <WorkspacePicker value={activeWorkspaceId} onChange={actions.activateWorkspace} placement="down" />
            <ContextPlus
              workspaceFolder={activeWorkspace?.folder}
              onAdd={addAttachments}
              onMore={() => actions.openOverlay("newTaskOpen")}
            />
          </div>

          {attachments.length > 0 && (
            <div className="welcome-attachments" aria-label="已附加上下文">
              {attachments.map((attachment) => (
                <span className="welcome-attachment" key={attachment.id}>
                  <Icon name={attachment.kind === "folder" ? "folder" : "tasks"} size={11} />
                  <span className="welcome-attachment-copy">
                    <b>{attachment.name}</b>
                    <small>
                      {attachment.files > 1 ? `${attachment.files} files · ` : ""}
                      {formatBytes(attachment.bytes)}
                      {attachment.source === "workspace" ? " · 工作区" : ""}
                    </small>
                  </span>
                  <button
                    type="button"
                    onClick={() => removeAttachment(attachment.id)}
                    aria-label={`移除 ${attachment.name}`}
                    title="移除"
                  >
                    <Icon name="close" size={9} />
                  </button>
                </span>
              ))}
            </div>
          )}

          <textarea
            ref={inputRef}
            rows={3}
            value={value}
            maxLength={4000}
            placeholder={__STATIC_ONLY__ ? "输入研究问题，查看示例回复…" : "例如：今年有哪些新的代码评审方法？能和测试演化的方法结合吗？"}
            aria-label="新会话输入"
            onChange={(event) => setValue(event.target.value)}
            onKeyDown={(event) => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                submit();
              }
            }}
          />

          <div className="welcome-toolbar">
            <div className="welcome-tools-left">
              <AccessPicker
                value={draftAccess}
                onChange={(mode) => actions.setUI({ draftAccess: mode })}
                placement="down"
              />
              <button
                type="button"
                className="welcome-skill-btn"
                onClick={() => actions.openOverlay("skillsOpen")}
                title="Skills：目录常驻；会话中按需加载"
              >
                <Icon name="spark" size={12} />
                <span>Skills</span>
                <b>{availableSkills}</b>
              </button>
            </div>
            <div className="welcome-tools-right">
              <ModelPicker
                value={draftProfileId}
                settings={draftModel}
                onChange={(profileId) => {
                  const next = modelSettingsForProfile(profileId);
                  actions.setUI({ draftProfileId: profileId });
                  setDraftThinkingStop(next.thinkingStop);
                }}
                onThinkingChange={setDraftThinkingStop}
              />
              <button
                type="button"
                className={`welcome-send${__STATIC_ONLY__ ? "" : " welcome-send-chat"}`}
                onClick={submit}
                disabled={!value.trim()}
                aria-label={__STATIC_ONLY__ ? "开始新会话" : "发送并开始新会话"}
                title="发送并开始新会话"
              >
                {!__STATIC_ONLY__ && <span>发送</span>}
                <Icon name="arrow" size={15} />
              </button>
            </div>
          </div>
        </div>
        <FrontierReferences references={frontierReferences} onRemove={(key) => {
          setFrontierReferences((current) => current.filter((reference) => frontierReferenceKey(reference) !== key));
        }} />

        {!__STATIC_ONLY__ && <p className="welcome-chat-note">发出第一条消息后，可以继续补充。选定资料来源后再提交运行。</p>}
        <p className="welcome-prompts-hint">
          {__STATIC_ONLY__ ? "会话示例只填入输入框，便于编辑后发送。" : "也可以从一句示例开始。"}
        </p>
        <div className="welcome-prompts" aria-label="会话示例">
          {PROMPTS.filter((prompt) => __STATIC_ONLY__ || !prompt.replayOnly).map((prompt) => (
            <button
              type="button"
              key={prompt.title}
              onClick={() => fillPrompt(prompt.text)}
              title={`${prompt.hint} · 点击填入输入框，再按发送（不会自动执行）`}
            >
              <Icon name={prompt.icon} size={13} />
              <span>{prompt.title}</span>
              <small>填入</small>
            </button>
          ))}
        </div>
        <FrontierWorkbench contextText={value} autoLoadSample={new URLSearchParams(window.location.search).get("frontier") === "sample"} onDraft={(text, reference) => {
          if (reference) setFrontierReferences((current) => addFrontierReference(current, reference));
          fillPrompt(text, true);
        }} />
        <details className="welcome-replays" open={__STATIC_ONLY__ || undefined}>
          <summary>教学与历史回放</summary>
          <div className="welcome-demo-row" aria-label="回放案例">
          <button
            type="button"
            className="welcome-demo-btn"
            onClick={() => actions.startDemoPlayer("teaching")}
            title="逐步回放教学版九阶段（S1→META）：自动播放、可暂停、可步进；不调用模型、不写盘、不生成签名"
          >
            <Icon name="play" size={13} />
            <span>教学流程回放</span>
            <small>教学版 · 九阶段 · 自动播放</small>
          </button>
          <button
            type="button"
            className="welcome-demo-btn is-real"
            onClick={() => actions.startDemoPlayer("real")}
            title="回放真实执行的端到端闭环（iris 0.956 · EA 不可变 · 委托签非人签）：真实执行 + fixture 语料 + 委托签，三件事一起讲"
          >
            <Icon name="shield" size={13} />
            <span>Iris 协议回放</span>
            <small>真实执行 + fixture 语料 · 委托签非人签</small>
          </button>
          <button
            type="button"
            className="welcome-demo-btn is-ese"
            onClick={() => actions.startDemoPlayer("ese")}
            title="回放真实 ESE 研究的完整闭环（ESE-MS-20261118-03）：3 仓库 / 5132 提交，合并 +0.046 但 click 内方向反转；claim / closure / signature 待人签"
          >
            <Icon name="branch" size={13} />
            <span>ESE 研究回放</span>
            <small>仓库挖掘 · Claim/Signature 待人签</small>
          </button>
          </div>
        </details>
      </div>
    </main>
  );
}
