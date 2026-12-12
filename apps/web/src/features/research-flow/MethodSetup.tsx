import { useEffect, useState } from "react";
import { researchFlowApi, type ExecutionConfiguration, type ExecutionPlan, type RepositoryReference, type ResearchSession } from "../../adapters/researchFlowApi";
import type { Act } from "./ProblemAndPlan";
import { useFlowDraft } from "./drafts";

export function MethodSetup({ session, plan, repositories, disabled, act, settingsOpen, openSettings }: {
  settingsOpen: boolean; openSettings: () => void;
  session: ResearchSession; plan?: ExecutionPlan; repositories: RepositoryReference[]; disabled: boolean; act: Act;
}) {
  const key = `${session.session_id}:method`;
  const baselineRepositories = [...new Map(repositories.filter((repository) => repository.role === "domain_baseline")
    .map((repository) => [repository.url, repository])).values()];
  const [url, setUrl] = useFlowDraft(`${key}:url`, session.config.repository_url ?? "");
  const [path, setPath] = useFlowDraft(`${key}:path`, session.config.repository_path ?? "");
  const [smokeTest, setSmokeTest] = useState(Boolean(plan?.smoke_command));
  const [refreshBaseline, setRefreshBaseline] = useState(false);
  const [executor, setExecutor] = useState<ExecutionConfiguration | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    if (settingsOpen) return;
    let active = true;
    setLoading(true);
    setError("");
    researchFlowApi.executor().then(value => { if (active) setExecutor(value); })
      .catch(reason => { if (active) setError(String(reason)); })
      .finally(() => { if (active) setLoading(false); });
    return () => { active = false; };
  }, [settingsOpen]);
  const saved = session.config.execution;
  const selected = executor ?? (saved?.dsh || saved?.command?.length ? saved : null);
  const ready = plan?.status === "prepared" && plan.validation_mode === "static" && plan.executable_available;
  return <details key={String(ready)} className="rf-confirmation rf-method-setup" open={!ready}>
    <summary>{ready ? "修改原论文仓库" : "配置原论文仓库"}</summary>
    <form onSubmit={(event) => {
      event.preventDefault();
      void act("retry", { smoke_test: smokeTest, repository_url: url.trim(), repository_path: path.trim(),
        ...(url.trim() && refreshBaseline ? { refresh_baseline: true } : {}) });
      setRefreshBaseline(false);
    }}>
      <fieldset disabled={disabled} className="rf-fields">
        <legend>在工作副本中准备改进代码</legend>
        {!!baselineRepositories.length && <ul className="rf-repositories">{baselineRepositories.map((repository) => <li key={repository.url}>
          <button type="button" onClick={() => { setUrl(repository.url); setPath(""); }}>{url === repository.url ? "已选中" : "选用此领域仓库"}</button>
          <span>{repository.url}</span><small>{repository.source_ref === "user_supplied" ? "用户提供" : repository.source_ref}</small>
        </li>)}</ul>}
        <div className="rf-columns"><label>原论文仓库 URL<input type="url" value={url} onChange={(event) => { setUrl(event.target.value); if (event.target.value) setPath(""); }} placeholder="https://github.com/组织/仓库" /></label>
          <label>或本地仓库路径<input value={path} onChange={(event) => { setPath(event.target.value); if (event.target.value) setUrl(""); }} placeholder="本地执行工作根下的仓库" /></label></div>
        <div className="rf-actions">
          <span>{error || (loading ? "正在读取本机执行器…" : selected ? `新计划使用 ${selected.backend} · ${selected.timeout_seconds} 秒` : "请先设置本机的方法执行器。")}</span>
          <button type="button" onClick={openSettings}>去设置</button>
        </div>
        <label className="rf-check"><input type="checkbox" checked={smokeTest} onChange={event => setSmokeTest(event.target.checked)} />
          在新计划中加入轻量运行检查。授权后会在本机运行工作副本中的 smoke.py，结果只用于检查各方法能否执行。
        </label>
        {url.trim() && <label className="rf-check">
          <input type="checkbox" checked={refreshBaseline} onChange={event => setRefreshBaseline(event.target.checked)} />
          刷新基线（重新从 GitHub 拉取）
        </label>}
        {url.trim() && selected && !selected.allow_network && <p>首次拉取和刷新基线需要在执行器设置中允许联网。</p>}
        <div className="rf-actions">
          <button className={ready ? undefined : "rf-primary"} type="submit" disabled={loading || Boolean(error) || !selected || (!url.trim() && !path.trim()) || Boolean(url.trim() && refreshBaseline && !selected.allow_network)}>生成执行计划</button>
          <span className="rf-muted">生成后可核对命令和预算，再决定是否执行。</span>
        </div>
      </fieldset>
    </form>
  </details>;
}
