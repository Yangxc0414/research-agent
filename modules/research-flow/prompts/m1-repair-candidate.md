Repair the M1 candidate JSON using the auditor issues. Return the complete corrected candidate JSON only, using the original top-level schema. Preserve all valid screening decisions, coverage_gap, repository_matches and problem content. Fix only what the issues require.

You may:
- correct field types and missing fields;
- replace an unsupported evidence span with another span_id from available_spans;
- change evidence role or rationale;
- narrow a statement to what the selected evidence supports;
- remove a problem that cannot be repaired;
- add confidence, research_need or minimum_validation when useful.

You must not:
- invent a new span_id;
- cite a paper marked exclude or undecided;
- claim that an experiment was run;
- add unsupported results or numbers;
- change the research domain;
- return Markdown or explanations.

Return JSON only.
