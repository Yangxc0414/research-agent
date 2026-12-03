"""Tests for method-bound efficacy contracts and generic advisory wiring."""

import json
import unittest

from research_agent.efficacy_compiler import (
    CLAIM_STRENGTHS,
    EVIDENCE_FORMS,
    INFERENCE_RULES,
    METHOD_CONTRACTS,
    METHOD_STEPS,
    CompileError,
    compile_plan,
    validate_plan,
)


class EfficacyCompilerTest(unittest.TestCase):
    def test_registries_are_closed_and_cover_the_declared_methods(self):
        self.assertEqual(len(EVIDENCE_FORMS), 7)
        self.assertEqual(len(INFERENCE_RULES), 6)
        self.assertEqual(len(CLAIM_STRENGTHS), 6)
        self.assertEqual(len(METHOD_CONTRACTS), 10)
        self.assertTrue(all(len(step["consumes"]) <= 2 for step in METHOD_STEPS))
        for contract in METHOD_CONTRACTS.values():
            self.assertTrue(contract["licenses"])
            self.assertTrue(set(contract["licenses"]) <= set(CLAIM_STRENGTHS))
            self.assertTrue(contract["independence_key"])
            self.assertTrue(contract["scope_reason"])

    def test_performance_with_rerun_is_compiled_with_a_flip_test(self):
        plan = compile_plan(
            {"question": "方法 A 是否在 held-out 上显著优于基线？", "claim_strength": "performance"},
            {"ea_rerun": 1}, budget=10,
        )
        self.assertEqual(plan["status"], "compiled")
        self.assertEqual(plan["inference"]["rule"], "statistical")
        self.assertEqual(plan["falsification"]["rule"], "statistical")
        self.assertTrue(plan["falsification"]["affordable_within_budget"])
        self.assertTrue(validate_plan(plan)["ok"])

    def test_span_only_cannot_license_performance_and_must_refuse(self):
        plan = compile_plan(
            {"question": "方法 A 是否更好？", "claim_strength": "performance"},
            {"span": 5}, budget=10,
        )
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["reason"], "insufficient_independent_units")
        self.assertIn("ea_rerun", plan["refusal"]["missing_evidence_forms"])
        self.assertIsNone(plan["falsification"])
        self.assertTrue(validate_plan(plan)["ok"])

    def test_wiring_order_comes_from_ports_not_from_a_fixed_stage_list(self):
        plan = compile_plan(
            {"question": "是否存在反例？", "claim_strength": "association"},
            {"span": 2}, budget=10,
        )
        self.assertEqual(plan["status"], "compiled")
        self.assertEqual(plan["inference"]["rule"], "thematic-synthesis")
        self.assertEqual([step["id"] for step in plan["steps"]], [])
        self.assertEqual(plan["held_evidence"]["span"], 2)

    def test_authorised_step_can_produce_the_licensing_evidence(self):
        plan = compile_plan(
            {"question": "性能？", "claim_strength": "performance"},
            {}, budget=20, allowed_steps=["controlled_run"],
        )
        self.assertEqual(plan["status"], "compiled")
        self.assertEqual([step["id"] for step in plan["steps"]], ["controlled_run"])
        self.assertTrue(validate_plan(plan)["ok"])

    def test_low_budget_marks_flip_test_unaffordable_without_hiding_it(self):
        plan = compile_plan({"claim_strength": "performance"}, {"ea_rerun": 1}, budget=1)
        self.assertEqual(plan["status"], "compiled")
        self.assertFalse(plan["falsification"]["affordable_within_budget"])
        self.assertFalse(plan["decision_ready"])
        self.assertTrue(any("not decision-ready" in note for note in plan["notes"]))
        self.assertTrue(validate_plan(plan)["ok"])

    def test_validate_rejects_tampered_plans(self):
        plan = compile_plan({"claim_strength": "performance"}, {"ea_rerun": 1})
        tampered = json.loads(json.dumps(plan))
        tampered["steps"] = [{"id": "literature_scan", "order": 1}]
        self.assertFalse(validate_plan(tampered)["ok"])
        tampered = json.loads(json.dumps(plan))
        tampered["falsification"] = None
        self.assertFalse(validate_plan(tampered)["ok"])
        tampered = json.loads(json.dumps(plan))
        tampered["claim"] = "A is better"
        self.assertFalse(validate_plan(tampered)["ok"])

    def test_bad_inputs_fail_loudly(self):
        with self.assertRaises(CompileError):
            compile_plan({"claim_strength": "vibes"})
        with self.assertRaises(CompileError):
            compile_plan({"claim_strength": "existence"}, {"unknown_form": 1})
        with self.assertRaises(CompileError):
            compile_plan({"claim_strength": "existence"}, budget=-1)
        with self.assertRaises(CompileError):
            compile_plan({"claim_strength": "association", "method_id": "unknown"})


class MethodBoundEfficacyTest(unittest.TestCase):
    def test_repository_causal_claim_is_refused_even_with_many_observations(self):
        plan = compile_plan(
            {"claim_strength": "causal", "method_id": "repository-mining"},
            {"forms": {"repo_observation": 20}, "independent_units": {"repo_observation": 3}, "provenance": ["fixed-snapshot", "no-causal-claim"]},
        )
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["reason"], "method_scope_violation")
        self.assertNotIn("causal", plan["refusal"]["allowed_strengths"])

    def test_repository_association_counts_repositories_not_raw_records(self):
        ledger = {
            "forms": {"repo_observation": 100},
            "independent_units": {"repo_observation": 1},
            "provenance": ["fixed-snapshot", "no-causal-claim"],
        }
        plan = compile_plan({"claim_strength": "association", "method_id": "repository-mining"}, ledger)
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["reason"], "insufficient_independent_units")
        ledger["independent_units"]["repo_observation"] = 2
        plan = compile_plan({"claim_strength": "association", "method_id": "repository-mining"}, ledger)
        self.assertEqual(plan["status"], "compiled")
        self.assertEqual(plan["inference"]["rule"], "observational-statistical")
        self.assertEqual(plan["independence"]["unit"], "per-repository-record")
        self.assertTrue(validate_plan(plan)["ok"])

    def test_controlled_performance_requires_pre_data_and_frozen_provenance(self):
        ledger = {"forms": {"ea_rerun": 1}, "independent_units": {"ea_rerun": 1}}
        plan = compile_plan({"claim_strength": "performance", "method_id": "controlled-experiment"}, ledger)
        self.assertEqual(plan["refusal"]["reason"], "missing_provenance")
        self.assertIn("hypothesis-before-data", plan["refusal"]["missing_provenance"])
        ledger["provenance"] = ["hypothesis-before-data"]
        plan = compile_plan(
            {"claim_strength": "performance", "method_id": "controlled-experiment"},
            ledger, allowed_steps=["controlled_run"],
        )
        self.assertEqual(plan["status"], "compiled")
        self.assertEqual(plan["terminal_mode"], "empirical_claim")
        self.assertTrue(validate_plan(plan)["ok"])

    def test_authorised_run_does_not_invent_a_pre_data_hypothesis(self):
        plan = compile_plan(
            {"claim_strength": "performance", "method_id": "controlled-experiment"},
            {}, allowed_steps=["controlled_run"],
        )
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["missing_provenance"], ["hypothesis-before-data"])

    def test_quasi_experimental_causality_requires_identification_and_sensitivity(self):
        ledger = {
            "forms": {"grouped_measurement": 4},
            "independent_units": {"grouped_measurement": 2},
            "provenance": ["identification-strategy"],
        }
        plan = compile_plan({"claim_strength": "causal", "method_id": "quasi-experiment"}, ledger)
        self.assertEqual(plan["refusal"]["reason"], "missing_provenance")
        self.assertIn("sensitivity-analysis", plan["refusal"]["missing_provenance"])
        ledger["provenance"].append("sensitivity-analysis")
        plan = compile_plan({"claim_strength": "causal", "method_id": "quasi-experiment"}, ledger)
        self.assertEqual(plan["status"], "compiled")
        self.assertEqual(plan["method_contract"]["purpose"], "estimate_effect")
        self.assertTrue(validate_plan(plan)["ok"])

    def test_survey_cannot_promote_sample_association_to_causality(self):
        plan = compile_plan(
            {"claim_strength": "causal", "method_id": "survey"},
            {"forms": {"response_dataset": 500}, "independent_units": {"response_dataset": 500}, "provenance": ["sampling-frame", "response-rate"]},
        )
        self.assertEqual(plan["refusal"]["reason"], "method_scope_violation")
        self.assertIn("样本内", plan["refusal"]["scope_reason"])

    def test_case_mechanism_requires_a_disconfirming_case_search(self):
        ledger = {
            "forms": {"case_record": 2},
            "independent_units": {"case_record": 2},
            "provenance": ["evidence-before-hypothesis", "triangulation", "chain-of-evidence"],
        }
        plan = compile_plan({"claim_strength": "mechanism", "method_id": "case-study"}, ledger)
        self.assertEqual(plan["refusal"]["reason"], "missing_provenance")
        self.assertIn("disconfirming-case-search", plan["refusal"]["missing_provenance"])
        ledger["provenance"].append("disconfirming-case-search")
        plan = compile_plan({"claim_strength": "mechanism", "method_id": "case-study"}, ledger)
        self.assertEqual(plan["status"], "compiled")
        self.assertTrue(validate_plan(plan)["ok"])

    def test_design_validity_needs_two_complete_design_cycles(self):
        ledger = {
            "forms": {"design_artifact": 1},
            "independent_units": {"design_artifact": 1},
            "provenance": ["artifact-evaluation-pair", "design-cycle-iterate"],
        }
        plan = compile_plan({"claim_strength": "design_validity", "method_id": "design-science"}, ledger)
        self.assertEqual(plan["refusal"]["reason"], "insufficient_independent_units")
        ledger["forms"]["design_artifact"] = 2
        ledger["independent_units"]["design_artifact"] = 2
        plan = compile_plan({"claim_strength": "design_validity", "method_id": "design-science"}, ledger)
        self.assertEqual(plan["status"], "compiled")
        self.assertEqual(plan["independence"]["required"], 2)
        self.assertTrue(validate_plan(plan)["ok"])

    def test_ml_component_claim_requires_ablation(self):
        ledger = {"forms": {"ea_rerun": 8}, "independent_units": {"ea_rerun": 8}, "provenance": ["report-seed-variance"]}
        brief = {"claim_strength": "performance", "method_id": "ml-iterative-experiment", "component_claim": True}
        plan = compile_plan(brief, ledger)
        self.assertEqual(plan["refusal"]["reason"], "missing_provenance")
        self.assertIn("ablation-required", plan["refusal"]["missing_provenance"])
        plan = compile_plan(brief, ledger, allowed_steps=["iterative_ablation"])
        self.assertEqual(plan["status"], "compiled")
        self.assertEqual([step["id"] for step in plan["steps"]], ["iterative_ablation"])
        self.assertTrue(validate_plan(plan)["ok"])

    def test_quasi_experiment_rejects_repository_observations_as_canonical_evidence(self):
        plan = compile_plan(
            {"claim_strength": "causal", "method_id": "quasi-experiment"},
            {
                "forms": {"repo_observation": 10},
                "independent_units": {"repo_observation": 10},
                "provenance": ["identification-strategy", "sensitivity-analysis"],
            },
        )
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["reason"], "insufficient_independent_units")
        self.assertEqual(plan["refusal"]["missing_evidence_forms"], ["grouped_measurement"])

    def test_method_bound_ledger_requires_explicit_independent_units(self):
        brief = {"claim_strength": "association", "method_id": "repository-mining"}
        provenance = ["fixed-snapshot", "no-causal-claim"]
        plan = compile_plan(brief, {"forms": {"repo_observation": 100}, "provenance": provenance})
        self.assertEqual(plan["status"], "refused")
        self.assertEqual(plan["refusal"]["reason"], "insufficient_independent_units")
        with self.assertRaises(CompileError):
            compile_plan(brief, {"independent_units": {"repo_observation": 2}, "provenance": provenance})

    def test_validate_rejects_flip_and_budget_tampering(self):
        plan = compile_plan({"claim_strength": "performance"}, {"ea_rerun": 1})
        tampered = json.loads(json.dumps(plan))
        tampered["falsification"].pop("step")
        tampered["falsification"].pop("flip_condition")
        self.assertFalse(validate_plan(tampered)["ok"])
        tampered = json.loads(json.dumps(plan))
        tampered["budget"]["limit"] = 0
        self.assertFalse(validate_plan(tampered)["ok"])
        tampered = json.loads(json.dumps(plan))
        tampered["falsification"]["cost"] = "free"
        self.assertFalse(validate_plan(tampered)["ok"])

    def test_validate_rejects_an_unstructured_refusal(self):
        plan = compile_plan({"claim_strength": "performance"}, {"span": 5})
        tampered = json.loads(json.dumps(plan))
        tampered["refusal"] = {}
        self.assertFalse(validate_plan(tampered)["ok"])
        tampered = json.loads(json.dumps(plan))
        tampered["steps"] = [{"id": "literature_scan", "order": 1, "cost": 2}]
        tampered["falsification"] = {"step": "controlled_run", "flip_condition": "伪造", "cost": 0}
        tampered["decision_ready"] = True
        self.assertFalse(validate_plan(tampered)["ok"])

    def test_validate_requires_explicit_method_independent_units(self):
        plan = compile_plan(
            {"claim_strength": "performance", "method_id": "controlled-experiment"},
            {"forms": {}, "independent_units": {}, "provenance": ["hypothesis-before-data", "assignment-recorded", "analysis-plan-frozen"]},
            allowed_steps=["controlled_run"],
        )
        plan.pop("held_independent_units")
        self.assertFalse(validate_plan(plan)["ok"])

    def test_method_rejects_an_unrelated_collection_step(self):
        with self.assertRaises(CompileError):
            compile_plan(
                {"claim_strength": "association", "method_id": "repository-mining"},
                {}, allowed_steps=["controlled_run"],
            )

    def test_method_contract_hash_detects_tampering(self):
        plan = compile_plan(
            {"claim_strength": "association", "method_id": "repository-mining"},
            {"forms": {"repo_observation": 2}, "independent_units": {"repo_observation": 2}, "provenance": ["fixed-snapshot", "no-causal-claim"]},
        )
        tampered = json.loads(json.dumps(plan))
        tampered["method_contract"]["licenses"].append("causal")
        self.assertFalse(validate_plan(tampered)["ok"])


if __name__ == "__main__":
    unittest.main()
