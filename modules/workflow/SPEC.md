---
id: workflow
name: 科研过程建模与工作流编排
stage: META
version: 0.2.1
status: draft
owner: research-agent
inputs:
  - ResearchBrief
  - MethodId
  - EvidenceState
  - GateApprovals
  - StageHandlers
outputs:
  - ResearchProcessModel
  - WorkflowPlan
  - WorkflowReceipt
  - WorkflowEvent
tools:
  - workflow.plan
gates: []
invariants:
  - 过程模型定义可复用活动的输入输出、依赖、循环、并行与终止条件，不为每种方法复制一条固定流程
  - 方法规则只改变活动组合与端口约束；Q0/G1/G2/S5b/G5 与 Claim/Closure 写权限不随编排改变
  - 活动顺序由端口依赖拓扑推导；缺失端口只能补入过程模型声明的 prerequisite 活动，不能猜测顺序
  - 证据状态决定已完成活动复用、缺口补救、循环继续与终止；预算和循环次数必须有界
  - 独立活动可并行，但人工门未批准时其下游不得执行；阶段产物结构校验失败默认阻断
  - 人工门节点不得因输出端口已存在而被 reused；外部状态文件/计划也不能跳过 G1/G2/S5b 批准
  - 工作流运行时只调用注入的 StageHandler，不直接写 Claim/EA/gate/signature/closure，也不执行实验
  - 非统计方法缺少 Claim/Closure 通道时必须显式 unsupported，不得用普通数值 Claim 冒充
  - Python 3.8 兼容；模型注册表损坏或过程模型非法时 fail-closed
---

# 科研过程建模与工作流编排

## Purpose

把会议要求的两个层次分开实现：

1. **Research Process Modeling**：定义可复用的研究活动、输入输出端口、依赖、循环、并行和终止条件；
2. **Research Workflow Orchestration**：针对具体研究问题、方法与当前证据状态，编译出 DAG 并执行、验证和调整。

本模块不替代文献、想法、实验、写作模块，也不替代人工门；它只回答“现在该调用哪些活动、为什么、何时停”。

## Contract

- 动态管线的假设活动接收与经典管线相同的前沿候选上下文。在有可定位片段并抵达 S2 时，按同一候选做一次查新，重复活动沿用本次查新回执。

- 输入：
  - `ResearchBrief`：研究问题与约束；
  - `MethodId`：方法注册表 id；`unbound` 使用确认式默认过程，但明确报告未绑定方法；
  - `EvidenceState`：已可用端口产物与事实（覆盖饱和、候选可检验、协议冻结、证据 verified、claim 已签等）；
  - `GateApprovals`：人工门批准及对应人工产物路径；运行时只读取，不创建批准；
  - `StageHandlers`：活动 id 到执行函数的映射；函数返回 `StageResult(outputs, facts, valid, errors, warnings)`。
- 输出：
  - `ResearchProcessModel`：数据驱动的活动、方法规则、缺口补救规则与终止条件；
  - `WorkflowPlan`：活动 DAG、拓扑波次、并行组、循环策略、补救活动与 unsupported 端口；
  - `WorkflowReceipt`：实际执行顺序、并行组、循环次数、门禁停点、失败原因与最终证据状态；
  - `WorkflowEvent`：工作流派生执行事件，包含活动、阶段、attempt、状态、原因、输出端口与逐端口 SHA-256；`WorkflowPlan` 带确定性 `plan_sha256`。权威哈希链仍是 run 的 `events.ndjson`，动态 adapter 会把工作流事件写入该链。
- 失败：
  - 过程模型 schema/活动/端口非法 → `WorkflowError`；
  - 必需端口无生产者且不在补救规则中 → `unsupported`，不伪造空产物；
  - handler 缺失/异常/输出不完整 → `blocked` 或 `failed`，下游不执行；
  - 人工门未批准 → `needs_human`，只保留独立可执行活动；
  - 预算或循环上限耗尽 → `exhausted`，不得无限重试。
- 证据边界：运行时只调用注入 handler；不直接创建 Claim/EA/Verdict，不改变 Q0/G1/G2/S5b/G5，不执行本地实验。

## Current Implementation

- `modules/workflow/process-model.json`：活动、方法规则、缺口补救、循环与终止的单一数据源；
- `research_agent/workflow_orchestration.py`：过程模型加载/校验、证据状态编译、拓扑波次、并行执行、循环与门禁停点；
- pipeline 的可选动态路径注册现有模块 handler；经典纵切保留用于兼容与完整稿件/闭包工具链；
- 测试覆盖确认式/探索式差异、缺口补活动、产物复用、并行、循环、终止、门禁、失败与预算上限。

## Boundaries

- 不把方法推荐当人工选择；`method=auto` 的弱信号仍不猜；
- 不自动批准 G1/G2/S5b/G5，不把 advisory 方法检查升级为门禁；
- 不为了“跑完”而给 SLR/案例/调查等方法虚构数值 Claim；
- 不执行 handler 未注册的活动，不把缺失 handler 当成功；
- 不保证并发 handler 的线程安全；接入层必须为并行活动提供独立资源或明确声明不可并行。

## Minimal Change Workflow

1. 先改 `process-model.json` 或本文件 Contract；
2. 升 version + Changelog；
3. 改 `workflow_orchestration.py` 与测试；
4. 若新增 CLI 命令，重新导出 plugin；若模块版本变化，重新导出 workspace；
5. 跑全量测试、docs audit、repo hygiene 与发布包同步。

## Changelog

- 2026-11-29 · v0.2.1 · status=draft · 人工门节点不再因输出已存在被 reused；执行层拒绝外部 plan 将人工门标记复用，防止状态文件跳过 G1/G2/S5b。

- 2026-11-28 · v0.2.0 · status=draft · 动态假设阶段接入选定候选的查新回执。
- 2026-11-25 · v0.1.0 · status=draft · 初始过程模型与工作流运行时：活动端口、方法规则、证据缺口补救、拓扑波次、并行、有界循环、人工门停点与阶段产物验证。
