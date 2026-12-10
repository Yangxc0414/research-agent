# ScientistTwo 论文机制对照表

> 依据 arXiv:2609.19644v1 正文、附录 A–D 与项目网站。  
> 状态：✅ 已实现；🟡 部分实现；❌ 未实现。

## 1. 总体流程

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| Human 给出 problem，AI 端到端产出 paper + code | CLI 输入 problem/repository，输出 state/manuscript/code | ✅ |
| 每阶段 candidate → critic → refine，最多 N 轮 | 限制、实验、消融、review、meta 均有有界循环 | ✅ |
| 长周期运行中断后可恢复 | `resume` 跳过完成阶段，未完成阶段幂等重跑 | ✅ |
| 无预设单指标目标， holistic multi-dataset benchmark | benchmark grid + 汇总/逐数据集指标 | 🟡 默认仍可单数据集 |
| 子集筛选后全集验证 | subset Good 才进入 full | ✅ |
| 5–6 个组件消融 | Planner 可生成任意数量 | 🟡 |
| 完整 ICLR 2025 会议论文 | 论文 `google.cls` + 可编译 PDF；官方 ICLR 模板仍缺 | 🟡 |
| 2–3 天、成本与 token/VM 记录 | cost ledger：调用、估算 token、延迟、实验时长、可配置价格 | ✅ |

## 2. Idea Generator

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| Limitation Extractor | 已实现 | ✅ |
| Limitation Verifier 不足则补提取，最多 16 轮 | 已实现 | ✅ |
| Initial Idea Generator | 已实现 | ✅ |
| Novelty Checker | 本地参考库 + arXiv | 🟡 论文使用 Google Search |
| 每次检索两篇参考 | limit=2 | ✅ |
| Idea Generator 扩展 distinct ideas | 已实现 | ✅ |
| 按 novelty 分数排序 | 已实现 | ✅ |

## 3. Evaluator

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| Baseline Coder 复现 subset baseline | 主动 reproduction audit，异常时修复 | ✅ |
| Subset Coder 实现 idea | 已实现 | ✅ |
| Subset Critic：Bad/Good/Engineer | 已实现 | ✅ |
| Subset Engineer 最多 2 轮 | 已实现 | ✅ |
| Full-Set Coder/Critic/Engineer | 已实现 | ✅ |
| 与 original SOTA 结果比较 | `original_sota_metrics` 输入 | ✅ |
| 禁止修改评测协议 | 受保护文件 + hash | ✅ |
| 实验后立即 Validation Filter，违规方案丢弃 | 每次实验后调用，违规 trace 直接 Bad | ✅ |
| Coding Agent 输出 self-contained reproducible scripts + instructions | Prompt 要求，但无结构化 instructions 字段 | 🟡 |

## 4. Idea Evolution

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| 利用成功与失败 traces | 已实现 | ✅ |
| 每轮 1 seed + 1 evolved | 已实现 | ✅ |
| 最多 4 轮，累计 4 个成功 idea 后停止 | 已实现 | ✅ |
| Selector 根据 full benchmark metrics/logs 选择 | 已实现 | ✅ |
| 保留 best idea code/results | best-workspace + traces | ✅ |

## 5. Analyzer / Ablation

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| Ablation Planner | 已实现 | ✅ |
| Ablation Coder | 已实现 | ✅ |
| Ablation Critic：Good/Refine | 已实现 | ✅ |
| Refine 后 Full-Set Engineer | 已实现 | ✅ |
| Result Comparison 只有更优才更新 | 已实现 | ✅ |
| 更新后重新消融，最多 1 次 | 已实现 | ✅ |
| 默认 5–6 个消融 | 默认强制 5–6，可配置 | ✅ |

## 6. Writer / Peer Review

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| Initial Drafter 生成完整会议稿 | Markdown 完整结构 | 🟡 |
| Peer Reviewer 1–10 分、strengths/weaknesses/questions | 已实现 | ✅ |
| ScholarPeer 作为 in-distribution reviewer | `reviewer_style=scholarpeer` 角色 | 🟡 非真实服务 |
| Stanford Agentic Reviewer 作为 held-out reviewer | `heldout_reviewer_style=stanford_agentic`，循环后单独评估 | 🟡 非真实服务 |
| 低于 8 触发 rebuttal | 已实现 | ✅ |
| Rebuttal Planner 生成补充实验 | 已实现 | ✅ |
| Rebuttal Coder 执行 | 已实现 | ✅ |
| Draft Enhancer 整合新结果 | 已实现 | ✅ |
| 最多 2 轮 review，最多 1 次 rebuttal refinement | 已实现 | ✅ |

## 7. Meta Review

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| Meta Critic：Accept/Refine | 已实现 | ✅ |
| Refine 触发 Idea Refiner | 已实现 | ✅ |
| 新 idea 必须 Result Comparison 更优 | 已实现 | ✅ |
| 重新消融、写稿、peer review | 已实现 | ✅ |
| 最多 2 轮 | 已实现 | ✅ |
| 将 previous best 作为新 frontier context | 自动导出 `frontier-context.json` + CLI 续跑 | ✅ |

## 8. Integrity Audit

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| Score verification：重跑仓库复现每个报告数字 | best workspace 重跑，核对汇总/逐数据集指标、代码 SHA、消融/rebuttal 回执 | ✅ |
| Specification compliance：实验后立即过滤 reward hacking | 每次实验后 Validation Filter | ✅ |
| Reference verification：search-augmented 检查 | Verifier 前执行检索并传入 search results | 🟡 arXiv 非 Google Search |
| 引用错误后 Writer 修复并复检 | 已实现 | ✅ |
| Method-code alignment：Coding Agent 审计 | `coding` 角色审计 | ✅ |
| 审计报告交给 Writer 修正方法节 | 已实现 | ✅ |
| 四类 audit 全部通过才输出 | 已实现 | ✅ |

## 9. 论文报告与定性材料

| 论文机制 | 当前实现 | 状态 |
|---|---|---|
| 保存 limitations/ideas/traces/ablations/critic feedback | state + artifacts | ✅ |
| 保存 reproducibility/spec/method-code audit | integrity report | 🟡 |
| 保存 rebuttal report | reviews/rebuttals | ✅ |
| 完整生成论文 PDF/LaTeX | 论文 `google.cls` / `iclr-like` + 本地 PDF | 🟡 非官方 ICLR 模板 |
| 人类评审 1–5 Likert 与 pairwise | 未实现 | ❌ |
| Frontier 滚动：把新 SOTA 作为下一轮 context | 自动导出 + `--frontier-context` | ✅ |

## 10. 下一步优先级

### 已完成 P0

1. 实验后立即 Validation Filter；
2. Integrity 真正重跑并核对报告数字；
3. 引用错误 → Writer 修复 → 复检；
4. 方法-代码错误 → Writer 修复 → 复检。

### P1：论文机制完整性

5. 接入真实 ScholarPeer / Stanford Agentic Reviewer 服务；
6. 官方 ICLR 2025 模板与 PDF。

### P2：评估与成本

10. 人类评审适配；
11. 真实 benchmark 替换 toy fixture。
