---
id: efficacy-compiler
name: 效力编译器
stage: S0
version: 0.2.0
status: draft
owner: research-agent
inputs:
  - ResearchBrief
  - EvidenceLedger
  - Budget
  - MethodId
  - ProvenanceLedger
outputs:
  - WiringPlan
  - Refusal
  - FalsificationBudget
  - MethodEfficacyContract
tools:
  - efficacy.compile
  - efficacy.validate
gates:
  - G1
  - G2
invariants:
  - 只编译与核验研究接线，不创建 Claim/EA/Verdict，不写门禁判定
  - 推论规则是封闭集合；证据形态不足时必须拒答，不能用自然语言理由绕过类型检查
  - 每个可答计划必须带一个可失败的反事实翻转测试，且预算优先给翻转测试
  - 编译结果是 advisory：不替代 G1/G2/S5b/G5 人签，不改变 pipeline 的物理阶段顺序
  - 不联网、不调用模型、不执行实验
  - 方法契约必须绑定证据形态、独立单位、推论范围与来源要求；通用规则不能替代方法约束
  - 证据数量不足或来源要求缺失时必须结构化拒答，不得由自然语言理由绕过
---

# 效力编译器（下一代科研智能体的原型切片）

## Purpose

把一个研究 brief 编译成方法绑定的「证据形态 → 独立单位 → provenance → 推论规则 → 结论范围」合法接线，并在证据、来源要求或方法范围不足时给出可计算、可解释的拒答。它不执行研究，只回答当前设计最多能支持什么主张，以及什么最小测试会推翻它。


## Contract

- 输入：ResearchBrief（问题、目标主张强度、领域、可选 method_id/component_claim）、EvidenceLedger（forms、可选 independent_units/instances/provenance）、Budget、MethodId、显式 allowed_steps。
- 方法契约：每个方法绑定 canonical evidence form、inference rule、independence key、按主张强度变化的独立单位下限、required/conditional provenance、collection steps、flip test、terminal mode 与 scope reason。
- 输出：WiringPlan 或 Refusal；计划同时带 MethodEfficacyContract 及其 contract_sha256、独立单位读数、来源要求、开放威胁、翻转预算与 decision_ready。
- 拒答：method_scope_violation / missing_provenance / insufficient_independent_units / no_licensed_inference；不得静默降级主张强度。
- 证据边界：allowed_steps 只表示本轮授权，不表示步骤已执行；编译器不生产证据、不创建 Claim/EA/Verdict、不改变人工门。


## Current Implementation

- modules/efficacy-compiler/registry.json：7 种证据形态、6 种推论规则、11 个产证步骤、10 个方法契约；通用规则保留用于未绑定方法的 advisory 原型。
- research_agent/efficacy_compiler.py：加载时 fail-closed 校验注册表；方法绑定只接受 canonical 证据形态与显式 independent_units；重放 allowed_steps 验证端口与来源要求；validate_plan 核对契约全文、SHA-256、翻转测试、成本与预算。
- CLI efficacy forms|plan|validate；plan 支持 --method，brief 也可声明 method_id。
- tests/test_efficacy_compiler.py：23 项覆盖通用编译、仓库/准实验/问卷/案例/设计科学/ML 的方法边界、canonical 绑定、显式独立单位、来源缺失与计划篡改。


## Boundaries

- 方法绑定改变的是 advisory 推论许可，不是 Claim/Closure/签名语义；terminal_mode 只说明未来出口，当前不会自动签署或导出。
- 同一证据形态在不同方法下可有不同许可：observational-statistical 在仓库挖掘只支持关联，在准实验只有识别策略与敏感性分析齐全时才支持因果。
- 方法绑定必须使用声明的 canonical 证据形态；准实验不能拿 repo_observation 代替 grouped_measurement。
- 方法绑定的 EvidenceLedger 必须显式给出 independent_units，且独立单位数不得超过已持有实例数；raw record 数不能自动充抵。
- provenance 字符串是声明，不是真实性证明；编译器不验证访谈、问卷、仓库快照或实验是否真的发生。
- 未实现采集器的方法仍只能在外部证据登记后编译，不得把 allowed_steps 当已执行。


## Minimal Change Workflow

1. 先改本文件 Contract 或 Current Implementation；
2. 升 version + Changelog；
3. 改编译器 + 测试 + CLI；
4. 跑 `python -m unittest discover -s tests -v` 与 `python -m research_agent plugin export`。

## Changelog

- 2026-11-26 · v0.2.0 · status=draft · 方法绑定的效力契约：区分仓库观察、准实验、基准、案例、问卷与设计周期，按独立单位和 provenance 判定推论许可
- 2026-11-25 · v0.1.0 · 初始 draft：证据形态 × 推论规则的封闭类型系统、按端口依赖推导的接线编译、拒答与可失败翻转预算；只做 advisory 编译，不创建 Claim/EA/门禁判定。
