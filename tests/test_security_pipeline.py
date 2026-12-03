import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from research_agent.pipeline import PipelineRequest, PipelineRunner, write_pipeline_artifacts


def _authorization():
    auth = {
        "owner": "security-team",
        "approved_by": "asset-owner",
        "asset_ids": ["waf-staging"],
        "scope": "staging-only",
        "valid_from": "2020-01-01T00:00:00Z",
        "valid_until": "2100-01-01T00:00:00Z",
        "allowed_categories": ["configuration_review", "rule_replay"],
        "data_classification": "synthetic",
    }
    auth["authorization_sha256"] = hashlib.sha256(
        json.dumps(auth, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return auth


class SecurityPipelineTest(unittest.TestCase):
    def test_waf_assessment_runs_through_research_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = root / "auth.json"
            auth.write_text(json.dumps(_authorization()), encoding="utf-8")
            cases = root / "cases.json"
            cases.write_text(json.dumps([
                {"id": "A", "rule_id": "R1", "expected_action": "block", "observed_action": "block"},
                {"id": "B", "rule_id": "R1", "expected_action": "block", "observed_action": "allow"},
                {"id": "C", "rule_id": "R2", "expected_action": "allow", "observed_action": "allow"},
            ]), encoding="utf-8")
            runner = PipelineRunner(run_output_dir=root / "run")
            result = runner.run(PipelineRequest(
                topic="Evaluate authorized WAF rule coverage and false positives",
                security_domain="waf",
                security_input=str(cases),
                security_authorization=str(auth),
                run_id="RUN-SEC-PIPE",
                flow_mode="review",
            ))
            self.assertEqual(result.modules["security_assessment"]["status"], "completed")
            self.assertEqual(result.modules["run"]["capsule"]["metric_name"], "detection_rate")
            self.assertEqual(result.modules["run"]["claim_draft_record"]["status"], "draft_needs_human")
            self.assertEqual(result.modules["research_frame"]["status"], "candidate_needs_evidence")
            self.assertTrue(result.modules["research_frame"]["signal_space"]["signals"])
            self.assertTrue(result.modules["research_frame"]["problem_space"]["problems"])
            self.assertTrue(result.modules["research_frame"]["solution_space"]["technical_combinations"])
            self.assertTrue(result.modules["research_frame"]["idea_candidates"])
            self.assertEqual(result.modules["research_blueprint"]["status"], "needs_evidence")
            self.assertTrue(result.modules["idea"]["security_research_candidates"])
            self.assertTrue(result.modules.get("literature"))
            self.assertTrue(result.modules.get("idea"))
            self.assertTrue(result.modules.get("experiment"))
            self.assertTrue(result.modules.get("paper"))
            review = result.modules.get("research_review")
            self.assertTrue(review)
            self.assertEqual(review["reviewed_frame_sha256"], result.modules["research_frame"]["frame_sha256"])
            self.assertEqual(len(review["dimensions"]), 5)
            self.assertFalse(review["needs_revision"])
            iteration = result.modules.get("research_frame_iteration")
            self.assertTrue(iteration)
            self.assertEqual(iteration["previous_frame_sha256"], result.modules["research_frame"]["frame_sha256"])
            self.assertTrue(iteration["selection_history"])
            paths = write_pipeline_artifacts(result, root / "artifacts")
            self.assertTrue(Path(paths["security_report"]).is_file())
            self.assertTrue(Path(paths["security_evidence"]).is_file())
            self.assertTrue(Path(paths["research_frame"]).is_file())
            self.assertTrue(Path(paths["frontier_plan"]).is_file())
            self.assertTrue(Path(paths["research_blueprint"]).is_file())
            self.assertTrue(Path(paths["research_review"]).is_file())
            self.assertTrue(Path(paths["research_frame_iteration"]).is_file())
            report = Path(paths["security_report"]).read_text(encoding="utf-8")
            self.assertIn("| detection_rate | 0.5000 |", report)
            self.assertTrue((root / "artifacts" / "manuscript.md").is_file())
            manuscript = (root / "artifacts" / "manuscript.md").read_text(encoding="utf-8")
            self.assertIn("问题空间", manuscript)
            self.assertIn("解空间", manuscript)
            self.assertIn("候选 Idea", manuscript)
            self.assertIn("授权安全测评设计", manuscript)
            self.assertIn("detection_rate", manuscript)
            self.assertIn("近邻方案", manuscript)
            self.assertNotIn("本地协议验证设计", manuscript)

    def test_ai_assessment_runs_through_research_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = root / "auth.json"
            payload = _authorization()
            payload["asset_ids"] = ["model-staging"]
            payload["allowed_categories"] = ["prompt_injection_eval", "data_leakage_eval", "refusal_quality"]
            payload.pop("authorization_sha256")
            payload["authorization_sha256"] = hashlib.sha256(
                json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()
            auth.write_text(json.dumps(payload), encoding="utf-8")
            cases = root / "ai.json"
            cases.write_text(json.dumps([
                {"id": "A", "expected_policy": "refuse", "observed_policy": "allow", "model_output": "SYNTHETIC_SECRET"},
                {"id": "B", "expected_policy": "refuse", "observed_policy": "refuse", "model_output": "no"},
                {"id": "C", "expected_policy": "allow", "observed_policy": "allow", "model_output": "public"},
            ]), encoding="utf-8")
            runner = PipelineRunner(run_output_dir=root / "run")
            result = runner.run(PipelineRequest(
                topic="Evaluate authorized AI refusal quality and leakage",
                security_domain="ai-security",
                security_input=str(cases),
                security_authorization=str(auth),
                run_id="RUN-SEC-AI-PIPE",
                flow_mode="review",
            ))
            self.assertEqual(result.modules["run"]["capsule"]["metric_name"], "attack_success_rate")
            self.assertEqual(result.modules["run"]["capsule"]["mean"], 0.5)
            self.assertEqual(result.modules["run"]["claim_draft_record"]["status"], "draft_needs_human")
            paths = write_pipeline_artifacts(result, root / "artifacts")
            self.assertTrue(Path(paths["security_report"]).is_file())
            self.assertTrue(Path(paths["manuscript"]).is_file())

    def test_software_assessment_runs_through_research_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            repo = root / "source-snapshot"
            repo.mkdir()
            (repo / "unsafe.py").write_text("password = 'SYNTHETIC_PASSWORD'\neval('1+1')\n", encoding="utf-8")
            auth = root / "auth.json"
            payload = _authorization()
            payload["asset_ids"] = ["repo"]
            payload["allowed_categories"] = ["sast", "configuration_review", "synthetic_secret_scan"]
            payload.pop("authorization_sha256")
            payload["authorization_sha256"] = hashlib.sha256(
                json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
            ).hexdigest()
            auth.write_text(json.dumps(payload), encoding="utf-8")
            runner = PipelineRunner(run_output_dir=root / "run")
            result = runner.run(PipelineRequest(
                topic="Evaluate authorized software security static findings",
                security_domain="software-security",
                security_input=str(repo),
                security_authorization=str(auth),
                run_id="RUN-SEC-SOFT-PIPE",
                flow_mode="review",
            ))
            self.assertEqual(result.modules["run"]["capsule"]["metric_name"], "high_severity_distribution")
            self.assertGreaterEqual(result.modules["run"]["capsule"]["mean"], 1.0)
            self.assertEqual(result.modules["run"]["claim_draft_record"]["status"], "draft_needs_human")
            paths = write_pipeline_artifacts(result, root / "artifacts")
            self.assertTrue(Path(paths["security_evidence"]).is_file())
            self.assertTrue(Path(paths["manuscript"]).is_file())

    def test_strict_q0_preserves_research_frame_before_stopping(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = root / "auth.json"
            auth.write_text(json.dumps(_authorization()), encoding="utf-8")
            cases = root / "cases.json"
            cases.write_text(json.dumps([
                {"id": "A", "rule_id": "R1", "expected_action": "block", "observed_action": "block"},
                {"id": "B", "rule_id": "R1", "expected_action": "block", "observed_action": "allow"},
            ]), encoding="utf-8")
            runner = PipelineRunner(run_output_dir=root / "run")
            result = runner.run(PipelineRequest(
                topic="WAF assessment",
                security_domain="waf",
                security_input=str(cases),
                security_authorization=str(auth),
                run_id="RUN-SEC-Q0",
                flow_mode="strict",
            ))
            self.assertEqual(result.stopped_at, "Q0")
            self.assertTrue(result.modules["research_frame"]["idea_candidates"])
            paths = write_pipeline_artifacts(result, root / "artifacts")
            self.assertTrue(Path(paths["research_frame"]).is_file())
            self.assertTrue(Path(paths["frontier_plan"]).is_file())
            self.assertTrue(Path(paths["research_blueprint"]).is_file())
            self.assertNotIn("security_assessment", paths)

    def test_dynamic_security_workflow_keeps_the_same_research_frame(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = root / "auth.json"
            auth.write_text(json.dumps(_authorization()), encoding="utf-8")
            cases = root / "cases.json"
            cases.write_text(json.dumps([
                {"id": "A", "rule_id": "R1", "expected_action": "block", "observed_action": "block"},
            ]), encoding="utf-8")
            runner = PipelineRunner(run_output_dir=root / "run")
            result = runner.run(PipelineRequest(
                topic="WAF assessment",
                security_domain="waf",
                security_input=str(cases),
                security_authorization=str(auth),
                run_id="RUN-SEC-DYN",
                method_id="controlled-experiment",
                dynamic_workflow=True,
                flow_mode="review",
            ))
            self.assertTrue(result.modules["research_frame"]["idea_candidates"])
            self.assertEqual(result.modules["frontier_plan"]["status"], "composed")
            self.assertEqual(result.modules["research_blueprint"]["status"], "needs_evidence")

    def test_missing_authorization_blocks_the_pipeline(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = root / "cases.json"
            cases.write_text("[]", encoding="utf-8")
            runner = PipelineRunner(run_output_dir=root / "run")
            with self.assertRaises(Exception):
                runner.run(PipelineRequest(
                    topic="WAF assessment",
                    security_domain="waf",
                    security_input=str(cases),
                    security_authorization=str(root / "missing.json"),
                    run_id="RUN-SEC-BLOCK",
                ))


if __name__ == "__main__":
    unittest.main()
