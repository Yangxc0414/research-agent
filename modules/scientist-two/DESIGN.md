# ScientistTwo 复现设计说明

## 1. 目标与边界

本模块参考 ScientistTwo 论文和项目网站，在独立 `scientist-v2` worktree 中复现其问题驱动科研闭环。它不复制私有 Prompt、数据、模型或论文结果，也不声称复现 SOTA。

输入：

- 一个科学问题；
- 一个可执行代码仓库；
- subset/full-set 实验命令；
- 主指标及方向；
- 模型 Profile；
- 显式执行授权。

输出：

- 限制集合；
- seed/evolved ideas；
- 子集与全集实验 traces；
- best idea 与代码；
- 消融报告；
- 完整稿件；
- peer review/rebuttal 记录；
- meta-review 记录；
- 四类完整性审计。

## 2. 与论文系统图的对应

### 2.1 Idea Generator

对应论文 Figure 3–4：

- Limitation Extractor：从问题和仓库提取可行动限制；
- Limitation Verifier：判断限制是否足以指导新方法；
- Initial Idea Generator：生成 seed ideas；
- Novelty Checker：根据参考论文评分；
- Idea Generator：扩展 distinct ideas。

实现：

- `extract_limitations()`：最多 16 轮，保存每轮限制和 Verifier 结论；
- `generate_ideas()`：生成 idea，逐个调用 Novelty Checker，按分数排序；
- 参考论文默认为本地列表，后续可接搜索适配器。

### 2.2 Evaluator

对应论文 Figure 5：

- Baseline Coder：准备或修复 baseline；
- Subset Coder：实现 idea；
- Subset Critic：Bad/Good/Engineer；
- Subset Engineer：有界精炼；
- Full-Set Coder/Critic/Engineer：全集验证。

实现：

- `_baseline_experiment()`：baseline 运行后主动审计，异常时调用 Baseline Coder；
- `_evaluate_candidate()`：代码写入、benchmark grid 逐数据集实验、立即 Validation Filter、Critic、Engineer 循环；
- subset Good 后才能进入 full-set；
- 每轮最多 2 个候选，最多 4 轮，累计 4 个成功 idea 后停止；
- engineering 最多 2 轮。

### 2.3 Idea Evolution

对应论文 Figure 6：

- 利用成功和失败 traces；
- Idea Evolver 生成 evolved ideas；
- 保留未评估 seed ideas；
- Selector 选择 best idea。

实现：

- `evolve_ideas()`：每轮一个 evolved + 一个未评估 seed；
- `_select_best()`：根据 full-set traces 选择；
- best idea 重新实施并保存独立 `best-workspace`。

### 2.4 Analyzer

对应论文 Figure 7 上半部分：

- Ablation Planner；
- Ablation Coder；
- Ablation Critic；
- Full-Set Engineer；
- Result Comparison；
- 重新消融。

实现：

- `run_ablations()`：默认规划 5–6 个组件移除、执行、评审；
- Critic Refine 时调用 Full-Set Engineer；
- Result Comparison 只有新结果更优才更新 best idea；
- 更新后重新规划并执行消融；
- 最多精炼 1 次。

### 2.5 Writer Agent

对应论文 Figure 7 右下：

- Initial Drafter；
- Draft Enhancer。

实现：

- `draft()`：根据 best idea、主结果和消融结果生成完整 Markdown 稿件，并导出 ICLR-2025 风格 LaTeX；`compile_pdf` 或 `scientist-two render` 调用本地编译器生成带哈希回执的 PDF；
- `peer_review()` 中低分时调用 Paper Enhancer；
- 后续可接 ICLR LaTeX 模板。

### 2.6 Peer-Review Agent

对应论文 Figure 7 右侧：

- Peer Reviewer；
- Rebuttal Planner；
- Rebuttal Coder；
- Review Agent 复审。

实现：

- Reviewer 按 1–10 打分；ScholarPeer 风格 in-distribution review 驱动 rebuttal，Stanford Agentic Reviewer 风格 held-out review 在循环后单独评估；`ReviewerRouter` 可分别接独立 HTTP 服务，并记录 `reviewer_source`；
- 低于阈值 8 时生成补充实验任务；
- Coding Agent 实施并执行；
- Enhancer 更新稿件；
- 最多 2 轮 review，最多 1 次 rebuttal refinement。

### 2.7 Meta-Review Agent

对应论文 Figure 7 左下：

- Meta Critic；
- Idea Refiner；
- Result Comparison；
- 重新实验、消融、写稿和评审。

实现：

- `meta_review()`：Accept 或 Refine；
- Refine 时调用 Idea Refiner；
- 新 idea 必须通过 Result Comparison；
- 接受后重新消融、写稿和 peer review；
- 最多 2 轮。

### 2.8 Integrity Agents

对应网站 Integrity 部分：

- Validation Filter：规范合规和 reward hacking；
- Reference Verifier：引用核验；
- Method-Code Auditor：方法-代码一致性；
- Score Verification：结果重跑和哈希核对。

实现：

- `integrity_audit()` 分别调用三个模型角色；score verification 重新运行 best workspace，核对汇总/逐数据集指标、代码 SHA、消融与 rebuttal 回执；Reference Verifier 接收真实检索结果；Method-Code Auditor 使用 coding 角色；引用或方法审计失败时调用 Writer 修复并复检；
- score verification 检查 trace 是否有成功 execution receipt；
- 受保护评估文件阻止 Coding Agent 改评测协议；
- 所有 artifact、代码快照、日志和回执持久化。

## 3. 模型角色路由

默认所有角色使用同一个 `--model-profile`。通过 `--role-profile ROLE=PROFILE` 或配置 `role_profiles` 可按角色覆盖：

- coding / ablation / rebuttal 可使用 coding-oriented 模型；
- writing 可使用写作模型；
- limitation / idea / critic / selector / integrity 可使用通用模型。

路由只改变模型端口，不改变 Prompt 契约、状态机或执行边界。

Novelty Checker 默认使用本地参考库；`--allow-novelty-search` 后使用 arXiv 搜索。检索结果保存到 `novelty_searches`，失败时回退本地池并记录错误。arXiv 标题/摘要只作为线索，不自动升级为已核验全文证据。

## 4. 状态机

```text
limitations
→ seed_ideas
→ subset_full_evaluation
→ idea_selection
→ ablation
→ manuscript
→ peer_review
→ meta_review
→ integrity
→ completed
```

每个阶段保存：

- 当前状态；
- artifact SHA；
- 模型调用请求哈希与回复；
- 错误；
- 代码快照；
- 执行回执。

`resume` 读取同一 state，跳过已有 artifact 的阶段；未完成实验清理部分 traces 后重跑，review/meta-review 从已有轮次继续。

## 5. 执行模型

- 仓库复制到独立工作副本；
- Coding Agent 返回文件写入列表；
- 程序校验路径、保护文件和内容大小；
- 命令使用 argv，不使用 shell；
- 环境变量过滤；
- stdout/stderr、metrics 和 execution receipt 持久化；
- `--allow-execute` 显式授权；
- 不自动安装依赖；
- 不是 OS 沙箱。

### Benchmark Grid

`benchmark_grid` 中每行声明一个 dataset 和 command。subset/full-set 对每行分别执行，保存逐数据集 raw metrics，并向 Critic 提供汇总指标与 `dataset_metrics`。这样评审看到的是完整 benchmark grid，而不是单一 split 的代理分数。

### Cost Ledger

每次模型调用记录延迟与估算 token，每次实验记录执行时长。`cost_ledger` 汇总模型调用数、输入/输出 token、实验秒数和估算美元成本；价格未配置时标记 `not_configured`。

## 6. 与论文的差异

当前复现保留机制，但不复现：

- Gemini 3.6 Flash / Claude Opus 4.8 的私有部署；
- Google Search 的完整 novelty retrieval；
- 107 个真实 benchmark；
- ScholarPeer 和 Stanford Agentic Reviewer 的真实服务；
- 官方 ICLR 2025 LaTeX 模板；当前提供本项目 `iclr-like` 与论文源码实际使用的 `scientisttwo/google.cls` 两种可编译模板；
- 论文中的 SOTA 和审稿分数。

`frontier_context` 可携带上一轮 best idea/results/code，实现迭代 frontier expansion；`original_sota_metrics` 供 Full-Set Critic 对比原始 SOTA。每次运行完成自动导出 `frontier-context.json`，包含 best idea、汇总/逐数据集指标、代码 workspace 与 SHA、稿件哈希、两类 review、integrity 和 cost ledger；下一轮通过 `--frontier-context` 读取，实现自动滚动。

这些差异在 SPEC 和最终报告中明确披露。

## 7. 当前验证

- fake model + real local executor 的 toy regression 闭环通过；
- step-5 真实模型完成完整闭环；
- 真实运行成功产生限制、idea、实验、消融、稿件、review/rebuttal、meta-review 和 integrity 报告；
- 真实运行未接受论文，因为 integrity 发现归因、引用和方法-代码问题；这是预期科学行为。

## 8. 下一步

1. 官方 ICLR 2025 模板（当前为论文 `google.cls` 与非官方 `iclr-like`）；
2. 用真实 benchmark 仓库替换 toy fixture；
3. 增加独立 reviewer 和外部 ground truth。
