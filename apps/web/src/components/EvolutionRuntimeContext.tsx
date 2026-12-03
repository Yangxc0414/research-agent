import { useEffect, useState } from "react";
import { loadEvolutionActive, loadEvolutionObservations } from "../adapters/runtimeApi";
import type { EvolutionActive, EvolutionObservations } from "../adapters/runtimeApi";
import { describeRuntimeError, runtimeAvailable } from "../domain/capabilities";

type LedgerReads = readonly [
  PromiseSettledResult<EvolutionObservations>,
  PromiseSettledResult<EvolutionActive>
];

export function EvolutionRuntimeContext() {
  const [reads, setReads] = useState<LedgerReads | null>(null);
  const [revision, setRevision] = useState(0);

  useEffect(() => {
    if (!runtimeAvailable) return;
    let alive = true;
    void Promise.allSettled([loadEvolutionObservations(8), loadEvolutionActive()]).then((results) => {
      if (alive) setReads(results);
    });
    return () => { alive = false; };
  }, [revision]);

  const [observationRead, policyRead] = reads ?? [];
  const observations = observationRead?.status === "fulfilled" ? observationRead.value : null;
  const policy = policyRead?.status === "fulfilled" ? policyRead.value : null;
  const active = policy?.active;

  return (
    <section className="context-card evolution-overview" aria-label="本地自进化账本">
      <div className="card-label">
        <span>本地自进化账本</span>
        <em>只读 · 运行服务</em>
      </div>
      <p className="run-hint">显示这台运行服务的策略与近期反馈，并标出已记录的运行编号。</p>
      {!runtimeAvailable ? (
        <p className="context-empty">公开演示不读取运行服务。请在本地工作台查看策略与反馈。</p>
      ) : (
        <>
          <button type="button" className="action-button" onClick={() => {
            setReads(null);
            setRevision((value) => value + 1);
          }} disabled={!reads}>刷新账本</button>
          {!reads && <p className="context-empty" role="status">正在读取策略与反馈…</p>}
          {policyRead?.status === "rejected" && (
            <p className="context-empty" role="alert">{describeRuntimeError(policyRead.reason, "读取策略失败")}</p>
          )}
          {policy && (active ? (
            <>
              <div className="run-numbers">
                <span>现行策略 <b>{active.policy_id}</b></span>
                <span>目标 <b>{active.target}</b></span>
                <span>租约状态 <b>{active.lease_state ?? "未记录"}</b></span>
              </div>
              <p className="run-hint">
                到期时间 {active.expires_at ?? "未记录"} · 参数 {JSON.stringify(active.patch ?? {})}
              </p>
              {policy.expired && <p className="run-hint">该策略已过期，后续运行按服务端校验结果处理。</p>}
            </>
          ) : <p className="context-empty">运行服务当前没有已启用的策略。</p>)}
          {observationRead?.status === "rejected" && (
            <p className="context-empty" role="alert">{describeRuntimeError(observationRead.reason, "读取反馈失败")}</p>
          )}
          {observations && (observations.observations.length ? (
            <>
              <div className="run-numbers">
                <span>反馈记录 <b>{observations.summary?.count ?? observations.observations.length}</b></span>
                <span>固定样本 <b>{observations.summary?.fixture_count ?? "未统计"}</b></span>
              </div>
              <ul className="evolution-feedback-list">
                {observations.observations.slice(0, 4).map((item) => (
                  <li key={item.observation_id ?? item.created_at ?? item.topic}>
                    <strong>{item.topic ?? "主题未记录"}</strong>
                    <span>
                      {item.fixture_mode === true ? "固定样本" : item.fixture_mode === false ? "真实运行记录" : "来源未标记"}
                      {" · "}{item.q0_status ?? item.status ?? "状态未记录"}
                    </span>
                    <div>
                      <code>{item.run_id ?? "运行编号未记录"}</code>
                      {item.observation_id && <code>{item.observation_id}</code>}
                    </div>
                  </li>
                ))}
              </ul>
            </>
          ) : <p className="context-empty">账本还没有反馈记录。</p>)}
        </>
      )}
      <p className="run-hint">
        策略准入与租约管理在本地 CLI 完成。反馈用于评估改进，也可按运行记录复查。
      </p>
    </section>
  );
}
