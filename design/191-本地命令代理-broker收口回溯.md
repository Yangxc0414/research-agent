# 本地命令代理：broker 收口回溯

> 状态基线：2026-11-29。承接 `modules/local-broker/SPEC.md` v0.1.0–0.1.3（同日四条 changelog）、`research_agent/local_broker.py`、`tests/test_local_broker.py`、工作台 `LocalBrokerPanel`（挂在 `ContextPanel`「运行上下文 → 本地」页）。本文是**回溯补档**：实现与 SPEC 先于设计档案落地（同日迭代四版的例外），本文补齐决策记录，不改任何契约；后续行为变更仍走 SPEC Minimal Change Workflow。

## 1. 要解决的问题

工作台跑在浏览器里，不能启动本地进程；而"真实可用的科研智能体"需要两件事：**打开本地项目文件夹**（浏览/读/写）与**在文件夹里执行命令**（跑脚本、看产物）。同时治理边界不能破：任何途径都不得 sign/approve/freeze/publish/export——浏览器、runtime、MCP 都不行，broker 也不行。

## 2. 设计决策与理由

| 决策 | 理由 | 被放弃的替代 |
| --- | --- | --- |
| **独立进程**，不并入 research runtime | runtime 的命令面被 AGENTS §5 限定为 pipeline/SSE/artifacts/只读 RSI；把文件写与进程执行塞进 runtime 会把"演示运行时"变成"任意执行面"，边界失守 | runtime 加 `/api/exec` 端点（否决：违反 runtime 边界不变量） |
| **plan → 人签 → execute 三段协议**，确认绑定计划 SHA-256 + 10 分钟 TTL | 智能体可以提议操作，但"执行哪个操作"的决定权在人的每一次点击；哈希绑定保证"确认过的"和"执行的"是同一份字节 | 会话级一次性授权（否决：一次批准被复用到不可预知的后续操作上） |
| **argv 数组、禁 shell** | shell 字符串拼接是注入面；argv 让白名单按可执行文件名判定成为可能 | 受控 shell（否决：`FORBIDDEN_EXECUTABLES` 无法穷举 shell 语义） |
| **三张禁止清单**：shell / 依赖安装器 / 研究门禁命令（含 `python -m research_agent <gate>` 与 inline code 正则扫描） | 前两张是安全；第三张是治理——智能体不得借 broker 的手执行 `experiment approve/claim/sign`、`flow g1/g2/g5` 等人工门命令 | 只禁 shell（否决：门禁命令是治理漏洞，不是安全问题） |
| **非沙箱诚实声明**（SPEC Boundaries） | root 限定只约束 broker 文件 API；被执行命令拥有进程权限，可读其他路径。任何"完全隔离"的表述都是假的，界面与 SPEC 必须写明 | 宣称沙箱（否决：虚假安全承诺） |
| **审计 append-only JSONL，执行前先写 `approved` 记录** | 审计目录不可写 → 拒绝执行；执行结果写失败 → 回执显式 `audit_error`。审计先于副作用 | 执行后补审计（否决：崩溃窗口会留下无账操作） |
| 回执边界显式声明：**不是 RunCapsule/EA/Claim，不自动晋升证据** | 命令 stdout 是操作记录；把它当证据会绕过 span/claim 全链 | stdout 自动入证据链（否决：证据必须走 ParserPort/Span/人签链） |

## 3. 已实测（带命令）

- `python -m unittest tests.test_local_broker`：7 例全绿（计划哈希不符拒绝、root 逃逸拒绝、shell/安装器/门禁命令拒绝、TTL 过期、审计先写）。
- 真实 broker 进程 HTTP 写入冒烟通过（v0.1.2 changelog 记录）。
- 启动方式见 `QUICKSTART.md` 本地代理一节：`python -m research_agent.local_broker serve --root <项目> [--allow-process --allow-executable python --allow-executable git]`，工作台「运行上下文 → 本地」连接 `http://127.0.0.1:8793`。

## 4. Roadmap（本文不改）

1. **回执进会话流**：回执目前只在面板 `<pre>` 与 broker 自身审计 JSONL；进对话与证据链需要增量设计（哪个对象、谁签、span 从哪来），留给 design/192 弧线的增量 4。
2. **framework_api dispatch**：broker 工具不进 MCP/HTTP 能力清单；保持 CLI+面板两入口，直到有跨宿主需求并重新过一遍治理评审。
3. 可执行白名单的按项目持久化 profile（当前仅启动参数）。

## 5. 可证伪主张

- 主张：禁令清单覆盖全部人工门命令。证伪方式：对 `FORBIDDEN_RESEARCH_PAIRS` 枚举之外新增门禁 CLI 时，若无对应清单更新即出现绕过——因此新增门禁命令的完成定义必须包含 broker 清单检查（已写入 SPEC Minimal Change Workflow 的隐含责任，本文显式化）。
- 主张：确认绑定计划字节。证伪方式：确认后改动 plan 任意字段再 execute → 拒绝（测试已覆盖）。
