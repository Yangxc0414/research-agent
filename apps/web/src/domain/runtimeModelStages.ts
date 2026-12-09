export const RESEARCH_FLOW_BINDINGS = [
  { stage: "M1", label: "问题空间", binding: "literature", hint: "规划文献检索，阅读论文并提取问题和解决阶段。" },
  { stage: "M2", label: "技术雷达与改进方案", binding: "idea", hint: "检索跨领域技术，为选定环节设计改进方案。" },
  { stage: "M3", label: "方法准备与静态验收", hint: "执行器保存在本机，供各研究生成计划时使用。DSH 的模型和服务地址由其配置指定。" },
  { stage: "M4", label: "实验方案与 RQ 统计", binding: "experiment", hint: "归纳研究问题，设计并审查对照实验。" },
  { stage: "M5", label: "全篇占位论文与图表", binding: "paper", hint: "根据确认的实验计划拟定大纲并撰写预实验论文。" },
  { stage: "M5 审稿", label: "占位论文审稿", binding: "judge", hint: "审阅 M5 整稿。选择与写稿不同的提供方和模型才记为独立审稿；未绑定时由写稿模型兼审。" },
  { stage: "M6", label: "正式实验与自动填表", hint: "运行 M3 登记的实验脚本，校验数据并回填结果。此阶段无需模型。" }
] as const;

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
