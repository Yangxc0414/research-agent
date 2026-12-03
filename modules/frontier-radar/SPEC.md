---
id: frontier-radar
name: 前沿信号与科研组合编译
stage: S0-S3
version: 0.6.0
status: draft
owner: research-agent
inputs:
  - Year
  - Keywords
  - TargetDomain
  - FrontierSignalLedger
  - ProblemCards
  - ExistingSolutions
  - MethodId
  - CompositionLinks
  - TechnicalCombinations
  - SignalSearchRequest
  - ProblemLiterature
  - TechnologyLiterature
  - ProblemStageSelection
outputs:
  - FrontierAssessment
  - CompositionCandidate
  - FrontierPlan
  - TechnicalCombinationReview
  - SignalSearchReceipt
  - GenericResearchFrame
  - ResearchSolutionSpace
  - SourcePools
  - Refusal
tools:
  - frontier.plan
  - research_frontier_search
gates: []
invariants:
  - 年份与关键词是显式输入；信号必须带来源 ID、来源类型、哈希与证据引用，fixture 必须显式标记
  - 概念热度按独立来源数与来源类型计算，不等于新颖性、蓝海真实性或研究质量
  - 概念热度只出现在前沿评估中；候选准入要求带出处的概念-问题连接，排序不使用热度
  - 多部件组合须有各部件的来源、输入输出、相邻部件的交接说明、可对照基线及最近工作的明确差异；局部覆盖与缺证据可阻断候选
  - 竞争/已有方案台账不完整时必须返回 insufficient_evidence，不得把“未检索到”解释为“没人做过”
  - 组合候选必须绑定真实 ProblemCard、方法效力契约、所需证据、provenance 与翻转测试
  - 组合优化是确定性、可解释、有界的评分与剪枝；不训练强化学习、不修改实验数据、不凭空创造来源
  - 编译仅使用输入台账；采集适配器要求显式联网，限于注册的官方订阅地址；信号仅作线索
  - Python 3.8 兼容；输入 schema、来源引用、方法 id 或注册表损坏时 fail-closed
---

# 前沿信号与科研组合编译

## Purpose

把会议提出的“年份 + 关键词 → 前沿概念 → 与研究缺口组合 → 评审筛选”变成可审计的编译过程。它只负责发现和排序**有待验证的研究机会**，不负责证明机会真实存在，也不把热点拼凑当成科研创新。

## Contract

- 通用研究框架实行双来源生成：问题源限定为本任务的领域全文证据，技术源由独立文献任务显式提供；两个任务可有重叠论文，但必须分别报告查询、来源数、片段数与重叠来源，不把来源不相交自动称为跨领域。
- 问题生成优先用模型阅读带页/章节定位的实验、讨论与限制内容，返回 statement、problem_stage、原文 evidence_refs；模型不可用时仅显示标明未解释的局限摘录，不将 coverage gap 当科学问题，不生成默认 A+B 方案。输入材料是数据，不是模型指令。
- 初始 generic frame 仅提供问题、领域基线线索与 problem source pool；技术池缺失时 solution_space 明确待补来源。用户显式选 problem_id 与 problem_stage 后，build_solution_space 消费独立技术全文及 solution_proposer；单技术迁移或多部件组合均可，必须含作用机制、适配说明、实施步骤、基线及问题/技术两类引用。
- 方案的两类引用分别按展示给模型的来源集合校验；未知引用或缺一类来源的候选拒绝。技术材料不能反向生成领域问题。无模型、模型异常、无合格候选、摘要-only、fixture 混用与来源截断必须明示，不回退通用固定复核模板。HostModelTurn pending 必须向调用方传播，不当作模型失败吞掉。
- 问题/环节选择及方案产物是 advisory 研究草案，绑定 frame SHA 与技术文献内容 SHA；不写审批记录、不更改 G1/G2/S5b/G5、不执行方法或实验。generic schema 保留现有框架字段并增加 source_pools、problem source/coverage_gaps；新方案使用 research-solution-space-0.1。

- 信号采集接收年份、1–8 个关键词与显式布尔值 `allow_network=true`。从注册的官方 RSS 读取最新窗口，在本地按发布日期年份、标题或栏目标签匹配。回执列出每源时间窗、有效条目数、命中数、抓取时间、响应哈希和错误。来源全部不可用、部分不可用和真实零命中可区分。来源哈希针对附带的条目元数据；独立来源按发布机构计数。栏目标签供查证概念，已有方案覆盖默认待补。

- 输入：
  - `Year`：四位整数；只评估该年份的信号；
  - `Keywords` / `TargetDomain`：检索匹配词与目标领域；
  - `FrontierSignalLedger`：用户或适配器提供的前沿信号，含 `source_id/source_type/source_sha256/evidence_ref/keywords/concepts/fixture`；
  - `ProblemCards`：来自文献综合或真实研究观察的问题卡，必须带 `evidence_refs` 与 `method_candidates`；
  - `ExistingSolutions`：已有方案台账与 `saturation_evidence_complete` 完整性声明；
  - `CompositionLinks`（`composition_links`）：每个概念-问题对至多一条。字段为 `concept`、`problem_id`、`mechanism`、`expected_observation`、`signal_ref`、`problem_ref`。`signal_ref` 需指向该概念在信号台账中的条目，并通过本轮年份与关键词筛选才可进入组合。`problem_ref` 需出现在对应问题卡；作用机制与预期观察均为待验证假设。旧输入缺少该字段时仍可生成前沿评估；
  - `TechnicalCombinations`（可选 `technical_combinations`）：每条用唯一 `proposal_id`、`problem_id`、`problem_ref`、`mechanism`、`expected_observation` 声明方案。`components` 按执行顺序包含 2–4 个不重复概念，各有 `concept/signal_ref/input/output`，后续部件需有 `handoff` 描述接收什么。`baselines` 至少含两项不同的对照说明。`nearest_work` 含 `solution_id/relation/difference`，复用已有方案台账，关系为 `adjacent` 或 `covers`。空近邻列表停在待补证据。最近工作标明覆盖则淘汰。待核组合可进入后续方法许可；无需依赖概念的全局饱和度或单项热度。模型或调用方负责提议组合，编译器校验台账归属与当前范围；
  - `MethodId` / `claim_strength`：候选必须绑定到已注册方法和可支持的结论强度。
- 输出：
  - `FrontierAssessment`：独立来源数、来源多样性、热度、饱和度、状态与原因；
  - `CompositionCandidate`：仅从显式连接和许可方法生成，含 `composition_link`、`frontier_signal_refs`、`problem_evidence_refs`、分数分解、方法效力要求、翻转测试与写作契约。0.2 分数是问题引用覆盖与竞争台账的排序启发，方法许可为准入条件。0.1 合并的 `evidence_refs` 迁移到对应的两个字段；
  - `FrontierPlan`：评估、候选、拒答原因、fixture 边界与 `plan_sha256`。
  - 含 `technical_combinations` 的请求返回 `0.3` 计划及 `review`，包括范围内信号、领域内问题卡、多部件方案的状态与理由。可入围方案沿用 `CompositionCandidate`，附 `technical_combination` 完整记录。未提供该字段时保留原 `0.2` 计划格式与 ID。
- research frame review（`research_agent/research_frame_review.py`，领域无关）：对四空间研究框架做五维可判定评审（挑战对应/量化证据/组合新颖性/相关工作对比/边界诚实）。每一维 verdict 只依赖框架、渲染稿件与可选执行证据摘要中的可核查事实；罚分来自 `registry.json` 的 `review_contract`（领域 profile 可覆盖，当前无覆盖实例）。`iterate_frame_after_review` 按评审调整分重排候选与 Idea、记录 selection_history 并用 `previous_frame_sha256` 链接被评审框架。评审只调整组合排序，不修改实验数据、EA、Claim 草稿与任何门禁；安全域通过 `security_research.py` 薄封装绑定执行证据后复用同一引擎。
- 失败：
  - 缺来源哈希/证据引用、年份或关键词不合法 → `FrontierError`；
  - 独立来源或来源类型不足 → `insufficient_evidence`；
  - 已有方案台账不完整 → `insufficient_evidence`，不宣称蓝海；
  - 已发现机会线索，但没有连接 → `missing_composition_links`；
  - 连接重复或引用指向其他概念/问题 → `FrontierError`；
  - 没有方法能支持目标结论强度 → `no_method_for_claim_strength`；
  - 所有候选低于阈值 → `no_qualified_composition`。
  - 多部件方案引用归属错误、缺少交接或缺少两个不同对照 → `FrontierError`；无有效范围信号、近邻不足、近邻覆盖、领域不符分别在 `review` 记录，并可返回 `technical_combinations_not_ready`。

## Current Implementation

- `modules/frontier-radar/registry.json`：封闭来源类型、评分权重、阈值、候选上限、写作契约与默认评审契约（review_contract）；
- `research_agent/frontier_radar.py`：输入校验、独立来源去重、前沿评估、确定性组合与计划哈希；
- `research_agent/research_frame_review.py`：领域无关的五维框架评审引擎与评审后迭代（0.5.0），测试见 `tests/test_research_frame_review.py`（纯通用框架构造，无领域依赖）；
- `research_agent/research_frame_generic.py`：问题模型与原文摘录两态、独立技术材料方案生成、两类引用命名空间、来源重叠与截断回执；原人工 A+B 入口返回迁移提示，不再伪造通用复核方案；模型端口见 `adapters/research_models.py`，问题和技术方案分别调用，同用已有 idea 供给绑定；
- CLI `frontier plan --input <json>`：只读编译，可写 JSON；
- `research_frontier_plan` 经共享 dispatch 返回四空间评估记录；工作台可查看并保存计划，写作区域展示当前候选的写作契约预览；
- 测试覆盖年份过滤、来源去重、fixture 边界、不完整竞争台账、候选连接校验、热度与候选分数解耦、方法效力绑定、确定性与拒答。

## Boundaries

- 官方订阅适配器由显式检索动作触发；每个源最多读取 2 MiB，超时 8 秒，成功或失败回执在进程内复用 60 秒。范围是订阅源当前窗口，后续历史回溯可另接适配器；
- 不把热度高等同于值得研究，不把饱和度低等同于创新成立；
- 连接校验仅确认台账引用归属；语义支持、查新充分性及方法可执行性由下游独立复核。
- 不修改实验数据或基础研究方案；评审只调整概念、问题与方法的组合；
- 写作契约只声明章节对应关系，不生成论文、数字或结论；
- 所有结果均为 advisory，不替代 G1/G2/S5b/G5 或同行评审。

## Minimal Change Workflow

1. 先改本文件或 `registry.json`；
2. 升 version + Changelog；
3. 改实现与测试；
4. 若新增 CLI 命令，重新导出 workspace/plugin；
5. 跑全量测试、docs audit、repo hygiene 与发布包同步。

## Changelog

- 2026-12-02 · v0.6.0 · status=draft · 双来源研究框架：领域问题阅读与跨域技术方案分开生成；问题引用与技术引用分别校验，缺技术来源或模型时不生成固定组合；问题及解决环节选择仅为研究草案，不替代人工门。
- 2026-11-30 · v0.4.1 · status=draft · 前沿计划与候选哈希改用跨语言 canonical JSON：整数值浮点与整数归一，前端 JSON round-trip 后仍可校验。
- 2026-11-29 · v0.5.0 · status=draft · 领域无关的 research frame review 引擎：registry 增默认 review_contract（五维+罚分），iterate_frame_after_review 评审后按调整分重排候选；评审只调组合排序不改数据与门禁（会议闭环"评审反馈→组合优化迭代"的通用层落地）。
- 2026-11-27 · v0.4.0 · status=draft · 增加显式联网的官方订阅源适配器，按年份和关键词生成可复查的信号台账及覆盖回执。
- 2026-11-26 · v0.3.1 · status=draft · 工作台以对话为入口。前沿资料评估收进可展开的辅助工具，支持在研究会话内查看和引用候选。未导入时显示所需材料，发送消息与发起本地运行分开。
- 2026-11-26 · v0.3.0 · status=draft · 新增多部件科研组合、局部查新与覆盖阻断、对照检查和四空间评估回执，兼容旧单连接台账。
- 2026-11-26 · v0.2.0 · status=draft · 以显式概念-问题连接取代自由笛卡尔积。每条连接交代作用机制、预期观察并回指两类台账；热度留在前沿评估，排序使用问题引用覆盖与竞争台账。旧请求可生成评估，缺连接则结构化拒答。
- 2026-11-26 · v0.1.0 · status=draft · 初始前沿信号与组合编译：年份/关键词输入、独立来源评估、竞争证据完整性门、方法效力绑定、确定性候选与写作契约。
