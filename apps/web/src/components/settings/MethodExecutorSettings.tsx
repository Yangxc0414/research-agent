import { useEffect, useState } from "react";
import { researchFlowApi, type ExecutionConfiguration } from "../../adapters/researchFlowApi";

const pathFields = [
  ["executable", "DSH 或 Node 可执行文件"],
  ["entry", "DSH 的 JS 入口（使用 Node 时填写）"],
  ["overlay", "DSH overlay（可选）"]
] as const;

export function MethodExecutorSettings({ disabled }: { disabled: boolean }) {
  const [backend, setBackend] = useState<ExecutionConfiguration["backend"]>("dsh-headless");
  const [manual, setManual] = useState(false);
  const [paths, setPaths] = useState({ executable: "", entry: "", overlay: "" });
  const [command, setCommand] = useState("");
  const [budget, setBudget] = useState(600);
  const [network, setNetwork] = useState(false);
  const [workspaceRoot, setWorkspaceRoot] = useState("");
  const [busy, setBusy] = useState(true);
  const [message, setMessage] = useState("");
  const [loadFailed, setLoadFailed] = useState(false);
  const [revision, setRevision] = useState(0);
  useEffect(() => {
    let active = true;
    setBusy(true);
    researchFlowApi.executor().then(config => {
      if (!active) return;
      setLoadFailed(false);
      setMessage("");
      if (config) {
        setBackend(config.backend);
        setManual(config.backend === "dsh-headless" && !config.dsh);
        if (config.dsh) setPaths({ executable: config.dsh.executable, entry: config.dsh.entry || "", overlay: config.dsh.overlay || "" });
        setCommand(config.command?.join("\n") || "");
        setBudget(config.timeout_seconds);
        setNetwork(config.allow_network);
        setWorkspaceRoot(config.workspace_root || "");
      }
    }).catch(error => { if (active) { setLoadFailed(true); setMessage(String(error)); } })
      .finally(() => { if (active) setBusy(false); });
    return () => { active = false; };
  }, [revision]);

  async function choose(field: keyof typeof paths | "workspace_root") {
    setBusy(true); setMessage("");
    try {
      const { path } = await researchFlowApi.pickExecutorPath(field);
      if (!path) return;
      if (field === "workspace_root") setWorkspaceRoot(path);
      else setPaths(current => ({ ...current, [field]: path }));
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  const structured = backend === "dsh-headless" && !manual;
  return <details><summary>配置 M3 方法执行器</summary>
    <form onSubmit={async event => {
      event.preventDefault(); setBusy(true); setMessage("");
      try {
        await researchFlowApi.saveExecutor({ backend, timeout_seconds: budget, allow_network: network,
          ...(workspaceRoot ? { workspace_root: workspaceRoot } : {}),
          ...(structured ? { dsh: { executable: paths.executable.trim(), entry: paths.entry.trim(), overlay: paths.overlay.trim() } }
            : { command: command.split("\n").map(line => line.trim()).filter(Boolean) }) });
        setMessage("本机执行器已保存，生成新计划时生效。");
      } catch (error) { setMessage(String(error)); }
      finally { setBusy(false); }
    }}>
      <fieldset className="rf-fields" disabled={busy || disabled || loadFailed}>
        <label>方法执行器<select value={backend} onChange={e => setBackend(e.target.value as typeof backend)}>
          <option value="dsh-headless">DeepSeek Harness（dsh-headless）</option><option value="opencode">OpenCode</option><option value="command">自定义本地命令</option>
        </select></label>
        {backend === "dsh-headless" && <label><input type="checkbox" checked={manual} onChange={e => setManual(e.target.checked)} />手动设置启动命令</label>}
        {structured ? pathFields.map(([field, label]) => <div key={field}>
          <label>{label}<input required={field === "executable"} value={paths[field]}
            onChange={e => setPaths({ ...paths, [field]: e.target.value })} /></label>
          <button type="button" aria-label={`选择${label}`} onClick={() => void choose(field)}>选择文件…</button>
        </div>) : <label>执行器命令（每行一个参数）<textarea required value={command} onChange={e => setCommand(e.target.value)} /></label>}
        <div>
          <label>实验工作目录<input readOnly value={workspaceRoot} placeholder="使用项目内默认目录" /></label>
          <button type="button" onClick={() => void choose("workspace_root")}>选择目录…</button>
          {workspaceRoot && <button type="button" onClick={() => setWorkspaceRoot("")}>恢复默认目录</button>}
        </div>
        <label>默认时间预算（秒）<input type="number" required min={10} max={3600} value={budget} onChange={e => setBudget(Number(e.target.value))} /></label>
        <label><input type="checkbox" checked={network} onChange={e => setNetwork(e.target.checked)} />允许克隆公开仓库并允许执行器联网</label>
        <button type="submit">保存执行器</button>
      </fieldset>
      {message && <p role="status">{message}</p>}
      {loadFailed && <button type="button" onClick={() => setRevision(n => n + 1)}>重新读取执行器</button>}
    </form>
  </details>;
}
