import copy
import importlib.util
import json
import random
import unittest
from pathlib import Path

from research_agent import research_flow_execution as execution

FIXTURE = Path(__file__).resolve().parents[1] / "modules/research-flow/fixtures/agent_memory_mock"
SPEC = importlib.util.spec_from_file_location("agent_memory_mock_experiment", FIXTURE / "experiment.py")
mock = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(mock)


class AgentMemoryMockFixtureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = json.loads((FIXTURE / "data/synthetic_memory_v1.json").read_text(encoding="utf-8"))["records"]
        cls.harness = json.loads((FIXTURE / "harness.json").read_text(encoding="utf-8"))
        cls.calibration = [row for row in cls.data if row["split_id"] == "calibration"]
        cls.evaluation = [row for row in cls.data if row["split_id"] == "evaluation"]
        cls.thresholds = mock.calibrate_thresholds(cls.calibration, 1)

    def test_data_contract_and_split_disjointness(self):
        result = execution._validate_data_contract(FIXTURE, self.harness)
        self.assertTrue(result["ok"], result)
        calibration_ids = {row["query_id"] for row in self.calibration}
        evaluation_ids = {row["query_id"] for row in self.evaluation}
        self.assertFalse(calibration_ids & evaluation_ids)

    def test_retrieval_score_ignores_evaluation_labels(self):
        memory = copy.deepcopy(self.evaluation[0])
        changed = copy.deepcopy(memory)
        changed["is_evidence"] = not changed["is_evidence"]
        changed["utility"] = 0.1 if memory["is_evidence"] else 0.99
        self.assertEqual(mock.score_memory(memory["query_tokens"], memory, random.Random(7)),
                         mock.score_memory(changed["query_tokens"], changed, random.Random(7)))

    def test_non_oracle_decision_trajectory_ignores_evaluation_labels(self):
        changed = copy.deepcopy(self.evaluation)
        for row in changed:
            row["is_evidence"] = not row["is_evidence"]
            row["utility"] = 0.1 if row["is_evidence"] else 0.99
        baseline = mock.run_case("confidence_margin_no_history", "recoverable_miss",
                                 self.evaluation, "Q1", 1, self.thresholds)
        relabeled = mock.run_case("confidence_margin_no_history", "recoverable_miss",
                                  changed, "Q1", 1, self.thresholds)
        self.assertEqual([(row["document_id"], row["action"]) for row in baseline["events"]],
                         [(row["document_id"], row["action"]) for row in relabeled["events"]])
        self.assertEqual(baseline["final_context_ids"], relabeled["final_context_ids"])
        self.assertEqual(baseline["token_cost"], relabeled["token_cost"])
        self.assertEqual(baseline["recovery_steps"], relabeled["recovery_steps"])

    def test_final_context_recall_differs_from_new_evidence_recall(self):
        old_budget, old_rounds = mock.TOKEN_BUDGET, mock.MAX_ROUNDS
        try:
            mock.TOKEN_BUDGET = 120
            mock.MAX_ROUNDS = 4
            result = mock.run_case("fixed_round_expansion", "recoverable_miss",
                                   self.evaluation, "Q1", 1, self.thresholds)
        finally:
            mock.TOKEN_BUDGET, mock.MAX_ROUNDS = old_budget, old_rounds
        self.assertGreater(result["new_evidence_recall"], result["evidence_recall_at_10"])
        self.assertLessEqual(result["evidence_recall_at_10"], 1.0)
        self.assertLessEqual(result["new_evidence_recall"], 1.0)

    def test_token_cost_is_capped_and_recovery_steps_exclude_initial(self):
        for method in self.harness["methods"]:
            for condition in self.harness["conditions"]:
                with self.subTest(method=method, condition=condition):
                    result = mock.run_case(method, condition, self.evaluation, "Q1", 1, self.thresholds)
                    self.assertLessEqual(result["token_cost"], mock.TOKEN_BUDGET)
                    self.assertGreaterEqual(result["recovery_steps"], 0)
                    self.assertLessEqual(result["recovery_steps"], mock.MAX_ROUNDS - 1)
                    if all(row["action"] == "initial" for row in result["events"]):
                        self.assertEqual(result["recovery_steps"], 0)
                    else:
                        self.assertGreaterEqual(result["recovery_steps"], 1)

    def test_query_rewrite_is_rule_based_not_evidence_derived(self):
        changed = copy.deepcopy(self.evaluation)
        for row in changed:
            row["memory_tokens"] = ["completely", "different"]
        self.assertEqual(mock.query_rewrite("Q1"), ["agent", "memory", "retrieval"])
        self.assertEqual(mock.query_rewrite("Q1"), mock.query_rewrite("Q1"))


if __name__ == "__main__":
    unittest.main()
