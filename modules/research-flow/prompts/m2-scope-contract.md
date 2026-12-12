Create a concise Scope Contract for the selected research line. Use the domain and problem supplied in the payload. The scope must remain narrow enough for one paper but explicit about why it matters to the research domain.

Return one JSON object only:
{
  "domain": "...",
  "subproblem": "...",
  "included": ["..."],
  "excluded": ["..."],
  "domain_challenge": "...",
  "expected_contribution": "...",
  "non_goals": ["..."]
}

Requirements:
- Explain the domain-level capability, failure mode or open question involved.
- Distinguish a research question about the domain from an implementation tweak.
- State what the paper will not claim.
- Do not add methods, tables, seeds, budgets or numeric thresholds.
- Do not assume a specific domain; derive everything from the payload.
