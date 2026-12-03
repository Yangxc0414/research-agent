import { useMemo, useState } from "react";
import { runtimeUrl } from "../adapters/runtimeApi";
import {
  artifactOrigin,
  artifactShape,
  buildRuntimeHistory,
  eventTone,
  type ArtifactOrigin,
  type HistoryFilter,
  type RuntimeRunCard
} from "../domain/runtimeHistory";

const ORIGIN_LABEL: Record<ArtifactOrigin, string> = {
  human: "人工产物",
  execution: "执行产物",
  rule: "规则/审计",
  agent: "阶段产物"
};

const FILTERS: Array<{ id: HistoryFilter; label: string }> = [
  { id: "all", label: "全部" },
  { id: "events", label: "事件" },
  { id: "artifacts", label: "产物" },
  { id: "gates", label: "门禁" },
  { id: "warnings", label: "警告" }
];

export function RuntimeHistory({
  card,
  onPreview
}: {
  card: RuntimeRunCard;
  onPreview: (artifact: { path: string; url: string }) => void;
}) {
  const [filter, setFilter] = useState<HistoryFilter>("all");
  const [showAll, setShowAll] = useState(false);
  const groups = useMemo(() => buildRuntimeHistory(card), [card.eventLog, card.artifacts]);
  const eventCount = card.eventLog?.length ?? 0;
  const artifactCount = card.artifacts?.length ?? 0;

  const exportHistory = () => {
    const payload = {
      schema: "research-runtime-history-0.1",
      job_id: card.jobId,
      run_id: card.runId,
      status: card.status,
      task_status: card.taskStatus,
      stopped_at: card.stoppedAt,
      source: card.source,
      fixture_mode: card.fixtureMode,
      events: card.eventLog ?? [],
      artifacts: card.artifacts ?? [],
      artifact_errors: card.artifactErrors ?? [],
      gates: card.gates ?? [],
      warnings: card.warnings ?? [],
      boundary: "derived from persisted runtime events/artifacts; API model prompts and responses are not stored by default"
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    anchor.download = `${card.jobId || "runtime"}-history.json`;
    anchor.click();
    setTimeout(() => URL.revokeObjectURL(url), 0);
  };

  const visibleGroups = groups.filter((group) =>
    filter === "all" || (filter === "events" && group.events.length > 0)
      || (filter === "artifacts" && group.artifacts.length > 0)
  );

  return (
    <details className="runtime-history">
      <summary>
        运行历史 · {eventCount} 事件 · {artifactCount} 产物{card.artifactErrors?.length ? ` · ${card.artifactErrors.length} 读取失败` : ""}
      </summary>
      <div className="history-toolbar">
        <div className="history-filters" aria-label="运行历史筛选">
          {FILTERS.map((item) => (
            <button
              type="button"
              key={item.id}
              className={filter === item.id ? "is-on" : ""}
              onClick={() => setFilter(item.id)}
            >
              {item.label}
            </button>
          ))}
        </div>
        <button type="button" className="artifact-preview-btn" onClick={exportHistory}>导出 JSON</button>
      </div>
      <p className="history-audit-note">事件与产物来自本次 job；API 默认不保存模型正文，Host-model 回合见宿主记录。</p>

      {(filter === "all" || filter === "gates") && (card.gates?.length ?? 0) > 0 && (
        <div className="history-gates">
          {card.gates!.map((gate) => (
            <div key={`${gate.gate}-${gate.status}`} data-status={gate.status}>
              <b>{gate.gate}</b>
              <span>{gate.status}</span>
              <em>{gate.reason}</em>
            </div>
          ))}
        </div>
      )}

      {(filter === "all" || filter === "warnings") && (card.artifactErrors?.length ?? 0) > 0 && (
        <ul className="history-warnings">
          {card.artifactErrors!.map((warning, index) => <li key={`artifact-${index}-${warning}`}>产物读取失败：{warning}</li>)}
        </ul>
      )}

      {(filter === "all" || filter === "warnings") && (card.warnings?.length ?? 0) > 0 && (
        <ul className="history-warnings">
          {card.warnings!.map((warning, index) => <li key={`${index}-${warning}`}>{warning}</li>)}
        </ul>
      )}

      {visibleGroups.map((group) => {
        const events = showAll ? group.events : group.events.slice(-80);
        return (
          <section className="history-stage" key={group.stage}>
            <header>
              <b>{group.stage}</b>
              <span>{group.label}</span>
              <em>{group.events.length} 事件 · {group.artifacts.length} 产物</em>
            </header>
            {(filter === "all" || filter === "events") && events.length > 0 && (
              <ol className="history-events">
                {events.map((event) => (
                  <li key={event.seq} data-tone={eventTone(event)}>
                    <code>#{event.seq}</code>
                    <span>{event.type}</span>
                    <p>{event.message}</p>
                    {event.data && Object.keys(event.data).length > 0 && (
                      <details>
                        <summary>事件数据</summary>
                        <pre>{JSON.stringify(event.data, null, 2)}</pre>
                      </details>
                    )}
                  </li>
                ))}
              </ol>
            )}
            {(filter === "all" || filter === "artifacts") && group.artifacts.length > 0 && (
              <ul className="history-artifacts">
                {group.artifacts.map((artifact) => (
                  <li key={artifact.path} data-origin={artifactOrigin(artifact.path)}>
                    <span className="history-artifact-origin">{ORIGIN_LABEL[artifactOrigin(artifact.path)]}</span>
                    <a href={runtimeUrl(artifact.url)} target="_blank" rel="noopener noreferrer">{artifact.path}</a>
                    <small>{artifact.kind} · {Math.round(artifact.size / 1024)} KB</small>
                    {artifactShape(artifact.path) && <em className="history-artifact-shape">{artifactShape(artifact.path)}</em>}
                    {artifact.sha256 && <code title={artifact.sha256}>sha256 {artifact.sha256.slice(0, 12)}…</code>}
                    <button type="button" className="artifact-preview-btn" onClick={() => onPreview(artifact)}>预览</button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        );
      })}
      {eventCount > 80 && !showAll && (filter === "all" || filter === "events") && (
        <button type="button" className="artifact-preview-btn" onClick={() => setShowAll(true)}>
          显示全部 {eventCount} 条事件
        </button>
      )}
      {eventCount === 0 && artifactCount === 0 && <p className="history-audit-note">本次运行没有可读取的事件或产物。</p>}
    </details>
  );
}
