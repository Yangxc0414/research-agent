---
id: scientist-two
name: ScientistTwo 自主科研闭环
stage: M1-M6
version: 0.13.0
status: pilot
owner: research-agent
inputs:
  - ScientificProblem
  - RepositoryReference
  - BenchmarkConfiguration
  - ModelGatewayConfiguration
  - ExplicitExecutionAuthorization
outputs:
  - ScientistTwoRun
  - LimitationSet
  - IdeaPool
  - ExperimentTraces
  - AblationReport
  - Manuscript
  - ReviewRebuttalReport
  - MetaReviewReport
  - IntegrityReport
tools:
  - scientist-two.run
  - scientist-two.status
gates: []
invariants:
  - 复现 ScientistTwo 的问题驱动闭环，不把已有六阶段 research-flow 改成单指标优化器
  - 每个阶段都由候选生成、critic 判定和有界 refine 组成
  - 子集筛选通过后才能进入全集实验
  - 想法进化同时利用成功与失败 traces，并保留未评估种子想法
  - 消融必须隔离组件贡献，精炼结果必须重新验证
  - peer-review 必须能触发补充实验，而不是只改文字
  - meta-review 可以回退到想法、消融和重新写稿
  - 所有代码、结果、稿件和审阅产物哈希绑定并持久化
  - 本地执行必须显式 --allow-execute，不自动安装依赖，不自动发布或签核
  - fixture 只用于流程验证，不得冒充真实 SOTA 或科学结论
---

# ScientistTwo 自主科研闭环

## Purpose

在独立 `scientist-v2` 分支中参考 ScientistTwo 论文与项目网站，复现其问题驱动的自主科研智能体。目标输入是一个科学问题和可执行代码库，输出是论文、可复现代码、实验 traces、消融结果、同行评审/rebuttal 记录、meta-review 记录和完整性审计。

## Contract

### 运行状态

一次运行保存在：

```text
<output>/<RUN-ID>/scientist-two-state.json
```

状态包含：

- `schema_version/run_id/problem/repository_path`；
- `status/current_stage`；
- `config`；
- `limitations/ideas/traces/best_idea`；
- `ablation_report/manuscript/reviews/meta_reviews`；
- `integrity`；
- 每个阶段的 attempt、error 和 artifact 哈希。

所有写操作使用原子 JSON。阶段失败保留具体错误，不用模板成功掩盖失败。

`ScientistTwoOrchestrator.resume()` 与 CLI `scientist-two resume` 可从持久化状态继续，跳过已有 artifact 的完成阶段；未完成实验会清理该阶段部分 traces 后重跑，review/meta-review 从已有轮次继续。恢复不重复执行已完成阶段的模型调用。

### Agent 角色

- Limitation Extractor / Verifier；
- Novelty Checker；
- Idea Generator / Evolver；
- Baseline / Subset / Full-Set Coding Agent；
- Subset / Full-Set Critic / Engineer；
- Selector；
- Ablation Planner / Coder / Critic；
- Initial Drafter；
- Peer Reviewer；
- Rebuttal Planner / Coder；
- Paper Enhancer；
- Meta Reviewer；
- Result Comparison Agent；
- Integrity Audit Agents。

### 模型角色路由

默认所有角色使用 `--model-profile`。CLI 可通过重复参数 `--role-profile ROLE=PROFILE` 或配置中的 `role_profiles` 为单个角色覆盖模型，例如：

```bash
--model-profile gemini-flash \
--role-profile coding=claude-code \
--role-profile ablation=claude-code \
--role-profile rebuttal=claude-code \
--role-profile writing=claude-code
```

角色路由只改变模型供给，不改变阶段契约、执行授权或证据边界。

### Novelty Search

Novelty Checker 默认在本地 `reference_papers` 中检索最相近的两篇参考。CLI `--allow-novelty-search` 显式授权后，可使用 arXiv 搜索；标题和摘要只作为线索，不自动成为已核验全文证据。检索失败时回退到本地参考池并记录错误，不把“搜索失败”当成“没有 prior art”。

### 阶段

1. **Limitation Extraction**：从问题与代码库提取可行动限制，Verifier 检查是否足以指导改进。
2. **Seed Idea Generation**：生成初始 idea，Novelty Checker 评分并按新颖性排序。
3. **Subset Evaluation**：主动审计 reproduced baseline，异常时由 Baseline Coder 修复；实施 top-N idea，Critic 输出 Bad/Good/Engineer，Engineer 有界修正。每次实验后立即运行 Validation Filter，规范违规或 reward hacking 方案直接丢弃。
4. **Full-Set Evaluation**：仅对 subset Good idea 扩展全集，Critic/Engineer 再次筛选。
5. **Idea Evolution**：利用全部 traces 生成 evolved ideas，同时探索未评估 seed ideas，Selector 选择 best idea。
6. **Ablation**：Planner 默认生成 5–6 个组件移除计划，Coder 执行，Critic 判断组件分解是否干净，必要时精炼并重新验证。
7. **Drafting**：根据 best idea、主结果和消融结果生成完整会议格式稿件，并导出 ICLR-2025 风格 LaTeX 源码。
8. **Peer Review / Rebuttal**：ScholarPeer 风格 in-distribution Reviewer 按 1–10 打分；低于阈值时 Planner 生成补充实验，Coder 执行，Enhancer 更新稿件。循环结束后调用 Stanford Agentic Reviewer 风格 held-out Reviewer，不把 held-out 分数用于当轮 refinement。两类 Reviewer 均可通过独立 HTTP 服务接入；服务不可用或未授权时回退模型角色，并在 review 中记录 `reviewer_source`。
9. **Meta Review**：Accept 或 Refine；Refine 可回到想法、消融和重新写稿。
10. **Integrity Audit**：score verification 重新运行 best workspace，核对汇总指标、逐数据集指标、代码 SHA、消融与 rebuttal 回执；specification compliance 检查实验后过滤结果；reference verification 先执行检索再把 search results 交给 Verifier，失败时调用 Writer 修复并复检；method-code alignment 由 `coding` 角色审计，失败时调用 Writer 修正方法节并复检。四类检查全部通过才输出最终稿件。

### 默认预算

复现论文附录配置：

- limitation 最多 16 轮；
- 每轮想法实验评估 2 个候选：1 个 seed + 1 个 evolved；
- 想法实验最多 4 轮，累计 4 个成功 idea 后提前停止；
- engineering 最多 2 轮；
- ablation refinement 最多 1 次；
- peer review 最多 2 轮，ScholarPeer 风格阈值 8；
- review-based refinement 最多 1 次；
- meta refinement 最多 2 轮。

配置可提供 `original_sota_metrics` 供 Full-Set Critic 对比原始 SOTA；`frontier_context` 可携带上一轮 best idea/results/code，用于迭代 frontier expansion。

每次运行完成或 resume 完成后自动导出 `frontier-context.json`，包含 source_run_id、best idea、汇总/逐数据集指标、代码 workspace 与 SHA、稿件哈希、in-distribution/held-out reviews、integrity 和 cost ledger。CLI `scientist-two frontier` 可从已有运行单独导出，下一轮通过 `--frontier-context` 直接读取。

`compile_pdf=true` 或 CLI `scientist-two render` 调用本地 LaTeX 编译器生成 PDF，保存 stdout/stderr、PDF SHA 和 `pdf-receipt.json`。编译器不可用或编译失败时明确返回失败，不伪造 PDF；本地编译不是 OS 沙箱。

`latex_template` 支持 `iclr-like`（本项目生成的非官方模板）与 `scientisttwo`（论文源码实际使用的 `google.cls`，附来源 NOTICE）。ScientistTwo 模板把 abstract 放在 `\begin{document}` 之前，并复制 class 文件到运行目录后编译。

`benchmark_grid` 可声明多个 `{dataset, command, metrics_file?}` 行。subset 与 full-set 都会逐数据集执行，向 Critic 同时提供汇总指标和 `dataset_metrics`，避免用单一 split 代替论文的完整 benchmark grid。CLI 通过 `--benchmark-grid grid.json` 读取。

运行保存 `cost_ledger`：模型调用次数、模型延迟、估算输入/输出 token、实验执行时长和估算美元成本。token 价格为 `--input-token-price` / `--output-token-price`（每百万 token），VM 价格为 `--vm-hourly-cost`；未配置价格时明确标记 `not_configured`，不伪装成零成本。

### 执行边界

- 代码仓库复制到独立工作副本；
- 命令使用 argv，不使用 shell；
- 环境变量过滤，日志和回执持久化；
- `--allow-execute` 是当次运行显式授权；
- 路径检查和过滤环境不是 OS 沙箱；
- 不自动安装依赖；
- 不自动创建 Claim、EA、签名、正式发布或 submission_ready。

## Current Implementation

初始版本提供：

- 模块化 orchestrator 与持久化状态；
- 模型角色路由与 `--role-profile ROLE=PROFILE` 覆盖；
- 本地参考库与显式授权的 arXiv novelty search；
- 实验后立即 Validation Filter；
- Baseline 主动 reproduction audit；
- Reference Verifier 检索增强与修复复检；
- Coding 角色执行 Method-Code Audit；
- Score Verification 核对汇总/逐数据集指标、代码 SHA、消融与 rebuttal 回执；
- ScholarPeer 风格 in-distribution review 与 Stanford Agentic Reviewer 风格 held-out review；
- 独立 HTTP reviewer adapter、显式网络授权与 `reviewer_source` 记录；
- ICLR-2025 风格 LaTeX 导出；
- original SOTA metrics 与 frontier context 输入；
- 多 dataset benchmark grid 与逐数据集结果；
- token/VM/时间成本账本；
- 默认 5–6 个消融计划；
- Integrity 真正重跑 best workspace，引用/方法审计失败后 Writer 修复并复检；
- 本地仓库快照、代码写入和命令执行；
- Baseline Coder 失败修复；
- Subset/Full-Set Critic 与 Engineer 有界精炼；
- 子集/全集实验协议；
- 限制、idea、trace、消融、稿件、评审和 meta-review 数据结构；
- Ablation Critic → Full-Set Engineer → Result Comparison → 重新消融闭环；
- Meta-Review Critic → Idea Refiner → 重新实验/消融/写稿闭环；
- Validation Filter、Reference Verifier、Method-Code Auditor 三类完整性审计；
- 受保护评估文件，阻止 Coding Agent 修改评测协议；
- JSON Prompt 契约与一次定向 JSON 修复；
- CLI `scientist-two run/status`；
- `scientist-two resume` 与阶段级幂等恢复；
- 自动 `frontier-context.json` 导出与 `scientist-two frontier`；
- 本地 LaTeX PDF 编译与 `scientist-two render`；
- `iclr-like` 与论文实际 `scientisttwo/google.cls` 双模板；
- toy benchmark 与假模型端到端测试。

## Boundaries

- 不复现 ScientistTwo 的私有数据、模型 Prompt 或 107 个真实 benchmark；
- 不声称复现论文中的 SOTA 或审稿分数；
- 不把合成 fixture 结果当成真实科学发现；
- 不替代正式科研签名、伦理审查或发表决定。

## Minimal Change Workflow

1. 先更新本规格；
2. 实现 Agent 契约和状态转换；
3. 增加 fake model / fake executor 测试；
4. 运行 toy benchmark 端到端测试；
5. 再接入真实模型和真实仓库。

## Changelog

- 2026-12-10 · v0.13.0 · status=pilot · 增加独立 HTTP reviewer adapter 与 ReviewerRouter，in-distribution/held-out 可分别接外部服务；显式授权、token 仅从 env 读取，review 记录来源。

- 2026-12-10 · v0.12.0 · status=pilot · 对齐论文 Agent 交互细节：Baseline 主动审计、Reference Verifier 检索增强、Method-Code Auditor 使用 coding 角色、Score Verification 全量核对汇总/逐数据集指标与消融/rebuttal 回执。

- 2026-12-10 · v0.11.0 · status=pilot · 增加 `scientisttwo/google.cls` 论文实际模板，修正 abstract 位置并通过真实 MiKTeX 编译；保留 `iclr-like` 非官方模板。

- 2026-12-10 · v0.10.0 · status=pilot · 增加本地 LaTeX PDF 编译、PDF 哈希与渲染回执；支持 `--compile-pdf` 和 `scientist-two render`，编译器不可用或失败时明确返回。

- 2026-12-10 · v0.9.0 · status=pilot · 运行完成自动导出 frontier-context.json，包含 best idea、指标、代码/稿件哈希、review、integrity 与成本；新增 `scientist-two frontier` 和下一轮 `--frontier-context` 续跑。

- 2026-12-10 · v0.8.0 · status=pilot · 增加 resume 与阶段级幂等恢复，跳过已完成 artifact，未完成实验清理部分 traces 后重跑，review/meta-review 从已有轮次继续。

- 2026-12-10 · v0.7.0 · status=pilot · 增加 cost ledger，记录模型调用、估算 token、延迟、实验时长与可配置 token/VM 成本；未配置价格时明确 not_configured。

- 2026-12-10 · v0.6.0 · status=pilot · 支持多 dataset benchmark grid，subset/full-set 逐数据集执行并向 Critic 提供汇总与逐数据集指标。

- 2026-12-10 · v0.5.0 · status=pilot · 补齐论文细节：实验后立即 Validation Filter、Integrity 真正重跑、引用/方法审计后 Writer 修复复检、双 reviewer、ICLR LaTeX、original SOTA metrics、5–6 消融和 frontier context。

- 2026-12-10 · v0.4.0 · status=pilot · Novelty Checker 支持本地参考库与显式授权的 arXiv 搜索，检索结果和错误持久化；搜索失败回退本地池，不冒充无 prior art。

- 2026-12-10 · v0.3.0 · status=pilot · 支持默认模型 Profile 与逐角色 `--role-profile ROLE=PROFILE` 覆盖，复现论文中通用模型与 Coding/Ablation/Rebuttal/Enhancer 模型分工。

- 2026-12-10 · v0.2.0 · status=pilot · 补齐 Baseline Coder、Subset/Full-Set Engineer、Idea Refiner、Meta Critic 与三类 Integrity Agent；实现消融和 meta-review 的重新实验闭环；增加受保护评估文件与 JSON 修复。

- 2026-12-10 · v0.1.0 · status=draft · 建立 ScientistTwo 复现模块契约、Agent 角色、阶段预算、执行边界和 CLI 计划。
