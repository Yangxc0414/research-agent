import { useCallback, useEffect, useRef, useState } from "react";
import { describeRuntimeError, runtimeAvailable } from "../../domain/capabilities";
import { RUNTIME_MODEL_STAGES } from "../../domain/runtimeModelStages";
import {
  bindRuntimeModule,
  clearRuntimeProviderKey,
  loadRuntimeModelSnapshot,
  setRuntimeProviderKey,
  validateRuntimeProfile
} from "../../adapters/modelRuntime";
import type { RuntimeModelProvider, RuntimeModelSnapshot } from "../../adapters/modelRuntime";
import { Icon } from "../Icon";

export function ModelBindings({ registryRevision, locked = false }: { registryRevision: number; locked?: boolean }) {
  const [snapshot, setSnapshot] = useState<RuntimeModelSnapshot | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [keyDraft, setKeyDraft] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");
  const [result, setResult] = useState<{ tone: "success" | "error"; text: string } | null>(null);
  const [stale, setStale] = useState(false);
  const [refreshRevision, setRefreshRevision] = useState(0);
  const requestRunning = useRef(false);
  const lastRead = useRef("");

  const execute = useCallback(async (
    id: string,
    errorLabel: string,
    request: () => Promise<RuntimeModelSnapshot>,
    onSuccess?: (value: RuntimeModelSnapshot) => string
  ) => {
    if (requestRunning.current) return;
    requestRunning.current = true;
    setBusy(id);
    if (id !== "load") setResult(null);
    try {
      const value = await request();
      setSnapshot(value);
      setStale(false);
      const text = onSuccess?.(value);
      if (text) setResult({ tone: "success", text });
      else setResult((current) => current?.tone === "error" ? null : current);
    } catch (error) {
      if (id === "load") setStale(true);
      setResult({ tone: "error", text: describeRuntimeError(error, errorLabel) });
    } finally {
      requestRunning.current = false;
      setBusy("");
    }
  }, []);

  useEffect(() => {
    const revision = `${registryRevision}:${refreshRevision}`;
    if (!runtimeAvailable || busy || lastRead.current === revision) return;
    lastRead.current = revision;
    void execute("load", "无法读取模型配置", loadRuntimeModelSnapshot);
  }, [registryRevision, refreshRevision, busy, execute]);

  const save = (module: string, label: string, profileId: string) => {
    if (locked) return;
    void execute(module, "保存阶段绑定失败", () => bindRuntimeModule(module, profileId), (value) => {
      const applied = value.bindings[module] ?? "";
      if (applied !== profileId) throw new Error("服务返回的阶段绑定与提交内容不同，请核对。");
      setDraft((current) => {
        if (current[module] !== profileId) return current;
        const next = { ...current };
        delete next[module];
        return next;
      });
      const profile = value.profiles.find((item) => item.profile_id === applied);
      return applied
        ? `${label}已保存为「${profile?.label || applied}」。`
        : `${label}的绑定已清除。`;
    });
  };

  const readiness = snapshot?.readiness;
  const profiles = snapshot?.profiles ?? [];
  const keyProviders = snapshot?.providers ?? [];
  const controlsDisabled = Boolean(busy) || stale || locked;

  const saveKey = (provider: RuntimeModelProvider) => {
    const apiKey = (keyDraft[provider.provider_id] ?? "").trim();
    if (!apiKey) return;
    void execute(`key:${provider.provider_id}`, "写入会话密钥失败",
      () => setRuntimeProviderKey(provider.provider_id, apiKey), () => {
        setKeyDraft((current) => {
          const next = { ...current };
          delete next[provider.provider_id];
          return next;
        });
        return `${provider.label || provider.provider_id} 的会话密钥已写入运行服务。`;
      });
  };

  const clearKey = (provider: RuntimeModelProvider) => {
    void execute(`clear:${provider.provider_id}`, "清除会话密钥失败",
      () => clearRuntimeProviderKey(provider.provider_id), (value) => {
        const status = value.providers.find((item) => item.provider_id === provider.provider_id);
        return status?.key_source === "env" ? "会话密钥已清除，当前使用环境变量。" : "会话密钥已清除。";
      });
  };

  const validateProfile = async (profileId: string, label: string) => {
    if (!profileId || requestRunning.current) return;
    requestRunning.current = true;
    setBusy(`validate:${profileId}`);
    setResult(null);
    try {
      const receipt = await validateRuntimeProfile(profileId);
      setResult(receipt.ok
        ? { tone: "success", text: `${label}连接成功：${receipt.latency_ms}ms，请求 ${receipt.request_sha256.slice(0, 10)}，响应 ${receipt.response_sha256.slice(0, 10)}。` }
        : { tone: "error", text: `${label}连接失败：${receipt.error_code || "unknown"}${receipt.http_status ? ` (HTTP ${receipt.http_status})` : ""}。` });
    } catch (error) {
      setResult({ tone: "error", text: describeRuntimeError(error, "模型连接验证失败") });
    } finally {
      requestRunning.current = false;
      setBusy("");
    }
  };

  return (
    <section className="settings-card model-binding-card" aria-label="运行服务的阶段绑定">
      <div className="settings-card-head">
        <div>
          <h2>运行服务的阶段绑定</h2>
          <p>
            运行服务在执行各阶段时读取这些绑定。生产模式要求下列阶段均有可用绑定和密钥。
          </p>
        </div>
        {runtimeAvailable && <button type="button" className="settings-btn" onClick={() => setRefreshRevision((value) => value + 1)} disabled={Boolean(busy)}>
          <Icon name="refresh" size={12} />
          {busy === "load" ? "读取中…" : "重新读取"}
        </button>}
      </div>

      {!runtimeAvailable && <p className="settings-empty">公开演示提供浏览器模型目录。运行服务绑定可在本地工作台设置。</p>}
      {locked && <p className="settings-note" role="status">当前研究会话正在运行。阶段绑定与密钥已锁定，避免热修改尚未执行阶段所用的模型；运行结束后再调整。</p>}
      {result && <p className="settings-note" role={result.tone === "error" ? "alert" : "status"}>{result.text}</p>}
      {stale && snapshot && <p className="settings-note">以下是上次读取的配置。重新读取成功后可继续保存。</p>}
      {runtimeAvailable && !snapshot && !result && <p className="settings-empty" role="status">正在读取运行服务的模型配置…</p>}

      {snapshot && (
        <>
          <div className="model-binding-list">
            {RUNTIME_MODEL_STAGES.map((module) => {
              const saved = snapshot.bindings[module.id] ?? "";
              const selected = draft[module.id] ?? saved;
              const savedProfile = profiles.find((item) => item.profile_id === saved);
              const provider = savedProfile
                ? snapshot.providers.find((item) => item.provider_id === savedProfile.provider_id)
                : undefined;
              const wired = snapshot.wired?.[module.id]?.wired;
              const changed = selected !== saved;
              return (
                <div className="model-binding-row" key={module.id}>
                  <div className="model-binding-label">
                    <span className="settings-state" data-state={wired ? "active" : "draft"}>
                      {module.stage}
                    </span>
                    <b>{module.label}</b>
                    <small>{module.hint}</small>
                  </div>
                  <label className="field">
                    <span>模型档案{changed ? " · 有待保存更改" : ""}</span>
                    <select
                      aria-label={`${module.label}的模型档案`}
                      value={selected}
                      disabled={controlsDisabled}
                      onChange={(event) => {
                        const picked = event.target.value;
                        setDraft((current) => {
                          const next = { ...current };
                          if (picked === saved) delete next[module.id];
                          else next[module.id] = picked;
                          return next;
                        });
                      }}
                    >
                      <option value="">不绑定模型</option>
                      {selected && !profiles.some((item) => item.profile_id === selected)
                        && <option value={selected} disabled>{selected}（档案不可用）</option>}
                      {profiles.map((item) => (
                        <option key={item.profile_id} value={item.profile_id}>
                          {item.label || item.model} · {item.provider_id}
                        </option>
                      ))}
                    </select>
                  </label>
                  <div className="model-binding-meta">
                    {savedProfile && (
                      <span>
                        {Math.round(savedProfile.context_window / 1000)}k ctx · {Math.round(savedProfile.max_output_tokens / 1000)}k out
                        {savedProfile.vision_supported ? " · 图像理解" : ""}
                      </span>
                    )}
                    <span data-ok={Boolean(wired && provider?.configured)}>
                      {saved
                        ? `已保存 ${savedProfile?.label || saved} · ${!wired ? "阶段尚未接入" : provider?.configured ? "密钥已配置" : "缺少可用密钥"}`
                        : "服务端尚未绑定"}
                    </span>
                    <button
                      type="button"
                      className="settings-btn"
                      aria-label={`验证${module.label}模型连接`}
                      onClick={() => void validateProfile(saved, savedProfile?.label || saved)}
                      disabled={controlsDisabled || !saved}
                    >
                      {busy === `validate:${saved}` ? "验证中…" : "验证连接"}
                    </button>
                    <button
                      type="button"
                      className="settings-btn primary"
                      aria-label={`保存${module.label}绑定`}
                      onClick={() => save(module.id, module.label, selected)}
                      disabled={controlsDisabled || !changed || Boolean(selected && !profiles.some((item) => item.profile_id === selected))}
                    >
                      {busy === module.id ? "保存中…" : "保存绑定"}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          <div className="runtime-key-panel">
            <div className="runtime-key-head">
              <div>
                <b>运行时供应商密钥</b>
                <small>
                  只写入当前 runtime 进程内存，不进入 localStorage 或任务产物；重启 runtime 后失效。
                </small>
              </div>
            </div>
            {keyProviders.length === 0 && (
              <p className="settings-empty">运行服务还没有供应商。</p>
            )}
            {keyProviders.map((provider) => {
              const sessionKey = provider.configured && provider.key_source === "session";
              return (
                <div className="runtime-key-row" key={provider.provider_id}>
                  <div className="runtime-key-label">
                    <b>{provider.label || provider.provider_id}</b>
                    <small>
                      {provider.provider_id}
                      {provider.api_key_env ? ` · ${provider.api_key_env}` : ""}
                    </small>
                  </div>
                  <span className="runtime-key-status" data-ok={provider.configured}>
                    {provider.configured ? `已配置 · ${provider.key_source}` : "未配置 key"}
                  </span>
                  <div className="runtime-key-actions">
                    <input
                      type="password"
                      disabled={controlsDisabled}
                      aria-label={`${provider.label || provider.provider_id} API key`}
                      placeholder={provider.configured ? "替换 key" : "粘贴 API key"}
                      value={keyDraft[provider.provider_id] ?? ""}
                      autoComplete="new-password"
                      spellCheck={false}
                      onChange={(event) =>
                        setKeyDraft((current) => ({
                          ...current,
                          [provider.provider_id]: event.target.value
                        }))
                      }
                    />
                    <button
                      type="button"
                      className="settings-btn primary"
                      onClick={() => saveKey(provider)}
                      disabled={controlsDisabled || !(keyDraft[provider.provider_id] ?? "").trim()}
                    >
                      {busy === `key:${provider.provider_id}` ? "写入中…" : "写入"}
                    </button>
                    {sessionKey && (
                      <button
                        type="button"
                        className="settings-btn"
                        onClick={() => clearKey(provider)}
                        disabled={controlsDisabled}
                      >
                        清除
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          <div className={`model-readiness${readiness?.production_ready ? " is-ready" : ""}`}>
            <Icon name={readiness?.production_ready ? "check" : "shield"} size={13} />
            <div>
              <b>
                {readiness?.production_ready
                  ? "生产模式配置齐备"
                  : "生产模式配置未齐"}
              </b>
              <small>
                {readiness?.blocking?.length
                  ? readiness.blocking.join(" · ")
                  : readiness?.production_ready ? "绑定和密钥状态已核对。实际调用记录可在使用统计中查看。" : "服务尚未提供完整的预检结果。"}
              </small>
            </div>
          </div>
          {!!readiness?.warnings?.length && (
            <div className="model-independence">
              <Icon name="shield" size={13} />
              <div>
                <b>独立性提醒</b>
                {readiness.warnings.map((item) => (
                  <small key={item}>{item}</small>
                ))}
              </div>
            </div>
          )}
          <p className="settings-note">
            绑定只写 provider/profile 标识；密钥可在上方运行时面板直接写入，仅进入本地 runtime
            会话内存，不写入 localStorage 或工作区导出。
          </p>
        </>
      )}
    </section>
  );
}
