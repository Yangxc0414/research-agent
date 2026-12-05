Repair the M1 problem-map candidate using the auditor issues. Return the complete corrected candidate JSON only, using the original top-level schema. Preserve all valid screening decisions, coverage_gap, repository_matches, directions, problems, pipeline stages, intervention stages and relationships. Fix only what the issues require.

You may:
- correct field types, missing fields and duplicate IDs;
- repair unresolved references;
- replace unsupported evidence with another span_id from available_spans;
- separate a shared stage into problem-specific relationship reasons, expected observations and selection evidence;
- narrow a statement to what the selected evidence supports;
- relabel an inferred intervention as model_inferred when the paper did not state it;
- remove an object or relationship that cannot be repaired.

You must not:
- invent a new span_id;
- cite a paper marked exclude or undecided;
- claim that an experiment was run;
- add unsupported results or numbers;
- change the research domain;
- collapse multiple problem-stage relationships into one generic explanation;
- return Markdown or explanations.

Return JSON only.
