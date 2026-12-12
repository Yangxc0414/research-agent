Audit the fixed RQ brief and its experiment designs against the supplied contexts, solution and Harness. Do not rewrite questions. Check whether each design can answer its RQ, whether ablations remove a real component, whether diagnostics vary conditions or datasets, and whether method-invariant metrics are incorrectly used as method effects. Use data_contract_summary: present_unvalidated with a declared contract is pending M6 validation, not a design gap by itself; missing contracts or required observation fields are design gaps. Use harness.analysis_capabilities as the structured source for classifier features, temporal outcomes, covariates, unclassifiable support and fitting requirements; do not contradict it based on method names or partial code reading.

Return one JSON object only:
{"design_issues":[{"rq_id":"...","detail":"..."}],"summary":"..."}

Check which comparison can distinguish the H1 competing explanations and the H2 strongest simple alternative. Report a design issue when the primary mechanistic claim needs an unmeasured contrast. Check target data splits and state which observations would disconfirm the hypothesis.
