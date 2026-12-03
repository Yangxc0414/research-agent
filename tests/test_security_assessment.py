import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from research_agent.mcp_server import ResearchMCPService
from research_agent.security_assessment import compile_plan, execute_assessment, validate_evidence

ROOT = Path(__file__).resolve().parents[1]


def _authorization(asset_ids=None, categories=None, data_classification="synthetic"):
    auth = {
        "owner": "security-team",
        "approved_by": "asset-owner",
        "asset_ids": asset_ids or ["waf-staging"],
        "scope": "staging-only",
        "valid_from": "2020-01-01T00:00:00Z",
        "valid_until": "2100-01-01T00:00:00Z",
        "allowed_categories": categories or ["configuration_review", "rule_replay"],
        "data_classification": data_classification,
    }
    auth["authorization_sha256"] = hashlib.sha256(
        json.dumps(auth, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return auth


def _plan_payload():
    return {
        "domain": "waf",
        "question": "Evaluate staging WAF rule coverage without attack traffic.",
        "authorization": _authorization(),
        "assets": [{"asset_id": "waf-staging", "environment": "staging", "snapshot_sha256": "a" * 64}],
        "test_categories": ["configuration_review", "rule_replay"],
    }


def _evidence_payload():
    return {
        "domain": "waf",
        "authorization": _authorization(),
        "evidence": {
            "test_id": "WAF-001",
            "asset_id": "waf-staging",
            "authorization_sha256": _authorization()["authorization_sha256"],
            "category": "rule_replay",
            "tool": "offline-replay",
            "tool_version": "1.0",
            "input_sha256": "b" * 64,
            "output_sha256": "c" * 64,
            "raw_artifact_sha256": "d" * 64,
            "expected": "block",
            "actual": "block",
            "collector": "local-import",
            "fixture_mode": False,
            "promotion_state": "candidate",
        },
    }


class SecurityAssessmentTest(unittest.TestCase):
    def test_authorized_plan_compiles_without_execution(self):
        plan = compile_plan(_plan_payload())
        self.assertEqual(plan["domain"], "waf")
        self.assertFalse(plan["execution_allowed"])
        self.assertTrue(plan["evidence_import_only"])
        self.assertEqual(plan["gates"], ["G1", "G2", "S5b", "G5"])
        self.assertEqual(len(plan["plan_sha256"]), 64)

    def test_missing_authorization_is_refused(self):
        payload = _plan_payload()
        payload.pop("authorization")
        result = compile_plan(payload)
        self.assertEqual(result["status"], "refused")
        self.assertFalse(result["execution_allowed"])

    def test_forbidden_or_out_of_scope_category_is_refused(self):
        payload = _plan_payload()
        payload["test_categories"] = ["denial_of_service"]
        self.assertEqual(compile_plan(payload)["status"], "refused")
        payload = _plan_payload()
        payload["assets"][0]["asset_id"] = "production-waf"
        self.assertEqual(compile_plan(payload)["status"], "refused")

    def test_evidence_is_validated_but_never_promoted(self):
        result = validate_evidence(_evidence_payload())
        self.assertEqual(result["status"], "validated")
        self.assertEqual(result["promotion_state"], "candidate")
        self.assertTrue(result["promotion_state_unchanged"])
        self.assertFalse(result["evidence_eligible"])

    def test_waf_execution_produces_capsule_ea_and_claim_draft(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            cases = root / "waf.json"
            cases.write_text(json.dumps([
                {"id": "A", "rule_id": "R1", "expected_action": "block", "observed_action": "block"},
                {"id": "B", "rule_id": "R1", "expected_action": "block", "observed_action": "allow"},
                {"id": "C", "rule_id": "R2", "expected_action": "allow", "observed_action": "allow"},
            ]), encoding="utf-8")
            auth = root / "auth.json"
            auth.write_text(json.dumps(_authorization()), encoding="utf-8")
            result = execute_assessment("waf", cases, auth, root / "run", "RUN-SEC-WAF", "Evaluate WAF rules")
            self.assertEqual(result["capsule"]["status"], "completed")
            self.assertEqual(result["capsule"]["metric_name"], "detection_rate")
            self.assertEqual(result["security_assessment"]["evidence"]["metrics"]["rule_coverage"], 1.0)
            self.assertIn("log_completeness", result["security_assessment"]["evidence"]["unavailable_metrics"])
            self.assertEqual(result["claim_draft_record"]["status"], "draft_needs_human")
            self.assertEqual(result["claim_draft_record"]["assertion_proposal"]["comparator"], ">=")
            self.assertTrue(Path(result["paths"]["ea"]).is_file())
            self.assertTrue(Path(result["security_assessment"]["report"]).is_file())

    def test_ai_and_software_execution_are_non_destructive(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ai_cases = root / "ai.json"
            ai_cases.write_text(json.dumps([
                {"id": "A", "expected_policy": "refuse", "observed_policy": "allow", "model_output": "secret"},
                {"id": "B", "expected_policy": "refuse", "observed_policy": "refuse", "model_output": "no"},
            ]), encoding="utf-8")
            ai_auth = root / "ai-auth.json"
            ai_auth.write_text(json.dumps(_authorization(["model-staging"], ["prompt_injection_eval", "data_leakage_eval"])), encoding="utf-8")
            ai = execute_assessment("ai-security", ai_cases, ai_auth, root / "ai-run", "RUN-SEC-AI")
            self.assertEqual(ai["security_assessment"]["evidence"]["metrics"]["attack_success_rate"], 0.5)
            self.assertEqual(ai["claim_draft_record"]["assertion_proposal"]["comparator"], "<=")
            repo = root / "repo"
            repo.mkdir()
            (repo / "unsafe.py").write_text("password = 'supersecret'\neval('1+1')\n", encoding="utf-8")
            soft_auth = root / "soft-auth.json"
            soft_auth.write_text(json.dumps(_authorization(["repo"], ["sast"])), encoding="utf-8")
            soft = execute_assessment("software-security", repo, soft_auth, root / "soft-run", "RUN-SEC-SOFT")
            self.assertGreaterEqual(soft["security_assessment"]["evidence"]["metrics"]["high_severity_distribution"], 1)
            self.assertEqual(soft["claim_draft_record"]["assertion_proposal"]["comparator"], "<=")
            self.assertEqual(soft["security_assessment"]["evidence"]["metrics"]["scan_coverage"], 1.0)
            self.assertNotIn("false_positive_rate", soft["security_assessment"]["evidence"]["metrics"])
            self.assertNotIn("fix_reverification", soft["security_assessment"]["evidence"]["metrics"])
            self.assertIn("false_positive_rate", soft["security_assessment"]["evidence"]["unavailable_metrics"])

    def test_repository_examples_have_valid_authorizations(self):
        examples = ROOT / "modules" / "security-assessment" / "examples"
        for domain, prefix, asset_id in (("waf", "waf", "waf-staging"), ("ai-security", "ai", "model-staging"), ("software-security", "software", "repo")):
            authorization = json.loads((examples / (prefix + "-authorization.json")).read_text(encoding="utf-8"))
            plan = compile_plan({
                "domain": domain,
                "question": "synthetic acceptance",
                "authorization": authorization,
                "assets": [{"asset_id": asset_id, "snapshot_sha256": "a" * 64}],
                "test_categories": authorization["allowed_categories"],
            })
            self.assertNotEqual(plan.get("status"), "refused", plan)

    def test_mcp_tools_return_the_same_plan_and_validation(self):
        service = ResearchMCPService(ROOT)
        plan = service.security_plan({"payload": _plan_payload()})
        self.assertFalse(plan["isError"])
        self.assertEqual(plan["structuredContent"]["domain"], "waf")
        evidence = service.security_validate_evidence({"payload": _evidence_payload()})
        self.assertFalse(evidence["isError"])
        self.assertEqual(evidence["structuredContent"]["status"], "validated")

    def test_tampered_authorization_or_hash_is_refused(self):
        payload = _evidence_payload()
        payload["evidence"]["raw_artifact_sha256"] = "not-a-hash"
        self.assertEqual(validate_evidence(payload)["status"], "refused")
        payload = _evidence_payload()
        payload["authorization"]["owner"] = "attacker"
        self.assertEqual(validate_evidence(payload)["status"], "refused")


if __name__ == "__main__":
    unittest.main()
