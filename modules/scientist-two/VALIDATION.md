# ScientistTwo 模块验证记录

## 1. 自动化测试

- `tests/test_scientist_two.py`：11 项通过；
- `tests/test_scientist_two_pdf.py`：3 项通过；
- `tests/test_scientist_two_review.py`：3 项通过；
  - fake model + real local executor 的完整闭环；
  - 显式执行授权；
  - Coding Agent JSON 修复；
  - 受保护评估文件拦截；
  - 角色模型路由；
  - 实验后规范违规立即拒绝；
  - 双 reviewer 与 ICLR LaTeX 输出；
- 独立 HTTP reviewer adapter；
  - 多 dataset benchmark grid；
  - resume 幂等恢复。
- 模块、工作区和插件派生文件 targeted tests：40 项通过。
- 全量离线套件：2443 项；既有 signal-distill、缺失 ignored runtime_data 等基线失败仍存在。新增 CLI 导致的 plugin 派生文件漂移已通过 `python -m research_agent plugin export` 修复。

## 2. 真实模型 Smoke

- 模型：step-5；
- 任务：toy synthetic regression 仓库；
- 运行 ID：`SCIENTIST-645a28fc6e5b`；
- 结果：完整闭环 `completed`。

真实模型完成：

```text
Limitation Extractor / Verifier
→ Seed Idea Generator / Novelty Checker
→ Subset / Full-Set Experiment
→ Idea Selection
→ Ablation
→ Initial Drafter
→ Peer Review / Rebuttal
→ Meta Critic
→ Integrity Agents
```

## 3. 科学结果

真实运行没有接受论文：

- Peer review：4/10；
- Meta review：Refine；
- Integrity：未通过。

Integrity 发现：

- 消融结果存在代码哈希复用或污染；
- 主结果收益来自预测函数修改，而不是被提出的契约测试；
- 稿件引用缺少可核验来源；
- 方法描述与仓库代码存在不一致；
- 部分 rebuttal 实验没有形成可核验的测试级证据。

这是预期行为：闭环能运行，也能拒绝不可靠论文。

## 4. 真实运行驱动的工程修复

- 仓库准备前移到限制提取之前；
- Coding Agent 非 JSON 输出允许一次定向修复；
- 可选 summary 字段；
- 非法路径和空白路径写入拦截；
- 评估脚本受保护，禁止修改评测协议；
- Baseline Coder、Engineer、Idea Refiner、Meta Critic 和三类 Integrity Agent 补齐；
- Integrity Agent 接收完整 traces、回执、消融、评审和 rebuttal 材料。

## 5. 论文机制补齐

- 实验后立即 Validation Filter；
- Baseline 主动审计；
- Reference Verifier 检索增强；
- Coding 角色 Method-Code Audit；
- 汇总/逐数据集 Score Verification；
- Integrity 真正重跑 best workspace；
- 引用/方法审计失败后 Writer 修复并复检；
- ScholarPeer 风格 in-distribution review + Stanford Agentic Reviewer 风格 held-out review；
- ICLR-2025 风格 LaTeX 源码；
- original SOTA metrics 输入；
- 默认 5–6 个消融；
- frontier context 自动导出与续跑；
- cost ledger 与多 dataset benchmark grid；
- 本地 MiKTeX PDF 编译 smoke 通过；
- 论文实际 `google.cls` 模板真实编译通过。

逐条对照见 `PAPER_COMPLIANCE.md`。

## 6. 边界

当前 toy smoke 只验证流程机制，不证明真实 benchmark 上的科研能力、SOTA 或审稿分数。下一步需要真实 benchmark、独立 reviewer、外部引用检索和 ICLR LaTeX 导出。
