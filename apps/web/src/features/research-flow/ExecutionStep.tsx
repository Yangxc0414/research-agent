import { useEffect, useState } from "react";
import { localBrokerApi, loadBrokerConnection, saveBrokerConnection } from "../../adapters/localBrokerApi";
import type { BrokerReceipt, BrokerStatus } from "../../adapters/localBrokerApi";
import { researchFlowApi } from "../../adapters/researchFlowApi";
import type { ExecutionPlan, ResearchSession } from "../../adapters/researchFlowApi";
import type { Act } from "./ProblemAndPlan";
import { assertBrokerPlan, assertBrokerReceipt, errorText, statusLabel } from "./presentation";

export function ExecutionStep({ plan, session, purpose, disabled, act, onBusy, refresh }: {
  plan?: ExecutionPlan; session: ResearchSession; purpose: "validation" | "confirmatory"; disabled: boolean;
  act: Act; onBusy: (value: boolean) => void; refresh: () => Promise<void>;
}) {
  const [connection, setConnection] = useState(loadBrokerConnection);
  const [status, setStatus] = useState<BrokerStatus | null>(null);
  const [connectionError, setConnectionError] = useState("");
  const [running, setRunning] = useState(false);
  const [error, setError] = useState("");
  const [receipt, setReceipt] = useState<BrokerReceipt | null>(null);
  const [probe, setProbe] = useState(0);
  const data = plan?.data_input;
  const [directory, setDirectory] = useState(data?.directory ?? "");
  useEffect(() => { setDirectory(data?.directory ?? ""); }, [plan?.plan_sha256, data?.directory]);
  const needsData = data && (data.error || data.missing_files.length > 0 || directory.trim() !== data.directory);
  const dataIssue = data?.error || (data?.missing_files.length ? `缺少或为空：${data.missing_files.join("、")}` : "");
  const legacyPlan = purpose === "validation" && plan && plan.validation_mode !== "static";
  const canExecute = plan?.status === "prepared" && plan.executable_available && !legacyPlan && status?.allow_process
    && !needsData && !plan.execution_error && !receipt;
  useEffect(() => {
    let cancelled = false;
    setStatus(null); setConnectionError("");
    const saved = loadBrokerConnection();
    setConnection(saved);
    void localBrokerApi.status(saved.url, saved.token).then((value) => { if (!cancelled) setStatus(value); })
      .catch((caught) => { if (!cancelled) setConnectionError(errorText(caught)); });
    return () => { cancelled = true; };
  }, [probe]);
  useEffect(() => { setReceipt(null); setError(""); }, [plan?.plan_sha256]);

  const execute = async () => {
    if (!plan || !canExecute || disabled || running) return;
    setRunning(true); onBusy(true); setError(""); setReceipt(null);
    try {
      // Recheck the session before touching the independent process broker. Never replay an expired decision.
      const current = await researchFlowApi.get(session.session_id);
      if (current.revision !== session.revision) {
        await refresh();
        throw new Error("研究版本已变化，已刷新；未执行。请核对新计划后重新授权。");
      }
      const saved = loadBrokerConnection();
      if (saved.url !== connection.url || saved.token !== connection.token) throw new Error("broker 连接设置已变化或尚未保存；未执行。请重新检查连接并授权。");
      const connected = await localBrokerApi.status(saved.url, saved.token);
      setStatus(connected);
      if (connected.root_name !== status?.root_name) throw new Error("broker 工作根已变化；未执行。请核对当前连接与工作根后重新授权。");
      if (!connected.allow_process) throw new Error("broker 未开启进程执行。请由你在本地检查启动参数；界面不会改动 root、token 或命令白名单。");
      const commandPlan = await localBrokerApi.commandPlan(saved.url, saved.token, plan.broker_command);
      assertBrokerPlan(commandPlan, plan.broker_command);
      const result = await localBrokerApi.execute(saved.url, saved.token, commandPlan,
        `用户已核对命令、工作副本与预算，允许非沙箱执行；research-flow ${session.session_id} ${purpose}; execution-plan ${plan.plan_sha256}`);
      setReceipt(result);
      assertBrokerReceipt(result, commandPlan);
      await act("ingest_execution", { purpose });
    } catch (caught) { setError(errorText(caught)); }
    finally { setRunning(false); onBusy(false); }
  };
  return <div className="rf-fields">
    <p>{purpose === "validation" ? "本步准备改进代码、静态检查 Harness 和实验入口。正式实验在占位稿确认后执行。" : "按已确认的 RQ、稿件与代码运行正式实验，校验齐全后统一填表。"}</p>
    {legacyPlan && <p className="rf-notice" role="alert">此计划使用旧的动态验收。请重试当前步骤，生成静态验收计划。</p>}
    {!plan ? <p className="rf-notice">尚无执行计划。请补齐执行器配置并重试本步。</p> : <>
      {plan.execution_error && <p className="rf-error" role="alert">上次执行未通过：{plan.execution_error}</p>}
      {data && <section className="rf-source rf-fields" aria-label="正式实验数据">
        <b>实验数据 · {data.dataset_id}</b>
        <p>选择直接包含 {data.required_files.join("、")} 的本机目录。数据保留在原处，不要放入已验收的代码工作副本。</p>
        <label>外部数据目录<input value={directory} placeholder="填写本机绝对路径" disabled={disabled || running}
          onChange={event => setDirectory(event.target.value)} /></label>
        <p className="rf-muted">{directory.trim() !== data.directory ? "目录已修改，请重新检查并准备计划。" :
          dataIssue || "文件齐全，内容由实验程序校验。"}</p>
        <div className="rf-actions"><button type="button" disabled={disabled || running || !directory.trim()}
          onClick={() => void act("retry", { data_directory: directory.trim() })}>检查数据并准备计划</button>
          <span className="rf-muted">只生成新计划，不启动实验。</span></div>
      </section>}
      <dl className="rf-execution-plan"><dt>本地代理启动命令</dt><dd><pre>{plan.broker_command?.argv.map((arg) => JSON.stringify(arg)).join(" ") || String(plan.command_preview)}</pre></dd>
        <dt>Broker 命令工作目录（工作根内）</dt><dd><code>{plan.broker_command?.cwd || "未提供"}</code></dd>
        <dt>{purpose === "validation" ? "代码准备命令" : "正式实验命令"}</dt><dd><pre>{Array.isArray(plan.command_preview) ? plan.command_preview.map((argument) => JSON.stringify(argument)).join(" ") : plan.command_preview}</pre></dd>
        <dt>独立研究工作副本</dt><dd><code>{plan.paths?.workspace || "由执行计划指定；请核对登记计划产物"}</code></dd>
        {plan.baseline && <>
          <dt>GitHub 基线</dt><dd>{plan.baseline.mode === "cached" ? <>复用缓存 · <code>{plan.baseline.commit}</code></>
            : plan.baseline.mode === "refresh" ? "授权后重新拉取" : "授权后首次拉取"}</dd>
        </>}
        <dt>时间预算</dt><dd>{plan.timeout_seconds ?? plan.broker_command?.timeout_sec} 秒
          {plan.timeout_seconds !== undefined && <small className="rf-hash">Broker 超时 {plan.broker_command?.timeout_sec} 秒</small>}</dd>
        <dt>执行计划</dt><dd>{statusLabel(plan.status)}<small className="rf-hash">SHA-256：{plan.plan_sha256}</small></dd>
        <dt>执行器网络策略</dt><dd>{session.config.execution?.allow_network ? "已允许联网" : "未授权联网"}（不是网络沙箱；以用户执行环境为边界）</dd>
      </dl>
      {plan.executable_available === false && <p className="rf-notice" role="alert">执行器不可用或未安装。请核对本机可执行文件及命令参数。</p>}
      {plan.warnings?.filter(warning => warning !== dataIssue).map((warning, index) => <p key={index} className="rf-notice">{warning}</p>)}
    </>}
    <section className="rf-broker" aria-label="独立本地 broker">
      <b>独立本地 broker</b>
      {!status?.allow_process && <p className="rf-muted">启动本地执行代理时开启 <code>--allow-process</code>，将上方代理命令的可执行文件加入白名单，并在下方填写连接信息。</p>}
      {status ? <p>{status.allow_process ? "已连接 · 允许执行" : "已连接 · 未开启进程执行"} · 工作根：{status.root_name}</p> : <p className="rf-notice">{connectionError ? `broker 未连接：${connectionError}` : "正在检查 broker 连接…"}</p>}
      {status && !status.allow_process && <p className="rf-notice">请在本机开启进程执行并配置白名单。</p>}
      <details><summary>检查 broker 地址与连接凭据</summary><div className="rf-fields">
        <label>Broker 地址<input disabled={running} value={connection.url} onChange={(event) => setConnection((value) => ({ ...value, url: event.target.value }))} /></label>
        <label>Broker token（仅此浏览器会话）<input type="password" autoComplete="off" disabled={running} value={connection.token} onChange={(event) => setConnection((value) => ({ ...value, token: event.target.value }))} /></label>
        <button type="button" disabled={running} onClick={() => { try { saveBrokerConnection(connection.url, connection.token); setProbe((value) => value + 1); } catch (caught) { setConnectionError(errorText(caught)); } }}>保存连接并检查</button>
        <p className="rf-muted">复用高级工具的连接设置；只保存你填写的地址和 token，不调整工作根或 allowlist。</p>
      </div></details>
      <button type="button" disabled={running} onClick={() => setProbe((value) => value + 1)}>重新检查连接</button>
    </section>
    {plan && <>
      <p className="rf-muted" id="rf-execution-scope">点击授权会以本机用户权限执行上方命令。授权仅适用于该命令、工作目录和时间预算。</p>
      <div className="rf-actions"><button type="button" className="rf-primary" aria-describedby="rf-execution-scope" disabled={disabled || running || !canExecute} onClick={() => void execute()}>
        {running ? "执行与核验中，请勿重复提交…" : purpose === "validation" ? "授权准备代码并静态验收" : "授权正式执行并填表"}
      </button><button type="button" disabled={disabled || running || Boolean(needsData || plan.execution_error)} onClick={() => void act("ingest_execution", { purpose })}>核对执行回执</button></div>
      <p className="rf-muted">若刷新或断线前已在本地执行，可核对已有回执；这只读取与校验，不再次执行或批准研究。</p>
    </>}
    {running && <p role="status">独立 broker 正在执行。离开页面不会终止已启动的本地进程；返回后请先核对回执。</p>}
    {error && <p className="rf-error" role="alert">{error}</p>}
    {receipt && <details open><summary>本地进程回执 · {receipt.status}（不等于科研验收通过）</summary><pre>{JSON.stringify(receipt, null, 2)}</pre></details>}
  </div>;
}
