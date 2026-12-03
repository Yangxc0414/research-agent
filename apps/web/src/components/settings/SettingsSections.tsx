import { useEffect, useRef, useState } from "react";
import type { ChangeEvent, ReactNode } from "react";
import { probeRuntime } from "../../adapters/runtimeApi";
import { canUseTeachingControls, runtimeAvailable } from "../../domain/capabilities";
import { DEMO_STORYLINES } from "../../domain/demoPlayer";
import { EvolutionRuntimeContext } from "../EvolutionRuntimeContext";
import {
  APP_VERSION,
  FONT_SCALE_OPTIONS,
  clampModel,
  compressionNote,
  formatTokens,
  formatUsageTokens,
  modelProfile,
  modelSettingsForProfile,
  thinkingLabel
} from "../../domain/catalog";
import { compareEmpiricalTasks, compareMethodProfiles } from "../../domain/taskCompare";
import { draftResearchBrief } from "../../domain/runtimeSnapshot";
import { loadSecurityProfiles, type SecurityProfileData } from "../../domain/securityModel";
import {
  blockerCount,
  evidenceProfileFor,
  fitMap,
  iterationLabel,
  loadEpistemics,
  loadMethodRegistry,
  loadOrchestrationPlans,
  loadStrategySpace,
  recommendMethods,
  stagePlanFor,
  tagAnalysis,
  validityName,
  type MethodRecommendation,
  type MethodRegistryData,
  type EpistemicsData,
  type OrchestrationPlansData,
  type StrategySpaceData
} from "../../domain/methodModel";
import {
  COMPOSITIONS,
  COMPOSITION_ORDER,
  validateComposition
} from "../../domain/composition";
import { ELEMENTS, isHumanElement } from "../../domain/elementGraph";
import { siteHref } from "../../domain/links";
import { folderStorage, folderStorageFileName } from "../../adapters/folderStorage";
import { isSnapshot } from "../../adapters/staticAdapter";
import type { ModelProfile, PersistedWorkspace } from "../../domain/types";
import { useAllModelProfiles } from "../../state/modelStore";
import { useFolderStorage } from "../../state/useFolderStorage";
import { selectCurrentTask, useWorkspaceStore } from "../../state/workspaceStore";
import { Icon } from "../Icon";
import { ConfirmDialog } from "../ConfirmDialog";
import { ModelBindings } from "./ModelBindings";
import { ModelProviderManager } from "./ModelProviderManager";

export function PageHead({
  eyebrow,
  title,
  description,
  tag
}: {
  eyebrow: string;
  title: string;
  description: string;
  tag?: string;
}) {
  return (
    <div className="settings-page-head">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <div className="settings-heading-line">
          <h1>{title}</h1>
          {tag && <span className="settings-tag">{tag}</span>}
        </div>
        <p>{description}</p>
      </div>
    </div>
  );
}

export function Card({
  title,
  description,
  children,
  className = ""
}: {
  title: string;
  description?: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <section className={`settings-card ${className}`.trim()}>
      <div className="settings-card-head">
        <div>
          <h2>{title}</h2>
          {description && <p>{description}</p>}
        </div>
      </div>
      {children}
    </section>
  );
}

export function GeneralSettings() {
  const preferences = useWorkspaceStore((state) => state.preferences);
  const tasks = useWorkspaceStore((state) => state.tasks);
  const archivedTaskIds = useWorkspaceStore((state) => state.archivedTaskIds);
  const plugins = useWorkspaceStore((state) => state.plugins);
  const actions = useWorkspaceStore((state) => state.actions);
  const totalMessages = tasks.reduce((sum, task) => sum + task.messages.length, 0);
  const activeTaskCount = tasks.filter((task) => !archivedTaskIds.includes(task.id)).length;

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="BASIC / GENERAL"
        title="常规"
        description="工作台行为、人工门与本地状态。所有设置只影响当前浏览器。"
      />

      <Card title="工作台行为" description="这些偏好在任务、模型与插件之间共享。">
        <label className="switch-row settings-switch-row">
          <span><b>自动展开演示阶段</b><small>教学推演时，运行面板自动展开当前阶段的详情。</small></span>
          <input
            type="checkbox"
            checked={preferences.autoExpandRunning}
            onChange={(event) => actions.setPreference("autoExpandRunning", event.target.checked)}
          />
        </label>
        <label className="switch-row settings-switch-row">
          <span><b>自动滚动新消息</b><small>关闭后保持当前阅读位置</small></span>
          <input
            type="checkbox"
            checked={preferences.autoScroll}
            onChange={(event) => actions.setPreference("autoScroll", event.target.checked)}
          />
        </label>
      </Card>

      <div className="settings-two-col">
        <Card title="人工门" description="这些约束不可在设置中关闭。">
          <div className="settings-lock-row">
            <Icon name="lock" size={14} />
            <span><b>claim 必须人工签署</b><small>全自动停在 S5b；系统不会自动生成结论。</small></span>
          </div>
          <div className="settings-lock-row">
            <Icon name="lock" size={14} />
            <span><b>closure 未通过时锁定导出</b><small>写作槽位与导出保持 pending。</small></span>
          </div>
        </Card>
        <Card title="本地状态" description="STATIC adapter · localStorage。">
          <div className="settings-kv-list">
            <div><span>任务</span><b>{activeTaskCount} active · {archivedTaskIds.length} archived</b></div>
            <div><span>消息</span><b>{totalMessages}</b></div>
            <div><span>连接器</span><b>{plugins.length} registered</b></div>
          </div>
        </Card>
      </div>
    </div>
  );
}

export function AppearanceSettings() {
  const preferences = useWorkspaceStore((state) => state.preferences);
  const actions = useWorkspaceStore((state) => state.actions);

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="BASIC / APPEARANCE"
        title="外观"
        description="字体大小与动效。字体缩放只影响文字，不改变三栏结构和卡片宽度。"
      />

      <Card title="页面字体大小" description="选择一档后立即应用；设置保存在当前浏览器。">
        <div className="font-size-control settings-font-control">
          <div className="font-size-head">
            <span>当前缩放</span>
            <b>{Math.round(preferences.fontScale * 100)}%</b>
          </div>
          <div className="font-size-options" role="group" aria-label="页面字体大小">
            {FONT_SCALE_OPTIONS.map((option) => (
              <button
                key={option.value}
                type="button"
                aria-pressed={preferences.fontScale === option.value}
                className={preferences.fontScale === option.value ? "is-on" : ""}
                onClick={() => actions.setPreference("fontScale", option.value)}
              >
                {option.label}
              </button>
            ))}
          </div>
          <div className="font-preview" aria-hidden="true">
            Aa 证据链 · Claim / Gate · Run 09
          </div>
          <small>90% / 100% / 110% / 120% · 只调整文字大小，不改变图标与布局。</small>
        </div>
        <label className="switch-row settings-switch-row">
          <span><b>减少动效</b><small>关闭入场、脉冲与过渡动画，保留状态文字。</small></span>
          <input
            type="checkbox"
            checked={preferences.reduceMotion}
            onChange={(event) => actions.setPreference("reduceMotion", event.target.checked)}
          />
        </label>
      </Card>

      <Card title="主题" description="静态工作台当前只有一套淡蓝主题。">
        <div className="settings-theme-row">
          <span className="theme-swatch" />
          <span><b>淡蓝证据工作台</b><small>白卡、细线、等宽标签；不引入第二套暗色主题。</small></span>
          <span className="quiet-chip">DEFAULT</span>
        </div>
      </Card>
    </div>
  );
}

export function ModelSettingsPage() {
  const [registryRevision, setRegistryRevision] = useState(0);
  const activeTask = useWorkspaceStore(selectCurrentTask);
  const welcomeOpen = useWorkspaceStore((state) => state.ui.welcomeOpen);
  const draftProfileId = useWorkspaceStore((state) => state.ui.draftProfileId);
  const task = welcomeOpen ? undefined : activeTask;
  const actions = useWorkspaceStore((state) => state.actions);
  const profiles = useAllModelProfiles();
  const settings = task?.model ?? modelSettingsForProfile(draftProfileId);
  const profile = modelProfile(settings);
  const usage = task
    ? task.usage[profile.id] ?? { prompt: 0, completion: 0, requests: 0 }
    : { prompt: 0, completion: 0, requests: 0 };

  const runtimeRunning = Boolean(task && (
    task.auto.running
    || task.messages.some((entry) => entry.card?.type === "runtime-run"
      && (entry.card.status === "queued" || entry.card.status === "running"))
  ));
  const selectProfile = (next: ModelProfile) => {
    if (!task) {
      actions.setUI({ draftProfileId: next.id });
      actions.notify(`已为新会话选择浏览器偏好「${next.short}」。`);
      return;
    }
    const maxReply = Math.min(task.model.maxReply, next.maxOutput);
    actions.saveModel(clampModel({
      ...task.model,
      profileId: next.id,
      contextLimit: Math.min(task.model.contextLimit, next.contextWindow),
      maxReply,
      thinkingStop: next.kind === "unsupported" ? null : next.defaultStop
    }));
    actions.notify(`当前会话的模型配置已切换为 ${next.short}。`);
  };

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="BASIC / MODEL"
        title="模型设置"
        description="上方管理会话偏好。运行服务实际使用的模型由下方阶段绑定决定。"
      />

      <Card title={task ? "当前会话的模型配置" : "新会话的默认模型"}
        description={task ? `${task.name} · 浏览器内的模型偏好` : "新会话会带入这里的浏览器偏好。"}>
        <div className="settings-profile-grid">
          {profiles.map((item) => {
            const itemUsage = task?.usage[item.id] ?? { prompt: 0, completion: 0, requests: 0 };
            const active = item.id === settings.profileId;
            return (
              <button
                key={item.id}
                type="button"
                className={`settings-profile-card${active ? " is-on" : ""}`}
                onClick={() => selectProfile(item)}
                aria-pressed={active}
              >
                <span className="settings-profile-name">
                  <b>{item.short}</b>
                  {active && <em>CURRENT</em>}
                </span>
                <small>{item.provider}</small>
                <span className="settings-profile-meta">{formatTokens(item.contextWindow)} ctx · {formatTokens(item.maxOutput)} out</span>
                <span className="settings-profile-usage">
                  {formatUsageTokens(itemUsage.prompt + itemUsage.completion)} tokens
                </span>
              </button>
            );
          })}
        </div>

        <div className="settings-kv-grid">
          <div><span>最大上下文</span><b>{formatTokens(settings.contextLimit)}</b></div>
          <div><span>最大回复</span><b>{formatTokens(settings.maxReply)}</b></div>
          <div><span>思考强度</span><b>{thinkingLabel(settings)}</b></div>
          <div><span>上下文压缩</span><b>{settings.compression}</b></div>
        </div>
        <p className="settings-note">{compressionNote(settings)}</p>
        {task && <p className="settings-note">
          本任务 {profile.short}：{formatUsageTokens(usage.prompt)} in · {formatUsageTokens(usage.completion)} out · {usage.requests} requests
        </p>}

        <div className="settings-actions">
          {task && <button type="button" className="settings-btn primary" onClick={() => actions.openOverlay("modelOpen")}>
            细调上下文与思考
          </button>}
          <a className="settings-btn" href={siteHref("models/")} target="_blank" rel="noopener noreferrer">
            Provider / Profile <Icon name="external" size={11} />
          </a>
        </div>
      </Card>

      <ModelProviderManager onRuntimeChanged={() => setRegistryRevision((revision) => revision + 1)} />

      <ModelBindings registryRevision={registryRevision} locked={runtimeRunning} />

      <Card title="能力边界" description="模型设置不能突破服务端声明的能力。">
        <div className="settings-boundary">
          <Icon name="shield" size={14} />
          <span>
            Anthropic thinking budget 必须小于最大回复长度；未声明思考能力的模型滑块保持禁用。
            密钥从本页提交给已连接的本地服务，使用会话内存，不写入浏览器存储。运行中的模型由下方模块绑定决定。
          </span>
        </div>
      </Card>
    </div>
  );
}

export function PluginsSettingsPage() {
  const task = useWorkspaceStore((state) => state.ui.welcomeOpen ? undefined : selectCurrentTask(state));
  const plugins = useWorkspaceStore((state) => state.plugins);
  const actions = useWorkspaceStore((state) => state.actions);
  const teaching = canUseTeachingControls(task);
  const canEdit = teaching && task.access !== "read_only";
  const calls = teaching ? task.toolCalls : [];

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="AGENT / TOOLS"
        title="插件与 MCP"
        description={teaching
          ? "可以在这条教学会话里演练工具提议、核对和拒绝。"
          : "这里保存连接描述。实际 MCP 调用由接入科研服务的宿主客户端发起。"}
      />

      <Card title="连接器目录" description="登记保存在当前浏览器。">
        <div className="settings-plugin-list">
          {plugins.map((plugin) => {
            const enabled = teaching && task.plugins.includes(plugin.id);
            return (
              <div className={`settings-plugin-row${enabled ? " is-on" : ""}`} key={plugin.id}>
                <span className="settings-plugin-icon"><Icon name="terminal" size={15} /></span>
                <span className="settings-plugin-copy">
                  <b>{plugin.name}</b>
                  <small>{plugin.transport} · {plugin.auth} · {plugin.readonly ? "read-only" : "writable"}</small>
                  <span className="settings-plugin-toolsets">
                    {plugin.toolsets.map((tool) => <em key={tool}>{tool}</em>)}
                  </span>
                </span>
                {teaching ? <button
                  type="button"
                  role="switch"
                  aria-checked={enabled}
                  className={`switch${enabled ? " is-on" : ""}`}
                  onClick={() => actions.togglePlugin(plugin.id)}
                  disabled={!canEdit}
                  aria-label={`${enabled ? "停用" : "启用"} ${plugin.name}`}
                >
                  <i />
                </button> : <span className="badge idle">仅登记</span>}
              </div>
            );
          })}
        </div>
        <div className="settings-actions">
          <button type="button" className="settings-btn primary" onClick={() => actions.openOverlay("pluginsOpen")}>
            {teaching ? "打开演练面板" : "管理连接描述"}
          </button>
          {canEdit && task.plugins.includes("github") && !calls.some((call) => call.status === "proposed") && (
            <button type="button" className="settings-btn" onClick={actions.proposeToolCall}>
              演练 GitHub 搜索提议
            </button>
          )}
        </div>
      </Card>

      {teaching && <Card title="教学审批记录" description="审批后显示固定样本，供核对来源。">
        {calls.length ? (
          <div className="settings-toolcall-list">
            {calls.map((call) => (
              <div className={`settings-toolcall${call.status === "proposed" ? " is-pending" : ""}`} key={call.id}>
                <div className="settings-toolcall-head">
                  <span><Icon name="terminal" size={12} />{call.server} · <code>{call.tool}</code></span>
                  <span className={`badge ${call.status === "approved" ? "ok" : call.status === "denied" ? "bad" : "warn"}`}>
                    {call.status}
                  </span>
                </div>
                <small>{call.args}</small>
                {call.result && <p>{call.result}</p>}
                {canEdit && call.status === "proposed" && (
                  <div className="settings-actions compact">
                    <button type="button" className="settings-btn primary" onClick={() => actions.approveToolCall(call.id)}>批准演练结果</button>
                    <button type="button" className="settings-btn danger" onClick={() => actions.denyToolCall(call.id)}>拒绝演练提议</button>
                  </div>
                )}
              </div>
            ))}
          </div>
        ) : (
          <p className="settings-empty">还没有演练记录。将 GitHub 加入教学会话后可以演练搜索审批。</p>
        )}
      </Card>}
    </div>
  );
}

export function EvolutionSettingsPage() {
  const task = useWorkspaceStore((state) => state.ui.welcomeOpen ? undefined : selectCurrentTask(state));
  const actions = useWorkspaceStore((state) => state.actions);
  const teaching = canUseTeachingControls(task);
  const canEdit = teaching && task.access !== "read_only";
  const candidate = teaching ? task.evolution.candidate : null;
  const status = candidate?.status;

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="AGENT / EVOLUTION"
        title="自进化"
        description={teaching ? "在教学会话中演练候选评审与回滚。" : "查看已启用的策略，以及运行反馈如何进入评估。"}
      />

      {!teaching && <EvolutionRuntimeContext />}
      {teaching && <Card title="教学候选与租约" description={`演练状态：${task.evolution.status}`}>
        {candidate ? (
          <>
            <div className="settings-evo-head">
              <Icon name="spark" size={15} />
              <b>{candidate.id}</b>
              <span className={`badge ${status === "active" ? "ok" : status === "rejected" ? "bad" : "warn"}`}>{status}</span>
            </div>
            <div className="settings-kv-grid">
              <div><span>Target</span><b>{candidate.target}</b></div>
              <div><span>Lease</span><b>{candidate.lease}</b></div>
              <div><span>Evidence</span><b>{candidate.evidence}</b></div>
              <div><span>Predicted</span><b>{candidate.predicted}</b></div>
            </div>
            <p className="settings-note">{candidate.patch}</p>
            <div className="settings-actions">
              {canEdit && status === "pending" && (
                <>
                  <button type="button" className="settings-btn primary" onClick={actions.approveCandidate}>演练批准候选</button>
                  <button type="button" className="settings-btn danger" onClick={actions.rejectCandidate}>演练拒绝候选</button>
                </>
              )}
              {canEdit && status === "active" && (
                <button type="button" className="settings-btn danger" onClick={actions.rollbackHarness}>演练撤销并回滚</button>
              )}
            </div>
          </>
        ) : (
          <div className="settings-empty-card">
            <Icon name="evolution" size={22} />
            <p>还没有教学候选。可以载入固定案例，练习核对试运行结果与评审条件。</p>
            {canEdit && <button type="button" className="settings-btn primary" onClick={actions.previewCandidate}>载入教学候选</button>}
          </div>
        )}
        <div className="settings-actions">
          <button
            type="button"
            className="settings-btn"
            onClick={() => {
              actions.closeSettings();
              actions.setContextTab("evolution");
            }}
          >
            在教学会话查看记录 <Icon name="arrow" size={11} />
          </button>
        </div>
      </Card>}

      <Card title="不可写面" description="RSI 不能修改这些对象。">
        <div className="settings-surface-list">
          {["claim", "evidence", "gate", "rubric", "export", "signature"].map((surface) => (
            <span key={surface}><Icon name="lock" size={11} />{surface}</span>
          ))}
        </div>
      </Card>
    </div>
  );
}

export function DataSettingsPage() {
  const tasks = useWorkspaceStore((state) => state.tasks);
  const archivedTaskIds = useWorkspaceStore((state) => state.archivedTaskIds);
  const plugins = useWorkspaceStore((state) => state.plugins);
  const actions = useWorkspaceStore((state) => state.actions);
  const storage = useFolderStorage();
  const importRef = useRef<HTMLInputElement>(null);
  const [storageBusy, setStorageBusy] = useState("");
  const [pendingReset, setPendingReset] = useState(false);
  const [pendingRestore, setPendingRestore] = useState<{
    source: "json" | "folder";
    label: string;
    snapshot: PersistedWorkspace;
  } | null>(null);
  const totalMessages = tasks.reduce((sum, task) => sum + task.messages.length, 0);
  const usageDays = tasks.reduce((sum, task) => sum + Object.keys(task.usageDays ?? {}).length, 0);
  const activeTaskCount = tasks.filter((task) => !archivedTaskIds.includes(task.id)).length;

  const chooseFolder = async () => {
    setStorageBusy("choose");
    try {
      const state = await folderStorage.choose();
      actions.notify(state === "existing" ? "发现已有备份，等待核对" : "已启用文件夹自动备份");
    } catch (error) {
      if (!(error instanceof DOMException && error.name === "AbortError")) {
        actions.notify(error instanceof Error ? error.message : "选择本地文件夹失败");
      }
    } finally {
      setStorageBusy("");
    }
  };

  const saveNow = async () => {
    setStorageBusy("save");
    try {
      const savedAt = await folderStorage.saveNow();
      actions.notify(savedAt ? "工作区已写入本地文件夹" : "没有可写入的数据，或文件夹权限已失效");
    } finally {
      setStorageBusy("");
    }
  };

  const stageRestore = (snapshot: unknown, source: "folder" | "json", label: string) => {
    if (!isSnapshot(snapshot)) {
      actions.notify("工作区文件格式不兼容，未恢复");
      return;
    }
    setPendingRestore({ source, label, snapshot });
  };

  const restore = async () => {
    setStorageBusy("restore");
    try {
      const snapshot = await folderStorage.restore();
      if (snapshot === null) {
        actions.notify("文件夹中没有 workspace.json");
        return;
      }
      stageRestore(snapshot, "folder", `${folderStorage.status.folderName}/${folderStorageFileName}`);
    } catch (error) {
      actions.notify(error instanceof SyntaxError ? "无法解析文件夹内的 workspace.json"
        : error instanceof Error ? error.message : "无法读取文件夹备份");
    } finally {
      setStorageBusy("");
    }
  };

  const importJson = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    event.target.value = "";
    if (!file) return;
    setStorageBusy("import");
    try {
      stageRestore(JSON.parse(await file.text()) as unknown, "json", file.name);
    } catch {
      actions.notify("无法读取所选文件，请检查工作区 JSON 格式");
    } finally {
      setStorageBusy("");
    }
  };

  const confirmRestore = async () => {
    if (!pendingRestore) return;
    const { snapshot, source } = pendingRestore;
    setStorageBusy("apply");
    try {
      const restored = actions.hydrateSnapshot(snapshot, false, "已恢复浏览器工作区");
      if (!restored) return;
      if (source === "json") await folderStorage.disconnect();
      setPendingRestore(null);
      if (source === "folder") folderStorage.resumeAfterRestore();
    } finally {
      setStorageBusy("");
    }
  };

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="DATA / STORAGE"
        title="数据与备份"
        description="会话保存在当前浏览器。可以启用文件夹备份，也可以导出或恢复完整的工作区 JSON。"
      />

      <Card
        title="存储位置"
        description="选择一个本地文件夹后，应用只写 workspace.json 与 storage.json，不扫描其他文件。"
      >
        <div className="storage-choice">
          <div className={`storage-option${storage.active ? "" : " is-on"}`}>
            <span className="storage-option-icon"><Icon name="database" size={15} /></span>
            <div><b>浏览器本地</b><small>localStorage · 默认 · 无权限弹窗</small></div>
            <span className="settings-state" data-state={storage.active ? "draft" : "ok"}>
              当前工作区
            </span>
          </div>
          <div className={`storage-option${storage.active ? " is-on" : ""}`}>
            <span className="storage-option-icon"><Icon name="folder" size={15} /></span>
            <div><b>本地文件夹</b><small>workspace.json · File System Access</small></div>
            <span className="settings-state" data-state={storage.active ? "ok" : storage.supported ? "draft" : "offline"}>
              {storage.active ? "自动备份" : storage.restoreRequired ? "等待核对" : storage.supported ? "可选" : "浏览器不支持"}
            </span>
          </div>
        </div>

        {storage.folderName ? (
          <div className="storage-kv">
            <div><span>文件夹</span><b>{storage.folderName || "已记录目录句柄"}</b></div>
            <div><span>工作区文件</span><b className="storage-path">{folderStorageFileName}</b></div>
            <div><span>本次连接写入</span><b>{storage.lastSavedAt ? storage.lastSavedAt.slice(0, 16).replace("T", " ") : "尚未写入"}</b></div>
          </div>
        ) : (
          <p className="settings-note">
            {storage.supported
              ? "选择空文件夹可启用自动备份。目录内已有备份时，先核对内容再决定是否恢复。"
              : "当前浏览器不支持文件夹直写。你仍可使用下方导出/导入 JSON。"}
          </p>
        )}

        {storage.error && <p className="storage-warning" role="alert">{storage.error}</p>}
        {!storage.active && storage.needsPermission && (
          <p className="storage-warning">文件夹权限需要重新确认。可点击「读取文件夹备份」核对内容。</p>
        )}
        {storage.restoreRequired && !storage.needsPermission && (
          <p className="storage-warning storage-review" role="status">文件夹备份等待核对，自动写入已暂停。</p>
        )}

        <div className="settings-actions storage-actions">
          {storage.supported && !storage.active && (
            <button type="button" className={`settings-btn${storage.folderName ? "" : " primary"}`} onClick={() => void chooseFolder()} disabled={Boolean(storageBusy)}>
              <Icon name="folder" size={12} />{storageBusy === "choose" ? "选择中…" : storage.folderName ? "选择其他文件夹" : "选择本地文件夹"}
            </button>
          )}
          {storage.folderName && (
            <button type="button" className="settings-btn primary" onClick={() => void restore()} disabled={Boolean(storageBusy)}>
              <Icon name="refresh" size={12} />{storageBusy === "restore" ? "读取中…" : "读取文件夹备份"}
            </button>
          )}
          {storage.active && (
            <button type="button" className="settings-btn" onClick={() => void saveNow()} disabled={Boolean(storageBusy)}>
              <Icon name="download" size={12} />{storageBusy === "save" ? "写入中…" : "立即保存到文件夹"}
            </button>
          )}
          {storage.folderName && (
            <button type="button" className="settings-btn" disabled={Boolean(storageBusy)} onClick={() => {
              setStorageBusy("disconnect");
              void folderStorage.disconnect().finally(() => setStorageBusy(""));
            }}>
              断开文件夹
            </button>
          )}
          <button type="button" className="settings-btn" onClick={() => importRef.current?.click()} disabled={Boolean(storageBusy)}>
            <Icon name="paperclip" size={12} />导入工作区 JSON
          </button>
        </div>

        <p className="settings-note">
          断开后可以继续使用浏览器工作区，磁盘上的备份会保留。
        </p>
        <input ref={importRef} type="file" accept="application/json,.json" className="folder-input storage-import" onChange={importJson} aria-hidden="true" tabIndex={-1} />
      </Card>

      <div className="settings-stat-row is-five">
        <div><b>{activeTaskCount}</b><span>活跃任务</span></div>
        <div><b>{archivedTaskIds.length}</b><span>已归档</span></div>
        <div><b>{totalMessages}</b><span>消息</span></div>
        <div><b>{usageDays}</b><span>用量日</span></div>
        <div><b>{plugins.length}</b><span>连接器</span></div>
      </div>

      <Card title="导出与重置" description="导出包含会话、证据引用、偏好与模型用量。">
        <div className="settings-actions">
          <button type="button" className="settings-btn primary" onClick={actions.exportWorkspace}>
            <Icon name="download" size={12} />导出工作区 JSON
          </button>
          <button
            type="button"
            className="settings-btn danger"
            onClick={() => setPendingReset(true)}
            disabled={Boolean(storageBusy)}
          >
            <Icon name="trash" size={12} />重置为示例
          </button>
        </div>
        <p className="settings-note">
          导出文件名形如 <code>research-agent-workspace-YYYY-MM-DD.json</code>；刷新不会上传任何内容。
        </p>
      </Card>

      <Card title="状态边界" description="存储位置的职责范围。">
        <div className="settings-boundary">
          <Icon name="shield" size={14} />
          <span>工作区快照包含会话、归档、偏好和产物引用。实验文件、证据原件和签署产物保存在各自的研究目录。</span>
        </div>
      </Card>
      <ConfirmDialog
        open={pendingReset}
        eyebrow="RESET / LOCAL"
        title="重置为示例？"
        body="浏览器里的会话、归档、记忆和设置将被替换为示例。文件夹自动备份会断开，已有磁盘备份会保留。"
        confirmLabel="重置"
        onConfirm={() => { setPendingReset(false); void actions.resetWorkspace(); }}
        onCancel={() => setPendingReset(false)}
      />
      <ConfirmDialog
        open={Boolean(pendingRestore)}
        title="替换浏览器工作区？"
        body={pendingRestore
          ? `用「${pendingRestore.label}」中的 ${pendingRestore.snapshot.tasks.length} 个会话，以及对应的归档和设置，替换当前工作区。可以先取消并导出当前工作区。 ${pendingRestore.source === "folder" ? "恢复后将启用该文件夹的自动备份。" : "当前连接的目录会断开，磁盘备份会保留。"}`
          : ""}
        confirmLabel={pendingRestore?.source === "folder" ? "恢复并启用备份" : "恢复工作区"}
        onConfirm={() => void confirmRestore()}
        onCancel={() => setPendingRestore(null)}
      />
    </div>
  );
}

export function GuideSettingsPage() {
  const actions = useWorkspaceStore((state) => state.actions);
  const teachingReady = useWorkspaceStore((state) => state.tasks.some(
    (item) => item.id === DEMO_STORYLINES.teaching.taskId && !item.runtime && item.replay?.basis === "demo"
  ));
  const task = useWorkspaceStore((state) => {
    const origin = state.ui.settingsOrigin;
    return origin.kind === "task" ? state.tasks.find((item) => item.id === origin.taskId) : undefined;
  });
  const draft = task?.conversationDraft && !task.runtime;
  const hasHistory = Boolean(task?.runtime || task?.replay);

  const startConversation = () => {
    actions.openWelcome(task?.workspaceId);
    actions.focusComposer();
  };

  const openFrontier = () => {
    if (draft) actions.closeSettings();
    else actions.openWelcome(task?.workspaceId);
    window.requestAnimationFrame(() => {
      const disclosure = document.querySelector<HTMLDetailsElement>("#frontier-workbench-disclosure");
      if (!disclosure) return;
      disclosure.open = true;
      disclosure.querySelector<HTMLElement>("summary")?.focus();
    });
  };

  const openRun = () => {
    actions.closeSettings();
    actions.setContextTab("run");
    window.requestAnimationFrame(() => document.getElementById("draft-research-brief")?.focus());
  };

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="SUPPORT / GUIDE"
        title="快速引导"
        description={runtimeAvailable
          ? "从对话提出研究问题，核对前沿来源与方法组合，再决定要运行哪一步。"
          : "从教学对话和四空间案例了解如何从来源走到研究产物。"}
      />
      <Card title={runtimeAvailable ? "研究会话" : "演练会话"}>
        <div className="settings-guide-list">
          <div className="settings-guide-step">
            <span className="guide-copy">
              <b>{runtimeAvailable ? "提出研究问题" : "试用对话"}</b>
              <small>{runtimeAvailable
                ? "在输入框说明关注的年份、关键词和领域，再补充待解决的问题。"
                : "在浏览器里试用消息、反馈和会话记录。"}</small>
            </span>
            <button type="button" className="settings-btn" onClick={startConversation}>打开欢迎页</button>
          </div>
          {runtimeAvailable ? (
            <div className="settings-guide-step">
              <span className="guide-copy">
                <b>核对前沿资料与候选</b>
                <small>按年份和关键词检索技术动态，也可以导入资料。选中的来源或候选可带回这条对话。</small>
              </span>
              <button type="button" className="settings-btn" onClick={openFrontier}>打开前沿资料评估</button>
            </div>
          ) : (
            <div className="settings-guide-step">
              <span className="guide-copy"><b>四空间案例</b><small>查看信号、问题、候选组合和写作骨架的对应关系。</small></span>
              <a className="settings-btn" href={siteHref("demo/autoresearch/")}>打开四空间案例</a>
            </div>
          )}
          {runtimeAvailable && task && !task.replay && (
            <div className="settings-guide-step">
              <span className="guide-copy">
                <b>{task.runtime ? "继续当前研究" : "确认研究输入"}</b>
                <small>{task.runtime
                  ? "查看同一会话的运行记录、当前停点和产物。"
                  : "检查研究说明、资料来源和运行设置，再选择是否提交。"}</small>
              </span>
              <button type="button" className="settings-btn" onClick={openRun}>
                {task.runtime ? "查看当前运行" : "核对运行设置"}
              </button>
            </div>
          )}
          {hasHistory && (
            <div className="settings-guide-step">
              <span className="guide-copy"><b>回查已有证据</b><small>从当前会话核对实验产物、证据引用和已有写作状态。人工确认可按记录给出的入口办理。</small></span>
              <button type="button" className="settings-btn" onClick={() => {
                actions.closeSettings();
                actions.setContextTab("evidence");
              }}>查看当前证据</button>
            </div>
          )}
        </div>
      </Card>

      <Card title="回放与工具">
        <div className="settings-guide-list">
          <div className="settings-guide-step">
            <span className="guide-copy"><b>教学流程回放</b><small>{teachingReady
              ? "看固定样例怎样走到实验、证据判定和人工停点。"
              : "当前工作区没有现成的教学会话。"}</small></span>
            <button type="button" className="settings-btn" disabled={!teachingReady} onClick={() => {
              actions.closeSettings();
              actions.startDemoPlayer("teaching");
            }}>切换并播放教学回放</button>
          </div>
          <div className="settings-guide-step">
            <span className="guide-copy"><b>技能目录</b><small>查看可用于当前工作台的检查与写作技能。</small></span>
            <button type="button" className="settings-btn" onClick={() => {
              actions.closeSettings();
              actions.openOverlay("skillsOpen");
            }}>打开 Skills</button>
          </div>
          <div className="settings-guide-step">
            <span className="guide-copy"><b>键盘操作</b><small>查看或修改工作台快捷键。</small></span>
            <button type="button" className="settings-btn" onClick={() => actions.setSettingsSection("shortcuts")}>打开快捷键</button>
          </div>
        </div>
      </Card>
    </div>
  );
}

/**
 * 方法模型（design/149）： ten governance slots × nine research methods, from
 * the method registry EXPORTED AS DATA (workspace export -> method-registry.json).
 * This page renders the 共性/差异 split the thesis asks for: the slots and their
 * governance never move; what changes per method is where it fits, which
 * protocol fields it must freeze, and what it cannot support.
 */
export function MethodModelSettingsPage() {
  const tasks = useWorkspaceStore((state) => state.tasks);
  const origin = useWorkspaceStore((state) => state.ui.settingsOrigin);
  const actions = useWorkspaceStore((state) => state.actions);
  const task = origin.kind === "task" ? tasks.find((item) => item.id === origin.taskId) : undefined;
  const draft = runtimeAvailable && task?.conversationDraft && !task.runtime ? task : undefined;
  const [registry, setRegistry] = useState<MethodRegistryData | null>(null);
  const [strategySpace, setStrategySpace] = useState<StrategySpaceData | null>(null);
  const [orchestration, setOrchestration] = useState<OrchestrationPlansData | null>(null);
  const [epistemics, setEpistemics] = useState<EpistemicsData | null>(null);
  const [securityProfiles, setSecurityProfiles] = useState<SecurityProfileData | null>(null);
  const [missing, setMissing] = useState(false);
  const [selected, setSelected] = useState<string | null>(draft?.draftMethodId ?? task?.methodId ?? null);
  const [draftMethod, setDraftMethod] = useState(draft?.draftMethodId ?? "");
  const [brief, setBrief] = useState(() => draft ? draftResearchBrief(draft) : task?.goal ?? "");
  const [recommendation, setRecommendation] = useState<MethodRecommendation | null>(null);
  // design/159: 任务卡矩阵视图 — the advisor's 阶段×方法 two-dimensional model
  // rendered as data (cross cells = 方法论约束下的阶段性任务 from stage_tasks).
  const [taskMatrixView, setTaskMatrixView] = useState(false);

  useEffect(() => {
    let cancelled = false;
    void loadMethodRegistry().then((data) => {
      if (cancelled) return;
      if (data) {
        setRegistry(data);
        setSelected((current) => current ?? data.methods[0]?.id ?? null);
      } else {
        setMissing(true);
      }
    });
    return () => {
      cancelled = true;
    };
  }, []);
  useEffect(() => {
    let cancelled = false;
    void loadStrategySpace().then((data) => {
      if (!cancelled) setStrategySpace(data);
    });
    void loadOrchestrationPlans().then((data) => {
      if (!cancelled) setOrchestration(data);
    });
    void loadEpistemics().then((data) => {
      if (!cancelled) setEpistemics(data);
    });
    void loadSecurityProfiles().then((data) => {
      if (!cancelled) setSecurityProfiles(data);
    });
    return () => {
      cancelled = true;
    };
  }, []);

  if (missing) {
    return (
      <div className="settings-section-body">
        <PageHead
          eyebrow="EVIDENCE / METHOD MODEL"
          title="方法模型"
          description="方法注册表快照缺失：运行 python -m research_agent workspace export 重新导出 method-registry.json。"
        />
      </div>
    );
  }
  if (!registry) {
    return (
      <div className="settings-section-body">
        <PageHead eyebrow="EVIDENCE / METHOD MODEL" title="方法模型" description="正在载入方法注册表…" />
      </div>
    );
  }

  const active = registry.methods.find((method) => method.id === selected) ?? registry.methods[0];
  // Cross-task comparison: the same governance slots instantiated by different
  // empirical tasks (design/150). Derived from each task's own fields.
  const compareRows = compareEmpiricalTasks(tasks, registry);
  const methodContrast = compareMethodProfiles(registry);
  // 标签化梳理 (design/155): the reproducible commonality/difference extraction.
  const tags = tagAnalysis(registry);
  const compositionList = registry.compositions ?? COMPOSITION_ORDER.map((id) => COMPOSITIONS[id]);
  const bringMethodToDraft = (id: string) => {
    if (!draft || !actions.setDraftMethod(draft.id, id)) return;
    actions.closeSettings();
    actions.setContextTab("run");
  };

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="EVIDENCE / METHOD MODEL"
        title="方法模型"
        description="核对研究方法安排的阶段、所需证据和结论适用范围。"
      />

      {securityProfiles && <Card title="安全测评领域 profile" description="授权、证据与报告契约；当前不开放攻击执行。">
        <div className="settings-actions">
          {Object.entries(securityProfiles.domains).map(([id, profile]) => (
            <div key={id} className="settings-card">
              <div className="settings-card-title">{profile.name_zh}</div>
              <p className="method-contrast-note">允许类别：{profile.allowed_categories.join(" / ")}</p>
              <p className="method-contrast-note">指标：{profile.metrics.join(" / ")}</p>
              <p className="method-contrast-note">报告：{profile.reporting_sections.join(" → ")}</p>
            </div>
          ))}
        </div>
        <p className="method-contrast-note">{securityProfiles.boundary}</p>
      </Card>}

      {draft && <Card title="当前研究草稿" description={draft.name}>
        <div className="settings-actions">
          <label className="settings-field">
            <span>准备采用的方法</span>
            <select value={draftMethod} onChange={(event) => {
              setDraftMethod(event.target.value);
              if (event.target.value) setSelected(event.target.value);
            }}>
              <option value="">未声明方法</option>
              {registry.methods.map(({ id, name_zh }) => <option value={id} key={id}>{name_zh}</option>)}
            </select>
          </label>
          <button type="button" className="settings-btn primary" onClick={() => bringMethodToDraft(draftMethod)}>
            带回草稿并核对运行
          </button>
        </div>
      </Card>}

      <div className="settings-card">
        <div className="settings-card-title">根据研究说明找候选方法</div>
        <p className="method-contrast-note" style={{ margin: "0 0 8px" }}>
          补充研究问题、数据来源、有无随机分组或对照。匹配结果会列出建议的方法、判断依据和拟走阶段。
        </p>
        <div className="method-recommend">
          <textarea
            value={brief}
            onChange={(event) => { setBrief(event.target.value); setRecommendation(null); }}
            aria-label="用于方法推荐的研究说明"
            placeholder="例：分析开源仓库的提交历史与缺陷修复，看是否更常触碰测试"
            rows={3}
          />
          <button
            type="button"
            className="control primary"
            disabled={!brief.trim()}
            onClick={() => {
              const result = recommendMethods(registry, brief);
              setRecommendation(result);
              if (result.proposed) setSelected(result.proposed);
            }}
          >
            推荐方法
          </button>
        </div>
        {recommendation ? (
          <div className="method-recommend-result">
            {recommendation.status === "ok" && recommendation.candidates.length ? (
              <p className="method-contrast-note">
                <b>建议：{recommendation.candidates[0].name_zh}</b>
                （score {recommendation.candidates[0].score}）——命中：
                {recommendation.candidates[0].matched.join(" / ")}。
                <br />
                阶段计划：{recommendation.candidates[0].plan.join(" → ")}。
                采用后可回到运行面板核对。运行中仍按 G1/G2 的要求确认。
              </p>
            ) : recommendation.status === "ambiguous" ? (
              <p className="method-contrast-note">
                <b>前两名同分，系统不替你选：</b>
                {recommendation.candidates.slice(0, 2).map((item) => `${item.name_zh}（${item.score}）`).join(" vs ")}。
                请补充“是否随机 / 有无对照 / 数据来源”后再试。
              </p>
            ) : (
              <p className="method-contrast-note">
                <b>信号不足，不做推荐。</b>请补充：研究问题、数据来源、是否有随机或对照、预期证据形态。
              </p>
            )}
            {recommendation.candidates.length > 1 ? (
              <div className="method-chips">
                {recommendation.candidates.slice(1).map((item) => (
                  <code key={item.id}>{item.name_zh} · {item.score}</code>
                ))}
              </div>
            ) : null}
            {draft && recommendation.proposed && <button type="button" className="settings-btn"
              onClick={() => bringMethodToDraft(recommendation.proposed ?? "")}>
              带回建议的方法
            </button>}
          </div>
        ) : null}
      </div>

      <div className="settings-callout">
        <b>注册表边界</b>
        <p>{registry.boundary}</p>
      </div>

      <div className="settings-card variance-card">
        <div className="settings-card-title">变与不变控制表</div>
        <p className="method-contrast-note" style={{ margin: "0 0 8px" }}>
          框架不是固定的，也不是无界的——每个维度由谁控制、能变到什么程度，都在这张表上。
          控制层级：治理语义（代码+SPEC，L3）→ 方法数据（注册表+租约，L2）→ 任务实例（runtime）。
        </p>
        <div className="variance-table">
          <div className="variance-head">
            <span>维度</span>
            <span className="is-fixed">不变（治理语义）</span>
            <span className="is-method">随方法变（注册表数据）</span>
            <span className="is-content">随内容变（任务实例）</span>
          </div>
          <div className="variance-row">
            <b>治理槽位与门</b>
            <span>槽位语义与门位置固定</span>
            <span>方法声明核心槽位（fit）</span>
            <span>实际走过的槽位</span>
          </div>
          <div className="variance-row">
            <b>证据形态</b>
            <span>可固定 / 可复算 / 可核查（抽象要求）</span>
            <span>RunCapsule、应答集、语料快照…（具体形态）</span>
            <span>本次执行的产物</span>
          </div>
          <div className="variance-row">
            <b>流程顺序</b>
            <span>端口依赖推导（拓扑）</span>
            <span>组合接线（验证式 / 探索式）</span>
            <span>实际执行记录</span>
          </div>
          <div className="variance-row">
            <b>主张</b>
            <span>claim 三元组（主张+依据+范围）</span>
            <span>cannot_support 能力边界</span>
            <span>本次的 statement 与范围</span>
          </div>
          <div className="variance-row">
            <b>自改进</b>
            <span>租约 + 门 + 人签（治理不变）</span>
            <span>方法/矩阵/组合的修订提案</span>
            <span>过程经验与教训</span>
          </div>
        </div>
        <small className="method-contrast-note">
          每格的控制者不同：治理语义由代码与 SPEC 强制（不可经前端修改）；
          方法数据经组合提案租约修订（L2）；任务实例由 runtime 产生（L1 只读投影）。
        </small>
      </div>

      <div className="settings-card essence-card">
        <div className="settings-card-title">研究的本质 · 原模型</div>
        <p className="essence-def">
          <b>研究是在公共可核查的约束下，把一个问题转成能判别候选答案的证据，再把证据转成经审查、带范围的主张，并积累进公共知识的循环。</b>
          方法的差异不在步骤多少，而在三个变量：证据<b>类型</b>、证据的<b>判别力</b>、主张的<b>有效范围</b>。
        </p>
        <div className="essence-triad">
          <div className="essence-layer">
            <b>主张层</b>
            <span>ClaimRecord：可检验的话 + 依据 + 范围</span>
          </div>
          <div className="essence-layer">
            <b>证据层</b>
            <span>RunCapsule + EA：受控条件下按方案生产、可复算的制品</span>
          </div>
          <div className="essence-layer">
            <b>审查层</b>
            <span>人工门 + 评审 + closure + lineage：组织化怀疑的制度化</span>
          </div>
        </div>
        <table className="essence-map">
          <thead>
            <tr><th>原模型要素</th><th>系统对象</th></tr>
          </thead>
          <tbody>
            <tr><td>问题</td><td>S0 研究问题 · S1 子查询 · coverage gap</td></tr>
            <tr><td>已知（文献）</td><td>文献台账 · 跨来源综合矩阵</td></tr>
            <tr><td>猜想（假设）</td><td>候选假设 CAND/IDEA —— 不是 claim</td></tr>
            <tr><td>方案（判别设计）</td><td>冻结协议 protocol sha256 · 设计审计</td></tr>
            <tr><td>证据</td><td>RunCapsule · EA（immutable）</td></tr>
            <tr><td>推断</td><td>判定/统计（分层、置换） · run contract 边界</td></tr>
            <tr><td>主张</td><td>ClaimRecord（statement + scope + refs）</td></tr>
            <tr><td>审查</td><td>人工门 · 评审包 · closure · lineage</td></tr>
            <tr><td>积累</td><td>记忆/经验 · 自改进候选（知识增量 roadmap）</td></tr>
          </tbody>
        </table>
        <small className="essence-basis">
          依据：Popper《科学发现的逻辑》（可否证性）；Merton 1942（organized skepticism）；
          Longino 1990《Science as Social Knowledge》（客观性 = 批判性 discourse）；
          Creswell《Research Design》（研究设计要素框架）；Easterbrook et al. 2008（按问题选择实证方法，证据类型差异）。
        </small>
      </div>

      <div className="settings-card">
        <div className="settings-card-title">研究方法 × 效力类型（变的部分也有依据）</div>
        <p className="method-contrast-note" style={{ margin: "0 0 8px" }}>
          不变的是“每个主张都要声明效力范围”；可变的是<b>买哪种效力</b>。下表每一行来自该方法的方法论文献，
          不是按经验分配——受控实验买内部效度，案例研究买可转移性，DSR 买效用，ML 迭代买判别力。
        </p>
        <table className="essence-map">
          <thead>
            <tr>
              <th>方法</th>
              <th>效力主类型</th>
              <th>证据形态</th>
              <th>停止规则</th>
              <th>组合</th>
            </tr>
          </thead>
          <tbody>
            {registry.methods.map((method) => (
              <tr key={method.id}>
                <td>{method.name_zh}</td>
                <td>
                  {validityName(registry, method.validity_focus?.primary)}
                  {method.validity_focus?.secondary?.length ? (
                    <small className="validity-secondary">
                      {" "}+ {method.validity_focus.secondary.map((key) => validityName(registry, key)).join(" / ")}
                    </small>
                  ) : null}
                </td>
                <td>{evidenceProfileFor(method.id)?.artifactForm ?? "—"}</td>
                <td>{iterationLabel(method.iteration_rule?.kind)}</td>
                <td>
                  {registry.compositions?.find((item) => item.id === method.composition_id)?.label
                    ?? method.composition_id
                    ?? "—"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <small className="essence-basis">
          效力词表：{registry.validity_vocabulary?.map((entry) => entry.name_zh).join(" / ") ?? "—"}。
          “判别力”是 ESE 工程实验的扩展，不属于 Cook &amp; Campbell 四分。
        </small>
        {registry.not_research?.length ? (
          <p className="method-contrast-note">
            <b>边界（不算完整研究）</b>：
            {registry.not_research.map((entry) => `「${entry.label}」缺 ${entry.missing}`).join("；")}。
          </p>
        ) : null}
      </div>

      <div className="settings-card">
        <div className="settings-card-title">共性槽位（治理不变）</div>
        <div className="method-slots">
          {registry.stages.map((slot) => {
            const node = ELEMENTS.find((item) => item.id === slot.id);
            return (
              <span className="method-slot" key={slot.id} title={node?.goal ?? slot.name}>
                <b>{slot.id}</b>
                <span>{slot.name}</span>
                {node?.goal && <small className="method-slot-goal">{node.goal}</small>}
              </span>
            );
          })}
        </div>
      </div>

      <div className="settings-card">
        <div className="settings-card-title">要素组合 · 端口与接线（变与不变的呈现）</div>
        <p className="method-contrast-note" style={{ margin: "0 0 8px" }}>
          元模型是<b>要素与端口</b>（每个要素消费什么、产出什么），方法是<b>接线方式</b>。
          验证式与探索式共享同一组治理要素与门；差异只在接线——方案的输入端口不同，
          产出也随之不同（判别式协议 vs 数据收集协议），假设的位置随接线移动。
          非法接线（如探索式里让方案消费尚不存在的假设）会被端口校验拒绝。
        </p>
        <div className="composition-grid">
          {compositionList.map((composition) => {
            const violations = validateComposition(composition as Parameters<typeof validateComposition>[0]);
            const other = compositionList.find((item) => item.id !== composition.id);
            // Mark the first position where the two wirings actually diverge, not a
            // fixed element: the difference is the order, not the element itself.
            const divergenceIndex = other
              ? composition.wiring.findIndex(
                  (step, index) => other.wiring[index]?.element !== step.element
                )
              : -1;
            return (
              <div className="composition-col" key={composition.id}>
                <div className="composition-head">
                  <b>{composition.label}</b>
                  <span>{composition.sub}</span>
                </div>
                <ol className="composition-wiring">
                  {composition.wiring.map((step, index) => {
                    const isDiverge = index === divergenceIndex;
                    return (
                      <li
                        key={`${composition.id}-${step.element}-${index}`}
                        className={`composition-step${isDiverge ? " is-diverge" : ""}`}
                      >
                        <b>{step.element}</b>
                        <small>{step.consumes ? `消费 ${step.consumes}` : "入口"}</small>
                        {step.rationale ? (
                          <small className="composition-rationale">{step.rationale}</small>
                        ) : null}
                      </li>
                    );
                  })}
                </ol>
                <small className={`composition-valid${violations.length ? " is-bad" : ""}`}>
                  {violations.length
                    ? `非法接线：${violations[0].message}`
                    : "✓ 端口校验通过：每步的输入都被上游产出满足"}
                </small>
              </div>
            );
          })}
        </div>
        <p className="method-contrast-note">
          自改进的组合化方向：智能体可提出新的接线（组合提案），必须通过同样的端口校验与治理门，租约由人授予——
          内部编排可变，用户面与治理语义不变。
        </p>
      </div>

      <div className="settings-card">
        <div className="settings-card-title">要素组合视图 · 顺序由依赖推导</div>
        <p className="method-contrast-note" style={{ margin: "0 0 8px" }}>
          流程顺序不是经验预设：每个治理要素声明它<b>消费</b>什么、<b>产出</b>什么，顺序是这张依赖图的拓扑序。
          调换两个要素（如「问题与假设」与「研究方案」）会改变输入输出关系——所以顺序是被推导的，也是可按方法组合的。
        </p>
        <ol className="element-chain">
          {ELEMENTS.map((node) => (
            <li
              key={node.id}
              className={`element-node${isHumanElement(node) ? " is-human" : ""}`}
              id={`element-${node.id}`}
            >
              <div className="element-node-head">
                <b>{node.id}</b>
                <span className="element-name">{node.element}</span>
                {isHumanElement(node) && <span className="element-human-tag">人</span>}
              </div>
              <span className="element-goal"><i>目标</i>{node.goal}</span>
              {node.consumes.length > 0 && (
                <div className="element-consumes">
                  {node.consumes.map((edge) => (
                    <div className="element-edge" key={`${edge.from}-${edge.what}`}>
                      <i>← {edge.from}</i>
                      <span>{edge.what}</span>
                      <small>{edge.source}</small>
                    </div>
                  ))}
                </div>
              )}
              <div className="element-produces">
                {node.produces.map((product) => (
                  <code key={product}>{product}</code>
                ))}
              </div>
            </li>
          ))}
        </ol>
        <p className="method-contrast-note">
          边上的每条输入都标注后端出处（SPEC / 模块不变式）；要素的粒度与组合方式即「变与不变」中的不变层——
          治理语义不变，方法组合可变。
        </p>
      </div>

      <div className="settings-card">
        <div className="settings-card-title">
          方法 × 槽位矩阵（差异）
          <span className="matrix-view-switch" role="group" aria-label="矩阵视图切换">
            <button
              type="button"
              className={`matrix-view-btn${!taskMatrixView ? " is-on" : ""}`}
              onClick={() => setTaskMatrixView(false)}
            >
              适配点阵
            </button>
            <button
              type="button"
              className={`matrix-view-btn${taskMatrixView ? " is-on" : ""}`}
              onClick={() => setTaskMatrixView(true)}
              title="交叉格 = 方法论约束下的阶段性任务卡（stage_tasks）"
            >
              任务卡
            </button>
          </span>
        </div>
        <p className="method-contrast-note" style={{ margin: "0 0 7px" }}>
          二维模型：行 = <b>研究阶段</b>（治理不变），列 = <b>研究方法</b>（数据声明）；
          交叉点 = 方法论约束下的阶段性任务。一个任务 = 选一列方法，按行走有效格——
          流程不是固定的链，而是这张矩阵上的走法。
        </p>
        <div className="method-matrix" role="table" aria-label="方法与槽位的适配矩阵">
          <div className="method-matrix-row method-matrix-head">
            <span className="method-matrix-name">方法</span>
            {registry.stages.map((slot) => (
              <span key={slot.id} className="method-matrix-cell" title={slot.name}>
                {slot.id}
              </span>
            ))}
          </div>
          {registry.methods.map((method) => {
            const fit = fitMap(method);
            return (
              <button
                type="button"
                key={method.id}
                className={`method-matrix-row${selected === method.id ? " is-on" : ""}`}
                aria-pressed={selected === method.id}
                onClick={() => setSelected(method.id)}
                title={`${method.name_zh}（${method.name_en}）`}
              >
                <span className="method-matrix-name">{method.name_zh}</span>
                {registry.stages.map((slot) => {
                  const taskText = taskMatrixView ? (method.stage_tasks?.[slot.id] ?? "") : "";
                  const cellClass = taskMatrixView
                    ? `method-matrix-cell method-matrix-cell-task${taskText ? " has-task" : ""}${fit[slot.id] ? " is-fit" : ""}`
                    : `method-matrix-cell${fit[slot.id] ? " is-fit" : ""}`;
                  return (
                    <span
                      key={slot.id}
                      className={cellClass}
                      title={taskMatrixView && taskText ? taskText : fit[slot.id] ? "核心槽位" : "非核心槽位"}
                    >
                      {taskMatrixView ? (taskText ? taskText.slice(0, 46) : "—") : fit[slot.id] ? "●" : "·"}
                    </span>
                  );
                })}
              </button>
            );
          })}
        </div>
        <small className="method-contrast-note">
          任务卡文本逐字来自注册表 stage_tasks（advisor 待办"标签化梳理"的落点之一）；
          自改进的层级：改 skill = 微观，修订本矩阵交叉点 = <b>流程级</b>（须走组合提案租约）。
        </small>
      </div>

      {tags.length > 0 && (
        <div className="settings-card">
          <div className="settings-card-title">标签 × 方法（共性与差异的可复现提取）</div>
          {[{ group: "common" as const, label: "共性（≥3 方法）" }, { group: "partial" as const, label: "部分共性（2 方法）" }, { group: "difference" as const, label: "本质差异（单方法独有）" }].map(
            ({ group, label }) => {
              const rows = tags.filter((row) => row.group === group);
              if (!rows.length) return null;
              return (
                <div className="tag-group" key={group}>
                  <div className="tag-group-title">{label}</div>
                  {rows.map((row) => (
                    <div className="tag-row" key={row.tag}>
                      <b>{row.tag}</b>
                      <span className="tag-row-def">{row.definition}</span>
                      <div className="tag-row-methods">
                        {row.methods.map((methodId) => {
                          const method = registry.methods.find((item) => item.id === methodId);
                          return <code key={methodId}>{method?.name_zh ?? methodId}</code>;
                        })}
                      </div>
                      <small>依据：{row.basis}</small>
                    </div>
                  ))}
                </div>
              );
            }
          )}
          <p className="method-contrast-note">
            标签来自各方法已注册的协议字段、检查项与任务卡——共性/差异的提取是数据计算，不再凭直觉。
          </p>
        </div>
      )}

      {active && (
        <div className="settings-card">
          <div className="settings-card-title">
            {active.name_zh} <small>{active.name_en}</small>
          </div>
          <div className="method-detail-grid">
            <div>
              <b>输入（该方法消费什么）</b>
              <div className="method-chips">
                {(active.inputs ?? []).map((input) => (
                  <code key={input}>{input}</code>
                ))}
              </div>
            </div>
            <div>
              <b>证据源（证据从哪里来）</b>
              <div className="method-chips">
                {(active.evidence_sources ?? []).map((source) => (
                  <code key={source}>{source}</code>
                ))}
              </div>
            </div>
            <div>
              <b>评估维度（维度 + 文献依据）</b>
              <div className="method-dims">
                {(active.evaluation_dimensions ?? []).map((dim) => (
                  <div className="method-dim" key={dim.dimension}>
                    <span>{dim.dimension}</span>
                    <small>{dim.basis}</small>
                  </div>
                ))}
              </div>
            </div>
            <div>
              <b>须冻结的协议字段</b>
              <div className="method-chips">
                {active.protocol_fields.map((field) => (
                  <code key={field}>{field}</code>
                ))}
              </div>
            </div>
            <div>
              <b>产物</b>
              <div className="method-chips">
                {active.artifacts.map((artifact) => (
                  <code key={artifact}>{artifact}</code>
                ))}
              </div>
            </div>
            <div>
              <b>检查（blocker {blockerCount(active)}/{active.checks.length}）</b>
              <div className="method-chips">
                {active.checks.map((check) => (
                  <code key={check.id} className={check.severity === "blocker" ? " is-blocker" : ""}>
                    {check.id}
                  </code>
                ))}
              </div>
            </div>
            <div>
              <b>证据类型与效力</b>
              <p className="method-evidence-kind">{evidenceProfileFor(active.id)?.kind ?? "—"}</p>
              <p className="method-artifact-form">
                <i>S5 证据形态：</i>{evidenceProfileFor(active.id)?.artifactForm ?? "—"}
              </p>
              <p className="method-artifact-form">
                <i>效力主类型：</i>{validityName(registry, active.validity_focus?.primary)}
                {active.validity_focus?.secondary?.length
                  ? `（次：${active.validity_focus.secondary.map((key) => validityName(registry, key)).join(" / ")}）`
                  : ""}
              </p>
              <p className="method-artifact-form">
                <i>停止规则：</i>{iterationLabel(active.iteration_rule?.kind)} —— {active.iteration_rule?.detail ?? "—"}
              </p>
              <small className="method-evidence-basis">{evidenceProfileFor(active.id)?.basis ?? ""}</small>
            </div>
            <div className="method-epistemics-block">
              <b>认识论：什么算证据、允许怎么推论</b>
              {epistemics?.methods[active.id] ? (
                <>
                  <p className="method-evidence-kind">
                    {epistemics.methods[active.id].evidence_form.label}
                    <span className="method-epi-rule">
                      推论规则：<code>{epistemics.methods[active.id].inference_rule}</code>
                    </span>
                  </p>
                  <p className="method-artifact-form">
                    <i>可固定为：</i>{epistemics.methods[active.id].evidence_form.hashable}
                  </p>
                  <p className="method-artifact-form">
                    <i>规则：</i>{epistemics.methods[active.id].rule_detail}
                  </p>
                  {epistemics.methods[active.id].constraints.map((constraint) => (
                    <div key={constraint.id} className="method-epi-constraint">
                      <span className="method-strategy-stage">{constraint.stage}</span>
                      <b>{constraint.id}</b> — {constraint.constraint}
                      <small>出处：{constraint.citation}</small>
                    </div>
                  ))}
                </>
              ) : (
                <small className="method-evidence-basis">
                  认识论快照缺失：运行 python -m research_agent workspace export 重新导出
                  method-epistemics.json。
                </small>
              )}
            </div>
            <div className="method-orchestration-block">
              <b>编排契约（元模型推导）</b>
              {orchestration?.plans[active.id] ? (
                <>
                  <p className="method-strategy-note">
                    实际顺序：
                    {orchestration.plans[active.id].order.map((element, index) => (
                      <span key={element}>
                        {index > 0 ? " → " : ""}
                        <code>{element}</code>
                      </span>
                    ))}
                    {orchestration.plans[active.id].order.join("") !==
                    orchestration.plans[active.id].full_order.join("") ? (
                      <small className="method-orchestration-gap">
                        （完整接线还含 {orchestration.plans[active.id].full_order
                          .filter((element) => !orchestration.plans[active.id].order.includes(element))
                          .join(" / ")}，本方法不覆盖）
                      </small>
                    ) : null}
                  </p>
                  {orchestration.plans[active.id].contracts
                    .filter((contract) => contract.covered)
                    .map((contract) => (
                      <div key={contract.stage} className="method-contract-row">
                        <span className="method-strategy-stage">{contract.stage}</span>
                        <b>{contract.element}</b>
                        {contract.role ? (
                          <code className="is-role">{contract.role}</code>
                        ) : null}
                        <em className={contract.human ? "is-human" : "is-agent"}>
                          {contract.executor === "human" ? "人" : contract.human ? "agent+人签" : "agent"}
                        </em>
                        {contract.human_sign ? (
                          <code className="is-gate">{contract.human_sign}</code>
                        ) : contract.gate ? (
                          <code className="is-gate">{contract.gate}</code>
                        ) : null}
                        <small>
                          入：{contract.requires.join(" / ") || "—"} · 出：
                          {contract.produces.join(" / ") || "—"}
                          {contract.agent_module ? ` · 实现：${contract.agent_module}` : ""}
                          {contract.tasks ? ` · ${contract.tasks}` : ""}
                        </small>
                      </div>
                    ))}
                  <small className="method-evidence-basis">
                    顺序由元素端口依赖拓扑推导，不由数组位置决定；门与角色来自元模型，不随方法变化。
                  </small>
                </>
              ) : (
                <small className="method-evidence-basis">
                  编排计划快照缺失：运行 python -m research_agent workspace export 重新导出
                  orchestration-plans.json。
                </small>
              )}
            </div>
            <div className="method-strategy-block">
              <b>护栏 / 可优化空间</b>
              {strategySpace?.methods[active.id]?.status === "modeled" ? (
                <>
                  <p className="method-strategy-note">
                    硬性约束（AI 不可改）：
                    {strategySpace.methods[active.id].hard_constraints.map((guard) => (
                      <code key={guard}>{guard}</code>
                    ))}
                  </p>
                  {strategySpace.methods[active.id].choice_points.map((point) => (
                    <div key={point.id} className="method-strategy-point">
                      <span className="method-strategy-stage">{point.stage}</span>
                      <b>{point.id}</b> — {point.description}
                      <div className="method-chips">
                        {point.options.map((option) => (
                          <code key={String(option)}>{String(option)}</code>
                        ))}
                      </div>
                      <small>guard：{point.guard.join(" / ")} · 判定：{point.evidence_of_effect}</small>
                    </div>
                  ))}
                  <small className="method-evidence-basis">{strategySpace.methods[active.id].boundary}</small>
                </>
              ) : (
                <small className="method-evidence-basis">
                  该方法尚未形式化建模可优化空间（只列护栏）；不据此处声称流程级自改进可用。
                </small>
              )}
            </div>
            <div>
              <b>对智能体设计的含义（Prompt 与基线）</b>
              <p className="method-design-baseline">
                <i>基线策略：</i>{evidenceProfileFor(active.id)?.baselinePolicy ?? "—"}
              </p>
              <p className="method-design-prompt">
                <i>Prompt 纪律：</i>不得宣称——
                {active.cannot_support.map((limit) => (
                  <code key={limit}>{limit}</code>
                ))}
              </p>
              <small>
                推导自该方法的证据类型与能力边界（cannot_support 逐字）；方法差异直接指导
                智能体 Prompt 与基线对比（研讨纪要）。
              </small>
            </div>
            <div>
              <b>不能支持（能力边界）</b>
              <ul className="method-limits">
                {active.cannot_support.map((limit) => (
                  <li key={limit}>{limit}</li>
                ))}
              </ul>
            </div>
            {active.guidelines && active.guidelines.length > 0 && (
              <div>
                <b>方法学依据</b>
                <ul className="method-limits">
                  {active.guidelines.map((guideline) => (
                    <li key={guideline.key}>{guideline.citation}</li>
                  ))}
                </ul>
              </div>
            )}
            {(active.tags ?? []).length > 0 && (
              <div>
                <b>标签（来自标签化梳理）</b>
                <div className="method-chips">
                  {(active.tags ?? []).map((tag) => (
                    <code key={tag}>{tag}</code>
                  ))}
                </div>
              </div>
            )}
            {active.stage_tasks && Object.keys(active.stage_tasks).length > 0 && (
              <div>
                <b>槽位任务卡（每槽位该做什么）</b>
                <div className="method-stage-tasks">
                  {Object.entries(active.stage_tasks).map(([slot, text]) => (
                    <div className="method-stage-task" key={slot}>
                      <b>{slot}</b>
                      <span>{text}</span>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {selected && (() => {
        const activeMethod = registry.methods.find((method) => method.id === selected);
        const plan = activeMethod ? stagePlanFor(activeMethod, registry) : null;
        if (!plan) return null;
        return (
          <div className="settings-card">
            <div className="settings-card-title">解析后的阶段计划 · {plan.label}</div>
            <p className="method-contrast-note" style={{ margin: "0 0 8px" }}>
              该方法实例化的组合接线，按治理槽位展开——<b>不同方法的计划顺序不同</b>，这就是「不是固定流程」的数据形态。
            </p>
            <ol className="method-plan">
              {plan.stages.map((step) => (
                <li key={step.slot} className={`method-plan-step${step.uncovered ? " is-uncovered" : ""}`}>
                  <b>{step.slot}</b>
                  <span>{step.task || "（无任务卡）"}</span>
                  {step.uncovered && <small>组合未编排 · 规范序补入</small>}
                </li>
              ))}
            </ol>
            <small className="method-contrast-note">
              执行器消费此计划仍为 roadmap（design/156 §4）；当前计划已通过端口校验。
            </small>
          </div>
        );
      })()}

      {methodContrast.length > 0 && (
        <div className="settings-card">
          <div className="settings-card-title">协议字段对比 · 两种实证方法</div>
          <div className="method-contrast">
            {methodContrast.map((method) => (
              <div className="method-contrast-col" key={method.id}>
                <b>{method.nameZh}</b>
                <div className="method-chips">
                  {method.protocolFields.map((field) => (
                    <code key={field}>{field}</code>
                  ))}
                </div>
                <small>blocker 检查：{method.blockers.join(" · ")}</small>
              </div>
            ))}
          </div>
          <p className="method-contrast-note">
            同一治理骨架：两边的差异只在「冻结什么、怎么检验」——执行、判定、签署的槽位与门完全复用。
          </p>
        </div>
      )}

      {compareRows.length > 0 && (
        <div className="settings-card">
          <div className="settings-card-title">实证任务对比 · 同一治理骨架，不同实例化</div>
          <div className="task-compare" role="table" aria-label="实证任务对比">
            <div className="task-compare-row task-compare-head">
              <span>维度</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>{row.name}</span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>方法 profile</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>{row.method?.name_zh ?? "—"}</span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>证据源</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>{row.dataset ?? "—"}</span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>主指标</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>{row.metric ?? "—"}</span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>seeds</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>{row.seeds ?? "—"}</span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>基线策略</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>{row.baseline ?? "—"}</span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>断言（claim）</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>
                  {row.claim ? (
                    <>
                      <b>{row.claim.id} · {row.claim.badge}</b>
                      <small>{row.claim.text}</small>
                      <small>范围：{row.claim.scope}</small>
                    </>
                  ) : (
                    "—"
                  )}
                </span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>已走槽位</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>{row.stagesWalked.join(" → ")}</span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>开着的人工门</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>{row.openGates.length ? row.openGates.join(" / ") : "无"}</span>
              ))}
            </div>
            <div className="task-compare-row">
              <span>标签差异（单方法独有）</span>
              {compareRows.map((row) => (
                <span key={row.taskId}>
                  {row.uniqueTags.length ? (
                    row.uniqueTags.map((tag) => <code key={tag}>{tag}</code>)
                  ) : (
                    "—"
                  )}
                </span>
              ))}
            </div>
          </div>
          <p className="method-contrast-note">
            对比派生自各任务自身字段与转录；运行时任务应由任务元数据携带 method_id 后进入同一张表。
          </p>
        </div>
      )}
    </div>
  );
}

export function AboutSettingsPage() {
  const [runtime, setRuntime] = useState<"checking" | "connected" | "offline" | "static">(
    "checking"
  );
  useEffect(() => {
    if (__STATIC_ONLY__) {
      setRuntime("static");
      return;
    }
    let cancelled = false;
    probeRuntime()
      .then(() => {
        if (!cancelled) setRuntime("connected");
      })
      .catch(() => {
        if (!cancelled) setRuntime("offline");
      });
    return () => {
      cancelled = true;
    };
  }, []);
  const runtimeLabel =
    runtime === "connected"
      ? "已连接本地运行服务"
      : runtime === "static"
        ? "静态演示"
        : runtime === "checking"
          ? "正在检测"
          : "运行服务未连接";

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="ABOUT"
        title="关于与边界"
        description="Research Agent · 证据闭合的对话式科研工作台。"
      />

      <Card title="版本与连接">
        <div className="settings-kv-list">
          <div><span>工作台版本</span><b>v{APP_VERSION}</b></div>
          <div><span>会话存储</span><b>当前浏览器</b></div>
          <div><span>运行服务</span><b role="status">{runtimeLabel}</b></div>
        </div>
      </Card>

      <Card title="相关入口">
        <div className="settings-link-grid">
          <a href={siteHref("models/")} target="_blank" rel="noopener noreferrer">
            <Icon name="cpu" size={14} />
            <span><b>模型接入</b><small>供应商、模型档案和阶段绑定</small></span>
            <Icon name="external" size={11} />
          </a>
          <a href={siteHref("live/")} target="_blank" rel="noopener noreferrer">
            <Icon name="play" size={14} />
            <span><b>运行控制台</b><small>连接状态、运行事件和产物</small></span>
            <Icon name="external" size={11} />
          </a>
          <a href={siteHref("demo/")} target="_blank" rel="noopener noreferrer">
            <Icon name="clock" size={14} />
            <span><b>研究运行回放</b><small>从研究输入追踪到产物</small></span>
            <Icon name="external" size={11} />
          </a>
        </div>
      </Card>
      <Card title="研究记录与签核">
        <ul className="settings-boundary-list">
          <li>研究结果从运行产物核验，人工签核在终端完成。</li>
          <li>{__STATIC_ONLY__ ? "静态演示可查看固定案例与已有运行回放。" : "模型档案、阶段绑定和会话密钥状态可在「模型设置」核对。"}</li>
        </ul>
      </Card>
    </div>
  );
}
