# AutoResearch 研究蓝图：从方法组合到可验证研究闭环

**状态基线：2026-11-28。** 承接 [183 的会后流程](183-AutoResearch会后反思-从前沿信号到可复核的研究决策.md)、[185 的四空间设计](185-AutoResearch四空间设计与方法组合推演.md) 与 [188 的证据关系图](188-证据关系图-从Span锚点到可审计论证链.md)。本文回应“从一开始进行方法组合”的要求：方法不是热点检索之后的装饰，而是研究蓝图的编译入口。

## 1. 会议目标与当前系统的差距

会议主线可以保留，但需要做三点纠偏：

1. **热度不是蓝海证明**：年份和关键词只决定检索时间窗，概念是否值得研究必须由问题出处、最近工作、可区分预测和方法许可共同决定。
2. **自由组合必须受约束**：组合不是概念笛卡尔积，而是“概念能力 × 真实问题 × 可连接端口 × 可取证方法”的受约束搜索。
3. **评审迭代不能偷改 frozen design**：G1 前可以改组合；G2 后数据、指标、切分、停止规则和基础设计冻结，反馈只能形成新协议版本。

当前系统已经拥有前沿编译、方法注册表、效力契约、工作流 DAG 和证据图，缺的是把它们编成一个**研究蓝图**，避免各模块各自为政。

## 2. 研究蓝图

```text
ResearchBlueprint
├── frontier_plan
│   ├── year / keywords / domain
│   ├── signals + source hashes
│   ├── problems + nearest work
│   └── candidate + composition links
├── method_contract
│   ├── canonical evidence form
│   ├── independence key
│   ├── inference rule + licenses
│   ├── required provenance
│   └── terminal mode
├── efficacy_plan
│   ├── held / reachable evidence
│   ├── collection steps
│   ├── flip test + budget
│   └── refusal or decision_ready
├── orchestration_plan
│   ├── stage order
│   ├── port dependencies
│   └── order rationale + citations
├── workflow_plan
│   ├── activities
│   ├── waves / parallel groups
│   ├── loops / gates
│   └── unsupported gaps
├── evidence_requirements
│   └── what must be collected before any claim
└── writing_contract
    └── challenge → method module → RQ → evidence → section
```

蓝图绑定所有子计划的 SHA-256。任何上游变化都会产生新蓝图，而不是就地修改旧计划。

## 3. 方法组合的三个层次

### 3.1 研究方法

回答“用什么推论规则”：

- 受控实验；
- 准实验；
- 基准评测；
- 案例研究；
- 系统综述；
- 设计科学；
- 仓库挖掘；
- 调查；
- 行动研究；
- 迭代 ML 实验。

方法决定证据形态、独立单位、来源要求和主张强度许可。

### 3.2 技术部件

回答“用什么机制”：

- 记忆归档；
- 失败分类；
- 历史样例检索；
- 代码扫描；
- 结构化判定；
- 反例搜索；
- 一致性检查。

技术部件不是研究方法。一个基准评测可以比较多个技术部件，但不会因此变成受控实验。

### 3.3 活动编排

回答“按什么顺序做”：

- 问题定义；
- 检索；
- 综合；
- 假设；
- 选择；
- 设计；
- 冻结；
- 取证；
- 判定；
- 图；
- 写作；
- 审计。

活动顺序由端口依赖推导，不由模型随意安排。

## 4. 受约束组合搜索

第一版使用确定性编译和排序，不急于引入 RL/MCTS。

```text
候选生成：
concept capability × problem × method license × port compatibility

硬过滤：
- 两边出处可解析
- 机制非空
- 预期观察可测
- 最近工作差异明确
- 方法能支持目标主张
- 工作流端口可连接

软排序：
- problem fit
- nearest-work headroom
- evidence availability
- flip-test affordability
- expected cost
```

后续 RL/MCTS 只能在这个空间内搜索，状态和奖励必须绑定：

- 蓝图哈希；
- 证据缺口；
- 人工评审；
- 实验结果；
- 成本；
- 失败类型。

不得把模型自评分直接当科研质量。

## 5. 评审反馈的作用域

### G1 前：composition-only

允许修改：

- concept/problem 连接；
- mechanism；
- expected observation；
- baseline；
- falsification；
- method choice；
- candidate ranking。

不允许：

- 伪造来源；
- 把热度当 novelty；
- 自动通过 G1；
- 写入 Claim/EA。

### G2 后：frozen

不允许修改：

- 数据快照；
- 切分；
- seeds；
- baseline；
- primary metric；
- stopping rule；
- analysis plan。

反馈只能：

- 生成新协议版本；
- 重跑；
- 重签；
- 或明确终止。

## 6. 标准化写作契约

写作不再是“按章节填空”，而是按挑战—方法—RQ—证据映射生成。

| 章节 | 必须回应的蓝图字段 |
| --- | --- |
| 摘要 | problem/pain、nearest work、method response、verified quantitative result |
| 引言 | challenge cases、why existing work is insufficient |
| 相关工作 | nearest-work comparison table、contrast dimensions |
| 方法 | method modules、mechanism、I/O handoff、design protocol |
| 实验 | RQ、dataset、baseline、metric、stopping rule |
| 结果 | EA/Claim、uncertainty、scope |
| 讨论 | why it works、limitations、threats、human-AI co-design |
| 结论 | only claims licensed by evidence |

没有 verified result 时，摘要和结果节保留待验证槽位，不编造数字。

## 7. 与证据图和执行反馈的连接

```text
Blueprint
→ EvidenceGraph
→ Experiment events
→ EA / Claim
→ Manuscript slots
→ Review feedback
→ new Blueprint version or new Protocol version
```

- 蓝图编译不产生证据；
- 实验事件只产生 observation；
- ingest 后才形成 EA；
- 人签后才形成 Claim；
- 写作只能消费合法 Claim 和 Span；
- 上游变化通过 EvidenceGraph/Lineage 传播 stale。

## 8. 代码扫描与垂直领域

代码扫描是可选能力适配器，不是内核：

```text
repository snapshot
→ static findings / test changes / issue links
→ problem cards
→ candidate methods
→ human review
```

必须固定仓库单位、时间窗、标签口径和可发布字段。防御性发现进入人工复核，不能把扫描器告警直接当科研结论。

## 9. 第一版实现范围

1. `research_blueprint.compile(payload)`；
2. 显式 candidate_id；
3. 复用现有四个编译层；
4. 输出蓝图哈希、gaps、review_scope 和 writing_contract；
5. CLI/MCP 只读工具；
6. 反例测试：候选缺失、证据不足、方法不许可、工作流 unsupported、输入篡改。

暂不实现：

- RL/MCTS；
- 自动实验；
- 自动 G1/G2；
- 非统计方法的新 handler；
- 自动投稿。

## 10. 验收标准

- 同一输入得到同一蓝图哈希；
- 改 candidate、method、evidence 或 workflow 任一输入，蓝图哈希必须变化；
- 证据不足时输出 `needs_evidence`，不伪造 ready；
- 方法不支持目标主张时输出 `refused`；
- 多候选未指定 candidate_id 时拒绝替人选择；
- G2 后评审建议不能修改 frozen 字段，只能生成新版本建议；
- 写作契约中的每个 RQ 都能回查 candidate、method、evidence requirement 和 manuscript section；
- 蓝图不写任何 Claim/EA/gate/signature 文件。

## 11. 实现记录（2026-11-28）

- 新增 `research_agent/research_blueprint.py` 与 `modules/research-blueprint/SPEC.md`；
- CLI：`blueprint compile|validate`；
- MCP：`research_blueprint`；
- 示例 AutoResearch 台账在未提供证据时返回 `needs_evidence`，不会伪装 ready；
- 提供 1 个已持有 `ea_rerun` 独立单位并显式授权 `benchmark_iterative_run` 后，蓝图返回 `ready_for_g1`，表示可提交人工 G1；
- 蓝图绑定 frontier、efficacy、orchestration、workflow 与 writing contract 五个 SHA-256；
- `validate_blueprint` 可发现蓝图正文、子计划或哈希被篡改；
- 8 项蓝图契约测试与 53 项工具面测试通过。

当前实现仍是确定性编译和封闭搜索空间，不声称已经实现 RL/MCTS，也不自动执行实验或通过人工门。

## 12. API 辅助取证：采集、归纳、验收分离

真实运行中，文献检索、案例编码、仓库观察和结果解释都可以使用 API 辅助，但必须分成三层：

1. **原始采集**：由本地解析器、实验 runner、人工录入或显式联网检索产生原始材料；
2. **API 辅助归纳**：模型根据原始材料生成查询计划、来源摘要、编码建议、设计批评或结果解释；
3. **确定性验收**：检查引用、哈希、schema、数字、provenance 和冻结设计，通过后才能写入 EvidenceLedger。

蓝图中的 `EvidenceGenerationPlan` 为每个方法步骤声明：

- `acquisition_mode`；
- `collector`；
- `raw_outputs`；
- `api_assistance`（module/purpose/input_refs/output_schema/validation）；
- `required_provenance`；
- `evidence_eligible=false`；
- `promotion_rule`。

硬边界：

- API 输出不能直接成为 EA 或 Claim；
- 模型不能生成实验测量值；
- 摘要句必须能回查 source/span/observation ID；
- 新数字必须来自 allowed numbers；
- G2 后不得修改数据、切分、seeds、baseline、metric、stopping rule；
- 蓝图编译本身不联网，真实调用需要模型绑定和显式许可。

## 13. 工作台接入记录（2026-11-28）

- 前沿候选新增“生成研究蓝图”动作；
- 蓝图面板展示方法、证据形态、独立单位、活动/波次、证据缺口和未授权步骤；
- 每个证据步骤展示采集模式、原始产物、来源要求、API 辅助阶段、输出 schema 和晋升规则；
- 写作契约按 challenge→RQ→evidence→section 展示；
- 评审边界明确 G1 前 composition-only、G2 后 frozen；
- 编译失败清除旧蓝图并显示错误，不保留过期计划；
- 用户可导入已有 EvidenceLedger 并显式勾选授权步骤后重新编译；授权仅进入计划，不代表步骤已执行或证据已生成；
- 新增桌面与 390px 浏览器回归，完整 31 项 Playwright 通过；
- 32 个静态页面状态与 17 个设置页按钮审计零异常。
