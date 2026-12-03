import { useEffect, useState } from "react";
import { localBrokerApi, loadBrokerConnection, saveBrokerConnection, type BrokerFileEntry, type BrokerPlan, type BrokerReceipt, type BrokerStatus } from "../adapters/localBrokerApi";
import { Icon } from "./Icon";

export function LocalBrokerPanel() {
  const [connection, setConnection] = useState(loadBrokerConnection);
  const [status, setStatus] = useState<BrokerStatus | null>(null);
  const [path, setPath] = useState("");
  const [entries, setEntries] = useState<BrokerFileEntry[]>([]);
  const [selectedPath, setSelectedPath] = useState("");
  const [content, setContent] = useState("");
  const [truncated, setTruncated] = useState(false);
  const [argvText, setArgvText] = useState('["python", "--version"]');
  const [cwd, setCwd] = useState("");
  const [timeout, setTimeout] = useState(60);
  const [plan, setPlan] = useState<BrokerPlan | null>(null);
  const [reason, setReason] = useState("");
  const [receipt, setReceipt] = useState<BrokerReceipt | null>(null);
  const [audit, setAudit] = useState<Array<Record<string, unknown>>>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const run = async (action: () => Promise<void>) => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await action();
    } catch (problem) {
      setError(problem instanceof Error ? problem.message : String(problem));
    } finally {
      setBusy(false);
    }
  };

  const connect = () => run(async () => {
    if (!/^https?:\/\//i.test(connection.url)) throw new Error("broker 地址必须以 http:// 或 https:// 开头");
    saveBrokerConnection(connection.url, connection.token);
    const next = await localBrokerApi.status(connection.url, connection.token);
    setStatus(next);
    const listed = await localBrokerApi.list(connection.url, connection.token, "");
    setEntries(listed.entries);
    setPath("");
    setNotice(`已连接本地目录「${next.root_name}」`);
  });

  const list = () => run(async () => {
    if (!status) throw new Error("请先连接 broker");
    const result = await localBrokerApi.list(connection.url, connection.token, path);
    setEntries(result.entries);
    setPath(result.path);
    if (result.truncated) setNotice("目录条目已达到 broker 上限");
  });

  const open = (entry: BrokerFileEntry) => run(async () => {
    if (!status) return;
    if (entry.kind === "directory") {
      setPath(entry.path);
      const result = await localBrokerApi.list(connection.url, connection.token, entry.path);
      setEntries(result.entries);
      return;
    }
    const result = await localBrokerApi.read(connection.url, connection.token, entry.path);
    setSelectedPath(result.path);
    setContent(result.content);
    setTruncated(result.truncated);
    setPlan(null);
    setReceipt(null);
  });

  const makeFilePlan = (op: "write" | "mkdir" | "delete") => run(async () => {
    if (!status) throw new Error("请先连接 broker");
    if (!selectedPath.trim()) throw new Error("请先选择文件或填写相对路径");
    const next = await localBrokerApi.filePlan(connection.url, connection.token, {
      op, path: selectedPath.trim(), content: op === "write" ? content : ""
    });
    setPlan(next);
    setReason("");
    setReceipt(null);
  });

  const makeCommandPlan = () => run(async () => {
    if (!status) throw new Error("请先连接 broker");
    let argv: string[];
    try {
      argv = JSON.parse(argvText);
    } catch {
      throw new Error("命令必须是 JSON 字符串数组，例如 [\"python\", \"--version\"]");
    }
    if (!Array.isArray(argv) || argv.some((item) => typeof item !== "string")) throw new Error("命令必须是 JSON 字符串数组");
    const next = await localBrokerApi.commandPlan(connection.url, connection.token, { argv, cwd, timeout_sec: timeout });
    setPlan(next);
    setReason("");
    setReceipt(null);
  });

  const execute = () => run(async () => {
    if (!plan) return;
    if (reason.trim().length < 2) throw new Error("请填写本次操作的人工确认理由");
    const result = await localBrokerApi.execute(connection.url, connection.token, plan, reason.trim());
    setReceipt(result);
    setPlan(null);
    setReason("");
    setNotice(`操作完成：${result.status}`);
    if (status) {
      const listed = await localBrokerApi.list(connection.url, connection.token, path);
      setEntries(listed.entries);
    }
    const latest = await localBrokerApi.audit(connection.url, connection.token);
    setAudit(latest.records);
  });

  useEffect(() => {
    if (!status) return;
    void localBrokerApi.audit(connection.url, connection.token).then((result) => setAudit(result.records)).catch(() => undefined);
  }, [status, connection.url, connection.token]);

  return (
    <div className="context-stack local-broker-panel">
      <section className="context-section">
        <div className="context-section-head"><span>本地 command broker</span><span>{status ? "已连接" : "未连接"}</span></div>
        <p className="context-note">独立本地进程限定项目根目录；写文件和命令执行必须先确认计划哈希。进程执行不是沙箱，仅使用你启动时批准的可执行文件。</p>
        <div className="broker-connection">
          <label><span>Broker 地址</span><input value={connection.url} onChange={(event) => setConnection({ ...connection, url: event.target.value })} placeholder="http://127.0.0.1:8793" /></label>
          <label><span>访问令牌（可选）</span><input type="password" value={connection.token} onChange={(event) => setConnection({ ...connection, token: event.target.value })} placeholder="仅保存在当前会话" /></label>
          <button type="button" className="action-button primary" disabled={busy} onClick={() => void connect()}>连接</button>
        </div>
        {status && <div className="broker-status"><b>{status.root_name}</b><span>进程执行：{status.allow_process ? "允许白名单" : "禁用"}</span><span>白名单：{status.allow_executables.join(", ") || "无"}</span></div>}
        {error && <p className="context-empty is-error" role="alert">{error}</p>}
        {notice && <p className="context-note" role="status">{notice}</p>}
      </section>

      <section className="context-section">
        <div className="context-section-head"><span>项目文件</span><span>只读浏览 / 计划写入</span></div>
        <div className="broker-file-toolbar">
          <input value={path} onChange={(event) => setPath(event.target.value)} placeholder="相对目录，留空为根目录" aria-label="文件目录" />
          <button type="button" className="action-button" disabled={!status || busy} onClick={() => void list()}>打开目录</button>
        </div>
        <div className="broker-file-grid">
          <ul className="broker-file-list" aria-label="本地文件列表">
            {entries.map((entry) => <li key={entry.path}>
              <button type="button" onClick={() => void open(entry)} disabled={!status || busy}>
                <Icon name={entry.kind === "directory" ? "folder" : "tasks"} size={12} />
                <span>{entry.name}</span><small>{entry.kind === "directory" ? "目录" : `${entry.bytes} B`}</small>
              </button>
            </li>)}
            {!entries.length && <li className="context-note">当前目录没有文件。</li>}
          </ul>
          <div className="broker-editor">
            <label><span>文件相对路径</span><input value={selectedPath} onChange={(event) => setSelectedPath(event.target.value)} placeholder="notes/idea.md" /></label>
            <textarea aria-label="文件内容" value={content} onChange={(event) => setContent(event.target.value)} rows={12} placeholder="选择文件后显示内容；新文件可直接输入。" />
            {truncated && <p className="context-note">内容已截断，保存将覆盖为当前编辑内容，请谨慎。</p>}
            <div className="broker-actions">
              <button type="button" disabled={!status || busy} onClick={() => void makeFilePlan("write")}>生成写入计划</button>
              <button type="button" disabled={!status || busy} onClick={() => void makeFilePlan("mkdir")}>生成新建目录计划</button>
              <button type="button" className="danger" disabled={!status || busy} onClick={() => void makeFilePlan("delete")}>生成删除计划</button>
            </div>
          </div>
        </div>
      </section>

      <section className="context-section">
        <div className="context-section-head"><span>argv 命令</span><span>无 shell · 白名单</span></div>
        <label><span>命令 JSON 数组</span><textarea aria-label="argv 命令" value={argvText} onChange={(event) => setArgvText(event.target.value)} rows={3} /></label>
        <div className="broker-command-fields">
          <label><span>工作目录（相对）</span><input value={cwd} onChange={(event) => setCwd(event.target.value)} placeholder="留空为根目录" /></label>
          <label><span>超时（秒）</span><input type="number" min={5} max={3600} value={timeout} onChange={(event) => setTimeout(Number(event.target.value))} /></label>
          <button type="button" disabled={!status || busy || !status?.allow_process} onClick={() => void makeCommandPlan()}>生成命令计划</button>
        </div>
      </section>

      {plan && <section className="context-section broker-plan" aria-label="待确认操作计划">
        <div className="context-section-head"><span>待确认操作计划</span><span>{plan.kind === "file" ? "文件操作" : "命令执行"}</span></div>
        <pre>{JSON.stringify(plan.payload, null, 2)}</pre>
        <code>{plan.plan_sha256}</code>
        <label><span>人工确认理由</span><textarea aria-label="人工确认理由" value={reason} onChange={(event) => setReason(event.target.value)} rows={2} placeholder="说明你为什么允许本次操作" /></label>
        <div className="broker-actions">
          <button type="button" className="primary" disabled={busy || reason.trim().length < 2} onClick={() => void execute()}>确认并执行</button>
          <button type="button" disabled={busy} onClick={() => { setPlan(null); setReason(""); }}>取消</button>
        </div>
      </section>}

      {receipt && <section className="context-section" aria-label="操作回执">
        <div className="context-section-head"><span>操作回执</span><span>{receipt.status}</span></div>
        <pre>{JSON.stringify(receipt, null, 2)}</pre>
      </section>}

      <section className="context-section">
        <div className="context-section-head"><span>最近审计</span><span>{audit.length} 条</span></div>
        <ul className="broker-audit">{audit.slice(-8).reverse().map((row, index) => <li key={String(row.plan_id || index)}>
          <b>{String(row.event || row.status || "record")}</b><span>{String(row.kind || "")}</span><code>{String(row.plan_sha256 || "").slice(0, 12)}</code>
        </li>)}</ul>
      </section>
    </div>
  );
}
