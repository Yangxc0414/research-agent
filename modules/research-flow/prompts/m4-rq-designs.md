Generate experiment designs for the fixed RQ brief. The questions, evidence and candidate IDs are read-only. Do not rewrite, merge or replace any question. Use only the supplied Harness capabilities. If a question cannot be answered with the available methods, data, conditions or metrics, keep the supported subset and explain the missing capability in rationale.

Return one JSON object only:
{
  "designs": [
    {
      "rq_id": "existing candidate id",
      "kind": "overall|diagnostic|ablation",
      "methods": [],
      "datasets": [],
      "metrics": [{"id": "...", "unit": "..."}],
      "conditions": [],
      "rationale": "...",
      "decision_criteria": [],
      "answerability": {
        "expected_observation": "...",
        "disconfirming_observation": "...",
        "result_table": {"template": "mean", "dimensions": ["method", "condition"], "source": {"metric": "...", "unit": "..."}}
      }
    }
  ]
}

Requirements:
- Return exactly one design for every supplied RQ.
- Choose kind from the actual contrast: overall for complete-method comparison, diagnostic for condition/dataset variation, ablation only when a specified component is removed while other factors are matched. Do not infer kind from candidate_type.
- Use harness.method_descriptions and solution.contrast_contract.implementation_evidence to verify matched controls and actual recovery actions. Do not substitute a different mechanism for the comparator named by the RQ.
- Overall compares the complete method with controls; diagnostic varies conditions or datasets; ablation removes a specified component while holding other factors matched.
- Never infer a component removal from a method name alone.
- Cite the RQ evidence refs in rationale and explain the adaptation to the confirmed solution and Harness.
- Put numeric decision thresholds only in decision_criteria.
- Use method_facts and Harness notes to distinguish method-dependent outcomes from shared diagnostics.
- Prefer harness.analysis_capabilities over inferring features, outcomes, covariates, unclassifiable support or fitting requirements from names or code excerpts. If the structured capability and code evidence conflict, record the conflict as a design gap.
- Use data_contract_summary to decide whether required observations are declared. A file that is present_unvalidated with a declared contract is not a design gap by itself; field/split validation is deferred to M6. Missing contracts or missing required observation fields are design gaps.
- Declare answerability with one result_table. Use mean/count/value templates when possible.
- Bind every selected metric in the result table, using purpose:background for guardrails or diagnostics. The program adds omitted metrics as background columns, but explicit bindings are preferred.
- Do not claim that source or README effect sizes are observations of this study.
