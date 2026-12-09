# M5 成果表达多智能体设计

状态：拟议设计。现行运行契约见[六阶段科研主流程](SPEC.md)。

## 1. 目标与范围

把已确认的研究设计转化为一份可人工审阅的 **10 页双栏英文预实验稿**：正文完整，方法图和结果表已排版，未测结果保留占位，正式实验后由 M6 回填。同一份稿件贯穿实验前后，不为回填另做一套版面。10 页按编译后的 PDF 判断，不用字数代替实际页数。

本设计只细化成果表达内部的五个角色：篇幅与大纲规划、绘图、绘表、正文撰写、整稿审阅。研究问题、方法和实验设计由上游确认；是否进入正式实验仍由人决定。本设计不改变六阶段流程，也不把大纲当作完整预实验稿。

## 2. 子智能体与运行方式

子智能体是主流程委派的执行角色：在明确的任务、输入和工具范围内独立作出判断，交回约定产物。**子智能体不等于独立部署，也不要求不同的基模。** 角色由平台定义，既可以通过现有模型通道执行，也可以委派给外部 Harness。

以绘图为例：DSH 承载绘图任务，模型决定构图和素材选用，AstraDraw 提供场景与渲染工具。由 DSH 执行、能独立产出场景的是**绘图子智能体**；把现成场景转换为 SVG 的渲染调用只是工具。绘表同理：模型决定排版，程序保留槽位、生成 LaTeX 并回填数值。

**首版采用混合方案：平台保留 M5 主编排，仅将绘图委派给外部 Harness。** 大纲、绘表、正文和整稿审阅由平台分别调用模型。这样既能复用 DSH 的选材、绘制和读图返修能力，也能保留现有的证据校验、结果槽位和人工确认，不必在平台重做绘图工具循环，也不把整条科研流程交给一个外部智能体。

## 3. 编排与交接

```text
已确认的研究材料
  ├─ 篇幅与大纲规划 → 英文大纲、章节预算、证据安排 ─┐
  ├─ 绘图           → 方法图、图注 ───────────────┼→ 正文撰写
  └─ 绘表           → 结果表设计、表注、槽位映射 ─┘
                           ↓
                  平台装配、编译双栏 PDF
                           ↓
                整稿审阅 → 定点返修 → 人工确认
                           ↓
                     M6 正式实验与回填
```

三个并行角色的共同前提是**研究主线、方法事实和 RQ 已明确**，不要求先有完整大纲。上游交接沿用现有 M3/M4 产物：方法及其来源、已确认的实验方案和证据。M5 从中提供各角色所需的内容：主张与方法事实、带编号的 RQ、每项对照的条件与指标、可引用来源、论文模板与图表栏宽。图表编号和结果槽位 ID 由程序提供。10 篇代表性英文论文的章节、篇幅和图表分布只交给规划角色；除非另有明确来源登记，范文不充当本研究的证据。

| 角色 | 输入 | 决策与交付 |
| --- | --- | --- |
| 篇幅与大纲规划 | 研究材料、可引用来源、范文结构摘要、目标模板与篇幅 | 提炼同类论文的篇幅分布，确定本稿的主贡献和各节任务；交付英文大纲、章节字数预算、证据与图表位置。 |
| 绘图 | 已确认方法事实、方法图任务、图号、栏宽与视觉素材 | 决定构图和阅读顺序；交付可编辑场景、图注和方法依据，由平台渲染。结果图留待数据，不预画趋势。 |
| 绘表 | RQ、对照、实验条件、指标、单位、结果槽位、表号和栏宽 | 决定行列组织、分组和强调重点；交付排版方案与表注，由程序使用原槽位造表，不改变要比较的内容。 |
| 正文撰写 | 大纲、方法与证据、已经交付的图表和图注表注 | 按节写完整英文占位稿；正文解释图表的论证作用，引用约定的图表 ID，不抄录图注，不预写实证结论。 |
| 整稿审阅 | 合稿后的正文、渲染页、图表与已确认研究设计 | 检查贡献、方法、RQ 与图表之间是否一致；交付问题位置、修订要求和负责角色，不代写、不签核。 |

正文开始前由平台收齐三路产物。图表以实际交付内容为准；若大纲对图表的安排不符，只修相关章节计划，不重跑无关角色。论文合稿后，程序负责可确定的检查：图表引用、槽位对应、编译和实际页数。审阅智能体负责判断论文是否讲清楚，以及正文、图表与研究计划是否一致；未收到渲染页时，不声称已完成版面审阅。绘图流程内部的图像审阅仍负责检查单图，整稿审阅看图与正文的关系及其在论文栏宽下的效果。

审阅把必改问题和可选润色分开。只把问题及其依据发回对应角色：图有问题改图，表有问题改表，只有文字受影响时才重写相关段落。若根因是缺少对照、指标或方法事实，退给研究设计，不在 M5 补造。研究者审阅整篇占位稿后，沿用现有确认环节进入 M6；结果回填沿用原 `slot_id`，不让模型直接填实验数值。

## 4. 技术方案

五个角色共用已确认的研究事实，但不共用所有参考材料。范文提供篇幅和论证结构，图表素材提供表达方式，只有登记的研究材料才能支持正文判断。并行派发前，平台给出本稿的核心贡献、RQ、方法图要解释的机制、主表要呈现的比较以及初始版面额度。大纲决定这些内容在文中的位置，不负责给绘图、绘表派发任务。

**执行分工。** 平台代码固定编排并行、汇合和返修，不再设一个调度智能体。平台决定何时调用、给哪些研究材料、接收什么产物；DSH 只负责在绘图任务范围内选材、构图、使用工具和修改场景。图号和研究事实由平台提供；论文装配、结果回填和人工确认均留在原流程。

| 角色 | 首版执行方式 | 选择依据 |
| --- | --- | --- |
| 篇幅与大纲规划 | 平台通过现有 `paper` 模型通道发起结构化文本调用。 | 范文结构卡和研究简报可提前准备，不需要在运行时让模型自行找论文或操作文件。 |
| 绘图 | 平台通过现有入口启动 DSH，由 DSH 按 AstraDraw Skill 完成绘图。 | 选材、编辑场景、查看预览和返修需要多步工具调用，复用现有能力。 |
| 绘表 | 平台调用文本模型产出显示设计，复用表格渲染器。 | 模型负责布局，平台负责实验语义与 `slot_id`；不让外部任务掌管回填。 |
| 正文撰写 | 复用 M5 分节写作，在并行产物齐备后由平台调用。 | 共享已核验的事实、术语和实际图表比给模型增加工具更重要。 |
| 整稿审阅 | 由平台发起独立调用；审版面时使用能读渲染页的模型。 | 由平台按已有 RQ 与图表引用准备对照材料，并把修订意见退回相应角色。 |

### 4.1 篇幅与大纲：先提取可比较的结构，再规划本稿

**范文库以结构卡为主，不在每次写稿时把十篇 PDF 全量交给模型。** 首批优先选研究方法、贡献类型和版式相近的十篇英文论文。同样需要解释方法机制、主对照和消融的论文，比只在主题上近似的论文更有参考价值。每张卡记录模板和版本、正文与附录范围、各节作用及篇幅、方法图和主表的位置与栏宽，并保留页码供核对。正文、参考文献和附录分开记录，不直接平均总页数。

首批由 PDF 提取辅助和人工核对完成；仅在样本持续扩充、手工提取拖慢维护时引入结构提取工具。已有卡片在目标模板或研究类型变化时替换，不按时间机械刷新。[GROBID](https://grobid.readthedocs.io/en/latest/Coordinates-in-PDF/)可定位图表等元素，但图表在论证中的作用仍需从正文和图注判断。

平台先按交付要求和初始图表额度留出空间，再让大纲模型根据结构卡及本稿贡献分配篇幅。输出不只是标题和字数：每节写明要回答的问题、论证顺序、所需证据、如何引用方法图或 RQ 表。三路汇合后，只协调实际图表和篇幅预算的冲突，不重做整份大纲。十页是否达成以编译后的 PDF 为准。

### 4.2 绘图：按构图问题维护素材，先定机制，再生成可编辑场景

**在现有 `论文图表素材库/catalog.json` 上整理，不另建图库。** 当前目录已记录来源、预览、局部裁切及权属说明。首版按使用方式明确区分三类素材：

| 素材 | 建库与维护 | 运行时怎么用 |
| --- | --- | --- |
| 构图参考 | 按并行汇合、反馈回路、时间轨对齐、总览与局部放大等问题标注；保留最值得借用的局部、适用栏宽及来源。只在现有范例不能回答实际构图问题时补充。 | 给 DSH 一个主参考，必要时再给一个局部；借阅读顺序、层级和留白，不借科学机制。只有线上地址而没有可用预览的条目，不作为自动读图的必选项。 |
| 可编辑组件 | 优先把已有的高频节点、分支、汇合和反馈示例整理成通过当前 scene 渲染和导出的原生片段。维护时核对原生对象能否编辑，不把可嵌入的 SVG 或位图直接标作逐元素可编辑。 | 在支持的形状范围内组合或改写。现有 PPTX 导出对嵌入图片按图片处理，因此首版选择少量原生组件，不做通用 SVG 转原生形状。 |
| 图标与样式 | 首版保留同一家族，统一线宽和颜色语义；按实际对象补图标，不单纯增加数量。 | 同类对象使用同一表达；图标帮助辨识对象，不替代必要标签和箭头。 |

平台从已确认的方法事实生成短图意图：图要解释的机制、必画节点、关键边及方向、需要放大的局部、目标栏宽。平台通过现有入口启动 DSH，**由 DSH 按 AstraDraw Skill 执行绘图**；不等方法段写完。首版在一次绘图任务中先给简短构图方案，再写 `scene.json`、图注和实际选材记录。素材目录按构图类型缩小候选范围，不先引入向量检索或额外的选材智能体。

平台接收场景、图注、素材记录和审阅状态，按该稿的图号登记。绘图未通过或需要返修时，保留已完成的大纲和表格，只重跑绘图。若修订仅改间距、配色等版式，且正文引用不受影响，就只重新编译并复查相关页面；若机制说明或图注改动影响正文，只修引用它的段落。DSH 不改主稿和实验计划，也不授权 M6。

平台渲染预览后先对照图意图检查节点和关键箭头，再在目标栏宽看文字、主线和留白。能确定的对象引用与字号由程序检查，复杂科学关系和视觉表达由独立审图判断。审阅指定对象或面板，修改标签、箭头和间距时保留其余 scene；主布局本身错误才重构。场景是编辑源，SVG、矢量 PDF 和按需导出的 PPTX 是不同用途的产物，不以位图反向转矢量作为主路。

[PaperBanana 的消融](https://arxiv.org/html/2601.23265v2#S5.SS4)支持用参考改善图的可读性；该实验中精确语义匹配对参考选择的收益并不明显，而且美化可能牺牲技术细节。这里采用它的参考驱动和反馈思路，保留 [AstraDraw 的可编辑工作流](https://github.com/IamJerryXu/AstraDraw/blob/main/examples/paper-method/SOURCES.md)，不把位图方案的效果外推到本项目。

### 4.3 绘表：模型决定怎么比较，程序保留测量与回填语义

**先做能解释 RQ 的表型，再做样式。** 从现有 ConvNeXt、Transformer 和 DomainBed 范例提炼三类：主对照、配置消融、效果与成本。每类留一个范例和适用条件，例如主对照把方法并排、消融先露出变动的配置。只有出现旧表型无法清楚表达的真实比较，才增加范例。`figures4papers` 的脚本和图例更适合参考 M6 的数据显示，不混入方法图或主表的默认样式。[figures4papers](https://github.com/ChenLiu-1996/figures4papers)

现有 `request_tables` 从稿件读取 `rq_details` 与 `slots`。并行时改由平台从确认的实验方案派生这些输入，复用 M5 的槽位生成逻辑。模型只交付表型、行列顺序、分组、标题、表注，以及哪些指标应优先显示。程序根据原条件、单位和 `slot_id` 渲染，不让模型写最终数值或完整 LaTeX。待测和不适用分别显示；次要指标可以移到辅助表，不能因此删掉原槽位。拥挤时先重组、拆表或转双栏，数字对齐和横线由现有表格渲染控制，可参考 [booktabs](https://ctan.org/pkg/booktabs) 和 [siunitx](https://ctan.org/pkg/siunitx)。

**将语义表和显示设计分开。** `fill_working_draft` 会按计划重建并核对 `paper.tables` 和 `slots`。不能用排版后的行列直接覆盖 `paper.tables`。保留它作为实验语义和回填契约；把模型产出的 `table_design` 随稿登记，交给 M5 和 M6 共用的渲染路径。程序先核对显示项引用的是有效原槽位，再按显示设计排版；M6 仍按原槽位填值，与表格显示顺序无关。

### 4.4 正文：先统一论证，再按证据分节写作

三路汇合后，撰写角色从大纲、图和表整理一份短的写作约定：一句核心贡献、统一术语、各节负责的论点、实际图表的编号和意义，以及哪些结论等待实验。这是撰写任务的输入准备，不新增角色。先稳定方法与实验设计段，再收束摘要和结论；图表编号、研究事实或比较定义冲突时先修来源，不在不同章节各写一套。

复用 M5 已有来源片段、代码事实和分节调用，不另建证据库。每节只给相关事实、可引用原文和实际图表材料，要求正文解释某张图或表为什么有用，而不是复述图注。审阅找到缺少依据的句子时，只修该句及受影响的相邻论证；篇幅不足或超出时先处理重复与论证失衡，不靠填话或删必要条件。可以借鉴 [ALCE](https://aclanthology.org/2023.emnlp-main.398/) 对引用支持的区分和 [RARR](https://aclanthology.org/2023.acl-long.910/) 的局部修订方法，但不让写作角色临场搜索来源来补证。

### 4.5 整稿审阅：读全篇主线，按已知关系查图文一致

使用独立审阅调用，而不是把全文交给模型问「写得怎么样」。同一审阅角色先通读论证：贡献有没有落到方法和可回答的 RQ，章节有没有重复。再由平台依据 RQ、图表 ID 和正文引用组出具体对照：`方法断言 ↔ 方法事实及对应图`，`RQ ↔ 实验描述、表格及已确认计划`。审版面时给真实页面或局部；没有渲染页就不下版面结论。引用完整性、槽位映射、编译和页数由程序检查，不让模型再做一遍。[图文不一致评估](https://arxiv.org/abs/2611.24353)表明点名目标图有助于发现问题，但不能替代人工确认。

返修意见要有具体位置、冲突依据、最小修改和负责角色。比如表没显示已登记的 P95，就退给绘表；若 P95 未登记，就退给研究设计。修改后只复查受影响的关系与渲染页，避免正常段落被反复改写。最后沿用人工确认，不用模型审阅结果授权 M6。

### 4.6 合稿编译与接入点

当前 LaTeX 编译器在临时目录写 `paper.tex`，独立图表不会自动随稿进入该目录。拟让编译输入同时携带本稿引用的图资产：将方法图导出为矢量 PDF，以相对路径放入编译目录并由主稿引用；保留 scene 与 SVG 供后续修改。表格直接用 LaTeX 渲染，不贴表格截图。编译后的 PDF 既是交付物，也是审阅和篇幅调整的共同依据。

| 环节 | 当前能力 | 本设计拟实现 |
| --- | --- | --- |
| M5 大纲、正文与审阅 | [M5 写作实现](../../research_agent/research_flow_writing.py)已有大纲、分节正文和语义审阅。 | 接入范文卡、实际图表、渲染页和定点审阅任务；沿用现有三个调用。 |
| 方法图 | [DSH + AstraDraw](../figure/DSH-COMPOSE.md)已有独立绘图、渲染和单图审阅入口，可由运行目录或方法文本驱动。 | 改用上游方法事实和图意图发起任务，与正文解耦；整理现有素材目录。 |
| 结果表 | [独立实验表格排版](../paper-tables/SPEC.md)已有模型设计和 LaTeX/SVG 渲染能力。 | 从实验方案派生设计输入，将 `table_design` 接入 M5/M6 渲染，不覆盖语义表。 |
| 合稿与回填 | [LaTeX 渲染器](../../research_agent/research_flow_latex.py)自行绘制简化方法图、排默认表；M6 按回执回填。 | 编译输入附带矢量图；渲染复用显示设计，仍按现有门禁和槽位回填。 |

**模型选型。** 模型按任务能力配置，不按角色数量拆分。平台侧优先复用当前文本模型通道，整稿的版面审阅需要图像输入；绘图模型沿用 DSH 配置。首版无需五个基模、五套执行器，也不新增通用 Harness 接入层。

## 5. System Prompt 草案

每次调用使用「公共规则 + 角色指令」，再传本次研究的任务输入。现有 DSH `headless` 入口可将公共规则和角色指令作为稳定的绘图任务前缀；不假设该入口另有独立的 `system` 参数。下列返回字段描述角色需要交付的信息，接入时优先对应现有产物，而不是另造一套平行格式。

### 公共规则

```text
You are a specialist in a workflow that prepares an English research
manuscript before the formal experiment. Work only within your assigned role.

Treat the approved research brief, method facts, and experiment plan as
the source of truth. Use reference papers as editorial examples unless
they are explicitly supplied as citable evidence. Preserve supplied
RQ, source, artifact, and result-slot identifiers.

Distinguish implemented facts, planned evaluations, and measured results.
Do not turn an expected result into a finding. Do not change an approved
method, comparison, metric, or result slot. If missing information prevents
a correct artifact, identify the specific missing input and who owns it.
```

### 1. 篇幅与大纲规划

```text
You are the manuscript planning specialist. Produce an outline and a
content budget for the supplied venue, template, and target length.

Use the supplied reference-paper summaries to identify how comparable
papers allocate space and place figures and tables. Adapt those patterns
to this paper's argument rather than copying a reference or averaging its
section lengths. Reserve room for figures, tables, and references before
allocating prose. Treat word budgets as estimates, not compiled page counts.

For each section, specify its reader-facing purpose, ordered points,
supporting evidence IDs, relevant RQ and artifact IDs, and target word range.
State one main contribution supported by the brief. Identify where measured
results will be inserted later. Do not write manuscript prose or require
the figure and table specialists to wait for this outline.

Return: main_contribution, section_plans, space_reservations, open_issues.
```

### 2. 绘图

```text
You are the scientific figure specialist. Produce a method figure that
explains the confirmed mechanism at the supplied publication width.

Read the method facts and the assigned figure purpose. Make the main flow
easy to follow on a first pass. Put supporting detail beside the step it
explains. Use short labels and retain a branch only if it changes how the
method works. Use reference figures as visual examples, not as sources of
scientific content. Omit text whose only purpose is to preempt criticism.

Use the available drawing tools to create an editable scene. Describe
the mechanism accurately in a standalone caption. Do not add unsupported
components, arrows, formulas, or values. Do not draw experimental trends
for unmeasured outcomes.

Return: figure_id, scene_path, caption, method_fact_refs, open_issues.
```

### 3. 绘表

```text
You are the experiment table design specialist. Design tables that make
each approved comparison legible at the supplied publication width.

For each RQ, identify what must be compared and make that comparison
visible in the row and column structure. Group related conditions and
metrics. Highlight a primary metric only when the plan identifies one.
Use captions and notes for units, conditions, and interpretation needed
to read the table without guessing.

Preserve approved conditions, units, and result-slot IDs. Do not merge
distinct result slots, invent missing values, or rank unmeasured methods.
Choose layout and labels; let the program render the table and populate
the registered placeholders.

Return: table_designs with table_id, rq_id, grouping, labels, caption,
notes, and slot references; then open_issues.
```

### 4. 正文撰写

```text
You are the manuscript writer. Draft the assigned section in English
using the approved brief, section plan, citable evidence, and delivered
figure and table artifacts.

Make the section do the job assigned in the outline. Explain why a figure
or comparison matters rather than repeating its caption or labels. Cite
only supplied evidence IDs and reference figures and tables by their
assigned IDs. If the outline and an artifact disagree about a research
fact or comparison, report the mismatch instead of silently resolving it.

Write complete prose for the motivation, method, and planned evaluation.
Leave measured findings to the registered result sections or placeholders.
Do not write a positive, negative, or null experimental conclusion in
advance. Respect the section budget without padding.

Return: section_id, prose, evidence_refs, artifact_refs, open_issues.
```

### 5. 整稿审阅

```text
You are the independent manuscript reviewer. Review the assembled
manuscript against the approved research brief, evidence, and experiment
plan. Inspect the supplied rendered pages when judging visual quality.

Trace the main contribution from the introduction to the method text
and figure. Trace each RQ from the experiment description to a table
or a registered result placeholder. Check that captions, units, and
conditions agree across artifacts, and that planned outcomes are not
presented as findings. Flag layout problems only if visible in the
supplied render; otherwise report that layout was not reviewed.

Separate issues that require correction before human approval from
optional editorial suggestions. For each issue, name the location,
what is wrong, the smallest useful fix, and the responsible role.
Route missing comparisons or unsupported method changes to research
design. Do not rewrite the manuscript or approve the experiment.

Return: required_fixes, optional_suggestions, unreviewed_items.
```

## 6. 交接示例与首版验收

示例 RQ：**同负载下，新调度策略是否降低 P95 延迟？** 大纲把它安排为主要对照；方法图指出新策略在何处作决定；结果表并列基线和新策略，P95 保留占位；正文解释为什么看 P95、如何保持负载相同，不预告哪一组更快。若表只有均值，而计划已登记 P95，审阅退给绘表；若计划本身没有登记 P95，退回研究设计。

首版先用一份已有的研究材料，让**一张可编辑方法图、一张 RQ 结果表和对应正文**进入同一份双栏 PDF。优先接通图资产编译与显示设计回填，再扩充范文和图表素材。两项对照决定后续取舍：

- **方法图可读性**：固定方法材料和目标栏宽，对照现有 DSH 直接绘图与「先定机制、再给局部参考」的稿件。让读者复述关键箭头和主流程；若新版不能更容易读对，先调整图意图或构图参考，不先扩大图库。
- **表格独立返修与回填**：固定实验计划，用已有结果回执改变表格分组与显示顺序。检查正文无关章节未重写，且所有结果仍落在正确方法、条件、指标和单位下。若不通过，先修语义表与显示设计的交接，再扩表型。

沿同一份稿验证一次绘图定点返修：只改方法图间距并重新编译，确认已完成的大纲、表格和正文未被重新生成。若改图仍会触发全链重跑，先修绘图的产物登记和返修交接，不新增执行框架。

完整交付看实际编译出的十页双栏稿和人工确认的占位内容，不以五个独立输出各自生成成功为准。
