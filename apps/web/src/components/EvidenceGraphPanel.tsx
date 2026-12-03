import { useEffect, useMemo, useState } from "react";
import type { ResearchTask } from "../domain/types";
import { jobCoordinates } from "../domain/evidenceGraph";
import {
  requestEvidenceGraph,
  type EvidenceGraph,
  type EvidenceGraphAudit,
  type EvidenceGraphNode
} from "../adapters/runtimeApi";
import { Icon } from "./Icon";

const KIND_ORDER = [
  "source_document",
  "span",
  "idea",
  "design",
  "protocol",
  "run",
  "ea",
  "claim",
  "figure",
  "manuscript_slot",
  "manuscript",
  "closure",
  "signature",
  "export"
];

const KIND_LABEL: Record<string, string> = {
  source_document: "来源",
  span: "Span",
  idea: "想法",
  design: "设计",
  protocol: "协议",
  run: "运行",
  ea: "EA",
  claim: "Claim",
  figure: "图",
  manuscript_slot: "稿件槽位",
  manuscript: "稿件",
  closure: "闭合",
  signature: "签名",
  export: "导出"
};

const RELATION_LABEL: Record<string, string> = {
  contains: "包含",
  cites: "引用",
  prior_art: "最近工作",
  contrasts: "对照",
  grounds: "支撑构思",
  derives_from: "派生自",
  executes: "执行产出",
  supports: "支持",
  refutes: "反驳",
  qualifies: "限定",
  binds: "绑定",
  stale_from: "取代"
};

function shortHash(value: string): string {
  return value ? `${value.slice(0, 12)}…${value.slice(-8)}` : "—";
}

export function EvidenceGraphPanel({ task }: { task: ResearchTask }) {
  const runtimeCard = [...task.messages]
    .reverse()
    .find((entry) => entry.card?.type === "runtime-run")?.card as Extract<NonNullable<ResearchTask["messages"][number]["card"]>, { type: "runtime-run" }> | undefined;
  const coordinates = runtimeCard?.jobDir ? jobCoordinates(runtimeCard.jobDir) : null;
  const [graph, setGraph] = useState<EvidenceGraph | null>(null);
  const [audit, setAudit] = useState<EvidenceGraphAudit | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [reload, setReload] = useState(0);
  const [selectedId, setSelectedId] = useState("");

  useEffect(() => {
    if (!coordinates) return;
    let active = true;
    setLoading(true);
    setError("");
    setGraph(null);
    setAudit(null);
    Promise.all([
      requestEvidenceGraph(coordinates.projectDir, coordinates.runId, "build"),
      requestEvidenceGraph(coordinates.projectDir, coordinates.runId, "audit")
    ])
      .then(([built, audited]) => {
        if (!active) return;
        setGraph(built as EvidenceGraph);
        setAudit(audited as EvidenceGraphAudit);
        const firstClaim = (built as EvidenceGraph).nodes.find((node) => node.kind === "claim");
        setSelectedId(firstClaim?.node_id ?? (built as EvidenceGraph).nodes[0]?.node_id ?? "");
      })
      .catch((problem: unknown) => {
        if (active) setError(problem instanceof Error ? problem.message : String(problem));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => { active = false; };
  }, [coordinates?.projectDir, coordinates?.runId, reload]);

  const nodeById = useMemo(
    () => new Map((graph?.nodes ?? []).map((node) => [node.node_id, node])),
    [graph]
  );
  const selected = selectedId ? nodeById.get(selectedId) : undefined;
  const groups = useMemo(
    () => KIND_ORDER.map((kind) => ({
      kind,
      nodes: (graph?.nodes ?? []).filter((node) => node.kind === kind)
    })).filter((group) => group.nodes.length > 0),
    [graph]
  );

  if (!coordinates) {
    return (
      <section className="context-card evidence-graph-panel">
        <div className="card-label"><span>EVIDENCE GRAPH</span><em>只读</em></div>
        <p className="evidence-graph-empty">本次 runtime 任务没有提供可解析的 job 目录，暂不能构建证据关系图。</p>
      </section>
    );
  }

  const download = () => {
    if (!graph) return;
    const blob = new Blob([JSON.stringify(graph, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${coordinates.runId}-evidence-graph.json`;
    anchor.click();
    URL.revokeObjectURL(url);
  };

  return (
    <section className="context-card evidence-graph-panel" aria-label="证据关系图">
      <div className="card-label">
        <span>EVIDENCE GRAPH</span>
        <em className={`is-${audit?.status ?? "loading"}`}>{audit?.status ?? (loading ? "读取中" : "未读取")}</em>
      </div>
      <div className="evidence-graph-toolbar">
        <span title={coordinates.projectDir}>{coordinates.runId}</span>
        <button type="button" onClick={() => setReload((value) => value + 1)} disabled={loading}>
          <Icon name="refresh" size={12} />刷新
        </button>
        <button type="button" onClick={download} disabled={!graph}>
          <Icon name="download" size={12} />下载图
        </button>
      </div>
      {error && <p className="evidence-graph-error" role="alert">{error}</p>}
      {loading && <p className="evidence-graph-empty">正在读取本次运行的节点、边和审计结果…</p>}
      {audit && (
        <>
          <div className="evidence-graph-summary">
            <div><b>{audit.summary.nodes}</b><span>节点</span></div>
            <div><b>{audit.summary.edges}</b><span>关系</span></div>
            <div className={audit.summary.unsupported_claims ? "is-bad" : ""}><b>{audit.summary.unsupported_claims}</b><span>无支持路径</span></div>
            <div className={audit.summary.unresolved_refs ? "is-bad" : ""}><b>{audit.summary.unresolved_refs}</b><span>未知引用</span></div>
            <div className={audit.summary.counterevidence ? "is-warn" : ""}><b>{audit.summary.counterevidence}</b><span>反驳/限定</span></div>
          </div>
          {audit.issues.length > 0 && (
            <details className="evidence-graph-issues" open={audit.status !== "clean"}>
              <summary>{audit.issues.length} 项证据图问题</summary>
              <ul>
                {audit.issues.slice(0, 12).map((issue, index) => (
                  <li key={`${issue.code}-${index}`}><b>{issue.code}</b><span>{issue.detail}</span></li>
                ))}
              </ul>
            </details>
          )}
        </>
      )}
      {graph && (
        <>
          <div className="evidence-graph-flow" aria-label="按研究阶段排列的证据节点">
            {groups.map((group) => (
              <div className="evidence-graph-stage" key={group.kind}>
                <b>{KIND_LABEL[group.kind] ?? group.kind}</b>
                <div>
                  {group.nodes.map((node) => (
                    <button
                      type="button"
                      key={node.node_id}
                      className={selectedId === node.node_id ? "is-selected" : ""}
                      onClick={() => setSelectedId(node.node_id)}
                      title={node.label}
                    >
                      <span>{node.label.slice(0, 42)}</span>
                      <code>{shortHash(node.content_sha256 || node.sha256)}</code>
                    </button>
                  ))}
                </div>
              </div>
            ))}
          </div>
          {selected && <NodeInspector node={selected} graph={graph} />}
          <details className="evidence-graph-edges">
            <summary>{graph.edges.length} 条显式/推导关系</summary>
            <div>
              {graph.edges.slice(0, 80).map((edge) => (
                <article key={edge.relation_id}>
                  <b>{RELATION_LABEL[edge.relation] ?? edge.relation}</b>
                  <span>{nodeById.get(edge.source)?.label ?? edge.source}</span>
                  <i>→</i>
                  <span>{nodeById.get(edge.target)?.label ?? edge.target}</span>
                  <em>{edge.origin === "explicit" ? "显式" : "推导"}</em>
                  <small>{edge.rule}</small>
                </article>
              ))}
              {graph.edges.length > 80 && <p>仅显示前 80 条；完整关系请下载图 JSON。</p>}
            </div>
          </details>
        </>
      )}
    </section>
  );
}

function NodeInspector({ node, graph }: { node: EvidenceGraphNode; graph: EvidenceGraph }) {
  const related = graph.edges.filter((edge) => edge.source === node.node_id || edge.target === node.node_id);
  return (
    <div className="evidence-graph-inspector">
      <div><b>{KIND_LABEL[node.kind] ?? node.kind}</b><span>{node.label}</span></div>
      <code title={node.content_sha256 || node.sha256}>{shortHash(node.content_sha256 || node.sha256)}</code>
      {node.path && <small>{node.path}</small>}
      <p>{related.length} 条相关关系</p>
    </div>
  );
}
