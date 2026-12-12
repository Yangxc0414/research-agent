import json
import tempfile
import unittest
from pathlib import Path

from research_agent.research_flow_research_design import (
    build_contrast_contract,
    build_main_rq_draft,
    build_research_judgment,
    build_scope_contract,
    review_question_override,
)


class FakeModel:
    def __init__(self, reply):
        self.reply = reply

    def complete(self, messages, json_mode=True):
        return json.dumps(self.reply)


class ResearchDesignTest(unittest.TestCase):
    def test_research_judgment_requires_two_explanations(self):
        span = {"span_id": "S1"}
        reply = {"phenomenon": "P", "context": "C", "evidence": [{"span_id": "S1", "role": "supporting"}],
                 "alternative_explanations": [{"explanation": "A", "design_implication": "X"},
                                               {"explanation": "B", "design_implication": "Y"}],
                 "decision_affected": "D", "minimum_distinguishing_observation": "M"}
        result = build_research_judgment(FakeModel(reply), {}, {}, {}, [span])
        self.assertEqual(len(result["alternative_explanations"]), 2)
        reply["alternative_explanations"] = reply["alternative_explanations"][:1]
        with self.assertRaises(ValueError):
            build_research_judgment(FakeModel(reply), {}, {}, {}, [span])

    def test_main_rq_draft(self):
        reply = {"main_rq_draft": "Does history help?", "mechanism_hypothesis": "History adds information.",
                 "strongest_simple_alternative": "Margin-only with equal budget.", "transfer_assumptions": ["History is visible."],
                 "failure_conditions": ["No recoverable evidence."], "expected_contribution": "Boundary map.",
                 "disconfirming_result": "No matched-budget gain."}
        result = build_main_rq_draft(FakeModel(reply), {}, {}, {})
        self.assertEqual(result["main_rq_draft"], "Does history help?")

    def test_scope_contract(self):
        reply = {"domain": "agent memory", "subproblem": "retrieval failure recovery",
                 "included": ["confidence gating", "failure history"], "excluded": ["memory consolidation"],
                 "domain_challenge": "Decide when additional retrieval is worth its token cost.",
                 "expected_contribution": "Boundary conditions for recovery.", "non_goals": ["No production superiority claim."]}
        result = build_scope_contract(FakeModel(reply), {}, {}, {}, {})
        self.assertEqual(result["subproblem"], "retrieval failure recovery")
        self.assertIn("memory consolidation", result["excluded"])


    def test_question_override_review(self):
        reply = {"revision_level": "research_target", "ok": False,
                 "issues": ["No one-year longitudinal observation exists."], "summary": "The design cannot answer the new time horizon."}
        result = review_question_override(FakeModel(reply), "Does the method beat the baseline?",
                                          "Does it improve one-year retention?", {}, {})
        self.assertEqual(result["revision_level"], "research_target")
        self.assertFalse(result["ok"])

    def test_code_evidence_plan_follows_local_imports_beyond_entry_excerpt(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "experiment.py").write_text("from strategy import decide_recovery\nprint(decide_recovery())\n", encoding="utf-8")
            (workspace / "strategy.py").write_text("# padding\n" * 1500 + "def decide_recovery(score):\n    return score < 0.5\n", encoding="utf-8")
            reply = {"actual_differences": ["Recovery trigger"], "held_constant": ["Budget"],
                     "decision_time_inputs": ["score"], "evaluation_only_inputs": ["gold"],
                     "supported_claims": ["Trigger comparison."], "unsupported_claims": [],
                     "mock_limitations": ["Workflow only."], "file_refs": [{"path": "strategy.py", "reason": "Decision logic."}]}
            result = build_contrast_contract(FakeModel(reply), {}, {}, {}, {},
                {"experiment_command": ["python", "experiment.py"]}, workspace)
            evidence = result["implementation_evidence"]
            self.assertIn("strategy.py", evidence["coverage"]["reviewed_files"])
            self.assertTrue(any(row["reason"] == "function:decide_recovery" for row in evidence["excerpts"]))
            self.assertIn("def decide_recovery", evidence["excerpt"])

    def test_contrast_contract_rejects_evaluation_leak_and_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            workspace = Path(tmp)
            (workspace / "experiment.py").write_text("print('ok')\n", encoding="utf-8")
            reply = {"actual_differences": ["History input"], "held_constant": ["Budget"],
                     "decision_time_inputs": ["gold labels"], "evaluation_only_inputs": ["gold labels"],
                     "supported_claims": ["Complete configuration comparison."], "unsupported_claims": [],
                     "mock_limitations": ["Workflow only."], "file_refs": [{"path": "experiment.py", "reason": "Entry."}]}
            with self.assertRaisesRegex(ValueError, "decision time"):
                build_contrast_contract(FakeModel(reply), {}, {}, {}, {}, {}, workspace)
            reply["decision_time_inputs"] = ["scores"]
            result = build_contrast_contract(FakeModel(reply), {}, {}, {}, {}, {}, workspace)
            self.assertEqual(result["implementation_evidence"]["path"], "experiment.py")
            self.assertEqual(len(result["implementation_evidence"]["file_sha256"]), 64)
            self.assertEqual(len(result["implementation_evidence"]["excerpt_sha256"]), 64)
            reply["file_refs"][0]["path"] = "missing.py"
            with self.assertRaisesRegex(ValueError, "missing workspace"):
                build_contrast_contract(FakeModel(reply), {}, {}, {}, {}, {}, workspace)


if __name__ == "__main__":
    unittest.main()
