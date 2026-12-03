---
id: local-broker
name: 本地命令代理
stage: META
version: 0.3.0
status: pilot
owner: research-agent
inputs:
  - BrokerRoot
  - FileOperationPlan
  - CommandPlan
  - HumanApproval
outputs:
  - BrokerStatus
  - FileListing
  - FileContent
  - OperationReceipt
  - CommandReceipt
  - AuditRecord
tools:
  - broker.status
  - broker.fs.list
  - broker.fs.read
  - broker.fs.write
  - broker.fs.mkdir
  - broker.fs.delete
  - broker.command.run
gates: []
invariants:
  - broker 是独立本地进程，不并入 research runtime/MCP，不提供 sign/approve/freeze/publish/export 能力
  - 所有路径相对 approved root 解析，绝对路径、..、符号链接逃逸和 Windows drive 路径一律拒绝
  - 文件写入/删除与命令执行必须逐次人工确认，确认绑定计划 SHA-256，计划变更后旧确认失效
  - 命令只接受 argv 数组，不使用 shell；默认禁用进程执行，显式启动参数与可执行文件白名单同时满足才允许
  - 禁止已知研究门禁与签核 CLI 模式（flow g1/g2/g5、rsi admit/reject/revoke、experiment approve/claim/sign、closure sign/publish/export、run/study claim、protocol freeze）及 inline code 中的对应调用；任意脚本语义无法在非沙箱进程中完全证明，界面必须明确这一边界
  - 默认仅绑定 loopback；远程绑定必须显式允许并提供 bearer token
  - 审计日志追加写，执行前先写 approved 记录；审计目录不可写时拒绝执行，执行结果写失败时回执显式带 audit_error，不记录环境密钥
  - 不创建 Claim/EA/Verdict/gate/signature，不把命令输出自动晋升为证据
---

# 本地命令代理（Local Broker · META）

## Purpose

让本地工作台在用户明确授权后操作指定项目文件夹：浏览、读取、写入、创建/删除文件，以及在白名单内执行 argv 命令。broker 是独立进程，弥补浏览器不能直接启动本地进程的能力，同时把权限、根目录、确认和审计集中在可审计边界内。

## Contract

- 命令超时参数上限为 3660 秒，覆盖研究执行预算上限与 60 秒回执收尾时间。
- 启动：`python -m research_agent.local_broker serve --root <project> [--allow-process] [--allow-executable python ...] [--port 8793]`。
- `broker.status`：返回 root 名称、是否允许进程执行、可执行文件白名单、策略版本；不返回机器绝对路径。
- `broker.fs.list/read`：只读，路径必须留在 root 内；列表有数量上限，读取有字节上限。
- `broker.fs.write/mkdir/delete`：先创建计划，返回 `plan_id` 与 `plan_sha256`；用户提交非空理由后执行。计划变更或重复确认拒绝。
- `broker.command.run`：先创建 argv/cwd/timeout 计划；执行前必须批准。`shell=false`，环境仅继承白名单，超时杀进程树，stdout/stderr 有上限。可执行程序绑定启动时从绝对 PATH 解析的完整路径，拒绝 cwd 中的同名程序；`research-flow execute` 是普通执行授权，不是研究签核，仍受既有 root/白名单/逐次 hash 确认约束，外部 source_root 不得越过 broker root。
- `experiment local-approve/sweep-approve` 与既有签核命令同样拒绝；文件 API 在计划和执行时禁止写删已知 Claim、gate、signature、approval、autopilot-policy 路径（包括解析后别名），只读不授予签核权限。
- 失败：路径逃逸、未批准、计划哈希不符、命令不在白名单、研究门禁命令等返回非 2xx，不静默降级。
- 证据边界：所有回执是操作记录，不是 RunCapsule/EA/Claim；研究签核仍只在原 CLI 人工流程。

## Current Implementation

- 端口：`research_agent/local_broker.py`，独立 FastAPI 服务与 CLI；提供 status、文件 list/read、文件 write/mkdir/delete 计划、argv 命令计划、逐次执行与 audit。
- 前端：`LocalBrokerPanel` 位于工作台「运行上下文 → 本地」，通过 broker HTTP API 连接；研究 runtime 不代理 broker 写操作。
- 是否联网：否，默认 loopback；非 loopback 必须 `--allow-remote` 且配置 token。fixture：测试使用临时目录与假批准，不执行真实危险命令。

## Boundaries

- 不安装依赖、不执行 shell、不绕过 G1/G2/S5b/G5、不签核 Claim/Closure。
- 进程执行不是沙箱；root 限定只约束 broker 文件 API，命令本身可能访问进程权限范围内的其他路径，因此必须使用最小可执行白名单并由用户逐次批准。
- 不允许 broker 自行扩大 root 或白名单；变更需重启进程。
- 不把命令 stdout 自动当成 span、EA 或科学结论。
- 浏览器“完全权限”不等于无边界 OS 权限；每次写操作仍需确认。

## Minimal Change Workflow

1. 先修改本 SPEC 的 Contract/Boundaries；
2. 升 version 并追加 Changelog；
3. 修改 broker 与前端面板，补安全/交互测试；
4. 跑 `workspace export`、定向测试、文档与仓库审计。

## Changelog

- 2026-12-03 · v0.3.0 · 调整命令超时上限以覆盖科研流程回执收尾。
- 2026-12-02 · v0.2.0 · status=pilot · 收紧本地执行边界：拒绝 local-approve/sweep-approve；文件 API 禁止写删已知 Claim/gate/signature/autopilot-policy 产物；可执行文件解析不再按 cwd 同名文件信任。
- 2026-11-29 · v0.1.3 · status=pilot · 命令拒绝从单参数禁词升级为已知研究 CLI 模式与 inline code 检查，覆盖 flow/rsi/experiment/closure/run/study/protocol 门禁动作；明确非沙箱无法证明任意脚本语义。
- 2026-11-29 · v0.1.2 · status=pilot · 增加计划过期、审计目录 API 保护、执行前 approved 审计与审计失败阻断；真实 broker 进程 HTTP 写入冒烟通过。
- 2026-11-29 · v0.1.1 · status=pilot · 实现独立 broker 与工作台本地面板：文件浏览/读取、写入/删除/新建目录计划、argv 白名单命令、逐次理由确认、审计与 390px 回归；明确进程执行不是沙箱。
- 2026-11-29 · v0.1.0 · status=draft · 初始契约：独立 loopback broker、根目录限定、文件操作计划、逐次批准、argv 白名单与审计；不并入 research runtime/MCP。
