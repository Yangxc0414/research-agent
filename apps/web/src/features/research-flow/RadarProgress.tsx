import { useEffect, useState } from "react";
import type { RadarAttempt } from "../../adapters/researchFlowApi";

function seconds(start: string, end: number) {
  return Math.max(0, Math.floor((end - Date.parse(start)) / 1000));
}

function responseText(text: string) {
  try { return JSON.stringify(JSON.parse(text), null, 2); }
  catch { return text; }
}

export function RadarProgress({ attempts, current, running }: {
  attempts: RadarAttempt[]; current: number; running: boolean;
}) {
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!running) return;
    const timer = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(timer);
  }, [running]);
  return <section aria-label="M2 执行进度" className="rf-radar-activity">
    {attempts.slice().reverse().map(attempt => {
      const last = attempt.events[attempt.events.length - 1];
      const live = running && attempt.attempt === current && attempt.status === "running";
      const elapsed = last && live ? seconds(last.at, now) : 0;
      const status = live ? last?.label || "正在启动" : attempt.status === "completed" ? "已完成"
        : attempt.status === "needs_input" ? "需要补充资料" : attempt.status === "needs_model" ? "需要处理模型调用"
        : attempt.status === "failed" ? "执行失败" : "已中断";
      return <div key={attempt.attempt}>
        <p role="status"><b>第 {attempt.attempt} 次 · {status}</b>
          {live && last && <span> · {last.task && !last.finished_at ? "等待模型回复" : "当前步骤"} {elapsed} 秒</span>}
        </p>
        {attempt.attempt === current && last?.detail && <p>{last.detail}</p>}
        <details className="rf-source"><summary>查看执行记录与模型回复（{attempt.events.length}）</summary>
          {attempt.error && <p>{attempt.error}</p>}
          <ol>{attempt.events.map((event, i) => <li key={i}>
            <time dateTime={event.at}>{new Date(event.at).toLocaleTimeString()}</time> · <b>{event.label}</b>
            {event.model && <span> · {event.model}</span>}
            {event.finished_at && <span> · {seconds(event.at, Date.parse(event.finished_at))} 秒</span>}
            {event.detail && <p>{event.detail}</p>}
            {(event.task || event.inputs != null || event.reply !== undefined) && <details>
              <summary>{event.task ? "模型任务与回复" : "查看详情"}</summary>
              {event.task && <><b>任务</b><pre>{event.task}</pre></>}
              {event.inputs != null && <><b>{event.task ? "输入摘要" : "记录"}</b><pre>{JSON.stringify(event.inputs, null, 2)}</pre></>}
              {event.reply !== undefined && <><b>模型回复</b><pre>{responseText(event.reply)}</pre></>}
            </details>}
          </li>)}</ol>
        </details>
      </div>;
    })}
  </section>;
}
