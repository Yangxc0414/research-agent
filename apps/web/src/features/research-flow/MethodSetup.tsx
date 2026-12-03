import type { ExecutionPlan, RepositoryReference, ResearchSession } from "../../adapters/researchFlowApi";
import type { Act } from "./ProblemAndPlan";
import { useFlowDraft } from "./drafts";

export function MethodSetup({ session, plan, repositories, disabled, act }: {
  session: ResearchSession; plan?: ExecutionPlan; repositories: RepositoryReference[]; disabled: boolean; act: Act;
}) {
  const key = `${session.session_id}:method`;
  const baselineRepositories = [...new Map(repositories.filter((repository) => repository.role === "domain_baseline")
    .map((repository) => [repository.url, repository])).values()];
  const [url, setUrl] = useFlowDraft(`${key}:url`, session.config.repository_url ?? "");
  const [path, setPath] = useFlowDraft(`${key}:path`, session.config.repository_path ?? "");
  const [backend, setBackend] = useFlowDraft(`${key}:backend`, session.config.execution?.backend ?? "command");
  const [command, setCommand] = useFlowDraft(`${key}:command`, session.config.execution?.command?.join("\n") ?? "");
  const saved = session.config.execution;
  const [useDshConfig, setUseDshConfig] = useFlowDraft(`${key}:useDshConfig`, !(saved?.backend === "dsh-headless" && saved.command?.length && !saved.dsh));
  const [executable, setExecutable] = useFlowDraft(`${key}:executable`, saved?.dsh?.executable ?? "");
  const [entry, setEntry] = useFlowDraft(`${key}:entry`, saved?.dsh?.entry ?? "");
  const [overlay, setOverlay] = useFlowDraft(`${key}:overlay`, saved?.dsh?.overlay ?? "");
  const configuredDsh = backend === "dsh-headless" && useDshConfig;
  const [timeout, setTimeout] = useFlowDraft(`${key}:timeout`, session.config.execution?.timeout_seconds ?? 600);
  const [network, setNetwork] = useFlowDraft(`${key}:network`, session.config.execution?.allow_network ?? false);
  const argv = command.split("\n").map((argument) => argument.trim()).filter(Boolean);
  const ready = plan?.status === "prepared" && plan.validation_mode === "static" && plan.executable_available;
  return <details key={String(ready)} className="rf-confirmation rf-method-setup" open={!ready}>
    <summary>{ready ? "修改仓库与执行器" : "配置原论文仓库与执行器"}</summary>
    <form onSubmit={(event) => {
      event.preventDefault();
      void act("retry", {
        repository_url: url.trim(), repository_path: path.trim(),
        execution: { backend, ...(configuredDsh ? { dsh: { executable: executable.trim(), entry: entry.trim(), overlay: overlay.trim() } } : { command: argv }),
          timeout_seconds: timeout, allow_network: network }
      });
    }}>
      <fieldset disabled={disabled} className="rf-fields">
        <legend>在工作副本中准备改进代码</legend>
        {!!baselineRepositories.length && <ul className="rf-repositories">{baselineRepositories.map((repository) => <li key={repository.url}>
          <button type="button" onClick={() => { setUrl(repository.url); setPath(""); }}>{url === repository.url ? "已选中" : "选用此领域仓库"}</button>
          <span>{repository.url}</span><small>{repository.source_ref === "user_supplied" ? "用户提供" : repository.source_ref}</small>
        </li>)}</ul>}
        <div className="rf-columns"><label>原论文仓库 URL<input type="url" value={url} onChange={(event) => { setUrl(event.target.value); if (event.target.value) setPath(""); }} placeholder="https://github.com/组织/仓库" /></label>
          <label>或本地仓库路径<input value={path} onChange={(event) => { setPath(event.target.value); if (event.target.value) setUrl(""); }} placeholder="本地执行工作根下的仓库" /></label></div>
        <div className="rf-columns"><label>方法执行器<select value={backend} onChange={(event) => setBackend(event.target.value as typeof backend)}>
          <option value="command">自定义本地命令</option><option value="dsh-headless">DeepSeek Harness（dsh-headless）</option><option value="opencode">OpenCode</option>
        </select></label>
          <label>时间预算（秒）<input required type="number" min={10} max={3600} value={timeout} onChange={(event) => setTimeout(Number(event.target.value))} /></label></div>
        {backend === "dsh-headless" && <label className="rf-check"><input type="checkbox" checked={useDshConfig} onChange={(event) => setUseDshConfig(event.target.checked)} />使用 DSH 配置，通过标准输入交付任务</label>}
        {configuredDsh ? <>
          <label>DSH 或 Node 可执行文件<input required value={executable} onChange={(event) => setExecutable(event.target.value)} placeholder="执行机上的原生程序名或绝对路径" /></label>
          <label>DSH 的 JS 入口（使用 Node 时填写）<input value={entry} onChange={(event) => setEntry(event.target.value)} placeholder="已安装入口文件的绝对路径" /></label>
          <label>DSH overlay（可选）<input value={overlay} onChange={(event) => setOverlay(event.target.value)} placeholder="执行机上的配置文件绝对路径" /></label>
        </> : <label>执行器命令（每行一个参数）<textarea required rows={3} value={command} onChange={(event) => setCommand(event.target.value)}
          placeholder={"第一行填写本机可执行文件\n后续每行一个参数，可用 {task_file}"} /></label>}
        <label className="rf-check"><input type="checkbox" checked={network} onChange={(event) => setNetwork(event.target.checked)} />
          {url.trim() ? "允许克隆公开仓库，并允许执行器按其配置联网" : "允许执行器按其配置联网"}</label>
        {url.trim() && !network && <p className="rf-muted">克隆 GitHub 仓库需要联网许可。也可以提供本地仓库路径。</p>}
        <div className="rf-actions">
          <button className={ready ? undefined : "rf-primary"} type="submit" disabled={(!url.trim() && !path.trim()) || !(configuredDsh ? executable.trim() : argv.length) || Boolean(url.trim() && !network)}>生成执行计划</button>
          <span className="rf-muted">生成后可核对命令和预算，再决定是否执行。</span>
        </div>
      </fieldset>
    </form>
  </details>;
}
