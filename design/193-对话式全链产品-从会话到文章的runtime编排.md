# 对话式全链产品：从会话到文章的 runtime 编排

> 状态基线：2026-11-29。承接 192（开放信号蒸馏增量 1）、185（四空间）、190（评审反馈迭代）、191（broker）、187（研究推理运行时）。本文回答产品级问题：**用户在前端对话里，从关键词开始，经过问题空间（热度排序）→ 解空间（候选+蓝图）→ 实验（设计与执行）→ 写作（文章产出）的整条链，现在由什么承载、哪些已实测、接入真实 API 的路径是什么、边界在哪里。** 本文以现状审计与工具面补齐为主，不新造编排框架。

## 1. 现状审计：链路的承载物（全部已存在，本文只补缺）

| 链路段 | 承载物 | 状态 |
| --- | --- | --- |
| 用户输入关键词+年份 | 工作台对话/表单 + `research_frontier_search` 工具（注册 RSS 采集）+ `research_conference_fetch` / `research_frontier_fetch`（arxiv+CCF-A 语料） | ✅ 已实现 |
| 逐篇阅读提炼能力卡 | `research_frontier_distill` 工具（**本文新增**，此前仅 CLI）：语料→卡→确定性验收→台账；无 key 时挂 host-model turn，**前端 host-model 面板可直接答卷**（`/api/host-model/turns` + `/api/host-model/respond`） | ✅ 本文新增并实测 |
| **热度排序** | `research_frontier_plan` 工具 → `FrontierAssessment`（独立来源数/多样性/年份匹配加权 heat_score）+ `CompositionCandidate` 分数分解；**不足时拒绝**（`no_verified_frontier_opportunity`），不把单来源说成蓝海 | ✅ 已实现并实测 |
| 人选候选 + 蓝图 | `research_blueprint` 工具 → `ready_for_g1`；`POST /api/runs` 请求携带 `frontier_candidate`（ledger+plan_sha256+candidate_id+blueprint），`prepare_frontier_selection` 校验哈希一致/候选在册/蓝图绑定后才进运行（runtime/frontier_selection.py） | ✅ 已实现；本轮起所选候选还会投影为通用 `research-frame.json`，驱动实验设计与稿件 |
| 实验设计 | full_research job 内 experiment 模块：**有 API key 时由模型产出设计**（假设/基线/指标/对照），无 key 降级为确定性模板并如实标注；`research_study_baseline` 工具绑定基线 | ✅ 已实现（设计质量依赖真实模型，见 §4） |
| **实验执行** | 本地执行：study search（组合因子搜索）/ experiment run；执行与批准是 CLI 人工门，**自动化委托的唯一合法路径是 autopilot 策略**（人写一次 policy → agent 带 `[delegated:autopilot]`+策略 SHA 代跑门禁）；runtime job 已支持 `active_policy` | ✅ 已实现（委托需人事先授权） |
| **超过 baseline** | study claim 断言绑定（`metric/value/comparator/tolerance`，可重算）；baseline 两态：论文报告数字只做对照声明、本地复跑才可签 | ✅ 机制在位；"超过"的结论必须来自人签 claim，不由系统自宣 |
| 写作输出文章 | job 产物：`manuscript.md`/`paper.md`/`manuscript-audit.json`（blocked 直到人签 claim）/`report.md`；`research_manuscript_draft/review` 工具链 | ✅ 已实现并实测（34 产物/26 SSE 事件/45s） |

## 2. 本文补齐：两个工具面（已实测）

- `research_frontier_fetch`：`fetch_top_conference_corpus` 的 MCP/runtime 面——keywords/years/venues/topic + 可选四键 `profile`（领域词表数据化，design/192），`allow_network` 显式必填；信封带 `topic_profile` 溯源（defaulted 标记）。
- `research_frontier_distill`：`distill_corpus` 的 MCP/runtime 面——`pending_host_turn` 信封带 `turn_id/messages_sha256/next`，**对话宿主答完卷重调即回放**（request hash 复用，跨进程共享台账）；无绑定且无宿主 → `tool_error`（不伪造卡片）。

验证（全部离线、隔离 store/ledger）：fetch 缺 `allow_network` 拒绝；无绑定拒答并列出 bind 指令；pending→`research_model_respond` 答卷→重调回放→2/2 卡片入台账。tests/test_mcp.py `SignalToolsOverMCPTest` 三例 + 既有 21 例模块测试。

## 3. 全链 headless 实测记录（2026-11-29，本机无 provider key）

```bash
curl -X POST http://127.0.0.1:8787/api/runs -d '{"topic":"...","task_type":"full_research",
  "run_dataset":"iris","run_seeds":4,"max_sources":6,"language":"en","venue_type":"en_conference"}'
# → JOB-20261129T154133Z-cb2804f2e9：45s 完成，26 条 SSE 事件（queued→models→literature→idea→…），
#   34 个产物：manuscript.md / paper.md / manuscript-audit.json / experiment.json / demo.json /
#   figure.svg+manifest / claim-registry.json / report.md
#   状态 needs_human：Q0 blocked（摘要不是证据）、G1 needs_human（候选待人选）——门停在设计位置
curl -X POST http://127.0.0.1:8787/api/research/tools/research_frontier_distill -d '{...fixture corpus...}'
# → result.signal_count=2（跨进程 request-hash 回放直接命中已答卷 turn）
```

前端同一时间在 5173 提供对话工作台 + broker 8793 提供本地执行面——三者组合即交付形态。

## 4. 用户接入真实 API 的路径（产品可用性关键）

1. **设 key**（二选一）：工作台「设置 → 模型」调 `POST /api/models/providers/{id}/key`（只进 runtime 内存），或在环境变量设 `AUTODL_API_KEY` 后重启 `start-local.bat`。
2. **模型位生效**：五个模块已绑定 `deepseek-v41` profile；key 就位后 idea/experiment/writer/judge 从确定性模板切到真实模型（`/api/health` 的 model_readiness 逐位可见）。
3. **无 key 也能跑完整链**：所有模型位可由宿主（人/外部智能体）经 host-model turns 代答——前端 host-model 面板或 `research_model_respond` 工具，答卷按哈希回放。
4. **实验自动化委托**：人写一次 `autopilot-policy.json`（scope/数据集/最低种子/有效期/次数）→ 会话内 agent 才能带 `[delegated:autopilot]` 代跑 G1/G2/S5b/G5；每步越界即停。没有策略时，运行停在门上并给出 CLI 签核命令。
5. **"超过 baseline"的诚实口径**：真实模型设计 + 本地执行 + 断言可重算 + **人签 claim** 之后，才有资格说"超过 baseline"；demo/fixture 模式的运行只是流程演示（`fixture_mode=true` 全程随行）。

## 5. 边界（不可宣称）

- runtime 不提供 approve/claim/sign 端点——浏览器里的签署是预览 store（SIM），真实签核只在 CLI 或预授权 autopilot；
- 热度排序不是新颖性证明；`insufficient_evidence` 是合格答案；
- 模型设计的实验在 fixture 数据集（iris/chemlab/本地 CSV）上执行——不是任意论文代码的自动复现（那是增量 3 基线卡的范畴）；
- `submission_ready` 恒 false 直到 closure 全链人签。

## 6. Roadmap（承接 192 §4 增量 2–4）

组合提议器（读卡→提议 technical_combinations，radar 只校验）、实验基线卡（reported/reproduced provenance）+ 改正环、工作台四空间深度接入（信号卡/热度上屏 + broker 回执进会话流）。

## 7. 2026-11-30 成熟度复核与无 API 全链验收

### 会议要求的四空间已落到同一条运行链

| 会议要求 | 当前承载物 | 本次复核结论 |
| --- | --- | --- |
| 年份 + 关键词 + 目标领域 | 对话简报、前沿检索、`FrontierPlan` | 已实现；热度不足时如实拒答 |
| 文献调研 → 待解决问题 | S1 文献/span + `problem_space` | 已实现；无全文时 Q0 阻断，不把摘要当证据 |
| 蓝海概念 × 问题自由组合 | `technical_combinations` + `solution_space` | 已实现确定性、可解释、有界筛选；RL/MCTS 未实现也不宣称 |
| 打分与选择 | `heat_score`、候选分数、人工 G1 | 已实现；分数是 advisory，不自动通过 G1 |
| 实验自主设计 | 候选机制进入 `ExperimentRequest`；真实 API 时由模型补全 | 无 API 时是确定性草案；设计质量仍需真实模型验证 |
| 跑通实验并对照 baseline | 本地 profile/study 执行 + baseline 断言 + 人签 Claim | 机制在位；当前单输入安全臂与通用 iris 臂不等于任意论文复现，也不保证超过 baseline |
| 标准化写作 | `paper_template` + `research_frame` + `manuscript.md` | 已实现；结果数字在人签 Claim 前保持锁定 |
| 评审反馈调组合 | `research-frame-review` + `research-frame-iteration` | 已实现；只重排候选，不改数据、EA、Claim 或门禁 |

### 本轮修复的两个真实产品阻断

1. **候选引用不等于运行采用**：前端“带入运行候选”后，运行面板还必须显式选择“本次运行采用的选题”。无 API 浏览器验收已按完整路径验证，`frontier-selection.json` 与 `frontier_selection` 回执均落盘。
2. **跨语言哈希不稳定**：JavaScript JSON 把 `1.0` 写成 `1`，Python 旧 canonical JSON 将两者视为不同，导致蓝图和前沿计划提交后校验失败。`research_agent/canonical.py` 统一归一整数值浮点后，计划、蓝图、效力、工作流与研究框架哈希可跨前后端 round-trip；授权哈希保持既有格式，不破坏既有授权。

### 无 API 前端 → 后端全链实测

- 路径：首页“找研究方向” → 发送会话 → 载入示例台账 → 评估选题 → 生成研究蓝图 → 带入运行候选 → 选择示例语料/iris/review → 提交本地运行。
- 结果：`JOB-20261130T055743Z-31f94b1ba1` 完成，43 个产物；包含 `frontier-selection.json`、`research-frame.json`、`frontier-plan.json`、`research-blueprint.json`、`experiment.json`、RunCapsule、EA、`manuscript.md`、`paper.md` 与审计。
- 稿件断言：包含“问题空间 / 解空间 / 候选 Idea”，且结果槽仍未签 Claim。
- 该路径证明**产品 plumbing 已闭环**；不证明真实模型的研究质量、热点新颖性或“超过 baseline”。

### 当前成熟度判断

**可作为“可接 API 的本地科研工作台”交付，不可宣称“自主科研质量已经成立”。** 已完成的是：对话入口、四空间编译、热度排序、候选/蓝图绑定、实验设计草案、本地执行、证据封存、写作骨架、评审重排与人工门停点。仍需真实 API 与独立评测证明的是：组合提议质量、模型实验设计质量、真实 baseline 增益、跨任务泛化和审稿独立性。下一步应优先用真实 key 跑同一路径，比较模型草案与确定性草案，再用 held-out 任务评估增益，而不是继续堆功能。
