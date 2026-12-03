---
id: signal-distill
name: 信号蒸馏
stage: S0-S1
version: 0.2.0
status: draft
owner: research-agent
inputs:
  - CorpusDir
  - FetchProfile
  - Year
  - Keywords
outputs:
  - SignalLedger
  - DistillReceipt
  - Refusal
tools:
  - signal.fetch
  - signal.distill
  - signal.show
  - research_frontier_fetch
  - research_frontier_distill
gates: []
invariants:
  - 默认不联网；fetch 段必须显式 allow_network 且仅访问注册的 arxiv 官方 API
  - 模型提炼物必须通过确定性验收（schema/来源哈希一致/evidence_ref 可定位/概念非空/年份关键词在范围内）才入台账；不合格字段原样丢弃不猜测补全
  - 无模型绑定且无宿主应答时 fail-closed 拒绝；不提供模板退化（能力卡不允许无中生有）
  - 提炼物是信号线索不是证据；不创建 Span/Claim/EA/Verdict/gate/signature
  - 语料缺失或不可解析的论文逐篇标记，不阻断其他论文
  - Python 3.8 兼容；写盘走 storage.write_json_atomic
---

# 信号蒸馏（Signal Distill · S0–S1）

## Purpose

把已下载的论文语料蒸馏成 frontier-radar 可消费的 `signals` 台账（source_id/source_type/source_sha256/evidence_ref/keywords/concepts/fixture）。只做"逐篇读→提卡→验收→落账"；不检索（`conference fetch` 负责）、不判新颖性（frontier-radar 负责）、不组合（radar 校验，增量 2 提议）。

## Contract

- 输入：
  - `CorpusDir`：`conference fetch` 产出的语料目录（PDF + 元数据）或 fixture 语料；
  - `FetchProfile`：可选领域 profile（topic_query/title_terms/topic_terms/strong_terms），不传=默认 LLM-agent 词表（向后兼容）；
  - `Year`：四位整数；`Keywords`：1–8 个关键词。
- 输出：
  - `SignalLedger`（`signal-ledger-0.1`）：`year/keywords/corpus_dir/fixture/signals[]/receipts[]`；每条 signal 含 `source_id/source_type/source_sha256/evidence_ref/keywords/concepts`；每篇论文一条 receipt（`extracted / needs_review / failed / skipped_fixture` + 原因）；
  - `Refusal`：无模型绑定且宿主未应答时列出待应答 turn（`MT-...`），不产出半成品台账。
- 失败：语料目录不存在、年份/关键词非法、模型绑定缺失且无回放 → 显式错误；验收不通过逐篇 `needs_review`，不静默降级。
- 证据边界：提炼物是信号线索，不是证据；不创建 Span/Claim/EA/Verdict/gate/signature；不写 `problems/existing_solutions/composition_links`（人或后续增量供给）。

## Current Implementation

- 端口：`research_agent/signal_distill.py`；模型经 `adapters/research_models.default_model_for("signal-distill")`——网关绑定优先，无 key 自动落 `HostModelPort`（host-model turns：创建→宿主应答→按 request_sha256 回放）。
- 适配器：`adapters/conference_fetcher.py` 增加可选 `topic_profile` 参数（默认=原硬编码常量，逐字节向后兼容）。
- CLI：`python -m research_agent signal fetch|distill|show`。
- 是否联网：默认否；fetch 段显式 `--allow-network` 后仅 arxiv 官方 API。
- fixture：`modules/signal-distill/fixtures/`，语料显式标 `fixture: true`，输出透传标记并带 fixture_mode 警告。

## Boundaries

- 不判新颖性/蓝海（热度只做探索排序，radar 不变量）；不把信号卡当 span 或证据；
- 不提议组合、不填问题卡/已有方案台账；
- 模型产出的 `evidence_ref` 必须指向该 PDF 内可定位位置，但**不解析为 Span**（那是 literature 模块的链路）；
- broker/runtime/MCP 不执行本模块的 fetch 联网；fetch 只在本地 CLI 显式授权。

## Minimal Change Workflow

1. 先改本文件的 `Contract` 或本节；
2. 升 `version`，在 Changelog 追加说明；
3. 改 `signal_distill.py` + `tests/test_signal_distill.py`；新增/删除 CLI 命令后跑 `plugin export`，改过 registry/SPEC 面后跑 `workspace export`；
4. `python -m unittest discover -s tests -v`。

## Changelog

- 2026-11-29 · v0.2.0 · status=draft · 工具面上屏：`research_frontier_fetch`（fetch+profile，allow_network 显式）与 `research_frontier_distill`（pending_host_turn 信封带 turn_id/messages_sha256/next，答卷后按 request hash 跨进程回放）进 MCP/runtime registry（design/193 §2）；CLI 面不变。
- 2026-11-29 · v0.1.0 · status=draft · 初始契约：语料→信号卡→确定性验收→signal-ledger-0.1；host-model turns 无 key 路径；conference_fetcher topic_profile 参数化（design/192 增量 1）。
