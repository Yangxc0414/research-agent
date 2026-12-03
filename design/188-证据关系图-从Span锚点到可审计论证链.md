# 证据关系图：从 Span 锚点到可审计论证链

**状态基线：2026-11-28。** 承接 [187 的底层设计深化](187-底层设计深化-从产物治理到研究推理运行时.md) 与 `modules/evidence-graph/SPEC.md`。本文把“如何串联各步骤证据、减少幻觉”展开为可实现契约；第一版只读现有产物，不改变 Claim/EA/签名/导出权限。

## 1. 问题：引用存在不等于结论被支持

当前系统已经能检查来源存在、Span 存在、EA 哈希、Claim 断言和稿件数字，但这些都是局部一致性检查。仅有一份 `evidence_refs` 列表，无法回答：

- 这条 Claim 引用的 EA 是否属于本次运行；
- EA 是否来自已冻结的协议；
- 协议中的假设是否来自某个 idea；
- idea 是否真的有 Span 支持；
- 稿件中的结果句是否绑定到该 Claim；
- 是否存在反驳或限定证据；
- 上游变化后哪些论证边失效。

因此需要把“引用列表”升级为**内容寻址的证据关系图**。

## 2. 核心对象

### 2.1 节点

| 节点 | 身份来源 | 必须携带 |
| --- | --- | --- |
| `source_document` | source_id + 内容哈希 | 标题、来源类型、全文/摘要状态、license、fixture |
| `span` | span_id + 文本哈希 | source_id、doc_sha、section/page、offset、text_sha |
| `idea` | idea_id | 假设、机制、evidence_refs、falsification |
| `design` | design_id/design_sha256 | hypothesis、baseline、metric、controls、seeds、budget |
| `protocol` | protocol_id + design_sha256 | 冻结字段、limitation、human_reason |
| `run` | run_id + capsule_sha256 | dataset/code/protocol 哈希、status、seeds |
| `ea` | artifact_id + file_sha256 | run_id、scope、metrics 路径与哈希 |
| `claim` | claim_id + file_sha256 | statement、scope、assertions、verification、evidence_refs |
| `figure` | figure_id + manifest_sha256 | claim/evidence 绑定、schematic 标记 |
| `manuscript_slot` | slot_id + 内容哈希 | claim_id、status、section |
| `manuscript` | draft_sha256 | 标题、pack marker、引用集合 |
| `closure/signature/export` | report_id/signature_id/bundle digest | 输入集合哈希与状态 |

节点 ID 由类型、业务 ID 和内容哈希共同决定。单独的文件名、目录名或 UUID 不能证明归属。

### 2.2 边

```text
contains          SourceDocument → Span
grounds           Span → Idea/Design
cites             Idea/Claim/Manuscript → Source/Span/EA
derives_from      Design → Protocol → Run → EA → Claim
executes          Run → EA
supports          Span/EA → Claim
refutes           Span/EA → Claim
qualifies         Span/EA → Claim
binds             ManuscriptSlot → Claim
stale_from        CurrentNode → SupersededNode
```

每条边必须包含：

```text
relation_id
source
target
relation
origin: explicit | derived
rule
evidence_path
note?
```

`explicit` 表示产物字段直接声明；`derived` 表示由稳定 ID、哈希或字段关系推导。词法重叠、模型评分和“看起来相关”不能生成 `supports`。

## 3. 反幻觉判定

### 3.1 Claim 支持路径

每个 Claim 至少需要一条可解析路径：

```text
文献路径：
SourceDocument → Span → Idea/Design → Claim

实证路径：
Protocol → Run → EA → Claim

混合路径：
Span → Idea → Design → Protocol → Run → EA → Claim
```

只有 `evidence_refs` 但没有可解析节点时，标记：

```text
unsupported_claim_path
unresolved_evidence_refs
```

### 3.2 跨运行与跨范围

以下情况直接阻断：

- Claim 的 `verification.run_id` 与 Capsule 不一致；
- EA.run_id 与 Capsule 不一致；
- Claim.scope 与 EA.scope 不一致；
- Protocol.design_sha256 与当前 Design 不一致；
- 节点路径逃逸项目根目录；
- 节点内容哈希与记录不一致。

### 3.3 反驳与限定证据

图中必须保留：

- `refutes`：直接反驳；
- `qualifies`：限制适用域；
- `tension`：来源间冲突；
- `not_supported` / `failed`：判定结果。

不能用一条 `supports` 边覆盖多条反驳边。存在未处理反驳时，Claim 可以存在，但审计必须 `needs_review` 或 `blocked`，不能报 clean。

### 3.4 Span 真实性

Span 节点至少校验：

- source_id 能解析到 SourceDocument；
- 文本非空；
- doc_sha/text_sha 存在；
- offset 在文档范围内；
- 按 offset 切片得到的文本与 Span 一致；
- 摘要-only 来源没有 Span；
- fixture 来源保持 fixture 标记。

第一版如果旧产物缺少 doc_sha/offset，不伪造这些字段，而是标记 `span_provenance_incomplete`。

## 4. 图审计状态

```text
clean
  所有必需节点可解析，边无断链，Claim 有支持路径，无未处理反驳

needs_review
  结构完整，但存在 optional 产物缺失、旧 Span provenance 不完整或限定证据

blocked
  存在 unsupported claim path、跨运行绑定失败、哈希不符、未知引用或路径逃逸
```

`clean` 只表示图结构和身份一致，不表示语义蕴含成立、结论正确或可以投稿。

## 5. 与写作和实验执行的连接

### 写作

写作包应能按 RQ 投影：

```text
研究问题
→ 候选机制
→ 引用 Span
→ 协议判据
→ EA/Claim
→ 稿件句子/槽位
```

写作审计可以消费图摘要，标记：

- 无 Claim 的结果数字；
- 无 Span 的文献主张；
- 引用了未进入图的 REF；
- 稿件槽位指向 stale Claim。

### 实验执行

实验事件流中的每个 checkpoint 可以绑定图节点：

```text
preflight → Protocol
seed/fold → Run
metric → EA candidate
ingest → EA
claim → Claim
```

中间指标在 ingest 前只能是 observation，不能提前成为 supports 边。

## 6. 第一版实现范围

第一版只做：

1. 从现有 JSON 产物构建节点与显式边；
2. 对可证明的 ID/哈希关系补 derived 边；
3. 输出断链、未知引用、无支持路径 Claim 和反驳证据；
4. 提供 CLI 与 MCP 只读工具；
5. 用真实闭合运行和故意断链运行验证。

暂不做：

- 自动生成 supports 边；
- 模型语义判定入图；
- 自动修复 stale；
- 自动重跑或重签；
- 改变 export 权限；
- 替换既有 Claim/EA schema。

## 7. 迁移策略

1. **只读适配器**：旧产物缺少字段时标记缺口，不修改旧文件；
2. **双写投影**：新运行可额外生成 `evidence-graph.json`，旧运行按需构建；
3. **消费端渐进接入**：先给工作台和写作审计展示，不直接阻断 closure；
4. **稳定后再升级门禁**：是否把图审计纳入 G5 必须另行确认。

## 8. 验收反例

- A 运行的 Claim 不能通过 B 运行的图审计；
- 空 `evidence_refs` 或无 EA/Span 路径的 Claim 必须 blocked；
- 修改 metrics 文件后 EA 哈希失败；
- 引用不存在的 Span/REF 必须进入 unresolved；
- 构造 `refutes` 边后不能被 supports 边掩盖；
- 旧产物缺少 doc_sha 时标记 provenance 不完整，不能伪造 clean；
- 项目外路径和 symlink 逃逸必须拒绝；
- CLI、MCP、HTTP、Python 返回同一图摘要；
- 构建和审计不改变任何输入文件字节。

## 9. 后续研究语义对象

证据图稳定后，再在其上增加：

- `ResearchDecision`：为什么继续、回退或停止；
- `RivalHypothesisGraph`：竞争解释与区分性观察；
- `EpistemicState`：已知、未知、适用域和主张强度；
- `KnowledgeDelta`：一次运行新增、推翻或收窄了什么知识。

这样证据链不只是“文件依赖链”，而会逐步成为“研究论证链”。

## 10. 实现记录（2026-11-28）

- 新增 `research_agent/evidence_graph.py` 与 `modules/evidence-graph/registry.json`；
- CLI：`evidence graph build|audit`；
- MCP：`research_evidence_graph`；
- 工作台“证据”页新增本次 runtime job 的只读图面板，支持节点选择、关系展开、问题定位、刷新和下载 JSON；
- 真实 `RUN-E2E-02`：23 个节点、24 条边，Claim 支持路径可解析，未知引用为 0；旧产物缺少文档哈希和 offset 的 9 项 provenance 缺口使审计诚实落在 `needs_review`；
- 合成完整链测试达到 `clean`；跨运行 Claim、缺失 EA、篡改 metrics、反驳证据和路径遍历分别被阻断或要求复核；
- Playwright 真实 runtime 纵切验证图面板加载与下载按钮可用。

当前图仍不自动生成 supports 边，不改变 Claim/EA/签名/导出权限；它是可消费的论证结构投影，不是结论正确性的证明。
