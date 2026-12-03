import {
  conceptOptions,
  ledgerReadiness,
  normaliseProblemsForScope,
  parseLines,
  parseTags,
  recordList,
  seedCompletionRows,
  stringList,
  type LedgerPayload
} from "../domain/frontierLedger";

function fieldValue(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function joined(value: unknown): string {
  return stringList(value).join("、");
}

function refsText(value: unknown): string {
  return stringList(value).join("\n");
}

function nextProblemRef(problem: Record<string, unknown>, fallback: string): string {
  return stringList(problem.evidence_refs)[0] ?? fallback;
}

export function FrontierLedgerEditor({ payload, domain, keywords, open, onOpenChange, onChange }: {
  payload: LedgerPayload;
  domain: string;
  keywords: string;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onChange: (payload: LedgerPayload) => void;
}) {
  const problems = recordList(payload, "problems");
  const solutions = recordList(payload, "existing_solutions");
  const links = recordList(payload, "composition_links");
  const concepts = conceptOptions(payload);
  const readiness = ledgerReadiness(payload, domain);
  const missing = readiness.filter((item) => !item.ready);

  const replaceList = (key: string, items: Array<Record<string, unknown>>) => {
    onChange({ ...payload, [key]: items });
  };

  const updateItem = (
    key: string,
    index: number,
    patch: Record<string, unknown>
  ) => {
    const items = recordList(payload, key);
    items[index] = { ...items[index], ...patch };
    replaceList(key, items);
  };

  const removeItem = (key: string, index: number) => {
    replaceList(key, recordList(payload, key).filter((_, itemIndex) => itemIndex !== index));
  };

  const addProblem = () => {
    const index = problems.length;
    replaceList("problems", [...problems, {
      id: `P-${String(index + 1).padStart(2, "0")}`,
      statement: "",
      domain: domain.trim(),
      keywords: parseTags(keywords),
      evidence_refs: [],
      method_candidates: ["benchmark-evaluation"]
    }]);
    onOpenChange(true);
  };

  const addSolution = () => {
    const index = solutions.length;
    replaceList("existing_solutions", [...solutions, {
      id: `S-${String(index + 1).padStart(2, "0")}`,
      concepts: concepts.slice(0, 2).map((item) => item.concept),
      evidence_refs: []
    }]);
    onOpenChange(true);
  };

  const addLink = () => {
    const problem = problems[0];
    const concept = concepts[0];
    replaceList("composition_links", [...links, {
      concept: concept?.concept ?? "",
      problem_id: fieldValue(problem?.id),
      signal_ref: concept?.signalRefs[0] ?? "",
      problem_ref: nextProblemRef(problem ?? {}, ""),
      mechanism: "",
      expected_observation: ""
    }]);
    onOpenChange(true);
  };

  const seedRows = () => {
    const seeded = seedCompletionRows(payload, domain, keywords);
    onChange(seeded.payload);
    onOpenChange(true);
    const target = seeded.focus === "problems"
      ? "frontier-editor-problem-statement"
      : seeded.focus === "solutions"
        ? "frontier-editor-solution-ref"
        : seeded.focus === "links"
          ? "frontier-editor-link-mechanism"
          : "";
    if (target) window.setTimeout(() => document.getElementById(target)?.focus(), 0);
  };

  return <details
    className="frontier-ledger-editor"
    open={open}
    onToggle={(event) => onOpenChange((event.currentTarget as HTMLDetailsElement).open)}
  >
    <summary>补齐缺失材料</summary>
    <p className="frontier-note">
      这里直接编辑当前评估台账。问题卡、已有方案和连接都必须带出处；完整性声明表示“已完成本轮已有方案检索”，不代表“没人做过”。
    </p>
    {missing.length > 0 && <ol className="frontier-editor-missing">
      {missing.map((item) => <li key={item.key}><b>{item.label}</b>：{item.hint}</li>)}
    </ol>}
    <div className="frontier-actions">
      <button type="button" className="frontier-secondary" onClick={seedRows}>补上空白草稿</button>
      <button type="button" className="frontier-secondary" onClick={() => onChange(normaliseProblemsForScope(payload, domain))}>同步问题卡领域</button>
      <button type="button" className="frontier-secondary" onClick={() => onOpenChange(false)}>收起编辑器</button>
    </div>

    <section className="frontier-editor-section" aria-labelledby="frontier-editor-problems-title">
      <header>
        <h4 id="frontier-editor-problems-title">目标领域问题卡</h4>
        <button type="button" className="frontier-secondary" onClick={addProblem}>添加问题卡</button>
      </header>
      {problems.length === 0 && <p className="frontier-note">还没有问题卡。至少添加一张，并填写问题陈述、出处和候选方法。</p>}
      {problems.map((problem, index) => <article className="frontier-editor-card" key={`problem-${index}`}>
        <div className="frontier-editor-grid">
          <label>问题编号
            <input value={fieldValue(problem.id)}
              onChange={(event) => updateItem("problems", index, { id: event.target.value })} />
          </label>
          <label>领域
            <input value={fieldValue(problem.domain)} placeholder={domain || "与上方目标领域一致"}
              onChange={(event) => updateItem("problems", index, { domain: event.target.value })} />
          </label>
          <label>关键词
            <input value={joined(problem.keywords)} placeholder="用、或逗号分隔"
              onChange={(event) => updateItem("problems", index, { keywords: parseTags(event.target.value) })} />
          </label>
        </div>
        <label>问题陈述
          <textarea id={index === 0 ? "frontier-editor-problem-statement" : undefined} rows={2}
            value={fieldValue(problem.statement)}
            placeholder="例如：如何在规则回放中区分真实误报与规则缺陷？"
            onChange={(event) => updateItem("problems", index, { statement: event.target.value })} />
        </label>
        <label>问题出处（每行一个 URL 或来源 ID）
          <textarea rows={2} value={refsText(problem.evidence_refs)}
            placeholder="https://... 或 LOCAL-..."
            onChange={(event) => updateItem("problems", index, { evidence_refs: parseLines(event.target.value) })} />
        </label>
        <label>候选方法
          <input value={joined(problem.method_candidates)} placeholder="如 benchmark-evaluation"
            onChange={(event) => updateItem("problems", index, { method_candidates: parseTags(event.target.value) })} />
        </label>
        <button type="button" className="frontier-secondary" onClick={() => removeItem("problems", index)}>删除这张问题卡</button>
      </article>)}
    </section>

    <section className="frontier-editor-section" aria-labelledby="frontier-editor-solutions-title">
      <header>
        <h4 id="frontier-editor-solutions-title">已有方案台账与完整性声明</h4>
        <button type="button" className="frontier-secondary" onClick={addSolution}>添加已有方案</button>
      </header>
      <label className="frontier-editor-check">
        <input type="checkbox" checked={payload.saturation_evidence_complete === true}
          onChange={(event) => onChange({ ...payload, saturation_evidence_complete: event.target.checked })} />
        我已完成本轮已有方案检索；下面台账是当前可核验结果，未检索到不等于没人做过。
      </label>
      {solutions.length === 0 && <p className="frontier-note">可以留空后只勾选完整性声明，但建议登记最接近的已有方案，便于后续查新和对比。</p>}
      {solutions.map((solution, index) => <article className="frontier-editor-card" key={`solution-${index}`}>
        <div className="frontier-editor-grid">
          <label>方案编号
            <input value={fieldValue(solution.id)}
              onChange={(event) => updateItem("existing_solutions", index, { id: event.target.value })} />
          </label>
          <label>涉及概念
            <input value={joined(solution.concepts)} placeholder="用、或逗号分隔"
              onChange={(event) => updateItem("existing_solutions", index, { concepts: parseTags(event.target.value) })} />
          </label>
        </div>
        <label>方案出处（每行一个 URL 或来源 ID）
          <textarea id={index === 0 ? "frontier-editor-solution-ref" : undefined} rows={2} value={refsText(solution.evidence_refs)}
            onChange={(event) => updateItem("existing_solutions", index, { evidence_refs: parseLines(event.target.value) })} />
        </label>
        <button type="button" className="frontier-secondary" onClick={() => removeItem("existing_solutions", index)}>删除这条已有方案</button>
      </article>)}
    </section>

    <section className="frontier-editor-section" aria-labelledby="frontier-editor-links-title">
      <header>
        <h4 id="frontier-editor-links-title">概念—问题连接或多部件方案</h4>
        <button type="button" className="frontier-secondary" disabled={!concepts.length || !problems.length} onClick={addLink}>添加概念—问题连接</button>
      </header>
      <p className="frontier-note">最简单可补方式是添加“概念—问题连接”。如果已经导入多部件 technical_combinations，可继续保留，不必重复填写。</p>
      {recordList(payload, "technical_combinations").length > 0 && <p className="frontier-note">
        当前台账已有多部件方案 {recordList(payload, "technical_combinations").length} 条；请确保每条都有 mechanism、expected_observation 和至少两个部件。
      </p>}
      {!concepts.length && <p className="frontier-note">信号里还没有 concepts，无法建立概念—问题连接。请先在信号中补充概念标签，或导入完整 JSON。</p>}
      {links.map((link, index) => {
        const problemId = fieldValue(link.problem_id);
        const problem = problems.find((item) => fieldValue(item.id) === problemId) ?? problems[0];
        const concept = fieldValue(link.concept);
        const refs = concepts.find((item) => item.concept === concept)?.signalRefs ?? [];
        return <article className="frontier-editor-card" key={`link-${index}`}>
          <div className="frontier-editor-grid">
            <label>概念
              <select value={concept} onChange={(event) => {
                const selected = concepts.find((item) => item.concept === event.target.value);
                updateItem("composition_links", index, {
                  concept: event.target.value,
                  signal_ref: selected?.signalRefs[0] ?? ""
                });
              }}>
                <option value="">选择概念</option>
                {concepts.map((item) => <option key={item.concept} value={item.concept}>{item.concept}</option>)}
              </select>
            </label>
            <label>问题卡
              <select value={problemId} onChange={(event) => {
                const selected = problems.find((item) => fieldValue(item.id) === event.target.value);
                updateItem("composition_links", index, {
                  problem_id: event.target.value,
                  problem_ref: nextProblemRef(selected ?? {}, "")
                });
              }}>
                <option value="">选择问题卡</option>
                {problems.map((item) => <option key={fieldValue(item.id)} value={fieldValue(item.id)}>
                  {fieldValue(item.id)} · {fieldValue(item.statement).slice(0, 28) || "未命名"}
                </option>)}
              </select>
            </label>
            <label>概念出处
              <select value={fieldValue(link.signal_ref)} onChange={(event) => updateItem("composition_links", index, { signal_ref: event.target.value })}>
                <option value="">选择出处</option>
                {refs.map((ref) => <option key={ref} value={ref}>{ref}</option>)}
              </select>
            </label>
            <label>问题出处
              <select value={fieldValue(link.problem_ref)} onChange={(event) => updateItem("composition_links", index, { problem_ref: event.target.value })}>
                <option value="">选择出处</option>
                {stringList(problem?.evidence_refs).map((ref) => <option key={ref} value={ref}>{ref}</option>)}
              </select>
            </label>
          </div>
          <label>作用机制
            <textarea id={index === 0 ? "frontier-editor-link-mechanism" : undefined} rows={2} value={fieldValue(link.mechanism)}
              placeholder="说清概念如何作用于这个问题，以及两者的交接点。"
              onChange={(event) => updateItem("composition_links", index, { mechanism: event.target.value })} />
          </label>
          <label>预期观察
            <textarea rows={2} value={fieldValue(link.expected_observation)}
              placeholder="写清可观察、可证伪的预期现象，不填结果数字。"
              onChange={(event) => updateItem("composition_links", index, { expected_observation: event.target.value })} />
          </label>
          <button type="button" className="frontier-secondary" onClick={() => removeItem("composition_links", index)}>删除这条连接</button>
        </article>;
      })}
    </section>
  </details>;
}
