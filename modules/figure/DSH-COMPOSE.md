# DSH + AstraDraw 绘图

方法图与框架图使用同一入口。输入为研究方法文本（Markdown 或纯文本）、本机 DSH headless 配置补丁和素材目录。DSH 的模型及中转站由补丁确定；密钥留在 DSH 本地凭据中。

## 配置

复制 [dsh.patch.example.yml](dsh.patch.example.yml) 到仓库外，填写本机 AstraDraw Skill 的绝对路径和模型服务 `baseURL`；`agent-default-model` 的 `provider`、`model` 及模型的 `contextWindow` 应与本机 DSH 配置和服务能力一致。示例不含密钥，实际凭据在 DSH 本地配置。模型需支持图像输入，供 `read_image` 审阅使用。

`--catalog` 指向本机素材库的 `catalog.json`；其中的相对 `preview` 和 `license` 路径必须能从该文件所在目录找到。只有索引文件、没有对应预览时，DSH 无法查看该素材。

## 运行

```powershell
python -m research_agent figure compose `
  --run path/to/RUN-... `
  --kind method `
  --catalog path/to/catalog.json `
  --dsh-patch path/to/dsh.patch.yml `
  --output-dir path/to/new-figure-dir
```

`--method path/to/method.md` 可替代 `--run` 使用独立文本；`--kind framework` 可绘制框架图；`--paper-width-mm` 指定目标论文版心宽度，默认 183 mm。输出目录应为新目录；若已有未完成场景与素材选择记录，重用同一命令会从平台渲染和审阅继续。平台从运行记录提取 M5 方法段，要求 DSH 提交 AstraDraw scene 和实际选用的素材目录 ID；平台渲染预览、调用独立 DSH 审阅，最多修订两轮。最终文件位于 `final/`：场景、SVG、PNG、可编辑 PPTX、audit 与 manifest。manifest 的 `status` 为 `ready` 或 `needs_review`，后者列出未解决问题。

运行时控制台会简要显示 `draw-0`、`review-0` 等阶段的开始、步骤和结束，以及预览、导出状态；完整事件仍保存在同名 `.jsonl` 文件中。

图中的示意数值必须标明 schematic；方法图不作为实验结果图。公式若未在方法原文出现，会进入修订。模型视觉审阅同时检查连线方向、文字遮挡和论文版心下的可读性。

实验表格排版使用 `python -m research_agent.paper_tables`，详见 [表格模块规格](../paper-tables/SPEC.md)。
