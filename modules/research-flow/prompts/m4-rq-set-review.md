Review the selected RQ set as a whole. Do not rewrite individual questions. Decide whether the set jointly answers the Main RQ Draft and Scope Contract, or merely repeats one comparison with different metrics.

Return one JSON object only:
{
  "coherent": true,
  "affects_main_claim": false,
  "allowed_scope": "main_claim|narrowed|none",
  "needs_topup": false,
  "missing_comparison": "...",
  "replace_candidate_id": "",
  "merge_candidate_ids": [],
  "summary": "..."
}

Rules:
- For final designs, compare the selected splits and seeds to the intended scope. Check the minimum distinguishing observation and each competing explanation in problem.research_judgment, the strongest simple alternative and falsifier in problem.main_rq_draft, and the actual differences and limitations in solution.contrast_contract. Identify missing measurements or controls explicitly. If the implementation cannot distinguish a necessary alternative, block the mechanistic claim and describe what M3 must add. Never infer generalization from a training-only split.
- coherent=true when the set covers the main uncertainty, a meaningful boundary or diagnostic, and the strongest simple alternative.
- affects_main_claim=true when the missing comparison is necessary to support the paper's main mechanistic claim; H4 must block.
- affects_main_claim=false when only a secondary diagnostic is missing; H4 may continue with allowed_scope=narrowed.
- needs_topup=true only when a specific missing comparison would change the conclusion and the set has fewer than 3 RQs.
- If the set already has 3 RQs and a main-claim comparison is missing, replace_candidate_id may name one existing RQ that is less central and should be replaced. Leave it empty when no replacement is justified.
- If all RQs only show that the complete method is better, set coherent=false and explain the redundancy.
- merge_candidate_ids lists RQs that should be merged because they answer the same question.
- Do not require three RQs for completeness.
