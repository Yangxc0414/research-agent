# Research Agent v1

本目录收录六阶段科研工作台 v0.29.1 的当前实现。

| 内容 | 目录或入口 |
| --- | --- |
| 六阶段规则 | [模块规格](modules/research-flow/SPEC.md) |
| 第一、二阶段的后续工程设计 | [文献核验与技术雷达](modules/research-flow/M1-M2-ENGINEERING-DESIGN.md) |
| 调度、执行与 LaTeX 出稿 | [Python 源码](research_agent/) |
| 交互与样式 | [前端源码](apps/web/src/features/research-flow/) |
| 可直接预览的静态前端 | [构建目录](site/app/) |
| 浏览器与后端回归用例 | [前端测试](apps/web/tests/) · [后端测试](tests/) |
| 最新的桌面与手机验收画面 | [验证截图](验证截图/) |

## 查看前端

用下面的命令从本目录启动只读预览。

    python -m http.server 4174 --bind 127.0.0.1 --directory site

用浏览器打开 http://127.0.0.1:4174/app/ 查看六阶段只读预览。验证截图目录保存了桌面论文审阅、手机新建研究和手机 RQ 界面，均使用明确标注的测试资料。

## 使用本地研究工作台

Python 后端使用 requirements-runtime.txt 中的依赖，前端使用 Node.js 20+ 及 apps/web/package-lock.json 中的依赖。准备好环境后，用下面的命令启动本地工作台。

    start-local.bat --skip-demo

默认工作台地址为 http://127.0.0.1:5173。DeepSeek 密钥通过运行环境或本机运行服务的模型设置提供。第三步真实接入仍需已配置的本地无头执行器和执行代理。正式实验在第六步显式授权后运行。

M5 占位稿和 M6 填表稿使用 [ACM 匿名双栏模板](modules/research-flow/templates/acm-sigconf-review.tex)。工作台可下载 LaTeX 源稿和编译通过的 PDF。本地编译需要包含 acmart 及其依赖的 XeLaTeX，或已有所需资源缓存的 Tectonic。中文稿件还使用 xeCJK 和 Fandol 字体。编译失败时，从稿件输出区查看编译记录。

文章的叙事和审阅风格在 [写稿 Prompt](modules/research-flow/prompts/m5-draft-section.md) 和 [审阅 Prompt](modules/research-flow/prompts/m5-review-draft.md) 中编辑。章节重点、篇幅分配和模板选择见 [论文配置](modules/research-flow/paper-writing.json)。重新生成占位稿时读取当前配置，已确认的稿件继续使用随稿保存的模板。

## 可复查的测试

v0.12.0 增加可确认的解决阶段卡及同一项目技术索引复用。证据不足时按所配置的来源补查。

v0.11.0 的第一步增加公开发表记录核验，已核验的相关 CCF A 类论文优先。随包目录覆盖人工智能和软件工程的若干场刊。44 项相关后端测试和 27 项浏览器流程测试通过。

v0.10.0 增加 DeepSeek 多轮只读阅读与论文回查，策略见 [M1 阅读 Prompt](modules/research-flow/prompts/m1-repository-reading.md)。本轮通过 35 项第一阶段相关测试和 27 项浏览器流程测试。

v0.9.0 新增第一阶段的整篇论文阅读和本地仓库核对。第一阶段相关后端测试及工作区检查共 34 项通过，前端流程测试 27 项通过。

2026-12-03 在本目录通过 114 项六阶段及工作区定向测试、文档审计与目录检查。静态前端已在浏览器中验证六步均可显示。

    python -m unittest tests.test_research_flow tests.test_research_flow_execution tests.test_research_flow_writing tests.test_workspace -q
    npm --prefix apps/web run check

浏览器测试配置位于 apps/web/tests/research-flow.playwright.config.ts。测试使用受控资料和模拟执行代理。[MANIFEST.txt](MANIFEST.txt) 记录交付文件的内容指纹和字节数。

本目录交付源码和可静态预览的前端，运行数据、会话密钥、原有 Git 历史、依赖缓存和嵌套发布副本保留在原环境。
