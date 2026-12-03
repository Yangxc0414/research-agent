---
id: research-blueprint
name: 研究蓝图编译
stage: S0–S12
version: 0.3.1
status: draft
owner: research-agent
inputs:
  - FrontierLedger
  - CandidateId
  - ResearchBrief
  - EvidenceLedger
  - EvidenceState
  - Budget
  - SecurityAssessmentPlan
outputs:
  - ResearchBlueprint
  - BlueprintRefusal
  - CompositionSearchSpace
  - EvidenceGenerationPlan
tools:
  - blueprint.compile
  - blueprint.validate
gates:
  - G1
  - G2
invariants:
  - 只读组合既有编译器与注册表；不创建 Claim/EA/Protocol/Gate/Signature/Closure/Export
  - 蓝图必须绑定 frontier plan、method contract、orchestration plan、workflow plan 与 writing contract 的 SHA-256
  - 提供 security_assessment 输入时，蓝图必须绑定安全测评计划哈希；授权缺失、越界或禁止类别返回 refused，执行始终 disabled
  - 证据生成计划必须区分原始采集、API 辅助归纳和确定性验收；API 输出只是候选材料，不能直接成为 EA/Claim
  - API 辅助必须声明模型模块、用途、输入引用、输出 schema、校验规则和证据晋升条件；未经验证的总结不得进入 EvidenceLedger
  - 蓝图编译不联网、不调用模型；真实 API 调用需要显式模型绑定与网络/执行许可
  - API 不得生成实验测量值、修改冻结后的数据/指标/切分/停止规则，或绕过人工门
  - 候选选择必须显式；多候选时不得静默替人做 G1
  - 方法许可不足或证据/provenance 不足时必须返回结构化拒答，不得降低主张强度绕过
  - 工作流 unsupported 活动或端口必须保留为缺口，不得伪造 handler 或数值 Claim
  - 评审反馈在 G1 前只能改组合字段；G2 后数据、指标、切分、停止规则和基础设计冻结，变化必须另立协议版本
  - 搜索算法只能生成或排序蓝图候选，不能绕过证据、方法许可、人工门和写权限
  - 蓝图 ready_for_g1 只表示可提交人工选题，不表示已通过 G1/G2 或可执行实验
---

# 研究蓝图编译（S0–S12）

## Purpose

把会议要求的“年份/关键词热点 → 待解决问题 → 概念/问题组合 → 方法选择 → 活动编排 → 证据要求 → 标准化写作”编译为一个可哈希、可验证、可被搜索算法消费的研究蓝图。它不替代前沿检索、方法注册表、效力编译器或工作流运行时，而是把这些已有能力编成同一条研究契约。

## Contract

- 输入：
  - `FrontierLedger`：年份、关键词、领域、signals、problems、existing_solutions、composition_links 或 technical_combinations；
  - `CandidateId`：必须显式指定；
  - `ResearchBrief`：问题、领域、目标主张强度、可选预算；
  - `EvidenceLedger`：当前已持有证据形态、独立单位、instances 与 provenance；
  - `EvidenceState`：工作流已完成端口与事实；
  - `Budget` 与显式 `allowed_steps`；
  - 可选 `SecurityAssessmentPlan` 输入：领域、授权、资产与测试类别；只编译计划与证据边界，不执行测试。
- 处理：
  1. 调用 `frontier_radar.compile_frontier_plan`；
  2. 解析指定 candidate 与 method；
  3. 调用 `efficacy_compiler.compile_plan` 检查方法许可、证据和翻转预算；
  4. 调用 `orchestration_plan_with_why` 生成方法顺序及出处；
  5. 调用 `compile_workflow` 生成活动 DAG、并行波次、循环和 unsupported 缺口；
  6. 从方法 collection steps 与 flip test 生成 `EvidenceGenerationPlan`：区分本地/人工采集、API 辅助归纳、输出 schema、 provenance、确定性验收和证据晋升条件；
  7. 生成 challenge→method module→RQ→evidence→manuscript section 的写作契约；
  8. 生成 pre-G1 composition-only 与 post-G2 frozen 的评审边界。
- 输出：`ResearchBlueprint`，包含 `blueprint_id/blueprint_sha256`、输入摘要、candidate、method_contract、efficacy_plan、orchestration_plan、workflow_plan、evidence_generation_plan、evidence_requirements、writing_contract、review_scope、stop_conditions、gaps 与 `status`。
- 状态：
  - `ready_for_g1`：候选、方法、证据要求和工作流均可解析，等待人工 G1；
  - `needs_evidence`：方法或主张需要更多证据/provenance；
  - `refused`：候选不存在、前沿拒绝、方法不许可或工作流存在不可绕过缺口。
- 失败：输入 schema 非法、未知 candidate/method、编译器异常时返回明确错误；不得静默改用默认方法。
- 证据边界：蓝图是 advisory 编译产物，不创建 Claim/EA/gate/signature，不执行实验，不自动开始写作。

## Current Implementation

- `research_agent/research_blueprint.py`：唯一组合实现；`compile_blueprint` 复用前沿、效力、方法编排和工作流编译器，`validate_blueprint` 重算蓝图及子计划哈希。
- `modules/research-blueprint/registry.json`：证据步骤的采集模式、API 辅助阶段、输入输出 schema、校验和晋升规则。
- CLI `blueprint compile|validate` 与 MCP `research_blueprint` 已接入，共用同一库函数；MCP 只读，CLI 仅在显式 `--output` 时写蓝图 JSON。
- 第一版不实现 RL/MCTS；输出封闭搜索空间，供后续算法在同一约束内生成和排序候选。

## Boundaries

- 不把热度当新颖性，不把引用存在当语义支持；
- 不自动选择候选，不自动通过 G1/G2；
- 不把 allowed_steps 当已执行证据；
- 不修改冻结后的实验数据、指标、切分或停止规则；
- 不让模型或搜索算法直接写 Claim/EA/gate/signature/export；
- 不保证非统计方法已有真实 handler；unsupported 必须显式保留。

## Minimal Change Workflow

1. 先改本文件 Contract 或 Boundaries。
2. 实现 `research_agent/research_blueprint.py` 与 `tests/test_research_blueprint.py`。
3. CLI/MCP 接入后补工具面与 dispatch 测试。
4. 用真实示例台账和合成反例验证。
5. 跑全量测试、workspace/plugin export、docs audit、repo hygiene 与 release 检查。

## Changelog
- 2026-11-30 · v0.3.1 · status=draft · 蓝图及子计划哈希统一使用跨语言 canonical JSON，修复前端 1.0→1 序列化导致的蓝图校验失败。
- 2026-11-29 · v0.3.0 · status=draft · 可选接入 security_assessment 计划：授权/资产/类别校验失败即 refused，成功则计划哈希进入蓝图与写作契约；不开放测试执行，不改变 Claim/EA/人工门。
- 2026-11-28 · v0.2.0 · status=draft · 新增 EvidenceGenerationPlan：把原始采集、API 辅助归纳、输出 schema、provenance、确定性验收和证据晋升条件编入蓝图；API 输出不直接成为 EA/Claim，编译阶段不联网。
- 2026-11-28 · v0.1.2 · status=draft · 接入 CLI `blueprint compile|validate` 与 MCP `research_blueprint`，补三面一致性与工具 schema；蓝图契约和只读边界不变。
- 2026-11-28 · v0.1.1 · status=draft · 实现蓝图编译与哈希校验：显式候选、方法许可、证据缺口、工作流 DAG、写作契约和评审作用域全部绑定到同一蓝图；不改变 Claim/EA/人工门权限。

- 2026-11-28 · v0.1.0 · status=draft · 新建研究蓝图契约：把前沿候选、方法效力、活动编排、证据要求和写作骨架编成可哈希对象；搜索只能在该空间内进行，不改变人工门和 Claim/签名权限。
