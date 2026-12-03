---
id: method-registry
name: 研究方法注册表（阶段 × 方法）
stage: META
version: 0.10.1
status: draft
owner: research-agent
inputs:
  - StageId
  - MethodId
  - MethodPair
  - ResearchBrief
  - DesignPayload
outputs:
  - MethodList
  - MethodDefinition
  - StageMethodMatrix
  - TaskCard
  - MethodCheckReport
  - PipelineStagePlan  # ordered plan: topological stage order + per-stage execution contracts
  - OrchestrationPlan  # design/177: metamodel-derived order + contracts + port dependency edges
  - OrchestrationPlanWithWhy  # design/180: + per-edge/per-contract sourced order rationale + invariant gate layer
  - MethodExecutionContext  # design/182: stage-bound task/checks/constraints/role + context_sha256
  - MethodDiff  # structural difference between two methods (validity/evidence/order)
  - MethodRecommendation  # advisory ranking of methods for a research brief
tools:
  - method.list
  - method.show
  - method.matrix
  - method.card
  - method.check
  - method.diff
  - method.recommend
  - method.plan  # design/180: read-only metamodel plan + sourced order rationale
  - method.adapt  # design/181: brief -> recommended method -> derived orchestration (advisory)
  - method.conformance  # design/181: executed coverage/order vs method-derived plan (read-only)
gates: []
invariants:
  - 注册表是数据不是门禁：检查结果只作 advisory，不改变 claim/EA/closure/signature 语义
  - 阶段顺序由元素端口依赖推导（拓扑），不由 wiring 数组位置或方法偏好决定；声明顺序违反依赖即拒绝加载
  - 每个阶段是元模型的契约实例：requires/produces/human/gate 来自 elements，iteration/tasks/checks 来自方法数据
  - 人签阶段（human=true）的产物列入 locked_outputs，策略空间不得改写；gate 不随方法变化
  - 拓扑遇到环、缺失上游端口或空 wiring 时 fail-closed，不猜顺序
  - 每个方法必须声明非空 cannot_support，否则拒绝加载
  - 每个方法必须引用至少一条指导性文献（key/citation/mandates 齐全）
  - 每个方法必须声明 `validity_focus`（主类型 + 次类型），取值限于封闭词表；主类型不得重复出现在次类型
  - 每个方法必须声明 `iteration_rule`（fixed/saturation/cycle/convergence + 停止条件的文字说明）
  - 每个组合接线步骤必须有非空 `rationale`：回答“为何是这个顺序”，而不是只记录顺序
  - 注册表必须带 `not_research` 对照：至少列出一种不算研究的形态及其缺失要素
- 每个方法必须声明 `selection_signals`（短语 + 1..3 权重），用于按研究内容排序候选；推荐是 advisory，不选方法、不读门
  - fit_stages 与 stage_tasks 必须落在已声明阶段内；未知阶段直接拒绝
  - 缺字段按 fail-closed 报告；TODO(...) 占位等同未填写
  - 不联网、不写项目产物、不创建 Claim
---

# 研究方法注册表（阶段 × 方法）

## Purpose

把导师提出的「研究阶段 × 研究方法」二维矩阵变成**可执行的数据**：给定阶段与方法，产出一张任务卡——该阶段在方法约束下必须写清哪些协议字段、产出哪些 artifact、按哪些章节报告、最常见的缺陷是什么。

本模块明确不解决：不实现统计检验、不生成研究内容、不替代 G2/S5b 的人工判断；它只把"方法要求什么"显式化，让人和 agent 都能核对。

## Contract

- 输入：
  - `StageId`：`S0` / `S1` / `S1b` / `S2-S3` / `S4` / `S5` / `S5b` / `S6` / `S8-S12` / `S13-S16`
  - `MethodId`：注册表内的 10 个方法之一（SLR、仓库挖掘、受控实验、准实验、基准评测、案例研究、调查、设计科学、行动研究、迭代 ML 实验）
  - `DesignPayload`：任意设计/预注册 JSON（`experiment.json`、study preregistration 等）
- 输出：
  - `MethodList` / `MethodDefinition`
  - `StageMethodMatrix`：每个阶段的 (方法, 该阶段任务, 检查项)
  - `TaskCard`：stage + method 合并后的必填字段、artifact、检查、报告章节、指导文献、`cannot_support`、`applicable`
  - `MethodCheckReport`：逐检查项 pass/missing + `status=advisory_ok|advisory_missing`
- 失败：
  - 注册表 schema 不符、id 重复、未知阶段、缺 cannot_support/guidelines/checks → `MethodRegistryError`
  - 未知方法/阶段 → 报错并列出已知值
- 证据边界：只读投影；`MethodCheckReport` **不是门禁判定**，不写任何文件。
- `MethodExecutionContext`（v0.10.0）：`execution_context(method_id, stage)` 合并任务卡、协议字段、检查项、指导文献、报告章节、cannot_support、证据形态/推论规则/方法论约束与阶段角色，带确定性 `context_sha256`。它进入阶段 Request 与模型 payload，并由 pipeline 落 `method-context.json` / `method-check.json` / `method-support.json` / `method-stage-receipts.json`；仍是 advisory，不改变 G1/G2/S5b/G5 或 Claim/Closure 语义。

## Current Implementation

- 数据：`modules/method-registry/registry.json`（`ese-method-registry-0.7`，10 方法 × 10 阶段）——方法的指导文献、协议字段、效度重点、artifact、`cannot_support`、检查项、报告章节与逐阶段任务。
- 代码：`research_agent/method_registry.py`——`load_registry`（含 fail-closed 校验）、`list_methods`、`get_method`、`matrix`、`task_card`、`check`、`pipeline_stage_plan`、`execution_context`。
- CLI：`python -m research_agent method list|show|matrix|card|check`（只读；`check` 读设计 JSON 并输出 advisory 报告）。
- 测试：`tests/test_method_registry.py` 覆盖注册表完整性、矩阵、任务卡、advisory 检查、TODO 占位、CLI 退出码与执行上下文确定性；pipeline/runtime 注入见 `tests/test_method_orchestration.py`、`tests/test_pipeline.py`、`tests/test_runtime.py`。
- 不联网；不改任何产物；Python 3.8 兼容。

## Boundaries

- **不是门禁**：`method check` 返回 `advisory_missing` 也不会阻断 pipeline、claim 或 closure；接门禁需要单独的设计评审与人工确认。
- **不是方法的替代品**：注册表只记录"该方法的指导文献要求什么"，不保证执行质量；方法能力由人和评审判断。
- **不覆盖数学/自然科学方法**：当前注册表只覆盖 ESE 方法；其它领域应新增注册表条目或独立注册表。
- **不自动写协议**：任务卡给出字段名与要求，内容仍由人/agent 填写并负责任。
- 文献条目是**导航**，不是对原文的复述；引用准确性需在精读时核对版本。

## Minimal Change Workflow

1. 先改 `registry.json`（新增方法或检查项）并保持 schema；
2. 跑 `python -m unittest tests.test_method_registry`；
3. 若新增 CLI 命令：`python -m research_agent plugin export`；
4. 若模块版本变化：`python -m research_agent workspace export`；
5. 不把检查项直接接进门禁；如确需，另写设计文档并人工确认。

## Changelog

- 2026-11-24 · v0.10.1 · status=draft · 治理语义修正：orchestration_plan_with_why 的 invariant.human_gates 只列 G1/G2/S5b/G5；Q0 保留在 stage_gate 作为自动门，不再宣称五道人门。方法页与导出数据同步。
- 2026-11-24 · v0.10.0 · status=draft · 方法执行上下文（design/182）：execution_context(method,stage) 合并任务卡、协议字段、检查项、指导文献、报告章节、cannot_support、认识论证据/推论约束与阶段角色，输出确定性 context_sha256；advisory，不改变门禁。pipeline 将上下文注入 literature/idea/experiment/run/figure/paper 请求与模型提示，并落 method-context/method-check/method-support/method-stage-receipts 回执；runtime 的 method 参数贯通 TaskRequest/PipelineRequest，方法工作台展示同一上下文预览。
- 2026-11-24 · v0.9.0 · status=draft · design/181 编排 conformance：orchestration_conformance(run_dir) 从 run-context/ese-method 解析方法，读 events 的 stage_start/skip，对账 pipeline_stage_plan 覆盖与顺序，报 supported/not_supported + missing/unexpected/out_of_order/next_action；无 method/events fail-visible，不把固定物理序伪装方法序。只读 CLI method conformance；scripts/export_orchestration_review.py 导出真实 run 报告（site/data/orchestration-review.json），前端编排自改进面板展示判定→提案→默认拒绝自动改写。tests/test_process_orchestration ConformanceTest 4 项。
- 2026-11-22 · v0.8.0 · status=draft · design/181：内容→方法→编排 自适应一等化——只读 CLI method adapt（brief→recommend_methods→orchestration_plan_with_why，信号不足/并列不猜、不套固定流程）；export_method_plans 增 selection_signals/cannot_support/validity_focus 供前端镜像同一打分；site/method 增自适应面板（brief 输入+min_score+自动应用+显示信号，实时推荐并重组，advisory 可手动改选）。tests/test_method_registry MethodAdaptTest 2 项。
- 2026-11-22 · v0.7.0 · status=draft · design/180（导师「顺序须推导且有理论依据」「变与不变」）：orchestration_plan_with_why 把端口依赖边与认识论约束 join，逐边/逐契约带方法论出处（citation/wiring rationale）+ 不变层（stage_gate/human_gates）；只读 CLI method plan；scripts/export_method_plans.py 导出 site/data/method-plans.json 供动态编排页；新增 site/method 交互页（不变元模型层静态 + 方法覆盖/顺序动态重组，≥7 实时控制，导出 JSON/SVG）。tests/test_process_orchestration 增 OrderProvenanceTest 4 项。编排级自改进（改 composition/顺序）登记 roadmap，须先过认识论校验。
- 2026-11-22 · v0.6.0 · status=draft · **元模型驱动编排（design/177）**：新增 `OrchestrationPlan` 输出与 `research_agent/process_orchestration.py`。阶段顺序改由 `elements` 的端口依赖做拓扑推导（Kahn），不再依赖 wiring 数组位置；每个覆盖阶段生成执行契约（requires/produces/human/gate/iteration/tasks/checks/locked_outputs）。`pipeline_stage_plan` 增加 `ordered_stages` 与 `stage_contracts`；`run_start` 事件分别声明 `stages`（物理序）与 `declared_order`（推导序），差距保持可见。环/缺失上游端口/空 wiring fail-closed。不改门禁、不产生 Claim、不重排 pipeline 代码块（后者仍属 174 §5 roadmap）。

- 2026-11-21 · v0.5.0 · status=draft · 新增 `selection_signals`（每方法 6 条短语+权重）与 `recommend_methods(brief)`：按研究内容命中短语排序候选，返回 ok / insufficient / ambiguous 三态，仅在 ok 时给出 `proposed`；`pipeline --method auto` 只在 ok 时采纳，并始终写 `needs_human=true`。schema 0.6→0.7。advisory 定位不变，不改变任何门。实现对应 design/168。

- 2026-11-21 · v0.4.0 · status=draft · 新增声明式字段与只读查询：`validity_focus`（效力主/次类型，封闭词表 9 项）、`iteration_rule`（fixed/saturation/cycle/convergence + 停止条件）、组合 wiring 每步 `rationale`、顶层 `not_research`（非研究形态对照）；新增 `method_diff(a,b)` 输出效力/证据/顺序结构差异。schema 0.5→0.6。动机：研讨纪要追问“为何是这个顺序”，原注册表只有顺序没有理由。不改变 claim/EA/closure/门禁语义。实现对应 design/166。

- 2026-11-21 · v0.3.0 · status=draft · 新增 advisory 输出 `pipeline_stage_plan(method_id)`：把组合驱动的槽位计划投影为 pipeline 阶段名集合，供执行器记录与发事件。契约变化仅为新增只读输出；注册表本身仍是数据不是门禁，fail-closed 加载校验不变，claim/EA/closure/signature 语义不变。实现对应 design/164，测试 `PipelineStagePlanTest` 五例。

- 2026-11-18 · v0.2.0 · status=draft · repository-mining 检查新增 mining.analysis（warn）：要求 analysis.stratification 与 analysis.permutation；advisory 语义不变
- 0.1.0（2026-11-18）：首版。9 个 ESE 方法 × 10 个阶段；任务卡、矩阵、advisory 检查与 CLI；18 例测试。承接设计文档 85。
