Revise only the RQ candidates marked revise. Preserve every paper_id and evidence_ref exactly. Address every required_change, keep the candidate linked to the confirmed H1, and keep each question narrow and falsifiable. Do not add Harness designs, result tables, seeds, budgets, or numeric thresholds.

Return one JSON object only:
{"candidates":[{"candidate_id":"existing id","question":"...","research_gap":"...","expected_contribution":"...","falsifier":"..."}]}

Return one entry for every revise candidate. Do not revise accept, reject or uncertain candidates.
