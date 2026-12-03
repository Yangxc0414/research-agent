"""Tests for the advisory frontier radar and composition compiler."""

import copy
import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from research_agent import cli
from research_agent.frontier_radar import FrontierError, compile_frontier_plan


def technical_payload():
    path = Path(__file__).resolve().parents[1] / "demo" / "autoresearch" / "ledger.json"
    return json.loads(path.read_text(encoding="utf-8"))


def signal(signal_id, source_id, source_type, concept="agent security", year=2026, fixture=False):
    digest = hashlib_sha(signal_id + source_id + source_type)
    return {
        "id": signal_id,
        "year": year,
        "title": "Frontier report on agent security",
        "source_id": source_id,
        "source_type": source_type,
        "source_sha256": digest,
        "evidence_ref": "REF-" + signal_id,
        "keywords": ["agent", "security"],
        "concepts": [concept],
        "fixture": fixture,
    }


def hashlib_sha(value):
    import hashlib
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def payload():
    return {
        "year": 2026,
        "keywords": ["agent", "security"],
        "domain": "software_security",
        "signals": [
            signal("S1", "paper-1", "paper"),
            signal("S2", "report-1", "technical_report"),
        ],
        "problems": [{
            "id": "P1",
            "statement": "Agent tool permission boundaries lack reproducible evaluation.",
            "domain": "software_security",
            "keywords": ["agent", "permission"],
            "evidence_refs": ["REF-P1-A", "REF-P1-B"],
            "method_candidates": ["controlled-experiment"],
        }],
        "composition_links": [{
            "concept": "agent security",
            "problem_id": "P1",
            "mechanism": "Compare tool decisions against a declared permission policy.",
            "expected_observation": "Independent reviewers agree on decisions outside the permitted policy.",
            "signal_ref": "REF-S1",
            "problem_ref": "REF-P1-A",
        }],
        "existing_solutions": [{
            "id": "SOL1",
            "concepts": ["agent security"],
            "evidence_refs": ["REF-SOL1"],
        }],
        "saturation_evidence_complete": True,
        "claim_strength": "association",
    }


class FrontierRadarTest(unittest.TestCase):
    def test_demo_ledger_keeps_combination_rejection_and_missing_evidence_visible(self):
        data = technical_payload()
        plan = compile_frontier_plan(data)
        self.assertEqual(plan, compile_frontier_plan(copy.deepcopy(data)))
        self.assertEqual(plan["schema_version"], "0.3")
        self.assertTrue(plan["fixture_mode"])
        self.assertEqual(len(plan["review"]["signals"]), 2)
        self.assertEqual(len(plan["review"]["problems"]), 2)
        self.assertEqual([item["status"] for item in plan["review"]["technical_combinations"]], [
            "ready_for_method_review", "nearest_work_covers", "needs_nearest_work",
        ])
        self.assertEqual(len(plan["candidates"]), 1)
        candidate = plan["candidates"][0]
        self.assertEqual(candidate["technical_combination"]["proposal_id"], "按需补历史样例")
        self.assertEqual(candidate["method_id"], "benchmark-evaluation")
        self.assertEqual(len(candidate["frontier_signal_refs"]), 2)

    def test_combination_needs_both_references_in_the_active_signal_scope(self):
        data = technical_payload()
        data["signals"][1]["year"] = 2025
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["candidates"], [])
        self.assertEqual([item["status"] for item in plan["review"]["technical_combinations"]],
                         ["missing_scoped_signal"] * 3)

    def test_combination_rejects_a_wrong_component_ref_or_missing_handoff_and_baselines(self):
        data = technical_payload()
        option = data["technical_combinations"][0]
        mutations = [
            (option["components"][1], "signal_ref", option["components"][0]["signal_ref"]),
            (option["components"][1], "handoff", ""),
            (option, "baselines", ["same", "same"]),
        ]
        for target, key, invalid in mutations:
            with self.subTest(key=key):
                valid = target[key]
                target[key] = invalid
                with self.assertRaisesRegex(FrontierError, key):
                    compile_frontier_plan(data)
                target[key] = valid

    def test_technical_combination_still_requires_a_method_for_claim_strength(self):
        data = technical_payload()
        data["claim_strength"] = "causal"
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["review"]["technical_combinations"][0]["status"], "ready_for_method_review")
        self.assertEqual(plan["refusal"]["reason"], "no_method_for_claim_strength")

    def test_composes_a_method_bound_candidate_with_writing_contract(self):
        plan = compile_frontier_plan(payload())
        self.assertEqual(plan["status"], "composed")
        self.assertEqual(len(plan["candidates"]), 1)
        candidate = plan["candidates"][0]
        self.assertEqual(plan["schema_version"], "0.2")
        self.assertEqual(candidate["composition_link"], payload()["composition_links"][0])
        self.assertEqual(candidate["frontier_signal_refs"], ["REF-S1", "REF-S2"])
        self.assertEqual(candidate["problem_evidence_refs"], ["REF-P1-A", "REF-P1-B"])
        self.assertNotIn("evidence_refs", candidate)
        self.assertEqual(candidate["method_id"], "controlled-experiment")
        self.assertEqual(candidate["required_evidence"]["canonical_evidence_form"], "ea_rerun")
        self.assertIn("hypothesis-before-data", candidate["required_evidence"]["required_provenance"])
        self.assertEqual(candidate["required_evidence"]["flip_test"]["rule"], "statistical")
        self.assertIn("module_maps_to_challenge", candidate["writing_contract"]["method"])
        self.assertEqual(len(plan["plan_sha256"]), 64)
        for forbidden in ("claim", "claim_id", "signature", "verdict", "ea"):
            self.assertNotIn(forbidden, plan)
            self.assertNotIn(forbidden, candidate)

    def test_old_request_preserves_assessments_and_refuses_implicit_composition(self):
        data = payload()
        del data["composition_links"]
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["assessments"][0]["status"], "opportunity_candidate")
        self.assertEqual(plan["candidates"], [])
        self.assertEqual(plan["refusal"]["reason"], "missing_composition_links")

    def test_more_heat_neither_creates_an_unlinked_candidate_nor_raises_its_score(self):
        data = payload()
        baseline = compile_frontier_plan(data)
        data["signals"] += [
            signal("S3", "news-1", "news"),
            signal("S4", "paper-2", "paper", "repository automation"),
            signal("S5", "report-2", "technical_report", "repository automation"),
        ]
        other_problem = dict(data["problems"][0], id="P2")
        data["problems"].append(other_problem)
        plan = compile_frontier_plan(data)
        self.assertGreater(plan["assessments"][0]["heat_score"], baseline["assessments"][0]["heat_score"])
        self.assertEqual(plan["assessments"][1]["status"], "opportunity_candidate")
        self.assertEqual(len(plan["candidates"]), 1)
        self.assertEqual(plan["candidates"][0]["problem_id"], "P1")
        self.assertEqual(plan["candidates"][0]["score"], baseline["candidates"][0]["score"])

    def test_composition_link_checks_both_ledger_references(self):
        for field, value in (("signal_ref", "REF-P1-A"), ("problem_ref", "REF-S1")):
            with self.subTest(field=field):
                data = payload()
                data["composition_links"][0][field] = value
                with self.assertRaisesRegex(FrontierError, field):
                    compile_frontier_plan(data)

    def test_composition_link_requires_mechanism_and_prediction(self):
        for field in ("mechanism", "expected_observation"):
            with self.subTest(field=field):
                data = payload()
                del data["composition_links"][0][field]
                with self.assertRaisesRegex(FrontierError, field):
                    compile_frontier_plan(data)

    def test_composition_link_signal_must_be_in_scope_for_the_run(self):
        data = payload()
        data["signals"][0]["year"] = 2025
        data["signals"].append(signal("S3", "paper-2", "paper"))
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["assessments"][0]["status"], "opportunity_candidate")
        self.assertEqual(plan["refusal"]["reason"], "no_qualified_composition")

    def test_method_allowlist_preserves_registry_ids(self):
        data = payload()
        data["allowed_methods"] = ["controlled-experiment"]
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["candidates"][0]["method_id"], "controlled-experiment")

    def test_common_dispatch_matches_compiler_without_writing_project(self):
        from research_agent.framework_api import ResearchAgentAPI, ResearchAgentAPIError

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            api = ResearchAgentAPI(root)
            data = payload()
            call = api.call_tool("research_frontier_plan", {"payload": data})
            self.assertEqual(call["result"], compile_frontier_plan(data))
            with self.assertRaisesRegex(ResearchAgentAPIError, "four-digit"):
                api.call_tool("research_frontier_plan", {"payload": dict(data, year=0)})
            self.assertEqual(list(root.iterdir()), [])

    def test_duplicate_mentions_from_one_source_are_not_independent(self):
        data = payload()
        data["signals"][1]["source_id"] = data["signals"][0]["source_id"]
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["assessments"][0]["independent_sources"], 1)
        self.assertEqual(plan["assessments"][0]["status"], "insufficient_evidence")

    def test_incomplete_competition_ledger_never_claims_blue_ocean(self):
        data = payload()
        data["saturation_evidence_complete"] = False
        data["existing_solutions"] = []
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["reason"], "no_verified_frontier_opportunity")
        self.assertIn("incomplete", plan["assessments"][0]["reasons"][0])

    def test_year_and_keywords_filter_signals(self):
        data = payload()
        data["signals"][0]["year"] = 2025
        data["signals"][1]["keywords"] = ["compiler"]
        data["signals"][1]["concepts"] = ["compiler optimization"]
        data["signals"][1]["title"] = "Compiler optimization report"
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["reason"], "insufficient_evidence")

    def test_saturated_concept_is_not_composed(self):
        data = payload()
        data["existing_solutions"] = [
            {"id": "SOL%d" % index, "concepts": ["agent security"], "evidence_refs": ["REF-SOL%d" % index]}
            for index in range(5)
        ]
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["assessments"][0]["status"], "saturated")
        self.assertEqual(plan["refusal"]["reason"], "no_verified_frontier_opportunity")

    def test_method_must_license_the_target_claim_strength(self):
        data = payload()
        data["claim_strength"] = "performance"
        data["problems"][0]["method_candidates"] = ["survey"]
        plan = compile_frontier_plan(data)
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["reason"], "no_method_for_claim_strength")

    def test_fixture_mode_is_explicit_and_deterministic(self):
        data = payload()
        data["signals"][0]["fixture"] = True
        first = compile_frontier_plan(data)
        second = compile_frontier_plan(copy.deepcopy(data))
        self.assertTrue(first["fixture_mode"])
        self.assertEqual(first, second)

    def test_bad_source_hash_fails_loudly(self):
        data = payload()
        data["signals"][0]["source_sha256"] = "not-a-hash"
        with self.assertRaises(FrontierError):
            compile_frontier_plan(data)

    def test_cli_plan_reads_ledger_and_writes_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "frontier.json"
            output = Path(tmp) / "plan.json"
            source.write_text(json.dumps(payload()), encoding="utf-8")
            buffer = io.StringIO()
            errors = io.StringIO()
            with redirect_stdout(buffer), redirect_stderr(errors):
                code = cli.main(["frontier", "plan", "--input", str(source), "--output", str(output)])
            self.assertEqual(code, 0)
            plan = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(plan["status"], "composed")
            self.assertIn("wrote", errors.getvalue())


if __name__ == "__main__":
    unittest.main()
