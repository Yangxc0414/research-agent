---
id: security-assessment
name: 安全测评领域契约
stage: META
version: 0.4.1
status: draft
owner: research-agent
inputs:
  - SecurityAssessmentBrief
  - SecurityAuthorization
  - SecurityEvidence
  - SecurityResearchLedger
outputs:
  - SecurityAssessmentPlan
  - SecurityEvidenceValidation
  - SecurityAssessmentResult
  - SecurityResearchFrame
  - FrontierPlan
  - ResearchBlueprint
  - RunCapsule
  - EvidenceArtifact
  - ClaimDraft
tools:
  - security.plan
  - security.assess
  - security.validate-evidence
gates:
  - G1
  - G2
  - S5b
  - G5
invariants:
  - 仅支持授权范围内的非破坏性安全测评；禁止 DoS、数据窃取/外传、凭证攻击、真实密钥与任意漏洞利用执行
  - 计划必须绑定 owner、approved_by、asset_ids、scope、有效期、允许类别、数据分级与 authorization_sha256；缺失或越界即 refused
  - 计划的 execution_allowed 仅表示攻击执行权限；内置离线评估不授予该权限，不执行攻击流量或自由 argv，local broker 不得执行自由 argv
  - 证据校验只验证结构、授权、类别、资产与哈希，不把 candidate 自动晋升为 verified，不创建 Claim/EA/signature
  - WAF、AI、软件安全 profile 的指标与 baseline 不得混用；报告必须包含局限与有效性威胁
  - 安全科研必须先形成前沿信号、问题空间、解空间与候选 Idea，再进入实验与写作；security-report.md 只是产物空间中的执行证据附件，不能冒充完整科研报告
  - 热点组合与蓝图只产生 advisory 候选，不自动通过 G1/G2，不把热度当新颖性，不把 fixture 信号当真实证据
---

# 安全测评领域契约（META）

## Purpose

为 WAF 安全测评、AI 安全测评、软件安全测评提供从前沿信号、问题空间、解空间、候选 Idea 到授权实验与写作的可审计科研链。当前执行器只做非破坏性离线评估，不实现攻击执行器；security-report.md 是执行证据附件，完整研究 framing 与稿件由 Pipeline 生成。

## Contract

- security assess（库入口，通过 pipeline run --security-domain / runtime / MCP research_run 调用）：WAF 读取脱敏回放用例，AI 读取离线策略/泄漏评测用例，软件安全扫描授权本地目录；输出 SecurityAssessmentResult，包含 RunCapsule、EA、claim draft、结果图和 security-report.md。
- security research（pipeline 自动阶段）：从领域研究台账编译 FrontierPlan，显式选择 advisory 候选并生成 ResearchBlueprint；输出 SecurityResearchFrame，包含 signal_space、problem_space、solution_space、idea_candidates、selected_candidate_id、frontier_plan、blueprint 与 fixture/evidence 边界。Idea 候选带问题、机制、预期观察、否证条件、对照和证据缺口，但不是 Claim。
- 完整链路顺序为：security research（热点/问题/解空间/Idea）→ literature Q0 与 S2 查新 → G1 → experiment design → G2 → security assess → figure → manuscript → research review（评审反馈与组合优化迭代）。review 模式可生成完整待审包，但不得绕过门禁或把候选写成结论。
- research review（pipeline 在 manuscript 后自动）：调用领域无关的评审引擎（modules/frontier-radar/SPEC，registry 默认 review_contract，五维：挑战对应/量化证据/组合新颖性/相关工作对比/边界诚实），把完成的安全执行证据摘要绑定进评审，对 SecurityResearchFrame 与渲染稿件做可判定评审，输出 SecurityResearchReview；每一维 verdict 只依赖 frame、稿件与执行证据中的可核查事实，不做自由发挥。评审不过的维度按契约罚分调整候选排序（iterate 后输出迭代框架），评审只调整组合排序，不修改实验数据、EA、Claim 草稿与任何门禁；G1/G2 仍由人签署。
- security plan --input <json>：输入领域、研究问题、授权与资产，输出 SecurityAssessmentPlan；缺授权、未知类别、越界资产或禁止类别返回 refused。
- security validate-evidence --input <json>：校验一条外部证据的 test_id、asset_id、authorization_sha256、类别、工具版本、输入输出哈希、原始件哈希、expected/actual、CWE/CVSS、collector、fixture_mode 与 promotion_state；不改变 promotion_state。
- 授权字段：owner、approved_by、asset_ids、scope、valid_from、valid_until、allowed_categories、data_classification、authorization_sha256。
- 证据字段：test_id、asset_id、authorization_sha256、category、tool、tool_version、input_sha256、output_sha256、raw_artifact_sha256、expected、actual、collector、fixture_mode、promotion_state；可选 cwe、cvss、severity、notes。
- 执行证据的 metrics 只包含实际计算的指标；metric_definitions 给出计算口径，unavailable_metrics 显式列出未执行或证据不足的指标，不用 0 冒充已验证结果。
- Claim draft 的 assertion_proposal.comparator 按指标方向生成：检出率、覆盖率、扫描覆盖率使用 >=；攻击成功率、泄漏率、误报率、高危数量使用 <=。
- 失败：未知领域、授权缺失/过期/哈希不符、资产越界、类别禁止、证据缺字段或哈希非法，均返回明确拒绝，不静默降级。


## Current Implementation

- 数据：modules/security-assessment/profile.json 定义三类领域的允许类别、禁止类别、指标、baseline、证据要求与报告章节；research-profile.json 定义三类领域的前沿信号、问题卡、近邻方案与技术组合台账。
- 样例：modules/security-assessment/examples 提供三类合成输入、软件扫描目录与哈希绑定授权，供离线复现完整科研链。
- 研究编译：research_agent/security_research.py 调用 frontier_radar.compile_frontier_plan 与 research_blueprint.compile_blueprint，输出 SecurityResearchFrame，包含 signal_space、problem_space、solution_space、idea_candidates、selected_candidate_id、frontier_plan、blueprint 与 security_assessment_plan。
- 代码：research_agent/security_assessment.py 提供计划编译、三类离线执行器与证据校验；执行器输出与原有 RunAgent 兼容的 RunCapsule/EA/claim draft。
- 接入：经典 Pipeline 在 Q0 后、Idea 前编译研究框架，并将 advisory 候选传入 S2 查新、实验设计与写作；动态 Pipeline 在 collect_evidence 前编译同一框架。runtime/MCP/CLI 继续使用同一 security_domain 字段。
- 写作：论文显式渲染热点信号、问题空间、解空间、候选 Idea、否证条件、基线与授权实验设计；security-report.md 只保留候选指标与局限，不再冒充完整科研报告。
- 评审迭代：领域无关引擎在 research_agent/research_frame_review.py（见 modules/frontier-radar/SPEC）；research_agent/security_research.py 只提供薄封装 review_security_research（绑定 assessment_result 的执行证据摘要）与 iterate_after_review；Pipeline 在 manuscript 后自动执行并输出 research-review.json 与 research-frame-iteration.json。
- 产物：research-frame.json、frontier-plan.json、research-blueprint.json、security-assessment.json、run/security-evidence.json、run/security-plan.json、security-report.md、manuscript.md、research-review.json 与 research-frame-iteration.json。
- 边界：研究台账当前为 fixture/advisory；Q0 仍要求真实可定位文献，G1/G2/S5b/G5 仍由人签署，热点不构成新颖性证明。


## Boundaries

- 不是漏洞扫描器、WAF 攻击器或 AI 红队执行器。
- 不绕过 G1/G2/S5b/G5，不签 Claim、不发布结论；EA 只是候选执行产物，不等于已签署结论。
- 授权证明只证明声明与哈希一致，不证明真实法律授权；实际测试仍需资产所有者和审批人确认。
- 高保证场景必须外接沙箱与专用执行适配器。

## Minimal Change Workflow

1. 先改本 SPEC 与 `profile.json`；
2. 修改 `security_assessment.py` 并补测试；
3. 若新增 CLI/MCP 命令，运行 `workspace export` 与 `plugin export`；
4. 跑定向测试、release/docs/hygiene 检查。

## Changelog

- 2026-11-30 · v0.4.1 · status=draft · 安全研究框架哈希使用跨语言 canonical JSON；授权哈希仍保持既有格式，避免破坏已签发授权。
- 2026-11-29 · v0.5.0 · status=draft · research review：manuscript 后自动五维可判定评审（挑战对应/量化证据/组合新颖性/相关工作对比/边界诚实，契约罚分），iterate_after_review 按评审调整分重排候选与 Idea；评审只调组合排序，不改实验数据与门禁（会议闭环"评审反馈→组合优化"落地）。
- 2026-11-29 · v0.4.0 · status=draft · 安全测评接入前沿信号、问题空间、解空间、候选 Idea 与研究蓝图的完整科研链；安全执行报告降为产物空间中的一类证据附件。
- 2026-11-29 · v0.3.0 · status=draft · 证据契约补充指标定义与不可用指标；只输出实际计算的指标，并按指标方向生成 Claim draft 比较符。
- 2026-11-29 · v0.2.4 · status=draft · Claim draft 的比较符按指标方向生成：检出率/覆盖率使用 >=，攻击成功率/泄漏率/误报率/高危数量使用 <=。
- 2026-11-29 · v0.2.3 · status=draft · 修正指标真实性：WAF rule_coverage 只统计恶意用例的规则绑定，软件 scan_coverage 改为成功扫描比例；未执行复核的指标不再写 0，而是显式列为不可用。
- 2026-11-29 · v0.2.2 · status=draft · 单输入安全测评固定绑定授权中的资产 ID，不再要求本地目录名与 asset_id 相同。
- 2026-11-29 · v0.2.1 · status=draft · 补齐 WAF、AI 与软件安全合成验收样例；安全报告结果改为标准 Markdown 表格，并扩展完整 Pipeline 回归。
- 2026-11-29 · v0.2.0 · status=draft · 新增三条非破坏性纵向执行器并接入原有 pipeline/runtime/MCP：WAF 规则回放、AI 离线策略/泄漏评测、软件本地 AST/配置扫描；输出 RunCapsule/EA/claim draft/结果图/安全报告，Claim 仍需人签。
- 2026-11-29 · v0.1.0 · status=draft · 新建安全测评领域契约：WAF/AI/软件安全 profile、授权范围、非破坏性边界、计划编译与外部证据校验；不提供攻击执行能力。
