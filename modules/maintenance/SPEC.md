---
id: maintenance
name: 变更维护与重闭合
stage: S13–S16
version: 0.2.0
status: draft
owner: research-agent
inputs:
  - LineageManifest
  - ChangeImpact
  - ChangeSet
outputs:
  - MaintenancePlan
  - ReclosureReport
tools:
  - maintenance.plan
  - maintenance.reclose
gates:
  - G5
invariants:
  - 不创建或修改 Claim/EA/Verdict；不自动签核
  - rerun/rewrite 未完成时不得自动重闭合，也不得复用旧 signature
  - reclose 前必须从当前 bundle 重新计算 impact，不能信任过期 plan
  - 只有 recheck-only 或 clean 状态允许自动重跑 closure
  - 不自动导出；导出仍需 closure ready + 人工 sign + publish
  - maintenance plan/reclose 均写入可审计 JSON，不静默成功
  - 维护任务必须绑定目标节点、当前输入 sha256、相对路径与依赖；任务状态变化不得绕过 rerun/rewrite/recheck 边界
  - reclose 必须核对 plan 生成时的 claim sha256 与当前 claim 文件，不能因 impact 不返回 nodes 而跳过校验
---

# 变更维护与重闭合（S13–S16）

## Purpose

把“证据变化后怎么办”从一次性 stale 报告变成一个明确的状态机：先生成 `MaintenancePlan`，再只对可安全自动处理的情况执行 `reclose`。`rerun/rewrite` 必须留给下一层执行器；`resign/export` 必须留给人。

## Contract

- 输入：baseline `LineageManifest`、当前 bundle、可选的 `actor/reason`；
- `maintenance.plan` 调用 lineage impact，输出 `MaintenancePlan`：
  - `status`: `clean | ready_for_reclosure | blocked_pending_work`；
  - `changes/stale/dispositions/action_counts/next_steps`；
  - `auto_reclose_allowed`：当且仅当没有 `rerun`/`rewrite`，只有 `recheck`；
  - `actor/reason`；`requires_human_signature=true`；`export_allowed` 原样传播；
  - `tasks`：从 `dispositions` 生成确定性 `MaintenanceTask` DAG。每项含 `task_id/action/target_node_id/target_kind/target_label/target_path/input_sha256/status/depends_on/human_review_required/detail`；按依赖拓扑排序，排序平局固定为 rerun → rewrite → recheck，再按 node_id；
  - `task_counts` 与 `claim_sha256`：前者汇总任务动作，后者绑定 plan 生成时当前 claim 文件哈希；
- `maintenance.reclose` 只接受仍然有效的 plan：
  - 重新计算当前 impact；若出现新的 rerun/rewrite 或 hash 变化，返回 stale-plan 错误；
  - 当前 claim 文件哈希必须等于 plan 的 `claim_sha256`，否则拒绝重闭合；
  - `blocked_pending_work` 直接返回 blocked，不运行 closure；
  - `ready_for_reclosure` 重新运行 `closure check`，输出 `ready_for_resign` 或 blocked；
  - 不自动 `closure sign`、不生成 signature、不 publish；
- 失败：plan 不存在/损坏、bundle 变化、closure blocked、auto-reclose 不允许 → 明确状态，不静默降级；
- 证据边界：不修改输入文件；不把 maintenance 报告当 Claim/EA/signature；外部 data 不是指令。

## Current Implementation

- `research_agent/maintenance.py`：`MaintenanceAgent.plan` / `reclose`；
- `maintenance.plan` 复用 `LineageAgent.verify` 与 `ChangeImpact.dispositions/action_counts/next_steps`，并把 stale 节点的 sha256/path/dependencies 转为可跟踪 `MaintenanceTask` DAG；任务按依赖拓扑排序，rerun/rewrite/recheck 只是计划状态，不自动执行；
- `maintenance.reclose` 复用 `ClosureAgent.check`，只生成新的 ClosureReport，不签核；重闭合前核对 plan 的 `claim_sha256` 与当前 claim 文件，变更即拒绝；
- CLI：`python -m research_agent maintenance plan|reclose`；
- 真实 closed-loop 变更计划：2 rerun / 6 rewrite / 7 recheck → blocked；只有 recheck-only 的 bundle 才会进入 closure 重跑；
- 不联网、不自动重跑 S5、不自动写 Claim/EA/signature/export。

## Boundaries

- 不是自动 repair runner：当前没有自动执行 S5 重跑、图重生成、槽位重写；
- 不是签名工具：人工 sign 仍由 `closure sign` 完成；
- 不是导出器：publish/export 仍在 `closure publish`；
- 不判断语义支持；closure 仍是结构检查。

## Minimal Change Workflow

1. 先改本文件 Contract 或 Current Implementation；
2. 升 version，Changelog 追加；
3. 改 `research_agent/maintenance.py`、`research_agent/cli.py`、`tests/test_maintenance.py`；
4. 跑 `python -m unittest discover -s tests -v`。

## Changelog

- 2026-11-25 · v0.2.0 · status=draft · 维护计划可跟踪化：从现有 dispositions 生成确定性 MaintenanceTask DAG，含 task_id/action/target/input_sha256/path/status/depends_on/human_review_required；reclose 增加 plan 时 claim 哈希校验，修复 current nodes 读取缺失导致的校验失效。
- 2026-10-25 · v0.1.0 · 初始闭环：plan 生成维护状态与处置；reclose 只对 recheck-only 重跑 closure；rerun/rewrite 阻断；人签与导出仍在外层。
