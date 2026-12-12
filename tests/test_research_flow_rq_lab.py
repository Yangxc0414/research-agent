import json
import unittest

from research_agent.research_flow_rq_lab import review_rq_set, run_rq_lab, select_rq_brief


class FakeModel:
    def __init__(self, candidates, screenings, revisions=None, topup=None, set_reviews=None, replacements=None):
        self.candidates = candidates
        self.screenings = screenings
        self.revisions = revisions or []
        self.topup = topup or []
        self.set_reviews = list(set_reviews or [])
        self.replacements = replacements or []
        self.calls = []

    def complete(self, messages, json_mode=True):
        payload = json.loads(messages[-1]["content"])
        self.calls.append(payload.get("task"))
        if payload.get("task") == "rq_candidate_pool":
            return json.dumps({"candidates": self.candidates})
        if payload.get("task") == "rq_candidate_judge":
            ids = {row["candidate_id"] for row in payload.get("candidates", [])}
            return json.dumps({"screenings": [row for row in self.screenings if row["candidate_id"] in ids]})
        if payload.get("task") == "rq_candidate_revise":
            return json.dumps({"candidates": self.revisions})
        if payload.get("task") == "rq_candidate_topup":
            return json.dumps({"candidates": self.topup})
        if payload.get("task") == "rq_candidate_replace":
            return json.dumps({"candidates": self.replacements})
        if payload.get("task") == "rq_set_review":
            if self.set_reviews:
                return json.dumps(self.set_reviews.pop(0))
            return json.dumps({"coherent": True, "affects_main_claim": False, "allowed_scope": "main_claim", "needs_topup": False, "missing_comparison": "",
                               "replace_candidate_id": "", "merge_candidate_ids": [], "summary": "The selected set is coherent."})
        raise AssertionError("unexpected task")


class RqLabTest(unittest.TestCase):
    def setUp(self):
        self.papers = [{"paper_id": "P1", "evidence_refs": ["P1-S1"]},
                       {"paper_id": "P2", "evidence_refs": ["P2-S1"]}]
        self.contexts = []
        self.problem = {"problem_id": "PROB-03", "stage_id": "STG-10"}
        self.solution = {"proposal_id": "GM-01"}
        self.candidates = [
            {"candidate_id": "RQC-01", "question": "Does margin gating reduce recovery steps?", "candidate_type": "mechanism",
             "research_gap": "Trigger contribution is unclear.", "h1_link": {"problem_id": "PROB-03", "stage_id": "STG-10", "relation_id": "REL-03", "coverage": "direct"},
             "evidence_for": [{"paper_id": "P1", "evidence_ref": "P1-S1", "role": "supporting"}], "evidence_against": [],
             "source_diversity": {"independent_source_count": 1, "single_source_risk": True}, "novelty_status": "unverified",
             "expected_contribution": "Identify trigger value.", "falsifier": "No reduction in recovery steps.",
             "feasibility": {"data": "available", "method": "available", "compute": "low"}},
            {"candidate_id": "RQC-02", "question": "Is irrelevant evidence a valid intent-drift proxy?", "candidate_type": "evaluation",
             "research_gap": "Proxy validity is unknown.", "h1_link": {"problem_id": "PROB-03", "stage_id": "STG-10", "relation_id": "REL-03", "coverage": "partial"},
             "evidence_for": [{"paper_id": "P2", "evidence_ref": "P2-S1", "role": "supporting"}], "evidence_against": [],
             "source_diversity": {"independent_source_count": 1, "single_source_risk": True}, "novelty_status": "unverified",
             "expected_contribution": "Validate a diagnostic proxy.", "falsifier": "Proxy diverges from direct labels.",
             "feasibility": {"data": "missing", "method": "unknown", "compute": "medium"}},
        ]
        self.screenings = [
            {"candidate_id": "RQC-01", "status": "accept", "scores": {"evidence_strength": 4, "h1_relevance": 5, "novelty": 3, "testability": 5, "feasibility": 4, "consequence": 4, "specificity": 4}, "reasons": ["Direct H1 match."], "required_changes": []},
            {"candidate_id": "RQC-02", "status": "accept", "scores": {"evidence_strength": 3, "h1_relevance": 3, "novelty": 4, "testability": 4, "feasibility": 2, "consequence": 3, "specificity": 4}, "reasons": ["Useful evaluation gap."], "required_changes": []},
        ]

    def test_explicit_judge_screens_candidates_separately(self):
        writer = FakeModel(self.candidates, [])
        judge = FakeModel([], self.screenings)
        writer.provider_id, writer.model_name = "one", "generator"
        judge.provider_id, judge.model_name = "two", "reviewer"
        result = run_rq_lab(writer, self.papers, self.contexts, self.problem, self.solution, reviewer=judge)
        self.assertEqual(writer.calls, ["rq_candidate_pool"])
        self.assertEqual(judge.calls, ["rq_candidate_judge", "rq_set_review"])
        self.assertTrue(result["review_supply"]["independent"])

    def test_candidate_pool_and_diverse_brief(self):
        model = FakeModel(self.candidates, self.screenings)
        result = run_rq_lab(model, self.papers, self.contexts, self.problem, self.solution)
        self.assertEqual(model.calls, ["rq_candidate_pool", "rq_candidate_judge", "rq_set_review"])
        self.assertEqual(len(result["candidate_pool"]), 2)
        self.assertEqual(len(result["rq_brief"]), 2)
        self.assertEqual({row["candidate_type"] for row in result["rq_brief"]}, {"mechanism", "evaluation"})
        self.assertEqual(result["h1_coverage"]["direct"], 1)
        self.assertIn("Only 2 accepted", result["shortfall_reason"])

    def test_revise_and_rejudge_can_reach_three(self):
        candidates = json.loads(json.dumps(self.candidates))
        third = json.loads(json.dumps(candidates[0]))
        third.update({"candidate_id": "RQC-03", "question": "Do recall gains come from new evidence?",
                      "candidate_type": "gap", "research_gap": "Evidence accounting is unclear."})
        candidates.append(third)
        first_screenings = [
            {"candidate_id": "RQC-01", "status": "accept", "scores": {"evidence_strength": 4, "h1_relevance": 5, "novelty": 3, "testability": 5, "feasibility": 4, "consequence": 4, "specificity": 4}, "reasons": ["Direct."], "required_changes": []},
            {"candidate_id": "RQC-02", "status": "accept", "scores": {"evidence_strength": 3, "h1_relevance": 3, "novelty": 4, "testability": 4, "feasibility": 2, "consequence": 3, "specificity": 4}, "reasons": ["Useful."], "required_changes": []},
            {"candidate_id": "RQC-03", "status": "revise", "scores": {"evidence_strength": 3, "h1_relevance": 4, "novelty": 3, "testability": 3, "feasibility": 3, "consequence": 3, "specificity": 4}, "reasons": ["Needs a clearer contrast."], "required_changes": ["Name the comparator."]},
        ]
        revised = [{"candidate_id": "RQC-03", "question": "Does recovery add new evidence relative to no recovery?",
                    "research_gap": "Evidence accounting is unclear.", "expected_contribution": "Separate new evidence from context growth.",
                    "falsifier": "Gains disappear after new-evidence accounting."}]
        final_screening = [{"candidate_id": "RQC-03", "status": "accept", "scores": {"evidence_strength": 4, "h1_relevance": 5, "novelty": 3, "testability": 5, "feasibility": 4, "consequence": 4, "specificity": 4}, "reasons": ["Contrast is now explicit."], "required_changes": []}]

        class SequenceModel:
            def __init__(self):
                self.judge_calls = 0

            def complete(self, messages, json_mode=True):
                task = json.loads(messages[-1]["content"]).get("task")
                if task == "rq_candidate_pool":
                    return json.dumps({"candidates": candidates})
                if task == "rq_candidate_judge":
                    self.judge_calls += 1
                    return json.dumps({"screenings": first_screenings if self.judge_calls == 1 else final_screening})
                if task == "rq_candidate_revise":
                    return json.dumps({"candidates": revised})
                if task == "rq_set_review":
                    return json.dumps({"coherent": True, "affects_main_claim": False, "allowed_scope": "main_claim", "needs_topup": False, "missing_comparison": "",
                                       "merge_candidate_ids": [], "summary": "The set is coherent."})
                raise AssertionError("unexpected task")

        result = run_rq_lab(SequenceModel(), self.papers, self.contexts, self.problem, self.solution)
        self.assertEqual(len(result["rq_brief"]), 3)
        self.assertEqual(result["shortfall_reason"], "")
        self.assertEqual(result["model_calls"], 5)

    def test_missing_revision_field_is_repaired_once(self):
        screenings = json.loads(json.dumps(self.screenings))
        screenings[0]["status"] = "revise"
        screenings[0]["required_changes"] = ["Name the comparator."]
        invalid = [{"candidate_id": "RQC-01", "question": "Does margin gating reduce recovery steps?",
                    "research_gap": "Trigger contribution is unclear.", "falsifier": "No reduction."}]
        valid = [dict(invalid[0], expected_contribution="Identify the trigger contribution.")]
        candidate_pool = self.candidates

        class RepairModel:
            def __init__(self):
                self.tasks = []
                self.judges = 0

            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                task = payload.get("task")
                self.tasks.append(task)
                if task == "rq_candidate_pool":
                    return json.dumps({"candidates": candidate_pool})
                if task == "rq_candidate_judge":
                    self.judges += 1
                    if self.judges == 1:
                        return json.dumps({"screenings": screenings})
                    return json.dumps({"screenings": [dict(screenings[0], status="accept")]})
                if task == "rq_candidate_revise":
                    return json.dumps({"candidates": invalid})
                if task == "rq_candidate_revise_repair":
                    return json.dumps({"candidates": valid})
                if task == "rq_set_review":
                    return json.dumps({"coherent": True, "affects_main_claim": False, "allowed_scope": "main_claim",
                                       "needs_topup": False, "missing_comparison": "", "replace_candidate_id": "",
                                       "merge_candidate_ids": [], "summary": "Coherent."})
                raise AssertionError(task)

        model = RepairModel()
        result = run_rq_lab(model, self.papers, self.contexts, self.problem, self.solution)
        self.assertIn("rq_candidate_revise_repair", model.tasks)
        self.assertEqual(result["candidate_pool"][0]["expected_contribution"], "Identify the trigger contribution.")

    def test_accept_with_required_changes_is_downgraded(self):
        screenings = json.loads(json.dumps(self.screenings))
        screenings[1]["required_changes"] = ["Define the proxy metric."]
        revisions = [{"candidate_id": "RQC-02", "question": "Is irrelevant evidence a valid intent-drift proxy?",
                      "research_gap": "Proxy validity is unknown.", "expected_contribution": "Validate a diagnostic proxy.",
                      "falsifier": "Proxy diverges from direct labels."}]
        result = run_rq_lab(FakeModel(self.candidates, screenings, revisions=revisions), self.papers, self.contexts, self.problem, self.solution)
        status = {row["candidate_id"]: row["status"] for row in result["screening_report"]}
        self.assertEqual(status["RQC-02"], "revise")
        self.assertEqual([row["candidate_id"] for row in result["rq_brief"]], ["RQC-01"])

    def test_rejects_unresolved_evidence(self):
        candidates = json.loads(json.dumps(self.candidates))
        candidates[0]["evidence_for"][0]["evidence_ref"] = "MISSING"
        with self.assertRaisesRegex(ValueError, "unresolved"):
            run_rq_lab(FakeModel(candidates, self.screenings), self.papers, self.contexts, self.problem, self.solution)

    def test_direct_candidate_survives_truncation_after_diverse_top_three(self):
        candidates = [{"candidate_id": str(i), "candidate_type": kind,
                       "h1_link": {"coverage": "direct" if i == 3 else "partial"}}
                      for i, kind in enumerate(["gap", "mechanism", "transfer", "evaluation"])]
        scores = {str(i): {"status": "accept", "scores": dict.fromkeys(self.screenings[0]["scores"], 5-i)}
                  for i in range(4)}
        self.assertEqual([row["candidate_id"] for row in select_rq_brief(candidates, scores)], ["0", "1", "3"])

    def test_selection_requires_direct_h1(self):
        screenings = {row["candidate_id"]: row for row in self.screenings}
        for row in self.candidates:
            row["h1_link"]["coverage"] = "indirect"
        self.assertEqual(select_rq_brief(self.candidates, screenings), [])

    def test_all_rejected_returns_explicit_shortfall(self):
        screenings = json.loads(json.dumps(self.screenings))
        for row in screenings:
            row["status"] = "reject"
        result = run_rq_lab(FakeModel(self.candidates, screenings), self.papers, self.contexts, self.problem, self.solution)
        self.assertEqual(result["rq_brief"], [])
        self.assertIn("Only 0 accepted", result["shortfall_reason"])
    def test_main_claim_gap_can_replace_a_less_central_rq(self):
        candidates = json.loads(json.dumps(self.candidates))
        third = json.loads(json.dumps(candidates[0]))
        third["candidate_id"] = "RQC-03"
        third["question"] = "Does a secondary diagnostic change the main conclusion?"
        candidates.append(third)
        screenings = json.loads(json.dumps(self.screenings))
        third_screen = json.loads(json.dumps(screenings[0]))
        third_screen["candidate_id"] = "RQC-03"
        screenings.append(third_screen)
        replacement = json.loads(json.dumps(candidates[0]))
        replacement["candidate_id"] = "RQC-R01"
        replacement["question"] = "Does the missing moisture pathway explain the trajectories?"
        replacement_screen = json.loads(json.dumps(screenings[0]))
        replacement_screen["candidate_id"] = "RQC-R01"
        screenings.append(replacement_screen)
        reviews = [
            {"coherent": False, "affects_main_claim": True, "allowed_scope": "none", "needs_topup": False,
             "missing_comparison": "The moisture pathway is missing.", "replace_candidate_id": "RQC-03",
             "merge_candidate_ids": [], "summary": "Replace the secondary diagnostic."},
            {"coherent": True, "affects_main_claim": False, "allowed_scope": "main_claim", "needs_topup": False,
             "missing_comparison": "", "replace_candidate_id": "", "merge_candidate_ids": [], "summary": "The set is coherent."},
        ]
        model = FakeModel(candidates, screenings, set_reviews=reviews, replacements=[replacement])
        result = run_rq_lab(model, self.papers, self.contexts, self.problem, self.solution)
        ids = {row["candidate_id"] for row in result["rq_brief"]}
        self.assertNotIn("RQC-03", ids)
        self.assertIn("RQC-R01", ids)
        self.assertIn("rq_candidate_replace", model.calls)
        self.assertTrue(result["set_review"]["coherent"])
        self.assertEqual([row["stage"] for row in result["set_review_history"]],
                         ["initial", "replacement_requested", "after_replacement"])

    def test_set_review_normalizes_inconsistent_main_claim_flags(self):
        class Inconsistent:
            def complete(self, messages, json_mode=True):
                return json.dumps({"coherent": True, "affects_main_claim": True, "allowed_scope": "none",
                    "needs_topup": False, "missing_comparison": "The decisive control is missing.",
                    "merge_candidate_ids": [], "summary": "The set cannot support the main claim."})
        result = review_rq_set(Inconsistent(), [{"candidate_id": "RQ1", "question": "Q?"}], {}, {})
        self.assertFalse(result["coherent"])
        self.assertTrue(result["affects_main_claim"])
        self.assertEqual(result["allowed_scope"], "none")


if __name__ == "__main__":
    unittest.main()
