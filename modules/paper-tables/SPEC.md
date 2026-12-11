---
id: paper-tables
name: 实验表格排版
stage: S6
version: 0.1.1
status: pilot
owner: research-agent
inputs:
  - ResearchRun
  - TableDesign
outputs:
  - TableLayout
  - LaTeX
  - SVG
tools:
  - paper_tables
gates:
  - G3
invariants:
  - 单元格数值来自已注册实验计划和写作槽位
  - 排版不生成测量值
---

# 实验表格排版

## Purpose

把实验计划和写作槽位排成论文表格，保留每个单元格的标识、单位及待测状态。

## Contract

`python -m research_agent.paper_tables --run <run> --output <new-dir> --design <json>` 使用人工审定的排版设计；提供 `--base-url` 与 `--model` 时可由模型生成排版设计。输出 `table-design.json`、`table-layout.json`、LaTeX 与 SVG。

## Current Implementation

`research_agent/paper_tables.py` 保存原实验表格透视、分组、标题、LaTeX 和 SVG 排版能力；`research_agent/artwork_assets.py` 提供表格视觉参考目录，默认索引随仓库位于 `assets/paper-artwork/catalog.json`。

## Boundaries

表格工作流不修改实验指标，不绘制方法示意图，不把待测槽位填成结果。

## Minimal Change Workflow

先改本规格，再改表格模块，最后核对单元格映射与导出文本。

## Changelog

- 2026-12-11 · v0.1.1 · 默认视觉参考目录迁入仓库 `assets/paper-artwork`，随附本地预览和许可说明。

- 2026-12-06 · v0.1.0 · 从旧论文图表混合入口迁出表格能力。
