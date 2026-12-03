# Wellspring-Agent 进展快照

> 最后更新：2026-11-21。本文是**运行状态快照**，不是宣传页——每条进展都标注验证方式与设计文档出处；没有实测的地方明确写"未实现"。
> 架构总览见 ARCHITECTURE.md；逐轮反思见 design/149–163；本文只做交叉引用与状态汇总。

---

## 1. 系统一句话

**以研究本质（证据三元组）为原模型的"治理元模型 + 方法组合"架构**——治理语义（门/签/证据边界）不变，方法作为注册表数据声明（加方法=加数据），组合作为要素端口上的接线（顺序可变），实例作为任务会话（内容可变）。

---

## 2. 架构三层（MDD 落地形态）

| 层 | 不变/可变 | 内容 | 控制者 |
|---|---|---|---|
| **元模型**（不变） | 不变（L3） | 治理语义：九槽位、五道门（四项人工）、证据三元组、EA 不可变、closure/lineage | 代码 + SPEC 强制 |
| **方法模型**（半可变，数据） | 随方法变（L2） | 方法注册表：10 方法 × fit_stages / 协议字段 / 检查 / 标签 / 组合绑定 / 证据类型与基线策略 / 三维（输入/证据源/评估维度） | 注册表数据（schema 0.5），fail-closed 校验 |
| **实例**（可变） | 随内容变（L1） | 每个研究任务会话：SESSION PATH、run/claim/断言范围、实验记录 | runtime 产生，只读投影 |

**控制表**（方法模型页顶部）五维三列，每格写明由谁控制、能变到什么程度——详见 design/163。

---

## 3. 核心功能设计 ↔ 实现状态（研讨纪要四项）

| 纪要要求 | 实现状态 | 设计文档 | 验证方式 |
|---|---|---|---|
| **研究方法细粒度建模** | ✅ 注册表 0.7：10 方法 × fit_stages / 协议字段 / 检查项 / 标签（40 词表）/ 三维 / 组合绑定 / 槽位任务卡 / 效力主类型（9 项）/ 停止规则（4 类）/ 每步接线理由 / 非研究负例 / **选择信号（短语+权重）**；**RESEARCH FLOW 按任务声明的方法投影阶段顺序（169）** | 149/153/155/158/166/167/169 | python 137/137 + web 75/75；方法模型页效力表 + 会话面板三轨道 |
| **过程可信与证据链** | ✅ 核心已有（span-only/capsule/EA/closure/lineage）；新增：要素组合视图、阶段目标、断言指向、S1 文献台账 | 151/160/147 | 静态实测截图 |
| **产物版本控制** | ✅ 已有 lineage build/verify/impact（stale 传播、阻断导出）；**自动修改**未实现（诚实：定位+标记+人签，非自动改写） | design/152 §2 | python 门 |
| **智能体自改进** | ✅ 已有 RSI 租约（propose→dry-run→regression→lease）；**组合提案租约**（L2 流程级）形式定义已精确化（154 §4），执行器迁移 SPEC 先行 | 154/156/162 §4 | 形式定义 + 端口校验负例 |

---

## 4. 本轮弧线（149–169）逐轮状态

| 轮 | 交付 | commit | CI |
|---|---|---|---|
| 149 | 方法模型上屏（设置页 + 10 槽位 + 9 方法矩阵 + 详情卡） | be4d1ff | ✅ |
| 150 | 实证任务对比表（九维：方法/证据源/指标/seeds/基线策略/断言/标签差异/已走槽位/开着门） | fb92d51 | ✅ |
| 151 | 要素组合视图（依赖链 + 顺序推导 + 拓扑性质单测） | ed29c22 | ✅ |
| 152 | 研究本质第一性推导上屏（定义/三层/映射表/文献依据） | 5a88493 | ✅ |
| 153 | 三维建模进注册表 0.2（九方法 × 输入/证据源/评估维度，fail-closed 校验） | d83ecd7 | ✅ |
| 154 | 端口模型自我修正（元模型=要素+端口，组合=接线；验证式/探索式两种合法接线） | f7a999a | ✅ |
| 155 | 标签层进注册表 0.3（32 词表 + 九方法标签；共性/差异提取可复现） | 29aca6d | ✅ |
| 156 | 治理元模型+组合进注册表 0.4（elements 端口模型 + compositions 接线，fail-closed 端口拓扑校验） | d129de4 | ✅ |
| 157 | 研究/工程/经验本质区别 + 方法差异→智能体设计含义（基线策略/Prompt 纪律） | 385479a | ✅ |
| 158 | ML 迭代实验科学进注册表（第十方法，pengsida 调研发现；词表+8） | cd03469 | ✅ |
| 159 | 任务卡矩阵视图（阶段×方法交叉格=方法论约束任务文本，逐字渲染） | 959b131 | ✅ |
| 160 | 阶段目标上屏（11 治理要素各带目标，锚定本质四段） | 7eb81a1 | ✅ |
| 161 | 对比表补标签差异行（单方法独有标签计算化呈现） | fb92d51 | ✅ |
| 162 | 组合驱动计划（每方法解析出自己的流程顺序；python stage_plan + web stagePlanFor 双实现） | ed29c22 | ✅ |
| 163 | 变与不变控制表（五维三列 + 控制层级 L3/L2/L1） | 74931d8 | ✅ |
| 164 | 组合解析 advisory 层：`PipelineRequest.method_id` + `pipeline_stage_plan` + `stage_skip` 事件（**阶段块仍全部执行，非真实跳过**） | 7a0d5f3 | ✅ |
| 165 | 执行层反思：计划可变不等于流程可变；给出可证伪判据 A/B | 7a0d5f3 | ✅ |
| 166 | 研究方法/流程的变与不变：主张-证据-效力三元组 + 十方法效力矩阵 | b489f67 | ✅ |
| 167 | 效力模型落地：注册表 0.6（validity_focus / iteration_rule / rationale / not_research / method_diff）+ 前端效力表 | 6f9d0a7 | ✅ |
| 168 | 研究内容→方法→编排：选择信号（0.7）+ recommend 三态拒答 + pipeline auto + 前端推荐卡 | 4a0e31e | ✅ |
| 169 | 执行流程对应研究方法：RESEARCH FLOW 三轨道（方法编排 / 治理固定 / 计划外）+ 计划-会话顺序分歧提示 + task.methodId | 870780b | — |
| 170 | 对 169 的独立反思：推翻三处事实错误（数据缺口≠方法事实 / UI 未验证因果 / advisory 口径丢失），给出最小修正清单（**只改判断，未改代码**） | 560bc42 | — |
| 171 | 研究方法/研究过程文献调研：Crotty/Creswell/Gravetter/Wallace/Cooper/预注册四层模型 + 六项设计裁决（**撤销 170 的补数据建议，数据不动**） | b258c69 | — |
| 172 | 八分类框架对照审计：10 方法全是经验类特化，理论/仿真/混合/通用观测四类缺失；提出 `evidence_regime` 一等字段、效力词表扩展、DSR 专用接线；**只提案未改契约** | 0b75c09 | — |
| 173 | 对连续四轮反省的反省：169 后**零产品代码改动**、执行器仍全阶段执行；把 165 判据 A 提升为完成门槛，提议先写一条必然红的测试 | 669d24f | — |
| 174 | **判据 A 变绿**：方法组合真正驱动阶段执行（4 方法实测序列不同），跳过阶段用 not_applicable 空产物 + 门不升格；run SPEC v0.10.0；5 例判据测试 | 405d37b | — |
| 175 | 研究方法形式化建模：护栏（checks/LOCKED_SCOPES）vs 可优化策略空间（choice_points）；4 方法首批建模，fail-closed 校验 9 例，方法详情卡上屏 | bc57759 | — |
| 176 | 元模型三层对齐审计：三层职责已分（数据/校验/执行），缺三态路由；落 researchVerdict advisory 投影（三态→四分支），web 82/82 | 9db0480 | — |
| 177 | 元模型驱动编排：端口依赖拓扑推导顺序 + 阶段执行契约（requires/produces/human/gate/tasks/checks），10 例测试；前端「编排契约」块上屏 | b055141 | — |
| 178 | 阶段智能体角色化：`stage-roles.json` 声明 role/executor/module/human_sign/interface，S5b 纯人签 fail-closed；统一 `run` 适配器；14 例测试 | a5dfc98 | — |
| 179 | 认识论一号：10 方法声明 evidence_form/inference_rule/带 citation 约束；5 种推论规则可判定；case-study 两案例可支撑、单案例被拒；16 例测试 + CLI | a83640d | — |
| 180–189 | 效力编译器/四空间研究蓝图/前沿信号雷达/证据关系图/安全科研链纵切（WAF/AI/软件）等十轮，全部带 SPEC 与测试；详见 design/180–189 | （批量落盘） | — |
| 190 | 评审反馈与组合优化迭代：领域无关五维评审引擎（research_frame_review）+ frontier 注册表默认评审契约 + iterate 候选重排/哈希链；评审首上线即抓到渲染对象传错与稿件缺近邻对比表两个真问题并修复；三域验收五维全过 | （本轮） | — |
| 191 | 本地命令代理 broker 收口：独立进程回溯设计档案（modules/local-broker SPEC v0.1.0–0.1.3 先行）+ 工作台「本地」页；plan 哈希人签、root 限定、argv 白名单、研究门禁命令禁面；7 例测试 | （本轮） | — |
| 192 | 开放信号蒸馏增量 1：signal-distill 模块（语料→能力卡→确定性验收→signal-ledger-0.1，host-model turns 无 key 路径）+ conference_fetcher topic_profile 领域词表数据化 + CLI `signal fetch/distill/show`；21 例测试全离线 | （本轮） | — |
| 193 | 对话式全链产品化审计：`research_frontier_fetch/distill` 进 MCP/runtime 工具面（pending→答卷→回放信封，3 例 MCP 测试）；headless 实测 POST /api/runs 全链 45s/26 SSE 事件/34 产物（含 manuscript+audit，门停设计位置）；design/193 交付口径 + QUICKSTART 对话全链章节 | （本轮） | — |

---

## 5. 前端面板清单（方法模型页）

| 区块 | 内容 | 数据源 |
|---|---|---|
| 变与不变控制表 | 五维三列：不变/随方法变/随内容变 + 控制层级 | design/163 控制模型 |
| 注册表边界 | registry.boundary 原文 | registry 0.5 |
| 研究的本质 · 原模型 | 定义 + 三层（主张/证据/审查）+ 九行要素映射 + 文献依据 | design/152 |
| 共性槽位 | 10 个治理槽位 + 阶段目标 | elementGraph.ts（逐要素 goal） |
| 方法 × 槽位矩阵 | 适配点阵 / 任务卡 双视图 | registry fit_stages + stage_tasks |
| 标签 × 方法 | 共性(≥3)/部分共性(2)/本质差异(1) 分组 | registry tag_vocabulary + tags |
| 研究内容 → 方法推荐 | 输入 brief，按 selection_signals 排序候选；ok/insufficient/ambiguous 三态 | recommendMethods（镜像 Python） |
| 研究方法 × 效力类型 | 10 方法 × 效力主类型/证据形态/停止规则/组合 + 词表 + 非研究边界 | registry.validity_focus / iteration_rule / not_research |
| 要素组合 · 端口与接线 | 验证式/探索式两种合法接线 + 每步顺序理由 + 首个分歧位置 | composition.ts + registry.wiring.rationale |
| 要素组合视图 · 依赖链 | 11 要素的消费/产出边（带 SPEC 出处）+ 阶段目标 | elementGraph.ts ELEMENTS |
| 解析后的阶段计划 | 该方法的组合接线按槽位展开（顺序随组合不同） | stagePlanFor(method, registry) |
| 研究编排轨道（会话面板） | ①方法声明编排（顺序+本方法任务+接线理由）②治理固定（闭包/经验）③计划外阶段；计划-会话顺序分歧提示 | buildMethodFlow(task, registry, messages) |
| 方法 × 槽位详情卡 | 三维（输入/证据源/评估维度）+ 协议字段 + 产物 + 检查 + 证据类型与基线策略 + 智能体含义 + 标签 + 槽位任务卡 + 方法学依据 | registry 方法对象全量 |
| 护栏 / 可优化空间 | 每方法硬性约束（checks/LOCKED_SCOPES）+ choice_points（可选项/guard/判定标准）；护栏 AI 不可改，策略点才是自改进对象 | method-strategy-space.json（只读投影） |
| 实证任务对比 | 三任务并排九维（方法/证据源/指标/seeds/基线策略/断言/标签差异/已走槽位/开着门） | taskCompare.ts（派生） |
| S1 文献台账 | 来源构成/六面向覆盖/gap 登记/检索计划 | literatureLedger.ts（派生） |
| 三态决策分支（advisory） | StudyComparison 四态 → 继续分析/修正假设/补证据/人签；不驱动执行器 | researchVerdict.ts（纯函数） |
| 编排契约（元模型推导） | 每阶段 requires/produces/人签/门禁/任务/检查；顺序由端口依赖拓扑推导 | orchestration-plans.json（CLI 导出） |
| 阶段角色 | 每阶段 role/executor/module/human_sign/interface；S5b 纯人签不可配 agent | stage-roles.json（只读声明） |
| 认识论 | 证据形态/推论规则/带出处的顺序约束；非统计证据可判定不签署 | method-epistemics.json（CLI 校验） |

---

## 6. 验证基线

| 检查 | 结果 |
|---|---|
| typecheck | ✅ |
| web test:unit | ✅ 75/75（15 个测试文件，新增 stagePlan 9 例：方法顺序/治理层/计划外/分歧位置/id 归一化） |
| build + build:site | ✅ |
| python pinned 门（method_registry/workspace/docs_audit/repo_hygiene/release/evolution/rsi/plugin/policy） | ✅ 137/137（新增 7 例：推荐三态/空 brief/信号校验/CLI） |
| readiness（check_task_readiness） | ✅ 7/7 会话可演示 |
| 发行副本（build_release --prune + test_release_integrity） | ✅ |
| CI（ci + Pages） | ✅ 全绿 |

---

## 7. 诚实差距（下一步队列）

| # | 差距 | 依赖 | 出处 |
|---|---|---|---|
| 1 | 组合驱动执行器：**判据 A 已达成（174）**——6 阶段按 `composition_plan.covered_stages` 真跳过，not_applicable 空产物 + 门不升格，4 方法实测序列不同；剩余：阶段**顺序**仍按 pipeline 物理序（未按 wiring 重排），判据 B 全链路审计未完 | 阶段拆分方法（顺序重排） | 156 §4 / 164 / 165 / 174 |
| 2 | 组合提案租约化：agent 提出新接线 → 端口校验 + 治理门 + 历史回放 + 人签 | 依赖 #1 | 154 §4 |
| 3 | G1 判别力：S4 协议增 discriminating_for 一等字段 | 后端 SPEC 先行 | 152 §2 |
| 4 | G2 知识增量：claim 增 knowledge_delta 声明 | 后端 SPEC 先行 | 152 §2 |
| 5 | G3 多拓扑组合：方法 profile 声明合法拓扑（探索式先证据后假设） | 依赖 #1 | 152 §2 |
| 6 | verdict-ledger / feedback 前端投影 | 前端增量 | 149 §6 |
| 7 | 对智能体设计含义扩展（协议字段→checklist 提问） | 前端增量 | 157 §6 |
| 8 | 证据形态绑定产物 schema（runtime 接入后 SPEC 收口） | runtime 接入 | 163 §6 |
| 9 | 方法×槽位活动文本逐格补全（90 格按"逐字有据"随真实会话积累） | 真实多方法任务 | 158 §6 |
| 10 | task-compare 联动评估维度差异行 | 前端增量 | 153 §6 |
| 11 | `method_diff` 的前端并排对比入口（目前只有 CLI + 效力表） | 前端增量 | 167 §5 |
| 12 | 停止规则的实际消费：`saturation` / `convergence` 如何判定尚未接到执行器 | 执行器迁移 | 167 §5 / 165 |
| 13 | ESE 会话的叙事顺序（S1→S2-S3→S4，验证式形状）与 `repository-mining` 绑定的探索式组合不一致；面板已显式报分歧（169 §1.1），**判定权在人**：改绑定 or 改叙事 | 人判定 | 169 §1.1 / 170 §2 |
| 14 | 注册表数据缺口：`repository-mining.fit_stages` 不含 S8-S12（但它自己的 reporting_sections 声明了报告章节）、`controlled-experiment` 不含 S1；面板把缺口说成"本方法未声明"，且测试固化了缺口（170 §1）→ **171 §3.1 裁决：当前数据正确，不是缺口；`fit_stages` 是方法特异约束点而非阶段全集，改措辞不改数据** | 措辞修正（无需改 SPEC） | 170 §1 / 171 §3.1 |
| 15 | advisory 口径在展示层丢失：`runtimeSnapshot` 丢 `method_selection.status/needs_human`，auto 推荐被 UI 说成"任务声明"；三态不足时方法信息反而完全消失（170 §3） | 前端增量 | 170 §3 / §9 |

---

## 8. 设计纪律（本弧线沉淀的方法论）

1. **每条新增内容必须逐字有据**：叙述来自注册表产物、目标锚定本质四段、标签溯源到已注册字段/检查——凭直觉的内容不上屏（152/155 反复验证）；
2. **变与不变是切分点问题**：治理语义不变（L3），方法数据可变（L2），实例内容可变（L1）——切错位置（如要求所有方法产出 RunCapsule）就会把合法方法挤出系统（163 证据形态教训）；
3. **元模型不含顺序**：顺序属于组合接线——"为何这个顺序"由端口拓扑校验回答（154/162）；
4. **遮蔽是潜伏 bug 温床**：stage_ids 局部遮蔽、S5b 的 nameZh 错位——都是测试逼出来的（151/157/162 排障记录）；
5. **一次改动一篇反思文档**：每轮的设计决策、排障过程、可证伪主张全部落 design/NNN，下次引用可查；编号唯一性与计数必须送 `docs_audit`，中断现场尤其容易留下重号草稿。
