export const RUNTIME_MODEL_STAGES: Array<{ id: string; label: string; stage: string; hint: string }> = [
  {
    id: "literature",
    label: "文献检索规划",
    stage: "S1",
    hint: "把研究问题拆成检索子查询；不生成 Span / 证据"
  },
  {
    id: "idea",
    label: "候选假设生成",
    stage: "S2–S3",
    hint: "只基于输入 Span 提候选；引用越界会被拒收，仍需 G1"
  },
  {
    id: "experiment",
    label: "实验设计草稿",
    stage: "S4",
    hint: "只补缺失字段；模型补全后仍为 needs_human，不执行、不冻结"
  },
  {
    id: "paper",
    label: "论文非结果章节",
    stage: "S8–S12",
    hint: "写摘要/引言/相关工作/讨论；不写 Results，不引未给出的来源"
  },
  {
    id: "judge",
    label: "引用支持审稿",
    stage: "S5b–S13",
    hint: "判断句子是否被证据支持；只产 advisory report，不改 claim/gate"
  }
];
