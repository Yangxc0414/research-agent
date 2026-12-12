---
id: research-flow
name: 六阶段科研主流程
stage: M1-M6
version: 0.52.0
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

方法图工作流通过 `figure compose --run` 读取已登记的研究运行，或通过 `--method` 读取独立方法文本。DSH 参考本地素材目录绘制可编辑 AstraDraw 场景；平台渲染预览并调用独立审阅，必要时要求定点修订。场景可离线重放为 SVG，`figure compose` 同时导出 PNG 和可编辑 PPTX。

### 项目与状态

- 一个 session 对应 `<project>/runs/<RUN-ID>/research-session.json`；复用 project 创建与目录围栏、storage 原子写入及 run_events 追加事件。
- session 最少包含 `session_id/run_id/domain/revision/created_at/updated_at/status/current_stage/stages/decisions/source_policy/config/artifacts/warnings`；每个 stage 有 id、状态、输入hash、产物、错误和attempt。
- 写操作要求 expected_revision；上游版本变化、过期确认或并发操作拒绝，不静默覆盖。生成过程保存running/needs_model/needs_input/needs_execution/awaiting_confirmation/ready/failed/completed等真实状态。模型调用或 JSON 解析失败时保留具体错误原因，不用笼统提示掩盖校验阶段。
- 项目主路径中的确认是有scope和输入hash的 ResearchDecision，不是假造 G1/G2/S5b/G5 通过；正式 Claim/Closure 状态不得被改写。

### 模型调用

- M1 问题空间、M2 技术雷达、M4 实验方案与 M5 占位论文分别读取网关绑定 `literature`、`idea`、`experiment`、`paper`。阶段设置按 M1–M6 展示，已有绑定直接生效。
- 显式绑定使用所选 API 档案及其供应商地址、协议和密钥。绑定不可用时停在该阶段。未绑定时依次尝试已有官方 DeepSeek 默认档案及其他可用的官方 DeepSeek 档案。
- M3 的代码改动通过用户配置的 headless 执行器完成。M3 静态验收与 M6 的正式执行、数值计算和单元格回填由程序处理。

### M1 问题空间

输入：已确认领域、领域文献源、可选实验/讨论观察及仓库线索，可指定本地原论文仓库作只读核对。

新建研究选择 arXiv 并允许公开发表元数据查询时，先检索与主题相关的预印本，再对有 DOI 的候选做有界 Crossref 核验。DOI 和题名一致的正式出版记录，在已收录的 CCF A 类目录范围内享受排序优先。会议还须有正式长文或常规论文类型的记录，未核实分轨的论文可以补充。检索回执标明核验状态、目录出处和 DOI 依据。主题相关性优先于目录分级。

本版目录收录人工智能和软件工程的部分 A 类场刊。Crossref 核验每轮查询最多 12 个相关候选 DOI，每个请求超时 3 秒。缺少 DOI、记录不匹配或服务不可用时保留候选并记录状态。

输出：语料筛选表、问题地图、原文证据定位、文献清单及来源中可核对的仓库引用。问题地图按研究领域、问题方向、具体问题、可改进解决阶段四层展示；每个方向可包含多个问题，每个问题可关联多个介入阶段。观察记忆与论文证据分型，用户笔记不是已验证实验。优先让模型读实验/讨论/限制的完整上下文；不得先用局限关键词或词频决定研究问题。文本长度有界且截断可见。无模型时暂停，而不是把规则摘录当已完成问题生成。

新会话默认最多读取 32 篇领域全文、补查 24 篇跨域全文，两个预算分别可设 1 至 50 篇。旧会话和只传 max_sources 的调用方继续使用共享配额。arXiv 由 DeepSeek 按覆盖方向规划多路查询，每路最多取全文预算 3 倍且不超过 50 条的候选，合并去重后共享一次全文预算。公开 PDF、元数据和回执保存在本次运行的 corpus 目录及其上级。全文配额是上限，实际读取量受公开全文和模型上下文预算限制。

M1 在按实际模型配置计算的预算内递交整篇可解析正文，提示重点读方法、实验和讨论。程序把可读正文按页或章节切分为带稳定 span_id 的证据段；模型通过 span_id 选择证据，不再逐字复制引文。预算外的论文记录为省略，片段来源标为不完整。指定本地仓库时，DeepSeek 逐轮选择列目录、读代码范围或回查论文范围。程序约束读取权限和预算，不按研究相关词或文件类型预筛。报告保留已读文件范围、论文回查、内容哈希及核对引句。GitHub URL 继续作为线索。

M1 的论文阅读采用分层管线：程序先建立阅读计划，依据模型输入预算优先提交完整可解析正文，超预算时由模型按目录选择原文段落，长论文不得因总上下文超限而整篇静默跳过；随后逐篇生成 PaperReadingNote，记录研究问题、设置、方法、评估、作者局限、有效性威胁、问题候选与证据候选，并区分 author_reported 与 model_inferred。阅读笔记必须分别回答 13 项科研问题：论文解决什么问题、为何重要、难点、前人方案、前人局限、本文方案、优势、技术细节、实验设计、结果、分析、结论、有效性与不足；每项附可定位证据，未涉及则明确说明。证据候选必须引用该篇论文的稳定 span_id，程序校验身份、来源和角色。跨论文综合阶段读取阅读笔记、证据候选和 Span 索引生成问题地图，不再从零阅读全部长文。阅读计划、笔记、证据候选和未读章节均进入产物与阅读回执。逐篇阅读以最多 4 个有限并发执行，并按论文内容哈希、阅读层级、模型供给与 Prompt 哈希缓存；修订或重试复用未变化论文的笔记，避免重复等待。缓存键不含密钥，失败笔记不写入完成缓存。M1 定向修订保留原筛选决定、文献与阅读笔记，只重生成问题地图并消费上一轮 validation issues，禁止重新筛选导致纳入集合漂移。

M1 筛选表记录候选文献的纳入、排除或待核查理由、实际阅读覆盖、发表记录和原文中的仓库线索。模型给出覆盖缺口与可选补搜词。问题卡和后续 RQ 的文献材料只采用纳入的来源。

问题地图包含问题方向、具体问题、原论文流程阶段和介入阶段。每个方向记录去重论文数，不声称论文之间数据或实验独立。论文已实现阶段和文献报告局限必须定位到对应 span；推测介入位置记录启发证据与模型理由。阶段保存功能、输入、输出和约束；问题与阶段的关系单独记录介入理由、预期观察和支持该关系的证据，允许同一阶段服务不同问题。

M1 输出契约由 JSON Schema 定义。模型校验者检查字段类型、证据与问题的语义关系、筛选一致性，并输出带字段路径的 issues 和 warnings；存在错误时允许一次修复。若问题地图和引文已生成、仅缺screening，程序先请求模型只补筛选表，再验证完整候选，不重跑问题地图。Schema 供模型理解字段与修复；程序按选中的 span_id 从已纳入来源回填原文，无法定位的引文不传给后续阶段。模型剩余意见随稿保留，仍有可定位证据的问题卡可以独立审阅。附加模型审阅或修订失败时保留上一个候选版本，并在页面与轨迹注明未完成，没有候选输出时仍显示生成失败。缺少可用结构的阶段卡保留名称，待用户补充。语义质量、置信度和是否值得进入 M2 由模型解释并由用户在 H1 确认。

最终 validation 仍含 severity=error 时，M1 保留候选产物但进入 needs_input，H1 不得确认；warning 不阻断，但必须在 H1 页面显示。问题卡必须收窄到一个主失败模式、一个主指标和一个护栏指标，每条关系聚焦一个介入阶段，同一问题可对应多个有依据的介入阶段；minimum_validation 至少写明 baseline、intervention、condition、primary metric 与 guardrail。介入关系 basis 必须与 stage status 一致：inferred_intervention 统一标记 model_inferred，paper_implemented/reported_limitation 才允许 paper_reported。

仓库阅读策略由 [M1 阅读 Prompt](prompts/m1-repository-reading.md) 提供，补读使用已读结果、论文定位和模型笔记。

领域提交即初始确认；H1 只确认一次「主问题 + 介入阶段」，直接进入 M2，不再要求重复选择 Idea 再签一次同内容决定。

H1 使用 problem_id + stage_id 定位问题地图中的具体关系，并保存本次 problem_map 的 SHA-256 指纹。调用方可传 stage_id，也可用 problem_stage 传 STG-xx ID 或阶段标签；程序解析到同一关系。H1 页面展示所选路线的可定位支持论文数、反证论文数、所属方向去重来源数，并明确标出模型推测和单篇覆盖提醒。介入理由、预期观察和选择证据从该关系读取，后续阶段可以还原当时为什么选择这条路线。未选方向和阶段保留在地图中，第一版每次只推进一条主线。旧会话兼容只有阶段名称和问题依据的交接；缺少问题地图时按历史路线只读展示，不重写旧产物。

H1 确认时只对选中路线生成 Research Judgment：记录现象、适用条件、支持证据、至少两种竞争解释、区分解释会改变的设计决策，以及最小区分观察。研究判断绑定 H1 内容哈希，M2 必须读取；它不定义方法、结果表或数值阈值。Research Judgment 的 SHA-256 必须加入 H1 dependency_sha256。

### M2 技术雷达

输入：H1 选定的主问题、介入阶段关系、领域baseline 和地图版本指纹；独立技术来源策略。

检索规划接收介入阶段的跨域功能目标、输入输出和约束，不把原领域名称或具体解法写入检索任务。方案适配时再读取主问题、原领域描述、原论文流程位置、问题证据、仓库与数据可得性、介入理由和预期观察。M2 绑定的模型判断哪些本项目已有技术索引可以复用、是否缺证据，并生成跨领域补查词。跨域配额用于本轮新增全文，历史技术索引可另外复用。可复用索引来自本项目已选择方案且原文产物哈希可核对的历史运行。缺证据时使用已配置来源补查。arXiv 补查按不同机制和验证角度规划多路查询。查询以简短聚焦为 Prompt 偏好，但程序不设硬性词数限制，只检查非空、长度和去重，以保留合理长方法名。首次回执出现零命中或无候选时强制进入补查；部分路线请求失败但已有其他候选时，也进入补查，避免限流或单点失败被误判为覆盖完成。arXiv 请求默认节流至 3 秒，429 优先遵循 Retry-After 并指数退避。零命中或失败路线必须丢弃限定词、改用更宽的稳定术语，不能在原窄查询上继续叠加约束。多路检索取得候选后按实际命中标题与覆盖目标审阅，模型判断是否需要补查。模型返回needs_followup与改写路线时才补查：零命中放宽，缺口路线替换，保留已有覆盖。方案生成Prompt默认禁止URL，并要求逐字复制P:/T:引用，减少双池引用校验返工。补查携带previous_receipt，按arxiv身份/title去重合并两轮候选，复用已有PDF，并从总下载预算扣除已取得全文数。原始回执保留为 harvest-receipt-initial.json，最终回执记录previous/new/reused计数和新增候选标题，便于判断补搜带来的新机制或新证据，而不只看下载数量。主查询命中也继续合并其他查询，按来源回执解释覆盖。每次尝试保存检索回执，用于区分搜索请求失败、无候选、PDF 下载失败和解析失败。

会话接口通过 M2 阶段的 `activity` 返回按执行次数分组的记录。每组包含子步骤、开始时间、执行结果和结束原因。检索记录包含实际查询、候选数量以及 PDF 下载与解析进度。模型调用开始时记录任务、输入摘要和模型标识，返回时追加本次调用的公开回复和结束时间。页面随会话轮询更新，刷新和重试后仍可查看已有记录。

输出：按解决阶段归属的方案，含机制、跨域适配、实施步骤、领域baseline仓库及技术仓库出处。方案卡同时记录 strongest simple alternative、transfer_assumptions、validation_status（direct/proxy/deferred）、complexity_cost、abandoned_requirements 和 failure_conditions，明确跨域相似不等于迁移成立。复用已采集语料/技术雷达；网络需要明确许可。缺仓库可让人补本地仓库路径，不能猜链接。

技术卡必须区分 source_claim（原文实际结论）与 transfer_hypothesis（目标域迁移假设），并显式给出 required_assumptions、minimum_transfer_test 和 transfer_failure_conditions；仅有原文引文不足以证明迁移成立。方案卡必须包含非空 simple_alternative、transfer_assumptions、complexity_cost、failure_conditions 与 blocking_gaps。validation_status 不由模型自报直接作为结论：程序仅在有目标领域证据且非 fixture 时判 direct，有 blocking_gaps 时判 deferred，其余判 proxy；M3/M4 可进一步降级，不得升级。

H2 选择方案时同步生成 Main RQ Draft：以 H1 Research Judgment 和所选机制为中心，记录主问题草案、机制假设、最强简单替代方案、迁移假设、失效条件和削弱机制解释的结果。Main RQ Draft 不定义表格、种子、预算或数值阈值，绑定 H2 决定，M3/M4 必须读取。H2 同时生成 Scope Contract，记录 domain/subproblem、纳入与排除范围、domain_challenge、预期贡献和非目标；M4a 候选与 Judge 必须检查范围一致性，拒绝纯实现调参或漂移到其他领域子问题。Scope Contract 与 RQ 机制不得硬编码 agent memory 等领域名称，领域挑战由当次 H1/H2 输入生成。Main RQ Draft 与 Scope Contract 的 SHA-256 必须加入 H2 dependency_sha256。

技术卡逐条核验。字段或引文校验失败的卡片记录原因；只有通过原文核验的卡片进入索引与方案生成。没有通过的卡片时停止并显示证据缺口。

检索结果记录阶段卡哈希、复用索引版本和补查状态。技术索引记录 schema_version、提取 Prompt 哈希、来源哈希与 scientific_review_status；版本或来源哈希不匹配、未审阅或过期索引只作为线索，不能直接支撑 H2。最后用原领域问题和跨域证据共同生成适配方案。演练索引与真实索引分开。

选择方案后进入方法准备。M3 页面选择原论文仓库，方法执行器在「模型与环境设置 → M3」配置。既有调用方仍可在选择方案时提交仓库和执行配置。

### M3 方法执行与Harness

M3 和 M6 的 broker 命令预算比研究执行预算多 60 秒。研究执行器按本次计划的预算停止工具，并保存日志和回执。计划预览显示两项预算。

本机执行器设置可用目录选择器指定实验工作目录。新计划在所选目录的 `<RUN>/<ATT>/workspace` 准备代码，默认仍使用项目内工作副本。计划、日志、回执和实验输出保存在项目 runs 中。M4、M5 复核 M3 的工作副本，M6 使用该验收版本，即使本机默认目录已经修改。

GitHub 基线按仓库缓存在实验工作目录（未设置时存于项目目录）。首次授权执行时浅克隆，后续计划记录缓存版本和 Git 提交，并从本地创建独立工作副本。选择「刷新基线」后，新计划经授权重新拉取；拉取及工作副本准备成功后发布最新缓存，先前计划保留其原版本。回执记录实际使用的 Git 提交。

在本机的 M3 执行器设置中选择 `dsh-headless` 时，`execution.dsh` 接受执行机上的 `executable`（原生 DSH 或 Node）、可选的 `entry`（npm 安装入口的绝对路径）与 `overlay`（本地 DSH 配置的绝对路径）。系统组装 `--profile headless [--patch 配置文件] --permission-mode workspace-write --approval-policy never -`，预览完整参数并经授权后，以任务工作副本为当前目录、以本次 UTF-8 的 task.json 为标准输入启动。中转地址、模型及凭据由执行机的 DSH 配置提供。入口与 overlay 属于工具安装文件；领域实验命令仍按工作副本边界检查。既有手填 command 的调用保持原语义。

输入：仓库、选定方案、已配置headless argv与用户执行环境。

输出：独立工作副本、代码指纹、Harness manifest 和静态验收回执。headless 执行器可为 OpenCode 或用户配置的命令。源码改动仅保存在工作副本。

方法阶段要求实现方案并登记 `experiment_command`、`result_file`、方法、数据集、指标及条件。Harness 可声明结构化 `analysis_capabilities`：按方法记录 features/outcomes/covariates、supports_unclassifiable、requires_fit，并按指标记录 effect/guardrail/diagnostic 角色；程序校验引用必须在已声明方法和指标内，features/outcomes/covariates 必须来自数据契约 required_fields、已声明指标或显式 derived_fields；未知“幽灵字段”直接拒绝。M4 优先使用该契约核对分类器、时序模型和护栏能力，减少从方法名或代码片段猜测造成的误读。静态验收检查 manifest、实验命令路径和执行程序指纹，对作为命令参数的 Python 入口及其可解析的本地 Python 导入模块（含相对导入）做语法编译检查。若代码已生成且工作副本指纹可核对，可通过 reuse_workspace 复用该副本，只重跑静态验收，不再次调用编码代理；指纹漂移仍拒绝。验收器无需模型 API，也不启动 Harness 的验证或实验命令，不产生样例指标。回执的 verified 仅代表静态检查通过。数据就绪单独记录：文件存在只标 `present_unvalidated`，字段、标签和切分在 confirmatory 前仍需核对，不能把“文件到了”写成“数据就绪”；每个数据集同时标记数据契约 `declared/not_declared`。旧回执或缺数组时 `datasets` 可为空，前端按空列表展示，不因缺数组崩溃。M4 接收 `data_contract_summary`：契约已声明且字段覆盖时，`present_unvalidated` 只表示 M6 待校验，不单独构成 design gap；契约缺失或必需观测字段未声明才是设计缺口。M4/M5读取并展示同一数据状态。此前的已生成回执仍可读取。正式实验入口在 M6 首次由主流程调用。

数据契约可声明 `unique_field` 与 `disjoint_field`：前者要求字段非空且唯一，后者要求不同 split 在该字段上完全不相交，用于阻止 calibration/evaluation 查询或文档泄漏。M6 只能回填执行回执实际包含的 output_columns；Harness 不得声明尚未纳入 receipt 的分组或事件字段。

M3 静态验收通过后，结合已核验工作副本、Harness、H1 Research Judgment、H2 Main RQ Draft 和选定方案生成 Contrast Contract。契约记录主比较的实际差异、保持不变的实验条件、方法决策时可见输入、仅用于离线评估的输入、当前实现支持的主张、不支持的主张及 mock 限制，并附带代码证据阅读计划：从声明的实验入口及本地导入出发，优先读取策略、指标、数据访问、校准、分类和时序函数，记录文件/行号/哈希、已覆盖与未覆盖文件；不再只读取 experiment.py 前 12000 字符。未覆盖或截断部分必须列为限制，不能假定与已读代码一致。程序核对引用文件和决策输入边界，模型判断对照是否能区分 H2 的竞争解释；M3 仍不运行正式实验。缺少契约时 M4 可以生成候选，但必须标记 scientific_readiness=incomplete，H4 不得确认 ready 计划。

GitHub baseline 优先使用 `git clone`；在已授权网络且 Git 通道失败时，自动回退到 GitHub 官方 `codeload` ZIP（依次尝试 main/master），校验 ZIP 路径安全、大小和哈希后在回执记录 `repository_download.mode`。工作目录应优先放在当前仓库的 `runtime_data/work` 等短路径下，避免 Windows MAX_PATH 导致深层仓库文件复制失败；外部短路径仅作为兼容选项。

M3 选择原论文仓库，显示新计划将使用的执行器和预算。默认值存于运行服务的 runtime_data/method-executor.json。生成计划时固定本次设置；修改默认值仅影响新计划。

### M4 实验方案与频次表

输入：同一仓库/Harness、H1 Research Judgment、H2 Main RQ Draft、M3 Contrast Contract、问题与计划、文献实验及讨论上下文。

M4 先形成问题集合，再编译实验。M4a 复用实验性 RQ 候选路径，并读取 H1/H2/H3 契约；M4b 以确定性方式组装固定 RQ、证据和类型，只让模型补充实验设计，不再重写问题或重建整张维度表。候选 RQ 证据与领域实验频次必须分开：M4a 只提供支持文献时，M4b 标记未判定论文数，`domain_frequency=null`，前端显示“候选证据”，不得把 1/1 解释为领域 100%。领域频次仍只来自逐篇明确判定。问题修订分为 wording、operationalization、research_target 三级：wording 可自动修订；operationalization 在 H4 并列展示原问题、可回答子问题和缺失观测；research_target 禁止自动替换，必须回到人工确认。design_status 非 ready 时阶段进入 needs_input，H4 不得确认。

M4 优先使用 M1 保存的正文页段，证据引用保留正文页码。阅读预算有限时优先保留方法、结果与诊断段落。只有材料覆盖完整、且模型明确判断缺席的论文可以计作 `absent`。仅有部分正文的来源仍可支持 `present`。

输出 `rq-matrix`：

- `papers`：规范paper_id、source_ids、阅读覆盖；DOI/arXiv优先，缺身份不得臆造跨论文等价。
- `dimensions`：`id/question/kind/paper_ids/evidence_refs/count/denominator/frequency/selected/reason`；kind为overall、diagnostic、ablation。每维另含模型建议 `design:{methods:[],datasets:[],metrics:[{id,unit}],conditions:[],rationale:string,decision_criteria?,answerability?}`（缺建议为null）、`design_status`与结构化`design_gaps`。rationale须结合本维已核对的evidence_refs解释比较、变因或移除组件对照，语义审计检查其来源与方案一致性，不通过方法名字猜消融身份；同时利用method_facts/Harness notes区分方法依赖结果与固定记录上的共享诊断，禁止把共享指标变化归因于方法。Harness声明method_invariant_metrics时，overall/ablation只有把这些指标绑定为purpose:effect列才产生确定性design gap；标记为background的共享指标允许与准入率等效果列同表，正文是否过强归因仍由模型审阅。诊断RQ仍可将其作为共享诊断。
- `matrix`：逐paper×dimension的present/absent/unknown；缺全文不算absent，重复切片不增加票数。矩阵的`status=ready_for_confirmation`仅代表统计表可审阅；另含`harness_capabilities`（methods/datasets/metrics/conditions/output_columns白名单，以及可选method_dependent_metrics/method_invariant_metrics）、默认所选维度的`design_status=ready|needs_design`和所有维度的`design_gaps`。能力不足仍保留真实统计，不虚构可执行性。
- `experiment_plan`：已选RQ、global methods/datasets/metrics/conditions允许集合、seeds、budget_seconds及`rq_designs:[{rq_id,methods,datasets,metrics,conditions,rationale,decision_criteria?,answerability?}]`。`config.rq_designs`可逐RQ覆盖，未覆盖项消费matrix中模型建议；`config.rq_questions`可在确认时修订已选RQ的问题句，程序只校验ID、非空、去重和计划一致性，不重新生成证据。题目改写由语义审阅绑定原题、新题、最终设计和 Harness 指纹；计划构建只核对绑定，不再用字符相似度二次否决。research_target 或语义审阅判定设计不可回答时，计划保持 needs_design，H4 同页展示原题、新题和缺口；用户在同意图下补好设计后可在同一阶段重新提交。H4 在调用任何语义审阅模型前，先校验 config 为对象、selected_ids 为非空唯一且存在、rq_questions 仅修改所选 RQ、rq_designs 的 RQ ID 合法且唯一。H4 前端允许在受影响的 RQ 旁修改问题范围以及补充方法、数据、条件和对照说明，重提时携带 `rq_questions/rq_designs`，不要求编辑大段 JSON。原矩阵为 needs_design 但用户已提交有效修订的 RQ 可进入复核，最终放行仍由服务端决定。`decision_criteria` 是可选的结构化判定语句列表，只有其中的数值可作为已确认设计数值在稿件中复述；rationale 中的来源数字不自动放行。不要求UI先手填大JSON。每维设计必须同时落在Harness及global允许集合内，未声明harness.conditions时只允许default；额外方法、数据、条件或未知指标直接拒绝。指标 ID 唯一但单位写错时，程序按 Harness 声明纠正并记录 `metric_unit_corrections`，不把清晰可修的字段错误升级为整阶段失败。
- 整体比较回答完整方法与参照的差异，消融回答移除指定组件的影响，两者至少两个方法；诊断回答条件或数据变化下的行为，至少两个条件或数据集；若answerability.result_table含Harness支持的组内维度（如group_name/stratum），单个留出集也可以ready。单组件方法可用baseline作removed-component对照，但rationale须说明保留项与移除项；模型审计发现无根据的消融或诊断设计时记可检查缺口，来源/README中的效果不是本次结果。
- 每条RQ另须声明`answerability:{expected_observation,disconfirming_observation,result_table}`：模型说明什么结果支持问题、什么结果会削弱问题，并只交付一张结果表定义；程序从表列派生required_columns，不再要求模型重复维护两套字段。选中但未绑定的指标由程序补为 `purpose:background` 的 mean 列，并记录 `answerability_metric_completions`，防止护栏或诊断指标在设计中列出却在结果表中消失。常见表可使用`{template:mean|count|value,dimensions:[],source:{metric?,unit?,field?}}`，特殊表才使用`columns`声明`{key,label,role,unit?,binding?}`，role为dimension/count/metric/value。`row_key`声明一行由哪些表列唯一确定，必须覆盖全部dimension列；程序再结合dataset、split与seed形成回执唯一键。分组表可用expected_coverage:{seeds:all_planned|observed,allow_empty_groups:boolean,groups?:[]}声明预期覆盖：all_planned要求每个已出现组覆盖全部计划种子，observed允许组自然缺席，groups可列出预期组名；没有额外row_key维度时groups不适用，程序忽略而不阻断。每个非维度列必须显式声明binding：metric列绑定metric/unit/aggregation，count/value列绑定field/aggregation，conditions可限定比较条件；可用purpose:effect|background说明该列回答方法效果还是提供背景。禁止跨指标或跨单位汇总。程序核对绑定是否属于当前RQ选中的指标、单位和条件，并检查Harness output_columns；需要组名、分母、误报计数或独立时段却未声明输出时，记录缺口并保持needs_design。只有汇总最值的表不能冒充能回答“哪个群体失败”。
- 计划含`status=ready|needs_design/design_gaps/warnings/fixture_mode/harness_capabilities`；缺建议或能力不足时`needs_design`且cells为空，不提供隐式global/default伪实验回退。新session只可确认ready计划；调用方须展示缺口，补Harness后重新验证/生成或显式修订有依据的设计，不能把统计表ready当执行ready。
- ready计划的cells由各自rq_designs的methods×datasets×conditions×metrics推导，总数上限120；每个cell保持rq_id/method/dataset/condition/metric/unit/statistic与稳定cell_id。rq_designs及能力集合均参与plan_sha256；验证、slot、表格、论文与回填共用同一推导函数，拒绝重封hash后仍不匹配的格子。result rows协议、paper/receipt哈希口径和未发表权限不变，schema_version仍为初始0.1。

模型抽取每篇实验目的并归并语义，同时给每维有出处的设计建议；代码算次数/分母和能力缺口。RQ 数量契约为 0–3 条：0 条表示 M4a 明确未形成合格问题，阶段停在 needs_input 并保留候选与拒绝理由；1–2 条只要覆盖主问题、证据充分且设计可回答，允许进入 H4；3 条也不强制类型齐全。kind 由实际比较决定，只有确实移除指定组件时才标记 ablation，禁止从 candidate_type 强行映射或为凑类型改标签。确认表展示每条RQ的预期结果、反证结果、必需列和可执行性缺口，用户只确认研究决策。确认表与ready实验计划的hash绑定，一次确认后进入M5；needs_design不得进入占位稿或正式取数。

实验性 RQ 候选筛选与主流程解耦：`research_agent.research_flow_rq_lab` 从同一 M1–M3 输入生成候选池，按 gap/tension/mechanism/evaluation/transfer 五类来源形成 RQ Candidate Card，再经独立 Judge Prompt 做证据准入、价值评分（含 specificity 单一性/聚焦度）和 accept/revise/reject/uncertain 筛选。revise 候选在保留证据引用的前提下按 required_changes 修订并重新 Judge；所选集合由集合级 Judge 判断是否能排除主问题中的关键替代解释，并保存实际审过的 RQ ID、问题指纹与最终设计指纹。补生成后集合变化时重新评审；只有集合存在明确缺失比较且不足 3 条时才补生成一次，不因数量不足自动凑题。若集合已有 3 条但缺少主主张必需比较，集合评审可指出一个较次要的 `replace_candidate_id`；系统针对缺失比较生成替代候选，仅在替代候选通过 Judge 后替换原 RQ，并重新评审最终集合。没有合理替换依据时保持阻断。M4a 保存 `set_review_history`，记录 initial、after_topup、replacement_requested 和 after_replacement 各阶段的实际评审内容，供后续评估替换是否改善集合。answerability 自动补全记录 `answerability_metric_completions` 并随 Plan 保留。H4 最终选择、改题或对照/观测变化后，按最终提交的问题和设计指纹决定复用或重审。无论缓存还是新调用，H4 都必须消费评审结论：缺少主主张必需对照时阻断，仅缺次要诊断时允许以 narrowed 范围继续。程序归一化 coherent/affects_main_claim/allowed_scope 的一致性：affects_main_claim=true 强制 coherent=false、allowed_scope=none；coherent=true 强制 allowed_scope=main_claim；其余不 coherent 情况按 narrowed 处理。最终 `allowed_scope/missing_comparison/summary` 随已确认计划交给 M5，提纲、分节写作和最终审阅都必须读取，禁止写出超出批准范围的机制归因。最终集合评审封装为带 SHA-256 的 `claim_scope`，绑定实际 RQ ID、问题指纹和设计指纹，进入 Experiment Plan、H4 dependency 与 Paper artifact；M5/M6 必须核对同一 claim_scope，不能只依赖会话配置或 Prompt 输入。Plan 构建与 round-trip 校验必须重算最终问题/设计指纹，与 claim_scope 不一致时拒绝，旧评审结论不能绑定到新问题或新设计。最终按类型多样性与 H1 覆盖选择最多 3 条 RQ Brief，只有证据仍不足时才允许少于 3 条并记录原因；无 accepted 或无 direct H1 覆盖时返回空 Brief 和明确 shortfall，不抛出伪成功。M4b 收到空 Brief 时必须停在 M4a，不能回退到旧 RQ 生成路径。该路径作为 M4a 候选形成与筛选层，读取 H1 Research Judgment、H2 Main RQ Draft 和 M3 Contrast Contract；其 RQ Brief 交给 M4b 生成正式设计与计划，不直接进入 M5。Judge 同模型分角色调用只表示提示词隔离，不证明模型独立性。

### M5 全篇预实验稿

输入：确认后的RQ、实验计划、代码事实、来源和layout。M5 从当前选定方案取得已核验的跨域引文，与领域论文共同构成引用池；从静态回执定位已验收工作副本。DeepSeek 用已知材料拟定分章提纲并请求必要的代码范围，同一次写稿的工作副本只全量核验一次，写作目录复用该文件快照；读取时逐文件复核与快照一致。代码摘录发给相关章节和审阅任务，稿件保存引用、文件与行号、哈希以及上游版本作为写作索引。

输出 `pre-experiment-paper`：`phase=pre_experiment/sections/section_budgets/tables/answerability_tables/slots/figures/markdown/latex/asset_rendering/audit`。

M5 拟定大纲、分节写稿并完成语义审查，然后装配图表。大纲单独读取[范文结构库](REFERENCE-PAPERS.md)，借鉴章节职责、篇幅比例和图表位置；空库沿用现有篇幅配置，范文不进入引用池。用户指定的章节预算不被覆盖。

新稿不再自动调用表格 DSH：首稿始终装配默认结果表，供完整审阅与确认。H5 前用户可在工作台分别点击「优化方法图并插入」「优化表格并插入」（动作 `optimize_paper_figure` / `optimize_paper_tables`，复用统一 actions 端点，payload 携带当前 `paper_sha256`）。图表素材库随仓库位于 `assets/paper-artwork`，默认索引及其本地预览可直接读取，不要求成员另建仓库外素材目录。表格优化按 `RESEARCH_M5_DSH_PATCH` 指定的本地补丁（或工作区 `产出/dsh-credentials.patch.yml`）运行 DSH：根据 RQ 和实验表的比较结构从论文图表素材库选一张范表并读取预览，再给出标题、标签和版式；平台在 `table_design.references` 记录素材 ID 和借鉴点，用 `build_tables` 确定性核对 cell/slot 覆盖后只替换 `table_design` 与 `display_tables`，默认规范表 `tables` 与 `answerability_tables` 不变。优化成功设置 `asset_rendering.styled_tables=v1`，Markdown 按该显式标记改用优化表渲染并替换同 RQ 的默认表（每个结果槽 token 在全文恰好出现一次）；无标记的旧稿沿用旧渲染字节，LaTeX 的 `styled` 分支不受该标记影响。M6 仍按原 `cell_id` 和 `slot_id` 回填并复用同一版式。

新首稿默认写入 `asset_rendering.float_layout=v1`，previous_paper 继承已有标记；无标记旧稿保持原 Markdown/LaTeX 字节输出。该版本把 answerability 表作为对应 RQ 的默认结果表并在结果说明前呈现：无优化表时只印 answerability 表，有优化表时由优化表替换，RQ 无 answerability 定义时才沿用默认槽位表；若 row_key 含 group_name/stratum 等 cell 以外维度，则优化表之外仍保留 answerability 表，避免分组结果丢失。默认槽位表的数据结构与 M6 校验不变，未印表时 Markdown 用 HTML 注释保持每个待填 slot token 恰好一次，回填完成后不再输出 token。`twocol-review` 下 1 个标签列、至多 4 列且各列最长文本合计不超过 64 字符的短表使用单栏 `table`/`\columnwidth`，其余使用 `table*`；answerability 表复用同一判定。Experiments 与 Discussion 前不再强制清空浮动体，只在参考文献前保留 `\FloatBarrier`，并收紧双栏顶部浮动数量与比例，避免纯表格浮动页和大块空白。

旧稿可在资产优化面板执行同步动作 `relayout_paper`（payload 携带当前 `paper_sha256`）：哈希不一致返回 409，任一图/表资产任务活动时拒绝；成功只设置 `float_layout=v1`、记录 `audit.relayout=true` 并重算 Markdown/LaTeX/PDF，attempt+1，正文、RQ、slots、tables、answerability_tables、已插入图表与资产任务状态不变。前端仅对无该标记的待确认稿显示「按新版式重排」，有优化表的 RQ 默认折叠 answerability 数据详情。

图表优化是可选的异步子任务：会话记录 `paper_asset_jobs`，按 `figure`/`table` 分槽、同类串行、两类可并行（读写字段不相交）。任务产物写入 `stages/paper/jobs/<job_id>/`，输入快照保存在 `inputs.json`；进度写 `progress.json` 且只并入公开状态，不增加 revision。方法图任务以当前稿方法节全文为唯一基线调用 `figure_dsh.compose`（绘制 + 最多两轮修订 + 独立看图审阅；每步 DSH 预算默认 1800 秒，可用 `RESEARCH_M5_FIGURE_TIMEOUT` 覆盖），ready 候选经 SVG/manifest 哈希复核后只替换 `FIG-METHOD` 的资产字段（`publication_asset=true`、`drawing_status=ready` 及 manifest/素材/审阅来源记录），LaTeX 改走矢量 `\includegraphics` 路径；needs_review 保留原图、展示候选与审阅问题，不阻断 H5。成功装回在会话锁内提交：当前稿哈希等于任务基线时直接合并，否则沿 `asset_revision` 链回溯——链上每一环都是另一类资产替换且本任务读取字段深度相等才可叠加到当前稿，否则标 `stale` 保留审计产物。每次成功提交 `attempt+1` 形成不可覆盖的新版本并重渲染 Markdown/LaTeX/PDF、重算阶段状态，A1–A3 计数不变。任务运行期间拒绝整稿确认、篇幅调整、revise/retry 与整稿启动，另一类优化与只读请求不受影响；服务重启后任务显示中断，可 `resume=true` 沿用原 job 目录续跑或新建任务并将旧任务标 abandoned，确认 H5/调整篇幅即视为放弃中断任务；失败的方法图任务同样可用 `resume=true` 续用原目录——超时被杀但已写出完整 scene 时，续跑跳过绘制直接进入预览与审阅，无可续产物则自动清空重画。失败信息按相对路径脱敏。needs_review 候选与任何历史任务的已导出方法图可经 `insert_paper_figure`（payload 含 `job_id` 与当前 `paper_sha256`）人工插入当前稿：平台复核该任务目录的 manifest/SVG 哈希与 `inputs.json` 输入快照（方法节、组件、版式、语言须与当前稿一致）后，按真实审阅结论（`review_passed`、问题清单）装回并记 `asset_revision.manual_insert=true`，成功即 `attempt+1`，同类任务运行期间拒绝插入；人工插入按内容一致校验而非 §5.4 链式规则，允许同类候选互换。前端 needs_review 行内提供插入按钮，「历史方法图候选」按产物库登记的 final SVG 分组列出历史任务供选择插入；`inputs.json` 起记录基线稿哈希。

方法图可由[独立论文图表](#独立论文图表)入口或上述「优化方法图」动作准备。图表装配复用已写好的正文和语义审查结果，占位稿仍由人工确认；篇幅调整与整稿重写经 previous_paper 路径继承优化图、优化表、`asset_rendering` 与图来源字段（`asset_revision` 不继承，叠加链在此正确断开），重写期间未完成的任务按 stale/abandoned 处理。

- 全文至少覆盖摘要、引言/相关工作、方法、实验、讨论/结论；每节有字数预算，方法和实验占主要篇幅。
- 新会话默认使用可编辑八页档案，保留六页会议档案供切换。八页规划合计包含摘要与引言约1.5页、相关工作与动机约1页、方法约2页、实验约2页、讨论与结论约0.5页、参考文献约1页。按实际图表数量保留空间后再按档案权重分配正文。既有会话沿用已保存的版面设置。
- 实验设计节显示已确认的逐 RQ 设置表，列出方法、数据、切分、条件和指标，另列随机种子与运行预算。结果表逐格显示 xxx，直到有核验结果。每张 RQ 结果表带基于 RQ 类型的角色说明（总体比较、单方法诊断、消融/配置对照），避免相似指标被误读为重复研究问题。相关工作对比表和引言贡献列表在通用层都是可选呈现；正文可以完整表达论证，不因模型未返回这些结构化数组而阻断整稿。`meeting_8p`档案通过delivery_preferences明确偏好“引言列贡献”和“相关工作表含This work”，模型一次漏返时局部修复，仍缺失则阻止该档案确认，并在audit.checks中直接显示。相关工作暂缺行内引用时不立即失败，先由统一引用覆盖修复补引；仍缺则记录警告并由语义审阅判断。若RQ声明answerability.result_table，M5用同一列定义生成专用占位表，例如群体、良性请求数、误报数和误报率；分组未知时显示待定行，不伪造群体。该表是M4/M6数据契约及M5默认结果表，是否进入正文按 `float_layout=v1` 的逐RQ选表规则决定，不因隐藏重复呈现而删除数据。
- 每个结果单元格为稳定 `slot_id`，绑定 rq_id/method/dataset/condition/metric/unit/statistic；槽位token只能来自登记清单。
- 方法图由已确认方法生成可渲染SVG/scene，结果图仅保留待数据槽位；不使用图像模型编造实验图。
- 生成正文和审阅使用同一份篇幅目标。章节超出目标区间时只对该章节定点修订一次；仍有偏差时记录实际篇幅和计划区间，继续编译供审阅。
- 七节写作指南随每次模型任务和审稿任务传递。摘要按背景与进展、核心挑战、对应设计的顺序展开，实测句由 M6 接续；引言拆挑战、举例、预留结果概览，并根据研究内容组织贡献；相关工作给出含本文行的有出处比较表，并解释研究动机；方法说明组件职责和流程；实验按 RQ 说明动机、数据集、基线与指标，再呈现表格与回答；讨论说明局限及有效性威胁；结论总结主要发现与适用范围。
- M5 的模型角色按[多智能体设计](../../design/195-成果表达多智能体设计.md)拆分：大纲规划（同时返回全文主线 storyline 与图表安排 artifact_plan，主线随每节写作任务传递，二者随稿保存并在定点修订时复用）、分节写作与补引、整稿审稿、表格排版、方法图。审稿优先使用 `judge` 绑定的模型；未绑定或不可用时由写稿模型兼审。稿件在 `audit.review_supply` 记录写稿与审稿的提供方和模型，只有二者均可识别且不同才记为 independent，否则在 limitations 注明非独立审稿。课题专用的写作提示放在论文配置的 `topic_guidance`，通用写稿 Prompt 不含课题内容。
- 写作风格和章节分工由 [写稿 Prompt](prompts/m5-draft-section.md)、[审阅 Prompt](prompts/m5-review-draft.md) 和 [论文配置](paper-writing.json) 提供。模型判断行文、贡献组织和结果陈述的含义。程序验证可用引用、数字、结果槽位和必需结构，并记录篇幅偏差；占位符只拦截明确标记（TODO/TBD/PLACEHOLDER/{{...}}），不把“待验证、待补实验”等正常计划表述当作占位符。审阅将事实或必需结构问题与可选润色分开，可选意见随稿展示。必需审阅字段缺失或为null时标记“未评估”，先请求模型只补缺失项；补审后仍缺失则保留草稿、audit.ok=false并阻止确认，不能把未审当作审过。每份新稿记录写作配置指纹并保存使用的模板内容，供核对和后续回填。M5 要求证据状态声明简洁且不重复，相关工作优先最近邻机制，并明确诊断与消融结果表的不同角色；贡献列表只允许陈述method_facts/code_excerpts核验已实现的内容，未实现组件必须标为计划，审阅逐项核对。定点修订可通过previous_paper与rewrite_sections复用未修改章节，同时复用原有提纲、引用计划和代码摘录，避免重复模型调用；程序仍对复用章节重新核对引用、数字、计划与版面，再统一审阅。数字校验预计算每个来源的数值集合，不在每句话重复扫描全文；方法/实验章节可引用代码摘录中的实现常量，拒绝时向修复模型提供问题句和包含该数值的可用来源，减少盲目删数字或错配引用。
- M5 提纲阶段同时生成按章节划分的引用计划。成稿后比较计划引用与实际正文引用；缺失时允许一次针对相关章节的补引，仍须通过引用、数字、语言和篇幅校验。若引用池中仍有未引用文献，模型可在同一次修复中挑选真正相关的来源补入引言或相关工作，不强行凑引用数。稿件记录可用文献数、实际引用数、计划引用数、未引用文献和补引结果，避免检索到的文献在写作阶段无声流失。最终存在章节预算偏差或分节计划引用缺失时，仍保留为可读整稿并进入确认审阅；这些项作为编辑提示展示，不阻止确认。只有编造或未执行结果、引用无法定位、关键论断缺少依据、结果表与已确认计划错配等硬性问题才阻断。未引用但未计划的文献同样只作提示。
- M5 在章节校验前归一化组合引用，修复时保留已有贡献项与相关工作比较行；章节在一次模型修复后仍超长时，按句边界裁剪并重新执行引用、数字和语言校验。裁剪失败或仍超出预算时保留原文并记录偏差，不静默接受不合规内容。已确认 RQ 的判定数值只从结构化 `decision_criteria` 提取，方法/实验中的 0、1、+1 只作为局部数学语境中的常数使用；带有测量或结果语义的 0/1 仍按未注册数字拒绝。M5 版面提供 `check_prose_numbers` 布尔开关，默认 false：关闭时上述数字问题只记录 warning，不阻断流程；设为 true 恢复硬阻断。引用、占位符、结果槽、语言和语义审稿不受该开关影响；audit 记录开关状态，关闭且发现可疑数字时 no_prewritten_effects=false，但 warning 本身不阻断确认。
- M5 和 M6 同时输出可下载的 LaTeX 源稿，正文、引文、表格、示意图、结果占位与结果图从同一工作稿对象生成。正文分配和 LaTeX 表图均纳入所选档案的内容预算，物理页数在实际模板环境中计算。
- 新工作稿默认采用 ACM sigconf 双栏匿名审阅版，文档类为 \documentclass[sigconf,anonymous,review]{acmart}。模板文件和排版数据独立，已有工作稿沿用确认时的模板。占位稿及填表稿登记 LaTeX 源稿、编译结果与可用 PDF。使用本地 XeLaTeX 或已有资源缓存的 Tectonic，关闭 shell escape 和运行时依赖下载。环境缺失或编译失败时保留源稿和原因。PDF 属于未发表工作稿。
- 结果段与摘要中的实证结论必须等待数据，不能先写“优于基线”再留空数字。

一次“确认论文与实验安排”冻结RQ、纸稿、slots、代码/Harness和数据/预算依赖，并准备M6的显式执行授权。

M6 已准备计划、尚未执行或执行失败时，可用 `reopen_paper` 返回 H5。保留 M1–M4、当前 M5 稿件及尝试号、历史产物与回执，撤销 H5 确认和 M6 活动计划。不重写论文、不启动实验。执行已开始且尚无回执，或已有通过的回执时不可使用。返回后可直接确认或先按新版式重排；重新确认后为当前稿件准备新计划。

### 独立论文图表

M5 占位稿和 M6 数据工作稿的实验表格可由[独立表格模块](../paper-tables/SPEC.md)排版，单元格显示值保留原结果槽引用。方法图与框架图由[DSH + AstraDraw 绘图入口](../figure/DSH-COMPOSE.md)生成，平台负责渲染、审阅与收尾。

### M6 正式执行与自动回填

- 输出 `phase=observational_working_draft/status=filled_unpublished/submission_ready=false` 的数据工作稿及单元格绑定清单。`interpretation_status=ready_for_human_review|needs_input`：answerability_pending 非空时设为 needs_input、audit.ok=false，并抑制摘要、引言和结论的自动结果句；逐 RQ 读数仍保留供人工核对。回填后调用结果解释审计，逐 RQ 输出 supported/contradicted/inconclusive、claim_revision_needed、reason 和 safe_statement；反证、证据不足或需要收窄主张时保持 needs_input，模型失败时记录 interpretation_incomplete，不伪造解释。该阶段完成不代表科学主张签名或正式发布通过；原正式写作审计/Claim/closure保持不变。

输入：已确认占位稿、实验计划、Harness及固定代码/数据。

- 已验收的 `coraza_shadow_replay_v1` 使用离线数据。M6 可通过 `retry` 的 `data_directory` 指定工作副本外的本机绝对目录；仅准备计划，不授权执行。训练与留出文件为 `train.jsonl`、`holdout.jsonl`，只计算良性误报和覆盖率的研究不要求 `suite.jsonl`。缺文件或空文件时停在待补充。按本次计划生成原生数据清单，仅向本次正式实验传递 `SHADOWFPR_DATASETS_MANIFEST`。数据绑定沿用 M6 输入不变约束，执行前后及摄取时核对，不把数据写入 M3 目录。文件齐全不代表记录内容已经通过实验程序校验。
- 未通过的执行回执返回具体失败原因，优先展示子进程日志中的错误。刷新 M6 仍可查看当前尝试的错误与缺失输入，不修改历史回执。

- M6 前置只读预检要求占位稿 slots 与结果表 cell_ids 同实验计划 cells 一一对应，无缺失、额外或重复；占位稿记录的计划与代码哈希必须同当前输入一致。预检不启动正式实验。
- 执行单独confirmatory attempt，检查计划hash与代码/data不变；原始结果、stdout/stderr与产物hash持久化。Harness声明data_contracts时，程序在启动实验前核对数据文件、required_fields、split_field与required_splits；不通过则不执行confirmatory命令。
- 结果文件采用rows：每条含 `rq_id/method/dataset/condition/split_id/metric/unit/seed/value`；`split_id` 缺省为 `default`，value必须为有限数。实际支持的种子/统计由协议决定，不以点估计代替区间。种子必须具有明确协议角色：固定记录上的无变化重复只是确定性回放，不能表述为独立随机重复；若使用 bootstrap，须明确校准记录固定、评估记录有放回重采样及其解释边界。
- 只接受成功且完整、hash复核通过的receipt，按完整键匹配所有必需cell，不按数字白名单或字符串猜测。缺值、错单位、错条件、重复记录和代码漂移拒绝回填。
- `answerability_tables`使用M4/M5同一列定义回填：dimension列对结果行分组；每个非维度列按binding过滤metric/unit/conditions或field，再按aggregation计算mean/std/sum/max/min/value/median/count。基础槽仍要求每个cell×seed有一条overall行；声明额外row_key维度的专用表可额外接收A/B等分组行，分组行不参与overall槽聚合，按cell×seed×row_key维度去重。分组观测按rq_id隔离，每张表只检查并使用自己的row_key，不要求其他RQ的维度，也不受表顺序影响。expected_coverage.seeds=all_planned时，M6核对每个组实际收到的种子；缺少任一种子则整组结果保留xxx并记录expected/received/missing_seeds，不能用部分种子聚合。observed模式允许组自然缺席；expected_coverage.groups列出的组若完全缺失，按allow_empty_groups显示no sample或记录missing_expected_group。缺少绑定值或value聚合不一致时保留xxx并记录answerability_pending，不伪造组名、分母或计数，也不跨指标、跨单位平均；dimension列在结果行中缺失时整张专用表保持待定，不能把全部记录归入pending组聚合。数值组编号0是合法维度值，不按缺失处理。`float_layout=v1` 只选择呈现哪张表，不改变上述回填、覆盖校验或绑定；无优化表时回填后的 answerability 表直接作为该RQ真实结果表，有额外分组维度时与优化表同时保留。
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

默认篇幅 profile 为 `meeting_8p`（中文八页，引言列贡献、相关工作含比较表）；另有 `meeting_6p`、`default` 与 `icml_10p_en`。`icml_10p_en` 为英文十页双栏稿：使用 `twocol-review` 模板（ICML 近似版心，投稿前换官方样式），英文按每页 600 词估算，大纲只读取 `field=ai` 的范文卡。档案可声明 `latex_template`、`units_per_page` 与 `reference_fields`；已有工作稿沿用其模板。在占位稿审阅时可修改总页数和章节字词预算，重新生成 M5 并使用原先确认的 RQ 与实验安排。服务端先核对新预算，校验失败时保留现有稿件。预算是内容约束，实际页数以排版后的文档为准。

用户可回到上游修改领域或提交当步修改意见。回退清除受影响的确认、活动输入引用和验收标记，保留历史产物；修改领域时重新记录 H0。M5/M6 发现 RQ 判据与实验单元不一致时，可显式使用 `reuse_matrix=true` 返回 H4：保留原 M4 矩阵，不重新调用 M4，只撤销 H4/H5 及下游活动引用；RQ 修订使用新尝试号，旧实验计划仍可下载。随后仍须用 `build_experiment_plan` 重建 ready 计划并重新确认 H4。能力索引公开 `rq_matrix_reuse`，调用方在旧后端上不得假定支持。网络/API/模型/执行错误留在本阶段，刷新可恢复；宿主pending可交接后继续，不吞掉为模板成功。

## Current Implementation

实现位于 `research_agent/research_flow.py`（状态与六任务协调）、`research_flow_writing.py`（RQ、占位稿与数据回填）、`research_flow_execution.py`（CLI 执行与回执验证）、runtime 接入及默认六步前端。底层复用 project、storage、run_events、已有检索、模型网关、双来源生成和本地 broker。当前为 pilot。问题页展示所选问题的原文锚点，雷达页展示本次按解决阶段构建的技术索引。M1 引文校验兼容 PDF 换行断词，匹配后仍使用原文 offset、页码和 section；模型输入预算按可用 tokens 保守换算为 UTF-8 bytes，全文省略仍显式记录。M1 以问题地图保存方向、问题、原论文流程阶段和介入阶段的多对多关系，H1 绑定具体关系与地图指纹，M2 分别读取跨域检索目标和原领域适配上下文。新会话默认读取更多领域与跨域全文；M5 通过分节引用计划和一次定向补引提高文献利用率，并记录引用覆盖。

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

- v0.52.0 · M1/M2 多路检索依据实际标题审阅覆盖；M3 取消函数名关键词排序，预算不足按模型选择读取代码；H4 未经语义审阅的改题待核对。

- v0.51.0 · M2 按篇提取来源技术事实，按论文版本缓存，按当前阶段重新审视迁移条件。H4 最终复核复用 M4 生成时的研究判断、范围与实现对照。

- v0.50.0 · M1 逐篇回查绑定 paper_id、正文 SHA 与 span_id，记录未读范围。跨论文比较保留可比条件与相反证据，按问题分别选择介入点。

- 2026-12-12 · v0.49.0 · status=pilot · M6 支持外部离线回放数据目录、分组文件预检与计划绑定，显示实际执行失败原因。

- 2026-12-12 · v0.48.0 · status=pilot · M6 增加「返回论文并保留当前稿」，复用原稿返回 H5 待确认，保留历史版本并解除旧计划绑定。

- 2026-12-12 · v0.47.0 · status=pilot · 按 [design/198](../../../design/198-M5双栏稿表格去重与浮动体排版.md) 修复双栏成稿大块空白：answerability 表改为每 RQ 默认结果表，优化表成功后替换重复呈现（额外分组维度仍保留）；短表按估算文本宽度使用单栏，调整双栏浮动参数并只在参考文献前清空浮动体；新稿写 `asset_rendering.float_layout=v1`，无标记旧稿字节兼容。新增同步 `relayout_paper` 动作与前端「按新版式重排」入口，SHA 过期或任一资产任务活动返回 409，成功 attempt+1 且正文、slots、M4/M6 数据契约不变。
- v0.46.0: Bind H4 review to dataset splits, preserve a direct RQ, and pass H1/H2 research contracts into M3 preparation.

- v0.45.0 · M6 增加逐 RQ 结果解释审计与不完整证据时的结论抑制。

- v0.44.0 · M1–M4 研究判断、方法对照和 H4 实验计划审阅。

- 2026-12-11 · v0.43.1 · 随仓库收录 M5 图表素材库，图表优化默认读取 `assets/paper-artwork/catalog.json`，克隆后无需额外复制仓库外素材目录。

- 2026-12-11 · v0.43.0 · status=pilot · 新增 `insert_paper_figure` 人工插入动作：needs_review 候选与历史任务的已导出方法图可按 job_id 直接装入当前稿，不重跑 DSH；平台复核 manifest/SVG 哈希与任务输入快照（方法节、组件、版式、语言须与当前稿一致），按真实审阅结论记录 `review_passed` 与问题清单，`asset_revision.manual_insert=true` 计入审计，成功即 attempt+1；同类任务运行期间拒绝插入，另一类不受影响；inputs.json 起持久化基线稿哈希。前端 needs_review 行内新增「插入此候选」按钮，并按产物库登记的 final SVG 分组提供「历史方法图候选」选择器；已插入行区分人工确认与审阅通过。
- 2026-12-11 · v0.42.1 · status=pilot · 方法图每步 DSH 超时从 900 秒提高到默认 1800 秒（RESEARCH_M5_FIGURE_TIMEOUT 可覆盖），并为失败的方法图任务开放 resume=true：沿用原 job 目录，已写出完整 scene 时跳过绘制直接进入预览与审阅；前端失败行提供「继续上次任务」入口。
- 2026-12-11 · v0.42.0 · status=pilot · 按 [design/197](../../../design/197-M5占位稿图表优化入口设计.md) 落地 M5 图表优化入口：首稿不再自动调用表格 DSH，H5 前提供 optimize_paper_figure/optimize_paper_tables 两个异步动作（figure/table 分槽、同类串行、两类可并行、可叠加提交、attempt+1 版本治理、job 目录与 inputs/progress 快照、interrupted 续跑/abandoned 恢复）；方法图 ready 候选装回 FIG-METHOD 资产字段并走矢量 LaTeX，needs_review 保留原图；表格优化经 build_tables 校验后只替换 table_design/display_tables 并以 asset_rendering.styled_tables=v1 控制 Markdown 替换渲染；任务运行期整稿操作门禁、错误脱敏；previous_paper 继承优化资产；能力索引公开 paper_asset_optimization。
- 2026-12-10 · v0.41.1 · status=pilot · 支持从 M5/M6 显式复用当前 M4 矩阵返回 H4，仅重建实验计划并撤销下游确认，避免修正 RQ 判据时重新生成矩阵；能力索引公开 rq_matrix_reuse，普通回退行为不变。
- 2026-12-10 · v0.41.0 · status=pilot · M5 新增 check_prose_numbers 布尔开关并默认关闭数字硬阻断，为优先打通主流程，未登记或疑似实测数字降级为警告；设为 true 可恢复严格校验，引用、占位符、结果槽、语言和语义审稿保持不变。
- 2026-12-10 · v0.40.1 · status=pilot · 修复 M5 已注册判定阈值的语境识别：含 guardrail 或复数 criteria 的 would/could pass|fail 假设判据句，不再因同句出现 score/rate 被误判为实测结果；measured/observed/was 等实际观测表述及未注册数字仍然拒绝。
- 2026-12-10 · v0.40.0 · 执行回执改为只校验内容哈希：不再比对解释器、git、headless 程序的 SHA-256，也不在读取回执时回查原始源仓库；环境写入 `environment` 并以 warnings 提示差异，运行目录可跨机器迁移。M6 的 Python 与 M3 不同时只提示。
- 2026-12-10 · v0.39.0 · M5 拆分模型角色：大纲返回 storyline 与 artifact_plan，审稿可用独立 `judge` 绑定并记录 review_supply；新增英文十页 `icml_10p_en` 档案与 `twocol-review` 双栏模板，档案可声明模板、每页词数与范文领域；范文卡支持 field 与章节 role，并向大纲提供范文篇幅中位数；课题专用写作提示移入 `topic_guidance`；修正默认篇幅档案说明。
- 2026-12-09 · v0.38.0 · M5 新稿接入可配置的 DSH 范表选择与版式生成，保留 M6 的原结果槽位与回填逻辑。
- 2026-12-09 · v0.37.0 · M5 直接交付带默认图表的占位稿；范文库只供大纲使用，独立图表由操作者另行调用。保留 LaTeX 装配与 M6 原槽位回填。
- 2026-12-09 · v0.36.0 · M5 新稿接入并行大纲、表格排版与可配置的 DSH 方法图；读取范文结构库，合稿编译后记录版面审阅。定点修订沿用已有大纲和图表，保留引用补引与审计检查；M5/M6 保留显示设计和 RQ 专用表。

- 2026-12-06 · v0.34.0 · 旧论文图表混合入口拆分为独立实验表格模块与 DSH + AstraDraw 方法／框架图入口；表格支持行分组、跨列表头与栏宽适配，方法图支持可编辑 PPTX 导出。

- 2026-12-05 · 方法图增加独立论文入口、参考局部、场景复用、原图放置与渲染稿视觉复核。

- 2026-12-05 · 方法图可按论文机制绘制对象对照或自定义矢量构图，支持指定构图参考、单独导出和离线重放。

- 2026-12-05 · 论文图表命令支持按研究问题选材、图像预览输入与可复现的素材选择记录。绘图可在原生场景中复用图库图标。

- 2026-12-05 · v0.35.0 · status=pilot · M5 增加分节引用计划与生成后引用覆盖检查；计划引用缺失时允许一次定向补引，并可挑选真正相关的未引用文献扩展覆盖，记录可用、已引用和未引用文献；新会话默认领域全文上限提高到 32 篇、跨域新增全文上限提高到 24 篇；检索词以简短聚焦为偏好并取消硬性词数限制；模型查看真实命中论文判断补搜缺口，词面重叠仅作提示，高产出且路线不同的检索跳过额外缺口审阅，补搜按论文身份继承已有候选、复用PDF并扣除已用下载预算；M4 在语义审计前对重复问题句做一次确定性结构化去重，RQ结构校验失败时允许一次模型修复，并对语义重复 RQ 允许两轮问题句修复，仍重复时按各 RQ 自身方法/指标/条件生成结构化兜底问题并标记来源；模型复审仍报重复时保留兜底结果和审计状态，不再反复阻断，确认时可用 rq_questions 修订已选问题句；M5 允许各节复述已确认 RQ 设计数值，方法/实验另允许数学常数 0、1 及等价的 +1，忽略 PIPE/STG/PROB 等注册 ID 中的数字，明确方括号只用于引用、路径不使用尖括号，修复中文紧邻小数时的数字边界误判，并增加组合引用归一化、章节结构/语言一次修复、修复结构保留和仅接受完整句子的超预算裁剪；同时修复旧计划回环、RQ 合并证据保留、异常修复回复兜底、比较行新增保留和设计数值误放行；重复 RQ 的证据合并限制在重复组内，裁剪采用临时变量验证后提交，0/1 仅限明确数学语境，英文裁剪识别常见缩写，组合引用兼容中英文逗号；设计数值改由结构化 decision_criteria 声明，重复 RQ 不再通过模型回复合并证据行；M5 提示词进一步要求压缩重复证据状态声明、突出最近邻相关工作并区分诊断/消融表格角色，贡献列表只陈述代码核验已实现内容；M6 增加 slots/表格 cells/计划哈希的只读交接预检；RQ 结果表增加基于类型的角色说明；M6 明确种子的协议角色，区分确定性回放与评估记录 bootstrap 重采样，并在 confirmatory 前按 data_contracts 校验必需字段与切分；M3 静态验收扩展到入口脚本的本地 Python 导入模块（含相对导入）；M3 将数据文件已提供与字段/切分已校验分开记录，并传递到 M4/M5；已生成工作副本可按指纹复用，只重跑静态验收，界面提供复用入口；H1 的 problem_stage 兼容 STG-xx ID 与阶段标签，并展示所选路线支持/反证论文数与模型推测标记；M5 将章节篇幅和分节引用位置降为编辑提示，相关工作对比表与引言贡献列表降为可选呈现，仅编造结果、引用无法定位、关键论断缺依据或结果表错配等硬性问题阻断确认；必需审阅字段缺失时先补审，仍缺失则标记未评估并保留草稿阻止确认；M5 定点修订可复用未修改章节、提纲、引用计划和代码摘录并重新校验，界面支持勾选重写章节；M1 缺筛选表时只补筛选，不重跑已生成的问题地图；M1 最终证据 error 阻断 H1，介入 basis 与 stage status 一致，问题卡要求单一失败模式、介入、主指标和护栏；M4 增加 RQ 可回答性契约（预期结果、反证结果、必需列）及 Harness 输出列核对，required_columns 从 result_table 列派生，允许诊断 RQ 使用 Harness 支持的组内维度，并把 result_table 列定义传入 M5 专用占位表与 M6 回填；非维度列显式绑定指标/字段、单位、条件和聚合口径，M6 禁止跨指标或跨单位平均，缺少分组维度时专用表保持待定；M4 result_table 支持 mean/count/value 模板并作为唯一表定义，新增 row_key 分组唯一键与 expected_coverage 种子/组覆盖声明；非维度列可用 purpose:effect|background 区分方法效果与共享背景，method_invariant_metrics 只拦截效果列；M4 提示与审阅明确区分方法依赖结果和固定记录共享诊断，并支持 Harness 声明 method_invariant_metrics 确定性拦截 overall/ablation 的共享指标效果claims；M6 允许 overall 行之外的分组观测，数值组编号0保留，缺分母保留xxx；多 RQ 分组表按 rq_id 与各自 row_key 隔离，表顺序不影响结果，M6 按 expected_coverage 核对分组种子完整性，缺种子时整组保留 xxx，界面分别提示主表已填与专用表缺项；meeting_8p 默认要求引言贡献列表与相关工作比较表；M3 数据状态增加契约 declared/not_declared，M2 补查记录新增候选标题；M2 对零命中、部分请求失败和低产出执行放宽补查，arXiv 默认 3 秒节流并处理 429 Retry-After；M3 GitHub 克隆失败时在授权网络下自动回退 codeload ZIP，并推荐仓库内 runtime_data/work 短路径；M2 方案 Prompt 默认禁止 URL 并要求原样复制双池引用- 2026-12-05 · v0.32.0 · status=pilot · M1 产出问题地图，支持领域、问题方向、具体问题与原论文流程阶段的多对多关系；H1 绑定主问题、介入阶段和地图指纹，M2 按跨域功能检索并保留原领域适配上下文
- 2026-12-05 · v0.31.1 · status=pilot · M1 附加模型审阅或修订暂不可用时，保留已经生成的候选与原文定位，并记录审阅未完成。
- 2026-12-05 · v0.31.0 · status=pilot · M1 的 Schema 仅供 DeepSeek 审阅和修正，程序按来源编号回填原文并保留其余有依据的问题卡，不再整批拒绝。
- 2026-12-05 · v0.30.0 · status=pilot · M1 改为证据 span 选择、JSON Schema 与 LLM 字段级校验；允许一次修复，程序最终硬校验 schema、span 身份和来源范围，并保存校验报告
- 2026-12-05 · v0.29.3 · status=pilot · M1 Prompt 明确问题卡与解决阶段的 JSON 结构、字段类型、正确与错误示例及逐字引文规则，减少模型输出歧义
- 2026-12-05 · v0.29.2 · status=pilot · M1 引文匹配兼容 PDF 换行断词并保留原文定位；模型输入预算按 tokens 到 UTF-8 bytes 保守换算，避免 1M 上下文被字节预算浪费
- 2026-12-05 · v0.29.1 · status=pilot · M2 引文 ref 支持唯一章节或页码后缀规范化，格式错误允许一次修复，来源与引文存在性硬门禁不变；M5 数字校验失败时定点修订当节一次，仍失败时显示章节、字段和未登记数字，实测结果继续由 M6 回填。
- 2026-12-05 · v0.29.0 · status=pilot · M5 章节篇幅偏差定点修订后作为排版提示；审阅区分必须修正的事实或结构问题与可选润色意见。
- 2026-12-05 · v0.28.1 · status=pilot · M5 回执核验与写作目录共用一次已验证的工作副本快照，读取代码片段时仍核对文件内容。
- 2026-12-05 · v0.28.0 · status=pilot · M5 接收选定方案的跨域原文和已验收代码范围，按提纲分章写作，稿件记录采用的证据、代码定位和上游版本。
- 2026-12-05 · v0.27.0 · status=pilot · 新项目采用八页匿名双栏写作档案，保留六页档案供审阅时切换；图表和参考文献占用总预算，章节权重可配置。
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
