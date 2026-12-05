---
id: research-flow
name: 六阶段科研主流程
stage: M1-M6
version: 0.26.0
status: pilot
owner: research-agent
inputs:
  - ConfirmedResearchDomain
  - SourcePolicy
  - RepositoryReference
  - ResearchDecision
  - HeadlessExecutionConfiguration
outputs:
  - ResearchSession
  - ProblemSpace
  - StageIndexedSolutionPlan
  - HarnessReceipt
  - RQFrequencyMatrix
  - ExperimentPlan
  - PreExperimentPaper
  - FilledWorkingDraft
tools:
  - research-flow.create
  - research-flow.status
  - research-flow.step
  - research-flow.execute
gates: []
invariants:
  - 默认产品流程固定为问题空间、技术雷达、方法验证、RQ设计、占位论文、正式实验回填六个独立任务；内部可复用已有能力，不再让用户操作旧九阶段演示
  - 研究确认只有领域提交、问题与解决阶段选择、RQ表确认、占位稿确认；方法阶段由程序静态验收，外部代码执行授权可嵌入对应主按钮
  - 问题证据限定领域；技术检索按选定解决阶段和机制跨域，不复制问题查询的领域过滤；两池可有交集且必须披露
  - 模型完成语义抽取、归并和写作，程序验证来源、计数、状态、篇幅、执行记录与单元格映射；不以固定词表或A+B模板冒充研究推理
  - 所有产物保存在项目runs目录；变更上游使依赖产物和确认失效，重跑只影响相应下游，不覆盖历史attempt
  - 方法验证和正式实验是两类独立执行；正式实验必须绑定已确认RQ、占位稿、Harness和代码版本
  - runtime与MCP不启动任意外部命令；实际执行走本地CLI或独立broker的哈希绑定授权，且不是OS沙箱
  - 用户已在2026-12-02明确授权verified数据自动填写未发表工作稿；不自动创建Claim、EA、签名、正式发布或submission_ready
  - 无模型、无全文、无仓库、无执行器、预算耗尽、失败和过期均显式停住；fixture只供测试，不替代真实研究
  - Python 3.8兼容，不自动安装依赖，不修改原始用户仓库
---

# 六阶段科研主流程

## Purpose

把会议最终方案变成默认产品路径，使用稳定证据和执行底座承载六个任务，而不是要求用户在会话、运行、四空间、门禁、实验包和写作工具之间手动搬运产物。它是特定科研产品流程，不是第二套通用智能体框架；正式科研签名和发布仍由既有内核负责。

## Contract

### 项目与状态

- 一个 session 对应 `<project>/runs/<RUN-ID>/research-session.json`；复用 project 创建与目录围栏、storage 原子写入及 run_events 追加事件。
- session 最少包含 `session_id/run_id/domain/revision/created_at/updated_at/status/current_stage/stages/decisions/source_policy/config/artifacts/warnings`；每个 stage 有 id、状态、输入hash、产物、错误和attempt。
- 写操作要求 expected_revision；上游版本变化、过期确认或并发操作拒绝，不静默覆盖。生成过程保存running/needs_model/needs_input/needs_execution/awaiting_confirmation/ready/failed/completed等真实状态。
- 项目主路径中的确认是有scope和输入hash的 ResearchDecision，不是假造 G1/G2/S5b/G5 通过；正式 Claim/Closure 状态不得被改写。

### 模型调用

- M1 问题空间、M2 技术雷达、M4 实验方案与 M5 占位论文分别读取网关绑定 `literature`、`idea`、`experiment`、`paper`。阶段设置按 M1–M6 展示，已有绑定直接生效。
- 显式绑定使用所选 API 档案及其供应商地址、协议和密钥。绑定不可用时停在该阶段。未绑定时依次尝试已有官方 DeepSeek 默认档案及其他可用的官方 DeepSeek 档案。
- M3 的代码改动通过用户配置的 headless 执行器完成。M3 静态验收与 M6 的正式执行、数值计算和单元格回填由程序处理。

### M1 问题空间

输入：已确认领域、领域文献源、可选实验/讨论观察及仓库线索，可指定本地原论文仓库作只读核对。

新建研究选择 arXiv 并允许公开发表元数据查询时，先检索与主题相关的预印本，再对有 DOI 的候选做有界 Crossref 核验。DOI 和题名一致的正式出版记录，在已收录的 CCF A 类目录范围内享受排序优先。会议还须有正式长文或常规论文类型的记录，未核实分轨的论文可以补充。检索回执标明核验状态、目录出处和 DOI 依据。主题相关性优先于目录分级。

本版目录收录人工智能和软件工程的部分 A 类场刊。Crossref 核验每轮查询最多 12 个相关候选 DOI，每个请求超时 3 秒。缺少 DOI、记录不匹配或服务不可用时保留候选并记录状态。

输出：问题卡、一般解决阶段、原文定位、文献清单及来源中可核对的仓库引用。观察记忆与论文证据分型，用户笔记不是已验证实验。优先让模型读实验/讨论/限制的完整上下文；不得先用局限关键词或词频决定研究问题。文本长度有界且截断可见。无模型时暂停，而不是把规则摘录当已完成问题生成。

新会话默认最多读取 16 篇领域全文、补查 12 篇跨域全文，两个预算分别可设 1 至 50 篇。旧会话和只传 max_sources 的调用方继续使用共享配额。arXiv 由 DeepSeek 按覆盖方向规划多路查询，每路最多取全文预算 3 倍且不超过 50 条的候选，合并去重后共享一次全文预算。公开 PDF、元数据和回执保存在本次运行的 corpus 目录及其上级。全文配额是上限，实际读取量受公开全文和模型上下文预算限制。

M1 在按实际模型配置计算的预算内递交整篇可解析正文，提示重点读方法、实验和讨论。预算外的论文记录为省略，片段来源标为不完整。指定本地仓库时，DeepSeek 逐轮选择列目录、读代码范围或回查论文范围。程序约束读取权限和预算，不按研究相关词或文件类型预筛。报告保留已读文件范围、论文回查、内容哈希及核对引句。GitHub URL 继续作为线索。

M1 筛选表记录候选文献的纳入、排除或待核查理由、实际阅读覆盖、发表记录和原文中的仓库线索。模型给出覆盖缺口与可选补搜词。问题卡和后续 RQ 的文献材料只采用纳入的来源。

仓库阅读策略由 [M1 阅读 Prompt](prompts/m1-repository-reading.md) 提供，补读使用已读结果、论文定位和模型笔记。

领域提交即初始确认；人选问题和解决阶段后直接进入M2，不再要求重复选择Idea再签一次同内容决定。

问题卡包含解决阶段候选的功能、输入、输出及约束。H1 以当前问题与证据版本确认阶段卡和用户选定的名称。旧会话兼容只有阶段名称和问题依据的交接。

### M2 技术雷达

输入：选定的问题、解决阶段和领域baseline；独立技术来源策略。

检索规划接收已确认阶段卡的功能、输入输出和约束。M2 绑定的模型判断哪些本项目已有技术索引可以复用、是否缺证据，并生成跨领域补查词。跨域配额用于本轮新增全文，历史技术索引可另外复用。可复用索引来自本项目已选择方案且原文产物哈希可核对的历史运行。缺证据时使用已配置来源补查。arXiv 补查按不同机制和验证角度规划多路查询。主查询命中也继续合并其他查询，按来源回执解释覆盖。每次尝试保存检索回执，用于区分搜索请求失败、无候选、PDF 下载失败和解析失败。

会话接口通过 M2 阶段的 `activity` 返回按执行次数分组的记录。每组包含子步骤、开始时间、执行结果和结束原因。检索记录包含实际查询、候选数量以及 PDF 下载与解析进度。模型调用开始时记录任务、输入摘要和模型标识，返回时追加本次调用的公开回复和结束时间。页面随会话轮询更新，刷新和重试后仍可查看已有记录。

输出：按解决阶段归属的方案，含机制、跨域适配、实施步骤、领域baseline仓库及技术仓库出处。复用已采集语料/技术雷达；网络需要明确许可。缺仓库可让人补本地仓库路径，不能猜链接。

DeepSeek 按机制去重，技术卡给出适配前提、原方法改动点、所需数据和最低验证方式。方案选择前展示所选问题的基线仓库线索及其核验限制。

技术卡逐条核验。字段或引文校验失败的卡片记录原因；只有通过原文核验的卡片进入索引与方案生成。没有通过的卡片时停止并显示证据缺口。

检索结果记录阶段卡哈希、复用索引版本和补查状态。最后用原领域问题和跨域证据共同生成适配方案。演练索引与真实索引分开。

选择方案后进入方法准备。M3 页面选择原论文仓库，方法执行器在「模型与环境设置 → M3」配置。既有调用方仍可在选择方案时提交仓库和执行配置。

### M3 方法执行与Harness

M3 和 M6 的 broker 命令预算比研究执行预算多 60 秒。研究执行器按本次计划的预算停止工具，并保存日志和回执。计划预览显示两项预算。

本机执行器设置可用目录选择器指定实验工作目录。新计划在所选目录的 `<RUN>/<ATT>/workspace` 准备代码，默认仍使用项目内工作副本。计划、日志、回执和实验输出保存在项目 runs 中。M4、M5 复核 M3 的工作副本，M6 使用该验收版本，即使本机默认目录已经修改。

GitHub 基线按仓库缓存在实验工作目录（未设置时存于项目目录）。首次授权执行时浅克隆，后续计划记录缓存版本和 Git 提交，并从本地创建独立工作副本。选择「刷新基线」后，新计划经授权重新拉取；拉取及工作副本准备成功后发布最新缓存，先前计划保留其原版本。回执记录实际使用的 Git 提交。

在本机的 M3 执行器设置中选择 `dsh-headless` 时，`execution.dsh` 接受执行机上的 `executable`（原生 DSH 或 Node）、可选的 `entry`（npm 安装入口的绝对路径）与 `overlay`（本地 DSH 配置的绝对路径）。系统组装 `--profile headless [--patch 配置文件] --permission-mode workspace-write --approval-policy never -`，预览完整参数并经授权后，以任务工作副本为当前目录、以本次 UTF-8 的 task.json 为标准输入启动。中转地址、模型及凭据由执行机的 DSH 配置提供。入口与 overlay 属于工具安装文件；领域实验命令仍按工作副本边界检查。既有手填 command 的调用保持原语义。

输入：仓库、选定方案、已配置headless argv与用户执行环境。

输出：独立工作副本、代码指纹、Harness manifest 和静态验收回执。headless 执行器可为 OpenCode 或用户配置的命令。源码改动仅保存在工作副本。

方法阶段要求实现方案并登记 `experiment_command`、`result_file`、方法、数据集、指标及条件。静态验收检查 manifest、实验命令路径和执行程序指纹，对作为命令参数的 Python 入口做语法编译检查。验收器无需模型 API，也不启动 Harness 的验证或实验命令，不产生样例指标。回执的 verified 仅代表静态检查通过。此前的已生成回执仍可读取。正式实验入口在 M6 首次由主流程调用。

M3 选择原论文仓库，显示新计划将使用的执行器和预算。默认值存于运行服务的 runtime_data/method-executor.json。生成计划时固定本次设置；修改默认值仅影响新计划。

### M4 实验方案与频次表

输入：同一仓库/Harness、问题与计划、文献实验及讨论上下文。

M4 优先使用 M1 保存的正文页段，证据引用保留正文页码。阅读预算有限时优先保留方法、结果与诊断段落。只有材料覆盖完整、且模型明确判断缺席的论文可以计作 `absent`。仅有部分正文的来源仍可支持 `present`。

输出 `rq-matrix`：

- `papers`：规范paper_id、source_ids、阅读覆盖；DOI/arXiv优先，缺身份不得臆造跨论文等价。
- `dimensions`：`id/question/kind/paper_ids/evidence_refs/count/denominator/frequency/selected/reason`；kind为overall、diagnostic、ablation。每维另含模型建议 `design:{methods:[],datasets:[],metrics:[{id,unit}],conditions:[],rationale:string}`（缺建议为null）、`design_status`与结构化`design_gaps`。rationale须结合本维已核对的evidence_refs解释比较、变因或移除组件对照，语义审计检查其来源与方案一致性，不通过方法名字猜消融身份。
- `matrix`：逐paper×dimension的present/absent/unknown；缺全文不算absent，重复切片不增加票数。矩阵的`status=ready_for_confirmation`仅代表统计表可审阅；另含`harness_capabilities`（methods/datasets/metrics/conditions白名单）、默认所选维度的`design_status=ready|needs_design`和所有维度的`design_gaps`。能力不足仍保留真实统计，不虚构可执行性。
- `experiment_plan`：已选RQ、global methods/datasets/metrics/conditions允许集合、seeds、budget_seconds及`rq_designs:[{rq_id,methods,datasets,metrics,conditions,rationale}]`。`config.rq_designs`可逐RQ覆盖，未覆盖项消费matrix中模型建议；不要求UI先手填大JSON。每维设计必须同时落在Harness及global允许集合内，未声明harness.conditions时只允许default；额外方法、数据、条件或指标/单位直接拒绝。
- 整体比较回答完整方法与参照的差异，消融回答移除指定组件的影响，两者至少两个方法；诊断回答条件或数据变化下的行为，至少两个条件或数据集，单数据集/default不能ready。单组件方法可用baseline作removed-component对照，但rationale须说明保留项与移除项；模型审计发现无根据的消融或诊断设计时记可检查缺口，来源/README中的效果不是本次结果。
- 计划含`status=ready|needs_design/design_gaps/warnings/fixture_mode/harness_capabilities`；缺建议或能力不足时`needs_design`且cells为空，不提供隐式global/default伪实验回退。新session只可确认ready计划；调用方须展示缺口，补Harness后重新验证/生成或显式修订有依据的设计，不能把统计表ready当执行ready。
- ready计划的cells由各自rq_designs的methods×datasets×conditions×metrics推导，总数上限120；每个cell保持rq_id/method/dataset/condition/metric/unit/statistic与稳定cell_id。rq_designs及能力集合均参与plan_sha256；验证、slot、表格、论文与回填共用同一推导函数，拒绝重封hash后仍不匹配的格子。result rows协议、paper/receipt哈希口径和未发表权限不变，schema_version仍为初始0.1。

模型抽取每篇实验目的并归并语义，同时给每维有出处的设计建议；代码算次数/分母和能力缺口，至少选择overall、diagnostic、ablation各一条，不能编造计数或把三个同义问句凑数。确认表与ready实验计划的hash绑定，一次确认后进入M5；needs_design不得进入占位稿或正式取数。

### M5 全篇预实验稿

输入：确认后的RQ、实验计划、代码事实、来源和layout。

输出 `pre-experiment-paper`：`phase=pre_experiment/sections/section_budgets/tables/slots/figures/markdown/latex/audit`。

- 全文至少覆盖摘要、引言/相关工作、方法、实验、讨论/结论；每节有字数预算，方法和实验占主要篇幅。
- 六页1/2/2/1作为可编辑会议profile示例，不当所有期刊的官方版式；图表及参考文献是否占页数须声明。
- 实验设计节显示已确认的逐 RQ 设置表，列出方法、数据、切分、条件和指标，另列随机种子与运行预算。结果表逐格显示 xxx，直到有核验结果。
- 每个结果单元格为稳定 `slot_id`，绑定 rq_id/method/dataset/condition/metric/unit/statistic；槽位token只能来自登记清单。
- 方法图由已确认方法生成可渲染SVG/scene，结果图仅保留待数据槽位；不使用图像模型编造实验图。
- 生成正文与审计都消费同一预算，超预算/过短需定点修订或明确失败；不能补无关附录凑页数。
- 七节写作指南随每次模型任务和审稿任务传递。摘要按背景与进展、核心挑战、对应设计的顺序展开，实测句由 M6 接续；引言拆挑战、举例、预留结果概览，并根据研究内容组织贡献；相关工作给出含本文行的有出处比较表，并解释研究动机；方法说明组件职责和流程；实验按 RQ 说明动机、数据集、基线与指标，再呈现表格与回答；讨论说明局限及有效性威胁；结论总结主要发现与适用范围。
- 写作风格和章节分工由 [写稿 Prompt](prompts/m5-draft-section.md)、[审阅 Prompt](prompts/m5-review-draft.md) 和 [论文配置](paper-writing.json) 提供。模型判断行文、贡献组织和结果陈述的含义。程序验证可用引用、数字、结果槽位、文本结构和篇幅。每份新稿记录写作配置指纹并保存使用的模板内容，供核对和后续回填。
- M5 和 M6 同时输出可下载的 LaTeX 源稿，正文、引文、表格、示意图、结果占位与结果图从同一工作稿对象生成。正文分配和 LaTeX 表图均纳入默认六页内容预算，物理页数在实际模板环境中计算。
- 新工作稿默认采用 ACM sigconf 双栏匿名审阅版，文档类为 \documentclass[sigconf,anonymous,review]{acmart}。模板文件和排版数据独立，已有工作稿沿用确认时的模板。占位稿及填表稿登记 LaTeX 源稿、编译结果与可用 PDF。使用本地 XeLaTeX 或已有资源缓存的 Tectonic，关闭 shell escape 和运行时依赖下载。环境缺失或编译失败时保留源稿和原因。PDF 属于未发表工作稿。
- 结果段与摘要中的实证结论必须等待数据，不能先写“优于基线”再留空数字。

一次“确认论文与实验安排”冻结RQ、纸稿、slots、代码/Harness和数据/预算依赖，并准备M6的显式执行授权。

### M6 正式执行与自动回填

输入：已确认占位稿、实验计划、Harness及固定代码/数据。

- 执行单独confirmatory attempt，检查计划hash与代码/data不变；原始结果、stdout/stderr与产物hash持久化。
- 结果文件采用rows：每条含 `rq_id/method/dataset/condition/split_id/metric/unit/seed/value`；`split_id` 缺省为 `default`，value必须为有限数。实际支持的种子/统计由协议决定，不以点估计代替区间。
- 只接受成功且完整、hash复核通过的receipt，按完整键匹配所有必需cell，不按数字白名单或字符串猜测。缺值、错单位、错条件、重复记录和代码漂移拒绝回填。
- 均值/标准差等由代码计算；负结果同样填表；结果图从 verified receipt 的绑定单元格确定性生成 SVG（`kind=data_result_plot`、`schematic=false`），不使用图像模型，也不复用方法示意图。
- 摘要、引言和结论中的代表性读数使用预先排序的整体效果 RQ；每条 RQ 的表后回答使用同一数据集、条件、切分、指标和单位下的观测。专业解释只覆盖已测试场景，实践或因果效果需要对应实验证据。
- 输出 `phase=observational_working_draft/status=filled_unpublished/submission_ready=false` 的数据工作稿及单元格绑定清单。该阶段完成不代表科学主张签名或正式发布通过；原正式写作审计/Claim/closure保持不变。

### 交互与恢复

默认主界面直接显示六个步骤、每步的输入产物、输出产物、当前需做的一个主要动作、确认记录和必要的修改入口。初始只需领域和来源策略；执行器配置在需要时提供。默认不展示旧九阶段、重复权限菜单或G1/S5b术语。高级入口仍可查看既有会话、证据和签核工具。

当前输入区仅显示本次生效的上游产物。更早的尝试在历史输出中可找回。

有默认语料时，新建研究以研究领域为唯一必填的手工输入，来源设置保留在可展开区域。缺默认语料时直接展示两类来源选择。联网检索单独展示授权，演练与真实来源混用时在提交前提示。

已完成步骤显示确认过的选择或可下载的确认产物。RQ 回看保留频次和建议依据，实际安排以当前实验计划为准。论文审阅提供正文、结果表、篇幅与确认区的直达入口，以及当前尝试的工作稿下载。

六阶段导航显示状态与未解锁原因。宽屏导航同时列出各步输入和输出，窄屏可选择任一步，在阶段面板查看完整输入和输出。H0（领域）、H1（问题与解决阶段）、H4（RQ 频次表）、H5（占位论文）四类研究确认记录 `checkpoint`、`object_id`、`content_sha256`、`dependency_sha256`、`decision`、`human_reason`、`at`、`source`。用户点击主按钮即完成该次确认；`human_reason` 保留人工填写的可选备注，省略时为空。H2 保留为方案选择记录，用于追溯实际采用的配置。M3 和 M6 分别以已核验的回执记账；各自的执行按钮即当次明确授权，点击前展示命令、工作目录、预算及权限边界。

桌面将阶段导览与当前审阅内容并排，窄屏按导览、交接信息和审阅内容纵向排列。当前步骤、已完成状态与区内主要动作同时使用文字和视觉标识。

默认篇幅 profile 为 `meeting_6p`：摘要/引言/相关工作约 1 页、方法约 2 页、实验约 2 页、讨论/结论约 1 页。在占位稿审阅时可修改总页数和章节字词预算，重新生成 M5 并使用原先确认的 RQ 与实验安排。服务端先核对新预算，校验失败时保留现有稿件。预算是内容约束，实际页数以排版后的文档为准。

用户可回到上游修改领域或提交当步修改意见。回退清除受影响的确认、活动输入引用和验收标记，保留历史产物；修改领域时重新记录 H0。网络/API/模型/执行错误留在本阶段，刷新可恢复；宿主pending可交接后继续，不吞掉为模板成功。

## Current Implementation

实现位于 `research_agent/research_flow.py`（状态与六任务协调）、`research_flow_writing.py`（RQ、占位稿与数据回填）、`research_flow_execution.py`（CLI 执行与回执验证）、runtime 接入及默认六步前端。底层复用 project、storage、run_events、已有检索、模型网关、双来源生成和本地 broker。当前为 pilot。问题页展示所选问题的原文锚点，雷达页展示本次按解决阶段构建的技术索引。

### Roadmap

- [M1–M2 工程设计](M1-M2-ENGINEERING-DESIGN.md)细化领域检索、发表补证、解决阶段卡及本地优先的跨域索引。文中列出的新契约作为设计草案。

- M1 按现有解决阶段汇总问题与证据，向 M2 交接选定的环节。当前支持用论文引导用户指定的本地仓库核对。公开 GitHub 仓库的自动核对与采集、访问失败与不可用状态的记录仍待实现。
- M2 支持同一项目复用已确认运行的技术索引。预先批量构建索引及跨项目导入仍待实现。
- M6 支持在同一冻结计划下定向补跑缺项，校验齐全后统一填表。当前保留占位稿，可按原计划重新执行正式实验。

## Boundaries

- 自动填表权限只适用于可追踪的未发表数据工作稿，不放宽正式发布审计，不创建/伪造Claim或签名。
- 研究确认不重复出现，但本地外部代码执行必须有可见的具体授权；不把一次确认扩成任意命令权限。
- 没有OpenCode/dsh-headless时可以准备任务和显示缺口，不能声称方法已跑通；不自动安装。
- 原有工具链保留为高级能力，不能通过把旧流程改名为六阶段来声称新顺序已经成立。

## Minimal Change Workflow

1. 先维护本SPEC及涉及的接入/写作/执行规格。
2. 按状态、生成、执行、UI切片实施；共享输入输出以本契约为准。
3. 定向测试覆盖每个阶段和回退，再跑全量unittest、前端类型/单元/浏览器测试。
4. 重导出workspace；CLI新增命令时重导出plugin；同步site/release并运行docs_audit/repo_hygiene。

## Changelog

- 2026-12-05 · v0.26.0 · status=pilot · M1 和 M2 由 DeepSeek 按领域覆盖或机制缺口分别规划多路 arXiv 查询，共用一次下载预算和本地语料目录。
- 2026-12-04 · v0.25.0 · status=pilot · M1 输出 DeepSeek 文献筛选和覆盖缺口，仅纳入材料传给问题卡和后续设计。M2 技术卡展示迁移条件、基线改动、数据与最低验证，并在选择前披露基线仓库线索。
- 2026-12-04 · v0.24.0 · status=pilot · M5 展示已确认的逐 RQ 实验设置表，未测结果在 Markdown、LaTeX/PDF 和预览中显示 xxx，稳定结果槽继续参与回填验证。
- 2026-12-04 · v0.23.0 · status=pilot · 新建研究分别设置领域全文与跨域补查全文预算，arXiv 扩大每条查询的候选池，旧会话沿用共享预算。
- 2026-12-04 · v0.22.0 · status=pilot · 技术雷达逐卡检查字段和引文，保留通过原文核验的卡片继续生成方案，零张合格时保留缺口。
- 2026-12-04 · v0.21.3 · status=pilot · 技术卡的名称、输入、输出和机制只校验为非空文本。引文继续逐条核对原文。
- 2026-12-04 · v0.21.2 · status=pilot · 在线技术雷达读取已下载的论文全文，按模型档案的上下文预算装入原文，保留页码与缺口。
- 2026-12-04 · v0.21.1 · status=pilot · 技术雷达使用可移植的功能单元与邻域术语规划补查，避免整张阶段卡被压缩为原领域检索词。
- 2026-12-04 · v0.21.0 · status=pilot · 将论文叙事、审阅指南和篇幅配置移出 Python，保留证据及数字核对，冻结每份工作稿使用的模板版本。
- 2026-12-04 · v0.20.0 · status=pilot · M5/M6 新工作稿采用 ACM sigconf 匿名双栏审阅模板，通过本地 XeLaTeX 编译 PDF 并登记编译状态。
- 2026-12-03 · v0.19.0 · M4 从保存的正文取证，按覆盖状态确定频次分母。
- 2026-12-03 · v0.18.0 · 给 M3/M6 执行回执预留 broker 收尾时间。
- 2026-12-03 · v0.17.0 · M3 复用 GitHub 基线缓存并支持按次刷新。

- 2026-12-03 · v0.14.2 · M2 支持有界的 arXiv 补查回退与逐次检索回执。
- 2026-12-03 · v0.16.0 · 本机执行器设置跨研究复用，M3 选择仓库并按生成计划时的设置执行。
- 2026-12-03 · v0.15.0 · M2 支持按次查看检索、模型回复与证据校验进度。
- 2026-12-03 · v0.14.1 · M1 引文校验容许 PDF 空白差异，保留原文位置，逐张筛选问题卡。
- 2026-12-03 · v0.14.0 · 设置页按 M1–M6 展示；四个模型阶段分别使用各自绑定的 API 档案。
- 2026-12-03 · v0.13.0 · status=pilot · M3 支持按执行机配置 DSH 入口与 overlay，通过标准输入交付任务，继续以静态回执向 M4 交接。

- 2026-12-03 · v0.12.0 · status=pilot · M1 交接带功能、输入输出和约束的阶段卡。M2 先按阶段语义复用有原文依据的本地技术索引，缺证据再使用已配置的来源补查。
- 2026-12-03 · v0.11.0 · status=pilot · M1 联网检索按主题相关性优先，在线核验正式发表来源后提升有凭据的 CCF A 类论文，并保留普通全文作为补充。
- 2026-12-03 · v0.10.0 · status=pilot · M1 由 DeepSeek 多轮决定只读目录、代码行和论文原文回查；阅读预算按模型配置计算，证据锁定到已读范围。
- 2026-12-03 · v0.9.0 · status=pilot · M1 按论文整篇输入，超预算披露；已提供本地仓库时，由论文方法与实验设定引导只读代码定位，报告核对线索。
- 2026-12-02 · v0.8.3 · status=pilot · 桌面工作台采用阶段导览与审阅区双栏，窄屏保留紧凑步骤网格，细化状态、候选和稿件视觉层次。
- 2026-12-02 · v0.8.2 · status=pilot · 有默认语料时收起来源设置；新建研究就地提示来源冲突，并明确区分静态验收与正式实验授权。
- 2026-12-02 · v0.8.1 · status=pilot · 完善阶段回看、实验参数展开、论文审阅跳转和当前稿件下载；保留后台门禁和产物契约。
- 2026-12-02 · v0.8.0 · status=pilot · 将论文七节叙事、篇幅和可核验结果入稿规则写入 M5/M6；两个阶段同步生成 LaTeX 工作稿。
- 2026-12-02 · v0.7.0 · status=pilot · 技术雷达只选择改进方案；原论文仓库与本地命令在方法准备时配置并可就地更新。工作台标明执行阻塞原因与生效的上游产物。
- 2026-12-02 · v0.6.0 · status=pilot · 第三阶段只准备改进代码并静态验收 Harness；命令运行、指标产生及回填只在第六阶段进行。
- 2026-12-02 · v0.5.0 · status=pilot · 主流程语义任务统一由 DeepSeek 官方 API 处理，复用本地模型网关、阶段绑定和密钥管理；缺少可用配置时停在当前阶段。
- 2026-12-02 · v0.4.0 · status=pilot · 研究确认可直接提交并附可选备注；方案选择单独记账，执行按钮绑定当次授权；回退支持修改输入并清理失效的验收引用；工作台展示问题原文、跨域阶段索引和逐 RQ 设计，未达到可执行状态时留在 M4；M5 保留默认会议篇幅配置并支持审阅时调整预算。
- 2026-12-02 · v0.3.0 · status=pilot · 2026-12-02 · v0.3.0 · 结果行加入 split_id 维度（缺省 default），M6 从 verified receipt 确定性生成数据结果图，不再只删除占位图。
- 2026-12-02 · v0.2.1 · status=pilot · 2026-12-02 · v0.2.1 · 产品确认理由改为必填；静态演示默认展示六阶段只读预览，网页演示签核仅在显式 demo 模式可见。
- 2026-12-02 · v0.2.0 · status=pilot · 对齐会议定稿：确认记录带 checkpoint/哈希/人工理由，六阶段界面展示每步输入输出与解锁条件，默认会议六页篇幅 profile。
- 2026-12-02 · v0.1.0 · status=draft · 按用户会议定稿建立六任务默认产品流程；用户明确授权verified数据自动填未发表工作稿，研究确认收敛而正式Claim/发布权限不变。
