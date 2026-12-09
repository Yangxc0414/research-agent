# M5 范文结构库

编辑同目录的 `reference-papers.json`。文件是 UTF-8 JSON 数组，目前收录三篇双栏实证软件工程论文；空库沿用现有篇幅配置。只在大纲调用中使用结构卡，不导入全文、不进入论文引用池。

每篇卡片的 `id` 唯一。页码从 1 起，均为闭区间；没有附录用 `null`，没有值得参考的图表用空数组。章节提供实际版面估算（以整页为单位，双栏的一整栏约为 0.5 页），不要求各节估算之和严格等于正文页数。

实录以所链接 PDF 的物理页码为准。正文和参考文献同页时，正文范围保留这一页；`length_pages` 是含该节图表在内的粗估，不是逐字计量。首轮优先参考三种安排：在方法处放解释机制的图，先写清 RQ、比较条件和指标，再按 RQ 放表；只有宽比较占双栏。长版稿用于看编排方式，不直接把它的字数或比例套进十页稿。

可选字段：卡片级 `field` 标记领域（如 `ai`、`se`），篇幅档案的 `reference_fields` 据此筛选范文，未标记的卡片总会保留；章节级 `role` 取 `abstract`、`introduction`、`related_work`、`method`、`experiments`、`discussion`、`conclusion` 之一。标了 role 的卡片会参与篇幅分布统计，大纲收到各节篇幅占比的中位数作为起点。合并章节（如“讨论与相关工作”）不要标 role；未标 role 的章节不计入占比。

以下是录入示例，非真实论文，不要加入目录：

```json
[
  {
    "id": "example",
    "field": "ai",
    "title": "Example Study",
    "source": "https://example.org/paper",
    "version": "conference version",
    "template": "ACM sigconf, two columns",
    "body_pages": [1, 9],
    "appendix_pages": null,
    "sections": [
      {"name": "Method", "role": "method", "purpose": "Explain the mechanism and its inputs", "pages": [3, 5], "length_pages": 2.0}
    ],
    "artifacts": [
      {"kind": "figure", "label": "Figure 1", "page": 3, "width": "double", "purpose": "Show the method overview"}
    ]
  }
]
```
