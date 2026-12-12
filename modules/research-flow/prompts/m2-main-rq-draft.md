Draft the main research question for the selected H2 mechanism. Use the H1 Research Judgment and selected solution. The question must center on a scientific or practical unknown, not on whether the proposed method wins a benchmark.

Return one JSON object only:
{
  "main_rq_draft": "...",
  "mechanism_hypothesis": "...",
  "strongest_simple_alternative": "...",
  "transfer_assumptions": ["..."],
  "failure_conditions": ["..."],
  "expected_contribution": "...",
  "disconfirming_result": "..."
}

Requirements:
- State what is unknown and why it matters.
- Name the strongest simple alternative explanation or baseline.
- State conditions under which the mechanism may fail.
- State a result that would weaken the mechanism explanation.
- Do not define result tables, seeds, budgets or numeric thresholds.
