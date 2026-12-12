import { useState } from "react";
import type { CreateFlow, FlowIndex, FlowSource } from "../../adapters/researchFlowApi";

const sourceNames: Record<FlowSource, string> = {
  local: "本地全文", real: "真实语料", arxiv: "arXiv", fixture: "演练语料"
};

export function NewResearch({ capabilities, busy, onCreate }: {
  capabilities: FlowIndex["capabilities"]; busy: boolean; onCreate: (input: CreateFlow) => void;
}) {
  const initialSource: FlowSource | "" = capabilities.local_corpus ? "local" : capabilities.real_corpus ? "real" : "";
  const [domain, setDomain] = useState("");
  const [source, setSource] = useState<FlowSource | "">(initialSource);
  const [technologySource, setTechnologySource] = useState<FlowSource | "">(initialSource);
  const [network, setNetwork] = useState(false);
  const [assessCoverage, setAssessCoverage] = useState(false);
  const [maxSources, setMaxSources] = useState(32);
  const [technologyMaxSources, setTechnologyMaxSources] = useState(24);
  const [observations, setObservations] = useState("");
  const [repository, setRepository] = useState("");
  const [readingRepository, setReadingRepository] = useState("");
  const [reason, setReason] = useState("");
  const needsNetwork = source === "arxiv" || technologySource === "arxiv";
  const fixture = source === "fixture" || technologySource === "fixture";
  const fixtureConflict = Boolean(source && technologySource && (source === "fixture") !== (technologySource === "fixture"));
  const canStart = Boolean(source && technologySource && domain.trim().length >= 2 && !fixtureConflict && (!needsNetwork || network));
  const options = <>
    <option value="">请选择来源</option>
    <option value="local" disabled={!capabilities.local_corpus}>本地全文{!capabilities.local_corpus ? "（未配置）" : ""}</option>
    <option value="real" disabled={!capabilities.real_corpus}>已配置真实语料{!capabilities.real_corpus ? "（未配置）" : ""}</option>
    <option value="arxiv" disabled={!capabilities.network_sources.includes("arxiv")}>arXiv 联网检索</option>
    <option value="fixture">fixture 演练（非真实研究）</option>
  </>;
  const sourceFields = <div className="rf-columns">
    <label>领域文献来源<select required value={source} onChange={(event) => setSource(event.target.value as FlowSource)}>{options}</select></label>
    <label>跨域技术来源<select required value={technologySource} onChange={(event) => setTechnologySource(event.target.value as FlowSource)}>{options}</select></label>
  </div>;
  return <section className="rf-sheet rf-new" aria-labelledby="new-research-title">
    <p className="rf-kicker">从一个领域开始</p>
    <h1 id="new-research-title">你想研究什么？</h1>
    <p className="rf-muted">先从全文中找到问题，再跨域寻找技术。代码通过静态检查后，确认 RQ 和整篇占位稿，最后执行并填表。</p>
    <p className="rf-muted">M1 会将研究领域、所选文献的相关片段和你填写的观察发送给本阶段使用的模型服务。已绑定 Judge 时，M1 和 M4 也会向其提供审查材料。</p>
    <form onSubmit={(event) => { event.preventDefault(); if (canStart && source && technologySource) onCreate({
      domain: domain.trim(), source, technology_source: technologySource, allow_network: needsNetwork && network,
      ...(source === "arxiv" && network ? { allow_publication_lookup: true } : {}),
      ...(assessCoverage ? { assess_rq_coverage: true } : {}),
      max_sources: maxSources, technology_max_sources: technologyMaxSources, ...(observations.trim() ? { observations: observations.trim() } : {}),
      ...(repository.trim() ? { repository_url: repository.trim() } : {}),
      ...(readingRepository.trim() ? { reading_repository_path: readingRepository.trim() } : {}),
      ...(reason.trim() ? { human_reason: reason.trim() } : {})
    }); }}>
      <fieldset disabled={busy} className="rf-fields">
        <label>研究领域<textarea aria-label="研究领域" autoFocus required minLength={2} maxLength={500} value={domain} onChange={(event) => setDomain(event.target.value)} placeholder="例如：代码评审中的测试演化与缺陷定位" rows={3} /></label>
        {initialSource ? <details className="rf-confirmation rf-inline-settings" onInvalid={(event) => { event.currentTarget.open = true; }}>
          <summary>文献与技术来源 <small>领域 {source ? sourceNames[source] : "待选择"} · 技术 {technologySource ? sourceNames[technologySource] : "待选择"}</small></summary>
          <div className="rf-fields">{sourceFields}</div>
        </details> : sourceFields}
        {!initialSource && <p className="rf-notice">尚未配置本地或真实语料。请在模型与环境设置中检查配置，或显式选择 arXiv；不会自动使用演练数据。</p>}
        {needsNetwork && <label className="rf-check"><input type="checkbox" checked={network} onChange={(event) => setNetwork(event.target.checked)} />允许为本研究访问 arXiv 获取文献{source === "arxiv" ? "，并查询公开发表记录" : ""}</label>}
        {fixtureConflict ? <p className="rf-notice" role="alert">两类来源须同时选择演练语料，或同时选择真实来源。</p> :
          fixture && <p className="rf-notice">当前已选择 fixture 演练；产生的材料不能作为真实科研结果。</p>}
        <details><summary>补充观察与来源范围（可选）</summary><div className="rf-fields">
          <label className="rf-check"><input type="checkbox" checked={assessCoverage} onChange={event => setAssessCoverage(event.target.checked)} />
            M4 逐篇核对哪些论文做过对应实验（每篇有可读正文的论文额外调用一次模型）
          </label>
          <label>实验或讨论观察<textarea value={observations} onChange={(event) => setObservations(event.target.value)} rows={3} placeholder="这是用户观察，不会自动作为已验证证据" /></label>
          <label>已知 baseline 仓库 URL<input type="url" value={repository} onChange={(event) => setRepository(event.target.value)} /></label>
          <label>本地原论文仓库（可选）<input value={readingRepository} maxLength={500} onChange={(event) => setReadingRepository(event.target.value)} />
            <small>填写后，M1 使用的模型会根据论文只读核对相关代码文件。</small></label>
          <div className="rf-columns">
            <label>第一步 · 领域全文上限<input type="number" min={1} max={50} required value={maxSources} onChange={(event) => setMaxSources(Number(event.target.value))} /></label>
            <label>第二步 · 跨域新增全文上限<input type="number" min={1} max={50} required value={technologyMaxSources} onChange={(event) => setTechnologyMaxSources(Number(event.target.value))} /></label>
          </div>
          <p className="rf-muted">实际阅读数取决于可获得的全文和模型上下文。第二步也可复用已有技术索引。</p>
          <label>本次领域确认理由<textarea rows={2} value={reason} onChange={(event) => setReason(event.target.value)} placeholder="写明为何选择该领域；写入 H0 产品确认记录" /></label>
        </div></details>
        <div className="rf-actions"><button className="rf-primary" type="submit" disabled={!canStart}>{busy ? "正在提交…" : "确认领域，开始研究"}</button><span className="rf-muted">领域提交即首次研究确认</span></div>
      </fieldset>
    </form>
  </section>;
}
