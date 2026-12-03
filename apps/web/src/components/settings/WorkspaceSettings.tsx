import { useCallback, useEffect, useMemo, useState } from "react";
import {
  createRuntimeArchive,
  createRuntimeMemory,
  deleteRuntimeArchive,
  deleteRuntimeMemory,
  loadAgents,
  loadCommands,
  loadRunArtifacts,
  loadRuns,
  loadRuntimeArchive,
  loadRuntimeMemory,
  loadSigners,
  probeRuntime,
  runtimeBaseLabel,
  runtimeUrl
} from "../../adapters/runtimeApi";
import type {
  AgentRegistrySnapshot,
  CommandCatalogSnapshot,
  RunArtifact,
  RunJob,
  RuntimeArchiveSnapshot,
  RuntimeHealth,
  RuntimeMemorySnapshot,
  SignerSnapshot,
  SnapshotResult
} from "../../adapters/runtimeApi";
import { describeRuntimeError, runtimeAvailable } from "../../domain/capabilities";
import { SHORTCUT_ACTIONS, formatShortcutLabel } from "../../domain/shortcuts";
import type { MemoryKind } from "../../domain/types";
import { useWorkspaceStore } from "../../state/workspaceStore";
import { ConfirmDialog } from "../ConfirmDialog";
import { Icon } from "../Icon";
import { SourcePill } from "../SourcePill";
import { AgentManagement } from "./AgentManagement";
import { OrchestrationOverview } from "./OrchestrationOverview";
import { Card, PageHead } from "./SettingsSections";

const MEMORY_KINDS: Array<{ id: MemoryKind; label: string }> = [
  { id: "decision", label: "决策" },
  { id: "preference", label: "偏好" },
  { id: "constraint", label: "约束" },
  { id: "note", label: "笔记" }
];

function isDemoMemory(entry: { id: string; source: string }): boolean {
  return entry.id.startsWith("mem-seed-") || entry.source.startsWith("demo-task:");
}

const SAFETY_LABEL = {
  read_only: "只读",
  local_write: "本地写入",
  network_opt_in: "显式联网",
  human_gate: "人工门",
  catalog_only: "未分类"
} as const;

function shortTime(value: string): string {
  return value ? value.slice(0, 16).replace("T", " ") : "—";
}

function useAgentsResource() {
  const [state, setState] = useState<{
    loading: boolean;
    result: SnapshotResult<AgentRegistrySnapshot> | null;
    error: string;
  }>({ loading: true, result: null, error: "" });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState((current) => ({ ...current, loading: true, error: "" }));
    loadAgents()
      .then((result) => {
        if (!cancelled) setState({ loading: false, result, error: "" });
      })
      .catch((error: unknown) => {
        if (!cancelled) setState({ loading: false, result: null, error: String(error) });
      });
    return () => {
      cancelled = true;
    };
  }, [tick]);

  return { ...state, reload: () => setTick((value) => value + 1) };
}

function useCommandsResource() {
  const [state, setState] = useState<{
    loading: boolean;
    result: SnapshotResult<CommandCatalogSnapshot> | null;
    error: string;
  }>({ loading: true, result: null, error: "" });
  const [tick, setTick] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setState((current) => ({ ...current, loading: true, error: "" }));
    loadCommands()
      .then((result) => {
        if (!cancelled) setState({ loading: false, result, error: "" });
      })
      .catch((error: unknown) => {
        if (!cancelled) setState({ loading: false, result: null, error: String(error) });
      });
    return () => {
      cancelled = true;
    };
  }, [tick]);

  return { ...state, reload: () => setTick((value) => value + 1) };
}

const SPEC_SOURCE_LABELS = { snapshot: "SPEC SNAPSHOT" };

function SourceBadge({ source }: { source: "runtime" | "snapshot" | null }) {
  return (
    <SourcePill
      source={source}
      labels={SPEC_SOURCE_LABELS}
      emptyLabel="STATIC · NO SNAPSHOT"
    />
  );
}

export function MemorySettingsPage() {
  const memory = useWorkspaceStore((state) => state.memory);
  const task = useWorkspaceStore((state) => state.ui.settingsOrigin.kind === "task"
    ? state.tasks.find((entry) => entry.id === state.ui.settingsOrigin.taskId) : undefined);
  const actions = useWorkspaceStore((state) => state.actions);
  const [text, setText] = useState("");
  const [kind, setKind] = useState<MemoryKind>("note");
  const [scope, setScope] = useState("workspace");
  const [syncBusy, setSyncBusy] = useState(false);
  const [remote, setRemote] = useState<RuntimeMemorySnapshot | null>(null);
  const [remoteError, setRemoteError] = useState("");
  const [syncError, setSyncError] = useState("");
  const [remoteLoading, setRemoteLoading] = useState(runtimeAvailable);
  const unsynced = memory.filter((entry) => !entry.syncedAt && !isDemoMemory(entry));

  const candidates = task?.evidence.filter((item) => item.text.trim() &&
    (item.kind === "claim" || item.kind === "hypothesis" || item.kind === "gap")).slice(0, 8) ?? [];
  const recorded = task?.runtime ? task.runtime.source !== "fixture" : task?.replay?.basis === "real";
  const taskSource = task ? `${recorded ? "task" : "demo-task"}:${task.name}`.slice(0, 120) : "";

  const refreshRemote = useCallback(async () => {
    setRemoteLoading(true);
    try {
      setRemote(await loadRuntimeMemory());
      setRemoteError("");
    } catch (error: unknown) {
      setRemoteError(describeRuntimeError(error, "读取运行服务记忆失败"));
    } finally {
      setRemoteLoading(false);
    }
  }, []);

  useEffect(() => {
    if (runtimeAvailable) void refreshRemote();
  }, [refreshRemote]);

  const add = () => {
    if (!text.trim()) return;
    actions.addMemory({ text, kind, scope, source: "user" });
    setText("");
  };

  const sync = async () => {
    if (!runtimeAvailable || syncBusy || !unsynced.length) return;
    setSyncBusy(true);
    setSyncError("");
    let accepted = 0;
    try {
      for (const entry of unsynced) {
        await createRuntimeMemory({
          text: entry.text,
          kind: entry.kind,
          scope: entry.scope,
          source: entry.source
        });
        actions.markMemorySynced([entry.id]);
        accepted++;
      }
    } catch (error: unknown) {
      setSyncError(describeRuntimeError(error, `已确认 ${accepted} 条，剩余 ${unsynced.length - accepted} 条待同步`));
    } finally {
      await refreshRemote();
      setSyncBusy(false);
    }
  };

  const removeRemote = async (id: string) => {
    try {
      await deleteRuntimeMemory(id);
      await refreshRemote();
    } catch {
      actions.notify("删除 runtime 记忆失败；请检查连接");
    }
  };

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="AGENT / MEMORY"
        title="记忆"
        description="用户自管的工作记忆：记录决策、约束与偏好。它不是证据，不进入 Claim、EA、门禁或导出。"
      />

      <Card title="写入一条记忆" description="本地即时保存；连接 runtime 后可同步到本地工作区存储。">
        <div className="memory-compose">
          <textarea
            value={text}
            onChange={(event) => setText(event.target.value)}
            aria-label="记忆内容"
            placeholder="例如：只在 85°C / 85% RH 条件下比较 T80；摘要-only 不能当证据。"
            rows={3}
            maxLength={2000}
          />
          <div className="memory-compose-row">
            <label>
              类型
              <select value={kind} onChange={(event) => setKind(event.target.value as MemoryKind)}>
                {MEMORY_KINDS.map((item) => (
                  <option key={item.id} value={item.id}>{item.label}</option>
                ))}
              </select>
            </label>
            <label>
              范围
              <input value={scope} onChange={(event) => setScope(event.target.value)} maxLength={120} />
            </label>
            <button type="button" className="settings-btn primary" onClick={add} disabled={!text.trim()}>
              <Icon name="plus" size={12} />记入本地
            </button>
          </div>
        </div>
      </Card>

      <div className="settings-two-col">
        <Card title={`本地记忆 · ${memory.length}`} description="随工作区持久化；刷新后保留。">
          {memory.length ? (
            <div className="memory-list">
              {memory.map((entry) => (
                <div className="memory-row" key={entry.id}>
                  <span className="memory-kind" data-kind={entry.kind}>{entry.kind}</span>
                  <div>
                    <b>{entry.text}</b>
                    <small>{entry.scope} · {isDemoMemory(entry) ? "演示记忆 · 浏览器" : entry.source} · {shortTime(entry.createdAt)}
                      {!isDemoMemory(entry) && entry.syncedAt ? " · 已同步" : ""}</small>
                  </div>
                  <button type="button" className="icon-button" onClick={() => actions.deleteMemory(entry.id)} aria-label="删除本地记忆">
                    <Icon name="trash" size={12} />
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <p className="settings-empty">还没有本地记忆。可以从下方任务证据中固定一条，或手动写入。</p>
          )}
          {runtimeAvailable && <div className="settings-actions">
            <button type="button" className="settings-btn" onClick={sync} disabled={syncBusy || !unsynced.length}>
              <Icon name="refresh" size={12} />{syncBusy ? "同步中…" : "同步待处理记忆"}
            </button>
            <span role="status">{unsynced.length} 条待同步</span>
          </div>}
          {syncError && <p className="settings-empty" role="alert">{syncError}</p>}
        </Card>

        <Card title={remote ? `运行服务记忆 · ${remote.count}` : "运行服务记忆"} description="保存在当前本地运行服务的工作区。">
          {runtimeAvailable && <button type="button" className="settings-btn" disabled={remoteLoading || syncBusy} onClick={refreshRemote}>
            {remoteLoading ? "读取中…" : "重新读取运行服务记忆"}
          </button>}
          {remoteError && <p className="settings-empty" role="alert">{remoteError}{remote ? "。下方为上一次读取的记录。" : ""}</p>}
          {remote ? (
            <div className="memory-list">
              {remote.entries.slice(0, 8).map((entry) => (
                <div className="memory-row" key={entry.id}>
                  <span className="memory-kind" data-kind={entry.kind}>{entry.kind}</span>
                  <div>
                    <b>{entry.text}</b>
                    <small>{entry.scope} · {entry.source} · {shortTime(entry.created_at)}</small>
                  </div>
                  <button type="button" className="icon-button" onClick={() => removeRemote(entry.id)} aria-label="删除 runtime 记忆">
                    <Icon name="trash" size={12} />
                  </button>
                </div>
              ))}
              {!remote.entries.length && <p className="settings-empty">runtime 记忆为空；先同步本地记忆。</p>}
            </div>
          ) : !runtimeAvailable && (
            <div className="settings-boundary">
              <Icon name="shield" size={14} />
              <span>静态演示的记忆保存在此浏览器。与运行服务同步请使用本地工作台。</span>
            </div>
          )}
        </Card>
      </div>

      {task && <Card title="从当前任务固定记忆" description={`${task.name} · 固定条目保存在工作区记忆。`}>
        <div className="memory-candidates">
          {candidates.map((item) => {
            const exists = memory.some((entry) => entry.text === item.text.trim().slice(0, 2000)
              && entry.scope === item.scope && entry.source === taskSource);
            return (
              <div className="memory-candidate" key={`${task.id}-${item.id}`}>
                <span className="memory-kind" data-kind={item.kind}>{item.kind}</span>
                <div>
                  <b>{item.text}</b>
                  <small>{task.name} · {item.scope} · {item.refs.length} refs</small>
                </div>
                <button
                  type="button"
                  className="settings-btn"
                  disabled={exists}
                  onClick={() => actions.addMemory({
                    text: item.text,
                    kind: item.kind === "claim" ? "decision" : item.kind === "gap" ? "constraint" : "note",
                    scope: item.scope,
                    source: taskSource
                  })}
                >
                  {exists ? "已记录" : "固定为记忆"}
                </button>
              </div>
            );
          })}
          {!candidates.length && <p className="settings-empty">当前任务还没有可固定的 claim / 候选 / gap。</p>}
        </div>
      </Card>}
    </div>
  );
}

export function AgentsSettingsPage() {
  const { loading, result, error, reload } = useAgentsResource();
  const [query, setQuery] = useState("");
  const agents = result?.data.agents ?? [];
  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return agents;
    return agents.filter((agent) =>
      `${agent.id} ${agent.name} ${agent.stage} ${agent.owner} ${agent.tools.join(" ")}`.toLowerCase().includes(needle)
    );
  }, [agents, query]);

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="AGENT / SUBAGENTS"
        title="子智能体"
        description="查看模块与协作阶段，或为后续研究注册检查角色。实际参加协作的角色以运行记录为准。"
      />
      <OrchestrationOverview />
      <AgentManagement />
      <Card title="模块注册表" description={result ? `来源：${result.data.source}` : "等待 SPEC 注册表"}>
        <div className="settings-toolbar">
          <label className="settings-search">
            <Icon name="search" size={13} />
            <input aria-label="搜索模块、阶段、负责人或工具" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="搜索模块、阶段、owner 或工具" />
          </label>
          <SourceBadge source={result?.source ?? null} />
          <button type="button" className="settings-btn" onClick={reload}>重新读取</button>
        </div>
        {loading && <p className="settings-empty">读取 SPEC 注册表…</p>}
        {error && <p className="settings-empty">{describeRuntimeError(error)}</p>}
        <div className="agent-list">
          {filtered.map((agent) => (
            <article className="agent-card" key={agent.id} data-status={agent.status}>
              <div className="agent-card-head">
                <div>
                  <b>{agent.name}</b>
                  <code>{agent.id}</code>
                </div>
                <span className="settings-state" data-state={agent.status}>{agent.status}</span>
              </div>
              <div className="agent-meta">
                <span>{agent.stage}</span>
                <span>v{agent.version}</span>
                <span>{agent.owner}</span>
                <span>{agent.tools.length} tools</span>
                <span>{agent.gates.length} gates</span>
                <span>{agent.invariants.length} invariants</span>
              </div>
              <p>{agent.outputs.slice(0, 3).join(" · ")}</p>
              <small>{agent.spec}</small>
            </article>
          ))}
        </div>
        {!loading && !error && !filtered.length && <p className="settings-empty">没有匹配的模块。</p>}
        {result?.source === "snapshot" && (
          <p className="settings-note">
            当前为 SPEC 快照。规格变化后运行 <code>python -m research_agent workspace export --output-dir apps/web/public</code> 更新。
          </p>
        )}
      </Card>
    </div>
  );
}

export function CommandsSettingsPage() {
  const { loading, result, error, reload } = useCommandsResource();
  const preferences = useWorkspaceStore((state) => state.preferences);
  const [query, setQuery] = useState("");
  const commands = result?.data.commands ?? [];
  const filtered = useMemo(() => {
    const needle = query.trim().toLowerCase();
    if (!needle) return commands;
    return commands.filter((command) =>
      [command.id, command.label, command.syntax, command.description, command.group,
        command.safety, SAFETY_LABEL[command.safety]].join(" ").toLowerCase().includes(needle)
    );
  }, [commands, query]);
  const groups = useMemo(() => {
    const map = new Map<string, typeof filtered>();
    for (const command of filtered) {
      const list = map.get(command.group) ?? [];
      list.push(command);
      map.set(command.group, list);
    }
    return Array.from(map.entries());
  }, [filtered]);

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="AGENT / COMMANDS"
        title="命令"
        description="查询本地研究命令、适用权限和当前快捷键。"
      />
      <Card title="CLI 目录" description="命令在本地终端执行。">
        <div className="settings-toolbar">
          <label className="settings-search">
            <Icon name="search" size={13} />
            <input value={query} onChange={(event) => setQuery(event.target.value)}
              aria-label="搜索命令、语法或安全级别" placeholder="搜索命令、语法或安全级别" />
          </label>
          <SourcePill source={result?.source ?? null} labels={{ runtime: "运行服务目录", snapshot: "发布快照" }}
            emptyLabel={loading ? "正在读取目录" : "目录未取得"} />
          <button type="button" className="settings-btn" onClick={reload} disabled={loading}>重新读取</button>
        </div>
        <details className="settings-command-help">
          <summary>快捷键与命令权限</summary>
          <div className="settings-boundary">
            <Icon name="shield" size={14} />
            <span>本地写入会修改文件。联网命令需显式开启网络，人工门按本地 CLI 的签核要求执行。</span>
          </div>
          <div className="command-list">
            {SHORTCUT_ACTIONS.map((action) => (
              <div className="command-row" key={action.id}>
                <div>
                  <b>{action.label}</b>
                  <small>{action.group} · {action.description}</small>
                </div>
                <kbd>{formatShortcutLabel(preferences.shortcuts[action.id])}</kbd>
              </div>
            ))}
          </div>
        </details>
        {loading && <p className="settings-empty">读取命令目录…</p>}
        {error && <p className="settings-empty">{describeRuntimeError(error)}</p>}
        {groups.map(([group, items]) => (
          <div className="command-group" key={group}>
            <div className="settings-group-label">{group}</div>
            {items.map((command) => (
              <div className="command-row" key={command.id}>
                <div>
                  <b>{command.label}</b>
                  <code>{command.syntax}</code>
                  <small>{command.description}</small>
                </div>
                <span className="settings-state" data-state={command.safety}>{SAFETY_LABEL[command.safety]}</span>
              </div>
            ))}
          </div>
        ))}
        {!loading && !error && !filtered.length && <p className="settings-empty">没有匹配的命令。</p>}
      </Card>
    </div>
  );
}

export function RuntimeSettingsPage() {
  const origin = useWorkspaceStore((state) => state.ui.settingsOrigin);
  const actions = useWorkspaceStore((state) => state.actions);
  const [health, setHealth] = useState<RuntimeHealth | null>(null);
  const [loading, setLoading] = useState(runtimeAvailable);
  const [reload, setReload] = useState(0);
  const [selectedJob, setSelectedJob] = useState("");
  const [artifactView, setArtifactView] = useState<{
    jobId: string; artifacts: RunArtifact[]; busy: boolean; error: string;
  } | null>(null);
  const [recentRuns, setRecentRuns] = useState<RunJob[]>([]);
  const [recentError, setRecentError] = useState("");
  const [signers, setSigners] = useState<SignerSnapshot | null>(null);
  const [signerError, setSignerError] = useState("");
  const run = recentRuns.find((job) => job.job_id === selectedJob);
  const currentArtifacts = artifactView?.jobId === run?.job_id ? artifactView : null;

  useEffect(() => {
    if (!runtimeAvailable) return;
    let cancelled = false;
    setLoading(true);
    Promise.allSettled([probeRuntime(), loadRuns(8), loadSigners()]).then(([connection, jobs, identities]) => {
      if (cancelled) return;
      setHealth(connection.status === "fulfilled" ? connection.value : null);
      setRecentRuns(jobs.status === "fulfilled" ? jobs.value : []);
      setRecentError(jobs.status === "rejected" ? describeRuntimeError(jobs.reason, "运行记录读取失败") : "");
      setSigners(identities.status === "fulfilled" ? identities.value : null);
      setSignerError(identities.status === "rejected" ? describeRuntimeError(identities.reason, "签署身份读取失败") : "");
      setLoading(false);
    });
    return () => { cancelled = true; };
  }, [reload]);

  useEffect(() => {
    if (!run || !["completed", "failed"].includes(run.status)) {
      setArtifactView(null);
      return;
    }
    let cancelled = false;
    const jobId = run.job_id;
    setArtifactView({ jobId, artifacts: [], busy: true, error: "" });
    loadRunArtifacts(run.job_id)
      .then((artifacts) => {
        if (!cancelled) setArtifactView({ jobId, artifacts, busy: false, error: "" });
      })
      .catch((error: unknown) => {
        if (!cancelled) setArtifactView({ jobId, artifacts: [], busy: false, error: describeRuntimeError(error, "产物读取失败") });
      });
    return () => {
      cancelled = true;
    };
  }, [run]);

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="SYSTEM / RUNTIME"
        title="执行环境"
        description="查看本地运行服务、签署身份和最近运行。研究任务从会话发起。"
      />
      <Card title="连接状态" description={`API base：${runtimeBaseLabel()}`}>
        <div className="settings-toolbar">
          <span className="settings-state" role="status" data-state={!loading && health?.status === "ok" ? "ok" : "offline"}>
            {!runtimeAvailable ? "静态演示" : loading ? "正在检测…" : health?.status === "ok" ? "运行服务已连接" : "未连接运行服务"}
          </span>
          {runtimeAvailable && <button type="button" className="settings-btn" onClick={() => setReload((tick) => tick + 1)} disabled={loading}>重新检测</button>}
          <button type="button" className="settings-btn" onClick={() => {
            actions.closeSettings();
            if (origin.kind === "task") actions.setContextTab("run");
          }}>{origin.kind === "task" ? "返回当前任务的运行面板" : "返回工作台首页"}</button>
        </div>
        {health ? (
          <div className="settings-kv-list">
            <div><span>service</span><b>{health.service} · v{health.version}</b></div>
            <div><span>mode</span><b>{health.mode} · {health.research_mode ?? "test"}</b></div>
            <div><span>production ready</span><b>{health.production_ready ? "yes" : "no"}</b></div>
            <div><span>queue</span><b>{health.queue.pending} pending / {health.queue.max_pending} max</b></div>
            <div><span>model gateway</span><b>{health.model_gateway ? "enabled" : "disabled"}</b></div>
            <div><span>real corpus</span><b>{health.real_corpus ? "available" : "missing"}</b></div>
            <div><span>local corpus</span><b>{health.local_corpus ? "available" : "missing"}</b></div>
            <div><span>RSI</span><b>{health.rsi_read_only ? "read-only" : "unexpected"}</b></div>
            <div><span>human sign</span><b>{health.human_sign ? "exposed" : "not exposed"}</b></div>
            <div><span>model store</span><b>{health.model_store ?? "—"}</b></div>
          </div>
        ) : (
            <div className="settings-boundary">
              <Icon name="shield" size={14} />
              <span>
                {__STATIC_ONLY__
                  ? "静态演示构建：runtime 在构建时已禁用，浏览器不会发起本地连接。真实运行 / 队列 / 签核请在本地 CLI 工作台查看。"
                  : loading
                    ? "正在连接本地 runtime…"
                    : "未连接本地 runtime。启动：python -m research_agent.runtime --port 8787"}
              </span>
            </div>
        )}
      </Card>
      {runtimeAvailable && <Card title="签署身份" description="这里可查看已登记的身份。创建身份和签署由作者在终端完成。">
        {loading ? <p className="settings-empty">正在读取签署身份…</p> : signerError ? (
          <p className="storage-warning" role="alert">{signerError}</p>
        ) : signers?.count ? (
          <>
            <div className="settings-kv-list">
              {signers.signers.map((signer) => (
                <div key={signer.signer_id}>
                  <span>{signer.name}</span>
                  <b>{signer.signer_id} · {signer.key_id}</b>
                </div>
              ))}
            </div>
            <p className="settings-note">{signers.boundary}</p>
          </>
        ) : (
          <p className="settings-empty">
            还没有本地 signer。终端运行：<code>python -m research_agent signer create --name "PI"</code>
          </p>
        )}
      </Card>}
      {health?.research_mode === "production" && !health.production_ready && (
        <Card title="生产模式被阻断" description="production 不允许规则模板静默兜底；必须先完成模型接线、绑定与 key 配置。">
          <div className="settings-boundary">
            <Icon name="alert" size={14} />
            <span>{(health.model_readiness?.blocking ?? []).join(" · ") || "模型 readiness 未就绪"}</span>
          </div>
        </Card>
      )}
      {runtimeAvailable && (
        <Card title="最近运行" description="查看运行服务保存的任务、停点和产物。">
          {loading ? <p className="settings-empty">正在读取运行记录…</p> : recentError ? (
            <div className="settings-boundary">
              <Icon name="alert" size={14} />
              <span role="alert">{recentError}</span>
            </div>
          ) : recentRuns.length ? (
            <div className="settings-kv-list">
              {recentRuns.map((job) => (
                <div key={job.job_id}>
                  <span>{job.status}</span>
                  <b title={job.request.topic}>{job.request.topic.slice(0, 42)}</b>
                  <button
                    type="button"
                    className="settings-btn"
                    aria-pressed={job.job_id === selectedJob}
                    onClick={() => setSelectedJob(job.job_id === selectedJob ? "" : job.job_id)}
                  >
                    {job.job_id === selectedJob ? "收起详情" : "查看详情"}
                  </button>
                </div>
              ))}
            </div>
          ) : (
            <p className="settings-note">还没有持久化运行记录。</p>
          )}
          {!loading && run && <section className="settings-section-body" aria-label="运行详情">
            <div className="settings-kv-list">
              <div><span>任务</span><b>{run.request.topic}</b></div>
              <div><span>运行编号</span><b>{run.job_id}</b></div>
              <div><span>运行状态</span><b>{run.status}</b></div>
              <div><span>研究停点</span><b>{run.result?.stopped_at ?? "尚未记录"}</b></div>
              {typeof run.result?.fixture_mode === "boolean" && <div><span>固定样本</span><b>{run.result.fixture_mode ? "是" : "否"}</b></div>}
            </div>
            {(run.error || run.result?.error || run.result?.failure?.suggested_action) && <p className="storage-warning" role="alert">
              {[run.error || run.result?.error, run.result?.failure?.suggested_action].filter(Boolean).join(" · ")}
            </p>}
            {run.result?.warnings?.length ? <p className="settings-note">{run.result.warnings.join(" · ")}</p> : null}
            {currentArtifacts?.error && <p className="storage-warning" role="alert">{currentArtifacts.error}</p>}
            {currentArtifacts?.busy && <p role="status">正在读取产物…</p>}
            {currentArtifacts && currentArtifacts.artifacts.length > 0 && <div className="settings-link-grid">
              {currentArtifacts.artifacts.map((artifact) => <a key={artifact.path} href={runtimeUrl(artifact.url)} target="_blank" rel="noopener noreferrer">
                <Icon name="download" size={14} />
                <span><b>{artifact.path}</b><small>{artifact.kind} · {Math.round(artifact.size / 1024)} KB</small></span>
                <Icon name="external" size={11} />
              </a>)}
            </div>}
          </section>}
        </Card>
      )}
      <div className="settings-two-col">
        <Card title="启动本地 runtime" description="默认只绑定 127.0.0.1。">
          <pre className="settings-code">python -m research_agent.runtime --port 8787</pre>
          <p className="settings-note">本地 Vite 工作台默认将 <code>/api</code> 代理到 8787。公开静态演示使用固定快照。</p>
        </Card>
        <Card title="能力边界" description="不把 runtime 当成云后端。">
          <div className="settings-boundary">
            <Icon name="lock" size={14} />
            <span>没有 /approve、/claim、/sign；没有鉴权、租户、数据库或沙箱。不要暴露到公网。</span>
          </div>
          {health && <p className="settings-note">CORS：{health.cors_origins.join(" · ")}</p>}
        </Card>
      </div>
    </div>
  );
}

export function ArchiveSettingsPage() {
  const tasks = useWorkspaceStore((state) => state.tasks);
  const archivedTaskIds = useWorkspaceStore((state) => state.archivedTaskIds);
  const actions = useWorkspaceStore((state) => state.actions);
  const [remote, setRemote] = useState<RuntimeArchiveSnapshot | null>(null);
  const [remoteError, setRemoteError] = useState("");
  const [loading, setLoading] = useState(runtimeAvailable);
  const [refresh, setRefresh] = useState(0);
  const [busy, setBusy] = useState("");
  const [pendingDelete, setPendingDelete] = useState<{ id: string; title: string } | null>(null);

  const archived = tasks.filter((task) => archivedTaskIds.includes(task.id));
  const active = tasks
    .filter((task) => !archivedTaskIds.includes(task.id))
    .sort((a, b) => b.updatedAt.localeCompare(a.updatedAt));

  useEffect(() => {
    if (!runtimeAvailable) return;
    let cancelled = false;
    setLoading(true);
    setRemoteError("");
    void loadRuntimeArchive()
      .then((snapshot) => {
        if (cancelled) return;
        setRemote(snapshot);
      })
      .catch((error: unknown) => {
        if (cancelled) return;
        setRemote(null);
        setRemoteError(describeRuntimeError(error, "读取运行服务归档失败"));
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => { cancelled = true; };
  }, [refresh]);

  const download = (taskId: string) => {
    const task = tasks.find((item) => item.id === taskId);
    if (!task) return;
    const blob = new Blob([JSON.stringify(task, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `research-agent-${task.id}.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  const sync = async (taskId: string) => {
    const task = tasks.find((item) => item.id === taskId);
    if (!task) return;
    setBusy(taskId);
    try {
      await createRuntimeArchive({
        title: task.name,
        task_id: task.id,
        note: `archived from workspace · ${task.workspaceId}`,
        payload: task as unknown as Record<string, unknown>
      });
      setRefresh((value) => value + 1);
      actions.notify(`已将「${task.name}」的快照保存到运行服务`);
    } catch (error) {
      actions.notify(describeRuntimeError(error, "快照未同步，本地归档仍保留"));
    } finally {
      setBusy("");
    }
  };

  const removeRemote = async () => {
    if (!pendingDelete || busy) return;
    const { id, title } = pendingDelete;
    setPendingDelete(null);
    setBusy(id);
    try {
      await deleteRuntimeArchive(id);
      setRemote((current) => current
        ? { ...current, items: current.items.filter((item) => item.id !== id), count: Math.max(0, current.count - 1) }
        : current);
      actions.notify(`已删除运行服务中的「${title}」快照`);
      setRefresh((value) => value + 1);
    } catch (error) {
      actions.notify(describeRuntimeError(error, "删除服务端快照失败"));
    } finally {
      setBusy("");
    }
  };

  return (
    <div className="settings-section-body">
      <PageHead
        eyebrow="DATA / ARCHIVE"
        title="归档管理"
        description="本地归档可以恢复到会话列表。运行服务归档单独保存任务快照。"
      />
      <Card title="可归档任务" description="归档会从任务列表隐藏；可在下方本地归档中恢复。">
        <div className="archive-list">
          {active.map((task) => (
            <div className="archive-row" key={task.id}>
              <div>
                <b>{task.name}</b>
                <small>{task.workspaceId} · {task.completedStages.length}/9 stages · {task.status}</small>
              </div>
              <button type="button" className="settings-btn" onClick={() => actions.archiveTask(task.id)}>
                归档
              </button>
            </div>
          ))}
          {!active.length && <p className="settings-empty">没有可归档的任务。</p>}
        </div>
      </Card>
      <div className="settings-two-col">
        <Card title={`本地归档 · ${archived.length}`} description="从任务列表隐藏，可恢复或下载。">
          {archived.length ? (
            <div className="archive-list">
              {archived.map((task) => (
                <div className="archive-row" key={task.id}>
                  <div>
                    <b>{task.name}</b>
                    <small>{task.workspaceId} · {task.completedStages.length}/9 stages · {task.status}</small>
                  </div>
                  <div className="archive-actions">
                    <button type="button" className="settings-btn" onClick={() => actions.restoreTask(task.id)}>恢复</button>
                    <button type="button" className="settings-btn" onClick={() => download(task.id)}>下载</button>
                    {runtimeAvailable && <button
                      type="button"
                      className="settings-btn"
                      onClick={() => void sync(task.id)}
                      disabled={Boolean(busy) || loading || !remote}
                    >
                      {busy === task.id ? "同步中…" : "归档到运行服务"}
                    </button>}
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <p className="settings-empty">还没有本地归档。上方列表可以归档一个任务。</p>
          )}
        </Card>
        <Card title={remote ? `运行服务归档 · ${remote.count}` : "运行服务归档"} description="每条记录保存一个任务的 JSON 快照。">
          {runtimeAvailable && <div className="settings-actions">
            <button type="button" className="settings-btn" onClick={() => setRefresh((value) => value + 1)} disabled={loading || Boolean(busy)}>
              刷新服务端归档
            </button>
          </div>}
          {loading ? <p className="settings-empty" role="status">正在读取运行服务归档…</p>
            : remoteError ? <p className="settings-empty" role="alert">{remoteError}</p>
            : remote ? (
            remote.items.length ? (
              <div className="archive-list">
                {remote.items.map((item) => (
                  <div className="archive-row" key={item.id}>
                    <div>
                      <b>{item.title}</b>
                      <small>{item.task_id} · {item.bytes} bytes · {shortTime(item.created_at)}</small>
                      {item.note && <small>{item.note}</small>}
                    </div>
                    <button type="button" className="icon-button" onClick={() => setPendingDelete(item)}
                      disabled={Boolean(busy)} aria-label={`删除运行服务归档 ${item.title}`}>
                      <Icon name="trash" size={12} />
                    </button>
                  </div>
                ))}
              </div>
            ) : (
              <p className="settings-empty">运行服务还没有归档快照。</p>
            )
          ) : (
            <div className="settings-boundary">
              <Icon name="shield" size={14} />
              <span>连接本地工作台的运行服务后，可查看服务端归档。</span>
            </div>
          )}
        </Card>
      </div>
      <ConfirmDialog
        open={Boolean(pendingDelete)}
        title="删除运行服务中的归档？"
        body={pendingDelete ? `将删除「${pendingDelete.title}」的服务端快照。本地会话及其归档记录会保留。` : ""}
        confirmLabel="删除快照"
        onConfirm={() => void removeRemote()}
        onCancel={() => setPendingDelete(null)}
      />
    </div>
  );
}
