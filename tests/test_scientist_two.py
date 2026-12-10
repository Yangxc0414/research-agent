import json
import sys
import tempfile
import unittest
from pathlib import Path

from research_agent.scientist_two import (
    ScientistTwoConfig,
    ScientistTwoError,
    ScientistTwoOrchestrator,
    set_execution_authorized,
)
from research_agent.scientist_two_review import ReviewerRouter


class FakeScientistModel:
    def complete(self, messages, json_mode=True):
        payload = json.loads(messages[-1]["content"])
        task = payload["task"]
        if task == "limitation-extractor.md":
            return json.dumps({"limitations": [{"title": "Linear baseline is too rigid",
                "evidence": "The repository contains a constant predictor.",
                "actionable_change": "Learn a linear mapping from input to output.",
                "expected_observation": "Lower error on the same synthetic regression."}]})
        if task == "limitation-verifier.md":
            return json.dumps({"verdict": "accept", "missing_limitations": [], "summary": "Actionable and testable."})
        if task == "idea-generator.md":
            return json.dumps({"ideas": [{"title": "Linear regression", "hypothesis": "A linear mapping reduces error.",
                "baseline": "constant zero predictor", "mechanism": "fit slope and intercept",
                "implementation_steps": ["replace solution.predict"], "expected_observation": "negative MSE improves",
                "falsifier": "no improvement on the same data"}]})
        if task == "novelty-checker.md":
            return json.dumps({"novelty_score": 0.8, "prior_art": [], "verdict": "incremental", "reason": "Simple but untested in the fixture."})
        if task == "coding-agent.md":
            idea = payload["idea"]
            if idea["id"].startswith("AB"):
                content = "def predict(xs):\n    return [2.0 * x for x in xs]\n"
            else:
                content = "def predict(xs):\n    return [2.0 * x + 1.0 for x in xs]\n"
            return json.dumps({"files": [{"path": "solution.py", "content": content}], "summary": "Implemented deterministic predictor."})
        if task in ("subset-critic.md", "full-critic.md"):
            better = payload["candidate_metrics"]["score"] > payload["baseline_metrics"]["score"]
            return json.dumps({"verdict": "Good" if better else "Bad", "feedback": "matched comparison", "reason": "metric comparison"})
        if task == "selector.md":
            return json.dumps({"idea_id": payload["candidates"][0]["idea"]["id"], "reason": "best verified trace", "metric_summary": {}})
        if task == "ablation-planner.md":
            return json.dumps({"plans": [
                {"component": "intercept", "change": "remove intercept", "expected_observation": "error increases", "implementation_steps": ["set intercept to zero"]},
                {"component": "slope", "change": "remove slope", "expected_observation": "error increases", "implementation_steps": ["set slope to zero"]},
                {"component": "input adaptation", "change": "ignore input", "expected_observation": "error increases", "implementation_steps": ["return constants"]},
                {"component": "output length", "change": "truncate output", "expected_observation": "contract fails", "implementation_steps": ["return fewer values"]},
                {"component": "finite output", "change": "return non-finite", "expected_observation": "contract fails", "implementation_steps": ["return NaN"]},
            ]})
        if task == "ablation-critic.md":
            return json.dumps({"verdict": "Good", "feedback": "clean removal", "reason": "only intercept changed"})
        if task == "initial-drafter.md":
            return json.dumps({"title": "A Minimal Linear Research Loop", "markdown": "# Abstract\nWe study a linear predictor.\n\n# Introduction\nA constant baseline is limited.\n\n# Method\nWe fit a linear mapping.\n\n# Experiments\nWe compare matched predictors.\n\n# Conclusion\nThe linear mapping is testable.", "claims": ["A linear mapping is evaluated."]})
        if task == "peer-reviewer.md":
            return json.dumps({"score": 8, "strengths": ["clear"], "weaknesses": [], "questions": [], "summary": "accept"})
        if task == "meta-critic.md":
            return json.dumps({"decision": "Accept", "feedback": "ready", "reason": "closed loop complete"})
        if task == "baseline-auditor.md":
            return json.dumps({"reproduced": True, "issues": [], "summary": "baseline reproduced"})
        if task == "validation-filter.md":
            return json.dumps({"compliant": True, "issues": [], "summary": "no violations"})
        if task == "reference-verifier.md":
            return json.dumps({"verified": True, "issues": [], "corrected_references": [], "summary": "references verified"})
        if task == "method-code-auditor.md":
            return json.dumps({"aligned": True, "issues": [], "summary": "method matches code"})
        raise AssertionError("unexpected task: " + task)


class ScientistTwoTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.repo = Path(__file__).resolve().parents[1] / "modules/scientist-two/fixtures/toy_regression"
        self.config = ScientistTwoConfig(
            problem="Improve the synthetic regression baseline in the supplied repository.",
            repository_path=str(self.repo),
            subset_command=[sys.executable, "run_experiment.py", "{output_dir}"],
            full_command=[sys.executable, "run_experiment.py", "{output_dir}"],
            max_successful_ideas=1,
        )
        set_execution_authorized(True)

    def tearDown(self):
        set_execution_authorized(False)
        self.tmp.cleanup()

    def test_closed_loop_runs_to_completion(self):
        orchestrator = ScientistTwoOrchestrator(self.root / "runs", self.config, model=FakeScientistModel())
        state = orchestrator.run()
        self.assertEqual(state["status"], "completed")
        self.assertEqual(state["best_idea"]["id"], "H001")
        self.assertTrue(state["ablation_report"]["results"])
        self.assertIn("Abstract", state["manuscript"]["markdown"])
        self.assertGreaterEqual(state["reviews"][-1]["score"], self.config.review_threshold)
        self.assertEqual(state["heldout_reviews"][-1]["reviewer_style"], "stanford_agentic")
        self.assertEqual(state["meta_reviews"][-1]["decision"], "Accept")
        self.assertTrue(state["integrity"]["ok"])
        self.assertTrue((orchestrator.run_dir / "scientist-two-state.json").is_file())
        self.assertTrue((orchestrator.run_dir / "manuscript.tex").is_file())
        self.assertIn("documentclass", (orchestrator.run_dir / "manuscript.tex").read_text(encoding="utf-8"))
        self.assertGreater(state["cost_ledger"]["model_calls"], 0)
        self.assertGreater(state["cost_ledger"]["execution_seconds"], 0)
        self.assertGreater(state["cost_ledger"]["estimated_input_tokens"], 0)
        frontier = json.loads((orchestrator.run_dir / "frontier-context.json").read_text(encoding="utf-8"))
        self.assertEqual(frontier["source_run_id"], state["run_id"])
        self.assertEqual(frontier["idea"]["id"], "H001")
        self.assertTrue(frontier["code"]["sha256"])

    def test_protected_evaluation_write_is_blocked(self):
        class BadCoder(FakeScientistModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload["task"] == "coding-agent.md":
                    return json.dumps({"files": [
                        {"path": "run_experiment.py", "content": "raise RuntimeError('changed')"},
                        {"path": "solution.py", "content": "def predict(xs):\n    return [2.0 * x + 1.0 for x in xs]\n"},
                    ], "summary": "attempted protocol change"})
                return super().complete(messages, json_mode=json_mode)
        orchestrator = ScientistTwoOrchestrator(self.root / "runs", self.config, model=BadCoder())
        orchestrator._prepare_repository()
        result = orchestrator._apply_idea({"id": "H1", "title": "test", "hypothesis": "test", "baseline": "zero",
            "mechanism": "linear", "implementation_steps": [], "expected_observation": "lower error", "falsifier": "none"}, "test")
        self.assertIn("run_experiment.py", result["blocked_writes"])
        self.assertEqual(orchestrator.runner.snapshot(orchestrator.workspace)["run_experiment.py"],
                         orchestrator.baseline_snapshot["run_experiment.py"])

    def test_coding_agent_json_is_repaired_once(self):
        class RepairModel(FakeScientistModel):
            def __init__(self):
                super().__init__()
                self.coding_calls = 0
            def complete(self, messages, json_mode=True):
                try:
                    payload = json.loads(messages[-1]["content"])
                except ValueError:
                    payload = {}
                if payload.get("task") == "coding-agent.md" or not payload:
                    self.coding_calls += 1
                    if self.coding_calls == 1:
                        return "not json"
                    return json.dumps({"files": [{"path": "solution.py", "content": "def predict(xs):\n    return [2.0 * x + 1.0 for x in xs]\n"}], "summary": "repaired"})
                return super().complete(messages, json_mode=json_mode)
        model = RepairModel()
        orchestrator = ScientistTwoOrchestrator(self.root / "runs", self.config, model=model)
        orchestrator._prepare_repository()
        result = orchestrator._apply_idea({"id": "H1", "title": "test", "hypothesis": "test", "baseline": "zero",
            "mechanism": "linear", "implementation_steps": [], "expected_observation": "lower error", "falsifier": "none"}, "test")
        self.assertEqual(result["writes"], 1)
        self.assertEqual(model.coding_calls, 2)

    def test_role_specific_model_profiles_are_used(self):
        class MarkerModel:
            def __init__(self, marker):
                self.marker = marker
            def complete(self, messages, json_mode=True):
                return json.dumps({"marker": self.marker})
        orchestrator = ScientistTwoOrchestrator(self.root / "runs", self.config,
            model=MarkerModel("default"), models={"coding": MarkerModel("coding")})
        self.assertEqual(orchestrator._call("coding", "coding-agent.md", {})["marker"], "coding")
        self.assertEqual(orchestrator._call("writing", "initial-drafter.md", {})["marker"], "default")

    def test_specification_violation_is_rejected_immediately(self):
        class RejectModel(FakeScientistModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload["task"] == "validation-filter.md" and payload.get("stage") == "subset":
                    return json.dumps({"compliant": False, "issues": ["evaluation protocol changed"], "summary": "reject"})
                if payload["task"] == "idea-evolver.md":
                    return json.dumps({"ideas": []})
                return super().complete(messages, json_mode=json_mode)
        orchestrator = ScientistTwoOrchestrator(self.root / "runs", self.config, model=RejectModel())
        with self.assertRaisesRegex(ScientistTwoError, "no successful idea"):
            orchestrator.run()
        self.assertTrue(any(row.get("validation", {}).get("compliant") is False for row in orchestrator.state["traces"]))

    def test_benchmark_grid_runs_multiple_datasets(self):
        self.config.benchmark_grid = [
            {"dataset": "toy-a", "command": [sys.executable, "run_experiment.py", "{output_dir}"]},
            {"dataset": "toy-b", "command": [sys.executable, "run_experiment.py", "{output_dir}"]},
        ]
        orchestrator = ScientistTwoOrchestrator(self.root / "runs", self.config, model=FakeScientistModel())
        state = orchestrator.run()
        full = [row for row in state["traces"] if row["stage"] == "full"]
        self.assertTrue(full)
        self.assertEqual(set(full[0]["dataset_metrics"]), {"toy-a", "toy-b"})
        self.assertTrue(state["integrity"]["score_details"]["dataset_metrics"])

    def test_resume_skips_completed_stages(self):
        first = ScientistTwoOrchestrator(self.root / "runs", self.config, model=FakeScientistModel())
        state = first.run()
        calls = len(state["model_calls"])
        artifacts = len(state["artifacts"])
        resumed = ScientistTwoOrchestrator.resume(first.run_dir, model=FakeScientistModel())
        state = resumed.run()
        self.assertEqual(state["status"], "completed")
        self.assertEqual(len(state["model_calls"]), calls)
        self.assertEqual(len(state["artifacts"]), artifacts)

    def test_external_reviewer_services_are_used_when_configured(self):
        class ExternalReviewer:
            def review(self, payload):
                return {"score": 8, "strengths": ["independent"], "weaknesses": [], "questions": [], "summary": "accept"}
        router = ReviewerRouter(ExternalReviewer(), ExternalReviewer())
        orchestrator = ScientistTwoOrchestrator(self.root / "runs", self.config, model=FakeScientistModel(), reviewer_router=router)
        state = orchestrator.run()
        self.assertEqual(state["reviews"][-1]["reviewer_source"], "external_service")
        self.assertEqual(state["heldout_reviews"][-1]["reviewer_source"], "external_service")

    def test_execution_requires_explicit_authorization(self):
        set_execution_authorized(False)
        orchestrator = ScientistTwoOrchestrator(self.root / "runs", self.config, model=FakeScientistModel())
        with self.assertRaisesRegex(ScientistTwoError, "allow-execute"):
            orchestrator.run()


if __name__ == "__main__":
    unittest.main()
