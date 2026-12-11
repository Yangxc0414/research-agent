# 论文图表素材库

用浏览器打开 [素材目录](index.html)，按绘图需求搜索或按类别浏览。点击缩略图可放大查看。程序读取 [catalog.json](catalog.json)，本地路径相对于本目录。

| 需要解决的问题 | 从这里看 |
| --- | --- |
| 双路输入怎样对齐，矩阵怎样对应到节点 | AstraDraw Demo 3 的角色对齐局部，再看[多模态融合组件](components/multimodal-fusion.svg) |
| 总览与机制放大如何分配空间 | AstraDraw Demo 1 的 Propose / Verify 面板和独立的状态转移图 |
| 怎样把并行客户端的读写关系和同步时刻讲清楚 | [WorldCast Figure 2](references/worldcast-fig2.png) 中同色的客户端行与时间轨 |
| 怎样画一次跨视角检索和写回 | [WorldCast Figure 3](references/worldcast-fig3.png) 左侧的记忆读取链和右下方的更新区 |
| 如何把场景、相机帧和标注对应起来 | [MineEngine 采集总览](references/mineengine-overview.png)、[双视角与中央俯视图](references/mineengine-multiview.png) |
| 如何解释局部像素或时间点上的变化 | [同帧多通道与编号裁切](references/mineengine-channels.png)、[事件帧与日志曲线](references/mineengine-events.png) |
| 如何画迭代、分支和汇合 | [训练回路](components/training-loop.svg)、[并行聚合](components/ensemble-voting.svg)、[箭头组件](components/hand-drawn-arrows.svg) |
| 怎样并排比较效果与计算开销 | [ConvNeXt 表格节选](tables/convnext.svg) · [LaTeX](tables/convnext.tex) |
| 怎样显示配置变动与性能 | [Transformer 表 3 节选](tables/heads.svg) · [LaTeX](tables/heads.tex) |
| 怎样排多个数据集及均值和误差 | [DomainBed 作者原表](tables/domainbed/results.tex)，定位 training-domain validation set 下的 Averages |
| 如何减少重复标签 | [共享方法顺序](plots/bars_comparison_IEDB.png)、[共享消融配置](plots/bars_ablation_IEDB.png) |

## 素材来源与使用

WorldCast 的两张方法图和 MineEngine 的四张示例图均有本地阅读预览。目录中的“作者原图”指向对应版本的源文件。WorldCast 的 CC BY 4.0 说明指向特定 OpenCS2 参考录像，两张方法图未单列复用许可。MineEngine 作者将截图里的 Minecraft 内容归属 Mojang / Microsoft，并指向 Minecraft Usage Guidelines。六项均按构图参考收录。[WorldCast 来源说明](https://github.com/Ziyang-Ye/WorldCast-Page/blob/73706a586699b60a151ae17dcb4aaa5d8e8c7682/README.md#credits-and-licenses) · [MineEngine 第三方材料说明](https://github.com/Ziyang-Ye/MineEngine/blob/8f295f6c0163cab8e992f8d0cceaa389e25a2a7e/THIRD_PARTY.md)

AstraDraw 的五项构图参考保存在线原图地址，涵盖四个示例。条目中的定位说明指向可借鉴的局部。可独立使用的 SVG 组件来自 AstraDraw 标注的上游 Academic Figure Master 的原创 primitives 目录。组件页保留命名图组，可在矢量编辑器中选取局部。示意数字应替换为当前论文的数据。[AstraDraw 选材说明](https://github.com/IamJerryXu/AstraDraw/blob/main/examples/paper-method/SOURCES.md) · [组件许可](licenses/academic-figure-master.txt)

图标选自 ml-paper-icons 的 Lucide 系列。保留原始 viewBox 与描边，以同一家族覆盖数据、模型、智能体、流程与评价。多次出现的同一类对象应复用同一轮廓。[图标许可](licenses/lucide.txt) · [上游来源说明](licenses/ml-paper-icons.md)

ConvNeXt 和 Transformer 的本地表格是基于原始数值重排的教学节选，LaTeX 片段可在载入 booktabs 的论文里引用。DomainBed 收录作者发布的完整 TeX 和配图。figures4papers 的两张实验图配有原始数据与绘图脚本，作者为 Chen Liu，适用 CC BY-NC 4.0。[ConvNeXt 原结果](https://github.com/facebookresearch/ConvNeXt#imagenet-1k-trained-models) · [Transformer 表 3](https://arxiv.org/html/1706.03762v7#S6.T3) · [DomainBed 许可](licenses/DomainBed.txt) · [figures4papers 许可](licenses/figures4papers.txt)

## 索引字段

每条素材含稳定的 `id`、中文标题、类别、适用方式、具体借用部位、来源和预览。可编辑条目另有本地 `path`。源实验数据见 `data`，随附许可见 `license`。`preview` 可指向本地文件或在线原图。`crops` 标注借用的局部，按整图宽高的比例记录左、上、右、下四个边界。方法图 Agent 读取整图和这些局部，`rights_source` 指向原作者的权属说明。
