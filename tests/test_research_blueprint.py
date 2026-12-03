import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from research_agent.cli import build_parser
from research_agent.frontier_radar import compile_frontier_plan
from research_agent.mcp_server import ResearchMCPService
from research_agent.research_blueprint import (
    BlueprintError,
    compile_blueprint,
    validate_blueprint,
)

ROOT = Path(__file__).resolve().parents[1]


class ResearchBlueprintTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ledger = json.loads((ROOT / "demo" / "autoresearch" / "ledger.json").read_text(encoding="utf-8"))
        cls.candidate_id = compile_frontier_plan(cls.ledger)["candidates"][0]["candidate_id"]

    def payload(self):
        return {
            "frontier_ledger": self.ledger,
            "candidate_id": self.candidate_id,
            "brief": {
                "question": "Can existing test changes protect the targeted fix?",
                "claim_strength": "performance",
                "domain": "software engineering",
            },
            "budget": 10,
        }

    def ready_payload(self):
        payload = self.payload()
        payload["evidence_ledger"] = {
            "forms": {"ea_rerun": 1},
            "independent_units": {"ea_rerun": 1},
            "instances": {"ea_rerun": 1},
            "provenance": [],
        }
        payload["allowed_steps"] = ["benchmark_iterative_run"]
        return payload

    def test_candidate_selection_is_explicit(self):
        payload = self.payload()
        payload.pop("candidate_id")
        with self.assertRaises(BlueprintError):
            compile_blueprint(payload)

    def test_unknown_candidate_is_refused_with_available_ids(self):
        payload = self.payload()
        payload["candidate_id"] = "FRC-NOT-FOUND"
        result = compile_blueprint(payload)
        self.assertEqual(result["status"], "refused")
        self.assertEqual(result["refusal"]["reason"], "candidate_not_found")
        self.assertIn(self.candidate_id, result["refusal"]["available_candidate_ids"])

    def test_missing_evidence_is_not_ready(self):
        result = compile_blueprint(self.payload())
        self.assertEqual(result["status"], "needs_evidence")
        self.assertTrue(result["gaps"])
        self.assertFalse(result["efficacy_plan"].get("decision_ready", False))

    def test_authorized_evidence_path_is_ready_for_human_g1(self):
        result = compile_blueprint(self.ready_payload())
        self.assertEqual(result["status"], "ready_for_g1")
        self.assertEqual(result["gaps"], [])
        self.assertTrue(result["efficacy_plan"]["decision_ready"])
        self.assertEqual(result["review_scope"]["pre_g1"]["mode"], "composition_only")
        self.assertEqual(result["review_scope"]["post_g2"]["mode"], "frozen")
        self.assertEqual(result["writing_contract"]["research_question_id"], "RQ-" + self.candidate_id)
        self.assertEqual(result["writing_contract"]["challenge_id"], "P-01")
        self.assertTrue(result["composition_search_space"]["hard_filters"])
        self.assertEqual(validate_blueprint(result)["ok"], True)

    def test_blueprint_hash_changes_with_evidence(self):
        first = compile_blueprint(self.ready_payload())
        second = compile_blueprint(self.payload())
        self.assertNotEqual(first["blueprint_sha256"], second["blueprint_sha256"])
        self.assertNotEqual(first["efficacy_plan_sha256"], second["efficacy_plan_sha256"])

    def test_blueprint_and_frontier_hashes_survive_json_round_trip(self):
        result = compile_blueprint(self.ready_payload())
        javascript_round_trip = lambda value: json.loads(
            json.dumps(value, ensure_ascii=False),
            parse_float=lambda text: int(float(text)) if float(text).is_integer() else float(text),
        )
        result_json = javascript_round_trip(result)
        self.assertEqual(validate_blueprint(result_json)["ok"], True)
        self.assertEqual(result_json["frontier_plan_sha256"], result["frontier_plan_sha256"])
        self.assertEqual(result_json["frontier_plan"]["plan_sha256"], result["frontier_plan"]["plan_sha256"])
        from research_agent.runtime.frontier_selection import prepare_frontier_selection

        selected = prepare_frontier_selection({
            "frontier_candidate": {
                "candidate_id": result_json["candidate_id"],
                "plan_sha256": result_json["frontier_plan_sha256"],
                "ledger": self.ledger,
                "blueprint": result_json,
            }
        })
        self.assertEqual(selected["selection"]["candidate_id"], result_json["candidate_id"])

    def test_tampered_blueprint_fails_validation(self):
        result = compile_blueprint(self.ready_payload())
        result["candidate"]["score"] = 0.0
        validation = validate_blueprint(result)
        self.assertFalse(validation["ok"])
        self.assertTrue(validation["errors"])

    def test_cli_and_mcp_return_the_same_blueprint(self):
        with tempfile.TemporaryDirectory() as tmp:
            input_path = Path(tmp) / "blueprint-input.json"
            input_path.write_text(json.dumps(self.ready_payload(), ensure_ascii=False), encoding="utf-8")
            args = build_parser().parse_args([
                "blueprint", "compile", "--input", str(input_path),
            ])
            buffer = io.StringIO()
            with redirect_stdout(buffer):
                code = args.func(args)
            cli_payload = json.loads(buffer.getvalue())
            mcp_result = ResearchMCPService(ROOT).blueprint({
                "payload": self.ready_payload(),
                "action": "compile",
            })
            self.assertFalse(mcp_result["isError"])
            mcp_payload = mcp_result["structuredContent"]
            self.assertEqual(code, 0)
            self.assertEqual(cli_payload["status"], mcp_payload["status"])
            self.assertEqual(cli_payload["blueprint_sha256"], mcp_payload["blueprint_sha256"])
            self.assertEqual(cli_payload["provenance"], mcp_payload["provenance"])

    def test_api_assisted_evidence_generation_is_planned_not_promoted(self):
        result = compile_blueprint(self.ready_payload())
        plan = result["evidence_generation_plan"]
        self.assertEqual(plan["status"], "planned")
        self.assertEqual(plan["authorized_steps"], ["benchmark_iterative_run"])
        step = next(item for item in plan["steps"] if item["step_id"] == "benchmark_iterative_run")
        self.assertEqual(step["acquisition_mode"], "approved_local_execution")
        self.assertEqual({item["stage"] for item in step["api_assistance"]}, {"design_review", "result_interpretation"})
        self.assertTrue(all(item["evidence_eligible"] is False for item in step["api_assistance"]))
        self.assertFalse(step["evidence_eligible"])
        self.assertIn("disabled during blueprint compilation", plan["api_policy"]["network"])
        self.assertEqual(validate_blueprint(result)["ok"], True)

    def security_assessment_payload(self):
        auth = {
            "owner": "security-team",
            "approved_by": "asset-owner",
            "asset_ids": ["scanner-target"],
            "scope": "synthetic-repository",
            "valid_from": "2020-01-01T00:00:00Z",
            "valid_until": "2100-01-01T00:00:00Z",
            "allowed_categories": ["sast", "sca"],
            "data_classification": "synthetic",
        }
        auth["authorization_sha256"] = hashlib.sha256(
            json.dumps(auth, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        return {
            "domain": "software-security",
            "question": "Evaluate scanner coverage on a synthetic repository.",
            "authorization": auth,
            "assets": [{"asset_id": "scanner-target", "environment": "local", "snapshot_sha256": "a" * 64}],
            "test_categories": ["sast", "sca"],
        }

    def test_security_assessment_plan_is_bound_without_execution(self):
        payload = self.ready_payload()
        payload["security_assessment"] = self.security_assessment_payload()
        result = compile_blueprint(payload)
        self.assertEqual(result["status"], "ready_for_g1")
        self.assertFalse(result["security_assessment_plan"]["execution_allowed"])
        self.assertEqual(len(result["security_assessment_plan_sha256"]), 64)
        self.assertEqual(
            result["writing_contract"]["security_assessment_plan_sha256"],
            result["security_assessment_plan_sha256"],
        )
        self.assertTrue(validate_blueprint(result)["ok"])

    def test_security_assessment_without_authorization_is_refused(self):
        payload = self.ready_payload()
        security = self.security_assessment_payload()
        security.pop("authorization")
        payload["security_assessment"] = security
        result = compile_blueprint(payload)
        self.assertEqual(result["status"], "refused")
        self.assertEqual(result["refusal"]["reason"], "security_assessment_refused")

    def test_all_subplans_are_bound(self):
        result = compile_blueprint(self.ready_payload())
        for key in (
            "frontier_plan_sha256",
            "efficacy_plan_sha256",
            "orchestration_plan_sha256",
            "workflow_plan_sha256",
            "evidence_generation_plan_sha256",
            "writing_contract_sha256",
        ):
            self.assertEqual(len(result[key]), 64)
        self.assertEqual(result["workflow_plan"]["method"], "benchmark-evaluation")
        self.assertEqual(result["orchestration_plan"]["method"], "benchmark-evaluation")


if __name__ == "__main__":
    unittest.main()
