---
id: evidence-graph
name: 证据关系图
stage: S1–S16
version: 0.1.2
status: draft
owner: research-agent
inputs:
  - ResearchRun
  - SourceDocument
  - Span
  - ExperimentDesign
  - RunCapsule
  - EvidenceArtifact
  - ClaimRecord
  - ManuscriptSlots
outputs:
  - EvidenceGraph
  - EvidenceGraphAudit
tools:
  - evidence.graph.build
  - evidence.graph.audit
gates: []
invariants:
  - 只读投影现有产物；不创建、修改或签署 Claim/EA/Protocol/Closure/Signature/Export
  - 节点身份必须绑定项目、运行、产物相对路径与内容 SHA-256；文件名或裸 ID 不能独立证明归属
  - supports/refutes/qualifies 等语义边只能来自显式字段或可定位推导，不得由词法重叠伪造
  - 显式边与推导边必须分别标记来源；缺失上游、未知引用和断链不得记为 pass
  - Claim 没有可解析的 EA 或 Span 推导路径时必须标记 unsupported_path，而不是默认相信 evidence_refs
  - 反驳或限定证据必须保留在图中，不能用正向支持边覆盖
  - 图完整不等于结论正确、语义蕴含成立、同行评审通过或可以导出
  - 所有路径必须限制在项目内；symlink 逃逸与项目外文件直接拒绝
---

# 证据关系图（S1–S16）

## Purpose

把一次研究运行中已经存在的来源、Span、假设、设计、执行证据、Claim 和稿件槽位组织成内容寻址的关系图，使“这条结论从哪里来、经过哪些步骤、依赖哪些字节、哪些地方断链”可以被确定性地检查和展示。它不替代语义评审，也不改变既有人工门和签名权限。

## Contract

- 输入：一个本地研究项目与 `run_id`，以及该运行中实际存在的 `literature-ledger.json`、`literature.json`、`idea.json` / `innovation-review.json`、`experiment.json` / `protocol-card.json`、`run/run-capsule.json`、`run/ea.json`、`claim/claim.json`、`paper.json` / `manuscript.json` / `writing-pack.json`。为标准项目使用 `<project>/runs/<run_id>`；runtime job 也可传“job 目录的父目录 + job 目录名”，库函数在标准路径不存在时只接受该父目录下同名的直接运行目录。
- 节点类型：`source_document`、`span`、`idea`、`design`、`protocol`、`run`、`ea`、`claim`、`figure`、`manuscript_slot`、`manuscript`、`closure`、`signature`、`export`。
- 边类型：`contains`、`cites`、`prior_art`、`contrasts`、`grounds`、`derives_from`、`executes`、`supports`、`refutes`、`qualifies`、`binds`、`stale_from`。
- 每条边包含 `relation_id`、`source`、`target`、`relation`、`origin`（`explicit` / `derived`）、`rule`、`evidence_path` 与可选 `note`。
- 构建 `EvidenceGraph`：节点含 `node_id/kind/label/sha256/path/run_id/metadata`；边只连接本项目、本运行中可解析的节点。
- 审计 `EvidenceGraphAudit`：返回 `clean` / `needs_review` / `blocked`、`missing_nodes`、`broken_edges`、`unsupported_claims`、`unresolved_refs`、`counterevidence`、`warnings` 与 `graph_sha256`。
- `clean` 只表示结构、引用和内容身份没有发现问题，不表示结论正确或语义支持成立。
- 失败：项目或运行不存在、关键 JSON 不可读、路径越界、节点哈希无法计算时返回明确错误；可选产物缺失时生成缺口，不静默补造节点。
- 工具不写文件；CLI 可用 `--output` 显式保存图或审计报告，MCP 始终只读。

## Current Implementation

- `research_agent/evidence_graph.py`：唯一图构建与审计实现；读取现有 JSON 产物，生成内容寻址节点和显式/推导边，检查无支持路径 Claim、未知引用、哈希不符、反驳证据和 Span provenance 缺口。
- `modules/evidence-graph/registry.json`：节点类型、边类型、origin、审计状态与问题代码的封闭注册表。
- CLI `evidence graph build|audit` 与 MCP `research_evidence_graph` 已接入，共用同一库函数；MCP 只读，CLI 仅在显式 `--output` 时写图或审计 JSON。
- 第一版已兼容 `protocol-binding.json`、写作包 REF→Span 映射、idea prior-art hits 与单 Claim 的 result.primary 槽位绑定。
- 不联网、不调用模型、不执行实验、不修改门禁。

## Boundaries

- 不把引用存在当成语义蕴含；不把词法重叠当成 supports。
- 不自动补齐 S1 Span 到 Claim 的边；只有产物中存在可解析推导时才连边。
- 不自动修复 stale、不重跑实验、不重新签署。
- 不把本图接入 export 放行逻辑；export 权限仍由既有 closure/signature/lineage 决定。
- 模型可以使用本图作为上下文，但模型输出不能直接改写本图或既有证据产物。

## Minimal Change Workflow

1. 先改本文件 Contract 或 Boundaries。
2. 实现 `research_agent/evidence_graph.py` 与 `tests/test_evidence_graph.py`。
3. CLI/MCP 接入后补 `tests/test_mcp.py` 或专门的三面一致性测试。
4. 至少用一个真实闭合运行和一个故意断链的运行验证。
5. 跑 `python -m unittest discover -s tests -v`、workspace/plugin export、docs audit 与 release/hygiene 检查。

## Changelog
- 2026-11-28 · v0.1.2 · status=draft · 增加 runtime job 目录兼容：标准 `<project>/runs/<run_id>` 不存在时，只接受父目录下同名的直接运行目录，供工作台按本次 job 构建证据图；不扩大项目外读取权限。
- 2026-11-28 · v0.1.1 · status=draft · 接入 CLI `evidence graph build|audit` 与 MCP `research_evidence_graph`，补真实运行适配、prior-art 节点、protocol-binding 和单 Claim 槽位绑定；契约与门禁边界不变。

- 2026-11-28 · v0.1.0 · status=draft · 新建证据关系图契约：只读连接来源、Span、设计、执行证据、Claim 与稿件槽位；显式边与推导边分离，断链和反驳证据必须可见，不改变 Claim/签名/导出语义。
