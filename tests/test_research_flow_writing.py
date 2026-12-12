import copy
import json
import math
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch

from research_agent.canonical import canonical_sha256
from research_agent.models import ModelRequiredError, ModelTurnPending
from research_agent.research_flow_writing import (
    SECTIONS,
    DEFAULT_OUTPUT_COLUMNS,
    _answerability_tables,
    _answerability_markdown,
    _capabilities,
    _claim_scope_binding,
    _check_prose,
    _normalize_number,
    _render,
    _trim_to_budget,
    apply_table_design,
    build_experiment_plan,
    fill_working_draft,
    generate_preexperiment_paper,
    generate_rq_matrix,
    relayout_paper,
)


MODULE = "research_agent.research_flow_writing"


def seal(value, key):
    value[key] = canonical_sha256({k: v for k, v in value.items() if k != key})
    return value


def literature():
    return {
        "fixture_mode": True,
        "hits": [
            {"source_id": "S1", "title": "Archive evaluation", "doi": "https://doi.org/10.1234/ARCHIVE",
             "arxiv_id": "arXiv:2401.12345v2", "full_text": True, "fixture": True},
            {"source_id": "S1-copy", "title": "Archive evaluation PDF", "arxiv_id": "https://arxiv.org/pdf/2401.12345v3.pdf",
             "full_text": True, "fixture": True},
            {"source_id": "S2", "title": "Diagnostic analysis", "doi": "doi:10.1234/diagnostic", "full_text": True, "fixture": True},
            {"source_id": "S3", "title": "Abstract clue", "full_text": False, "fixture": True},
        ],
        "spans": [
            {"span_id": "SP1", "source_id": "S1", "section": "Experiments", "page": 4, "start": 0,
             "text": "The study compares archive strategies under a shared evaluation protocol.", "fixture": True},
            {"span_id": "SP1-copy", "source_id": "S1-copy", "section": "Discussion", "page": 6, "start": 100,
             "text": "Removing the archive changes behavior; some comparisons favor the baseline.", "fixture": True},
            {"span_id": "SP2", "source_id": "S2", "section": "Experiments", "page": 3, "start": 0,
             "text": "Diagnostic tests vary the archive retrieval conditions and inspect failures.", "fixture": True},
            {"span_id": "SP3", "source_id": "S3", "section": "Abstract", "page": 1, "start": 0,
             "text": "An abstract alone must never be evidence.", "fixture": True},
        ],
    }


PROBLEM = {"statement": "When does archive retrieval help?", "problem_stage": "retrieval"}
SOLUTION = {"components": ["Archive <store> & index", "Retriever", "Evaluator"],
            "mechanism": "Select prior traces using the confirmed query rule."}
HARNESS = {"code_sha256": "a" * 64, "validation": "passed",
           "methods": ["baseline", "archive", "no-archive"], "datasets": ["user-corpus", "held-out-corpus"],
           "metrics": [{"id": "utility", "unit": "points"}, {"id": "cost", "unit": "seconds"}],
           "conditions": ["default", "sparse-query"],
           "method_facts": {"archive": "Archive store, retriever and evaluator enabled.",
                            "no-archive": "Remove archive store; retain the same retriever and evaluator.",
                            "baseline": "Existing domain reference, distinct retrieval implementation."}}
CONFIG = {key: copy.deepcopy(HARNESS[key]) for key in ("methods", "datasets", "metrics")}
CONFIG.update(seeds=[7, 3, 7], budget_seconds=600)
DESIGNS = [
    {"methods": ["baseline", "archive"], "datasets": ["user-corpus"],
     "metrics": copy.deepcopy(HARNESS["metrics"]), "conditions": ["default"],
     "rationale": "SP1 compares complete strategies: compare the implemented method and domain reference for utility and cost."},
    {"methods": ["archive"], "datasets": ["user-corpus"], "metrics": [dict(HARNESS["metrics"][0])],
     "conditions": ["default", "sparse-query"],
     "rationale": "SP2 varies retrieval conditions: hold the archive method and corpus fixed and vary query sparsity to inspect failures."},
    {"methods": ["archive", "no-archive"], "datasets": ["user-corpus"], "metrics": [dict(HARNESS["metrics"][0])],
     "conditions": ["default"],
     "rationale": "SP1-copy studies archive removal: disable only the archive store, retaining the matched retriever and evaluator per harness facts."},
]
ANSWERABILITY = [
    {"expected_observation": "Archive improves utility without increasing cost relative to the baseline.",
     "disconfirming_observation": "Archive shows no utility gain or increases cost.",
     "required_columns": ["method", "metric", "mean", "std"],
     "result_table": {"row_key": ["method", "metric"], "columns": [
         {"key": "method", "label": "Method", "role": "dimension"},
         {"key": "metric", "label": "Metric", "role": "dimension"},
         {"key": "mean", "label": "Mean", "role": "metric", "purpose": "effect", "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
         {"key": "std", "label": "Sample SD", "role": "metric", "purpose": "effect", "binding": {"metric": "utility", "unit": "points", "aggregation": "std"}},
     ]}},
    {"expected_observation": "Utility changes across sparse-query conditions within the archive method.",
     "disconfirming_observation": "Utility is unchanged across query-sparsity conditions.",
     "required_columns": ["condition", "metric", "mean", "std"]},
    {"expected_observation": "Removing the archive reduces utility relative to the complete method.",
     "disconfirming_observation": "Removing the archive leaves utility unchanged.",
     "required_columns": ["method", "metric", "mean", "std"]},
]
for design, answerability in zip(DESIGNS, ANSWERABILITY):
    design["answerability"] = copy.deepcopy(answerability)


class FakeRQModel:
    def __init__(self, edit=None, audit=None):
        self.edit = edit
        self.audit = audit
        self.payloads = []
        self.systems = []

    def complete(self, messages, json_mode=True):
        self.payloads.append(json.loads(messages[-1]["content"]))
        self.system = messages[0]["content"]
        self.systems.append(self.system)
        if self.payloads[-1]["task"] == "audit_rq_matrix":
            return json.dumps(self.audit if self.audit is not None else {
                "duplicate_question_ids": [], "unsupported_dimension_ids": [], "design_issues": []})
        if self.payloads[-1]["task"] == "audit_rq_designs_for_brief":
            return json.dumps({"design_issues": [], "summary": "fixed RQ designs passed"})
        if self.payloads[-1]["task"] == "rq_designs_for_brief":
            designs = []
            by_kind = {"overall": DESIGNS[0], "diagnostic": DESIGNS[1], "ablation": DESIGNS[2]}
            for index, row in enumerate(self.payloads[-1]["rq_brief"]):
                kind = row.get("kind") or ("overall", "diagnostic", "ablation")[index % 3]
                design = copy.deepcopy(by_kind.get(kind, DESIGNS[0]))
                design["rq_id"] = row["candidate_id"]
                design["kind"] = kind
                designs.append(design)
            return json.dumps({"designs": designs})
        dimensions = [
            {"id": "RQ1", "question": "How does the complete method compare with the baseline?", "kind": "overall",
             "reason": "A matched overall comparison in the full-text evaluation.",
             "supports": [{"paper_id": "doi:10.1234/archive", "evidence_refs": ["SP1"]},
                          {"paper_id": "doi:10.1234/archive", "evidence_refs": ["SP1-copy"]}],
             "absent_paper_ids": ["doi:10.1234/diagnostic"]},
            {"id": "RQ2", "question": "Which retrieval conditions explain failures?", "kind": "diagnostic",
             "reason": "The neighboring paper tests retrieval conditions.",
             "supports": [{"paper_id": "doi:10.1234/diagnostic", "evidence_refs": ["SP2"]}]},
            {"id": "RQ3", "question": "What changes when the archive component is removed?", "kind": "ablation",
             "reason": "A component removal study supports this question.",
             "supports": [{"paper_id": "doi:10.1234/archive", "evidence_refs": ["SP1-copy"]}]},
        ]
        for dimension, design in zip(dimensions, DESIGNS):
            dimension["design"] = copy.deepcopy(design)
        reply = {"dimensions": dimensions}
        if self.edit:
            self.edit(reply)
        return json.dumps(reply)


class FakePaperModel:
    def __init__(self, edit=None, audit=None, citation_plan=None, citation_repair=None):
        self.payloads = []
        self.edit = edit
        self.audit = audit
        self.citation_plan = citation_plan
        self.citation_repair = citation_repair

    def complete(self, messages, json_mode=True):
        payload = json.loads(messages[-1]["content"])
        self.payloads.append(payload)
        if payload["task"] == "paper_outline":
            reply = {"sections": {"method": "Explain the verified experiment entry."},
                     "code_reads": [{"path": "experiment.py", "start_line": 1, "end_line": 8}]}
            if self.citation_plan is not None:
                reply["citation_plan"] = self.citation_plan
            return json.dumps(reply)
        if payload["task"] == "citation_repair":
            return json.dumps(self.citation_repair or {"sections": {}})
        if payload["task"] == "audit_preexperiment":
            return json.dumps(self.audit if self.audit is not None else {
                "unmeasured_effect_claims": [], "unsupported_result_numbers": [], "duplicate_questions": [],
                "section_structure_gaps": []})
        if payload["task"] == "audit_preexperiment_missing":
            return json.dumps({field: [] for field in payload["missing_fields"]})
        count = (payload["budget"]["min"] + payload["budget"]["max"]) // 2
        if payload["language"] == "zh":
            text = ("围绕归档检索机制定义评价协议并分析待验证的问题与适用边界" * count)[:count] + " [REF-01]"
        else:
            words = ("The protocol compares archived traces under matched conditions while retaining failure cases for inspection ".split() * count)[:count]
            text = " ".join(words) + " [REF-01]."
        reply = {"title": payload["section_id"].replace("_", " ").title(), "text": text}
        if payload["section_id"] == "introduction":
            reply["contributions"] = ["提出归档评价方案。" if payload["language"] == "zh" else "A matched archive evaluation protocol."]
        if payload["section_id"] == "related_work":
            reply["comparisons"] = [{"reference_id": "REF-01", "approach": "Archive retrieval",
                                     "gap": "Evaluation under matched conditions"}]
        if self.edit:
            self.edit(payload, reply)
        return json.dumps(reply, ensure_ascii=False)


class PendingModel:
    def complete(self, messages, json_mode=True):
        raise ModelTurnPending("waiting for host", turn_id="MT-test", messages_sha256="b" * 64)


def matrix():
    return generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel())


def artifacts(model=None, layout=None, check_numbers=True):
    rq = matrix()
    plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
    layout = dict(layout or {"language": "en", "target_pages": 6})
    if check_numbers is not None:
        layout["check_prose_numbers"] = check_numbers
    paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                         layout=layout, model=model or FakePaperModel())
    return rq, plan, paper


def receipt_for(plan, paper):
    rows = []
    for cell in plan["cells"]:
        for index, seed in enumerate(plan["seeds"]):
            row = {key: cell[key] for key in ("rq_id", "method", "dataset", "condition", "split_id", "metric", "unit")
                   if key in cell}
            row.update(seed=seed, value=-4.0 + 2 * index)
            rows.append(row)
    return {"verified": True, "purpose": "confirmatory", "plan_sha256": "d" * 64,
            "bindings": {"experiment_plan_sha256": plan["plan_sha256"], "paper_sha256": paper["paper_sha256"]},
            "code_sha256": "a" * 64, "execution_sha256": "e" * 64, "metrics": {"rows": rows}}


def receipt_for_groups(plan, paper, dimension, rq_ids=None):
    receipt = receipt_for(plan, paper)
    rows = list(receipt["metrics"]["rows"])
    for row in list(rows):
        if rq_ids is not None and row["rq_id"] not in rq_ids:
            continue
        for group in ("A", "B"):
            rows.append(dict(row, value=2.0, **{dimension: group}))
    receipt["metrics"]["rows"] = rows
    return receipt


class ResearchFlowRQTest(unittest.TestCase):
    def test_duplicate_rq_audit_allows_one_semantic_repair(self):
        class RepairRQModel(FakeRQModel):
            def __init__(self):
                super().__init__()
                self.audits = 0

            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "audit_rq_matrix":
                    self.audits += 1
                    if self.audits == 1:
                        return json.dumps({"duplicate_question_ids": ["RQ1", "RQ2"],
                                           "unsupported_dimension_ids": [], "design_issues": []})
                    return json.dumps({"duplicate_question_ids": [], "unsupported_dimension_ids": [],
                                       "design_issues": []})
                if payload.get("task") == "repair_rq_matrix":
                    dimensions = payload["original_dimensions"]
                    dimensions[1]["question"] = "Which retrieval sparsity conditions explain diagnostic failures?"
                    return json.dumps({"dimensions": dimensions})
                return super().complete(messages, json_mode=json_mode)

        model = RepairRQModel()
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        self.assertEqual(model.audits, 2)
        self.assertEqual(result["semantic_audit"]["checks"]["duplicate_question_ids"], [])

    def test_research_target_revision_is_not_silently_applied(self):
        class TargetChangeModel(FakeRQModel):
            def __init__(self):
                super().__init__()
                self.audits = 0

            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "audit_rq_matrix":
                    self.audits += 1
                    if self.audits == 1:
                        return json.dumps({"duplicate_question_ids": [], "unsupported_dimension_ids": [],
                                           "design_issues": [{"rq_id": "RQ1", "detail": "Needs a narrower target."}]})
                    return json.dumps({"duplicate_question_ids": [], "unsupported_dimension_ids": [], "design_issues": []})
                if payload.get("task") == "repair_rq_questions":
                    return json.dumps({"questions": [{"id": "RQ1", "question": "What is the overall error rate?",
                                                       "revision_level": "research_target"}]})
                return super().complete(messages, json_mode=json_mode)

        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=TargetChangeModel())
        self.assertEqual(len(result["revision_conflicts"]), 1)
        self.assertEqual(result["revision_conflicts"][0]["rq_id"], "RQ1")
        self.assertNotEqual(result["dimensions"][0]["question"], "What is the overall error rate?")

    def test_empty_brief_stays_needs_rq_without_old_fallback(self):
        model = FakeRQModel()
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model, rq_brief=[])
        self.assertEqual(result["status"], "needs_rq")
        self.assertEqual(result["dimensions"], [])
        self.assertEqual(model.payloads, [])

    def test_single_rq_brief_is_allowed_and_kind_is_not_forced(self):
        prior = [{"candidate_id": "RQ1", "question": "Does the complete method beat the baseline?",
                  "candidate_type": "mechanism", "kind": "overall",
                  "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1"}]}]
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(), rq_brief=prior)
        self.assertEqual(len(result["dimensions"]), 1)
        self.assertEqual(result["dimensions"][0]["kind"], "overall")

    def test_prior_rq_question_is_read_only_in_m4b(self):
        prior = [
            {"candidate_id": "RQ1", "question": "Does failure history add information beyond score margin?", "kind": "overall",
             "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1"}]},
            {"candidate_id": "RQ2", "question": "Which failure types benefit from recovery?", "kind": "diagnostic",
             "evidence_for": [{"paper_id": "doi:10.1234/diagnostic", "evidence_ref": "SP2"}]},
            {"candidate_id": "RQ3", "question": "Does query rewriting add value beyond candidate depth?", "kind": "ablation",
             "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1-copy"}]},
        ]
        model = FakeRQModel(lambda reply: reply["dimensions"][0].update(question="What is the overall error rate?"))
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model, rq_brief=prior)
        self.assertEqual(result["dimensions"][0]["question"], "Does failure history add information beyond score margin?")

    def test_unsupported_brief_design_selection_becomes_gap(self):
        class InvalidDesignModel(FakeRQModel):
            def complete(self, messages, json_mode=True):
                reply = super().complete(messages, json_mode=json_mode)
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "rq_designs_for_brief":
                    body = json.loads(reply)
                    body["designs"][0]["conditions"].append("invented_condition")
                    return json.dumps(body)
                return reply

        prior = [
            {"candidate_id": "RQ1", "question": "Q1?", "kind": "overall", "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1"}]},
            {"candidate_id": "RQ2", "question": "Q2?", "kind": "diagnostic", "evidence_for": [{"paper_id": "doi:10.1234/diagnostic", "evidence_ref": "SP2"}]},
            {"candidate_id": "RQ3", "question": "Q3?", "kind": "ablation", "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1-copy"}]},
        ]
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=InvalidDesignModel(), rq_brief=prior)
        self.assertTrue(any(gap["code"] == "unsupported_design_selection" for gap in result["design_gaps"]))

    def test_metric_unit_is_corrected_from_unique_harness_id(self):
        class WrongUnitModel(FakeRQModel):
            def complete(self, messages, json_mode=True):
                reply = super().complete(messages, json_mode=json_mode)
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "rq_designs_for_brief":
                    body = json.loads(reply)
                    body["designs"][0]["metrics"][0]["unit"] = "wrong-unit"
                    return json.dumps(body)
                return reply
        prior = [{"candidate_id": "RQ1", "question": "Q1?", "kind": "overall",
                  "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1"}]}]
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=WrongUnitModel(), rq_brief=prior)
        design = result["dimensions"][0]["design"]
        self.assertEqual(design["metrics"][0]["unit"], HARNESS["metrics"][0]["unit"])
        self.assertTrue(design["metric_unit_corrections"])
        self.assertFalse(any(gap["code"] == "unsupported_design_selection" for gap in result["design_gaps"]))

    def test_data_contract_summary_marks_validation_deferred(self):
        harness = dict(HARNESS, data_contracts={"user-corpus": {"required_fields": ["x"], "unique_field": "id"}},
                       data_readiness={"datasets": [{"dataset_id": "user-corpus", "status": "present_unvalidated",
                                                     "contract_status": "declared", "validation_status": "not_checked"}]})
        prior = [{"candidate_id": "RQ1", "question": "Q1?", "kind": "overall",
                  "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1"}]}]
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel(), rq_brief=prior)
        summary = result["data_contract_summary"]
        self.assertEqual(summary["validation_deferred_to"], "M6")
        self.assertFalse(summary["pending_validation_is_design_gap"])
        self.assertEqual(summary["datasets"][0]["contract_status"], "declared")

    def test_duplicate_proposed_questions_are_repaired_before_audit(self):
        model = FakeRQModel(lambda reply: reply["dimensions"][1].update(question=reply["dimensions"][0]["question"]))
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        self.assertTrue(result["semantic_audit"]["pre_audit_duplicate_repair"])
        self.assertEqual(len({row["question"] for row in result["dimensions"]}), 3)

    def test_invalid_rq_structure_gets_one_model_repair(self):
        class RepairStructure(FakeRQModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "rq_matrix":
                    reply = json.loads(super().complete(messages, json_mode=json_mode))
                    reply["dimensions"][2]["kind"] = "diagnostic"
                    return json.dumps(reply)
                return super().complete(messages, json_mode=json_mode)
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=RepairStructure())
        self.assertEqual({row["kind"] for row in result["dimensions"]}, {"overall", "diagnostic"})

    def test_analysis_capabilities_are_forwarded_to_m4(self):
        harness = dict(HARNESS, analysis_capabilities={"methods": {"archive": {"features": ["utility"],
            "outcomes": ["score"], "covariates": [], "supports_unclassifiable": True, "requires_fit": True}},
            "metrics": {"utility": {"role": "effect"}}})
        self.assertEqual(_capabilities(harness)["analysis_capabilities"], harness["analysis_capabilities"])

    def test_canonical_paper_votes_and_unknown_are_not_slice_counts(self):
        model = FakeRQModel()
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        self.assertEqual(result["schema_version"], "rq-matrix-0.1")
        self.assertEqual(result["paper_count"], 3)
        paper = result["papers"][0]
        self.assertEqual(paper["source_ids"], ["S1", "S1-copy"])
        self.assertTrue(paper["identity_resolved"])
        dim = result["dimensions"][0]
        self.assertEqual((dim["count"], dim["denominator"], dim["frequency"]), (1, 2, .5))
        self.assertEqual(dim["evidence_refs"], ["SP1", "SP1-copy"])
        self.assertTrue(all(row["status"] == "unknown" for row in result["matrix"] if row["paper_id"] == "source:S3"))
        self.assertEqual(len(result["matrix"]), 9)
        self.assertEqual(result["input_coverage"]["excluded_abstract_refs"], ["SP3"])
        self.assertTrue(result["fixture_mode"])
        self.assertTrue(any("fixture_mode" in warning for warning in result["warnings"]))
        self.assertEqual(result["matrix_sha256"], canonical_sha256({k: v for k, v in result.items() if k != "matrix_sha256"}))

    def test_declared_output_columns_keep_base_dimensions(self):
        harness = dict(HARNESS, output_columns=["group_name"])
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel())
        self.assertIn("method", result["harness_capabilities"]["output_columns"])
        self.assertIn("condition", result["harness_capabilities"]["output_columns"])
        self.assertIn("group_name", result["harness_capabilities"]["output_columns"])

    def test_model_receives_kind_specific_design_contract_and_audit_context(self):
        model = FakeRQModel()
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        self.assertEqual(len(model.payloads), 2)
        self.assertEqual(rq["harness_capabilities"], dict({key: HARNESS[key] for key in ("methods", "datasets", "metrics", "conditions")},
                                                        output_columns=DEFAULT_OUTPUT_COLUMNS,
                                                        method_dependent_metrics=[], method_invariant_metrics=[], analysis_capabilities={}))
        self.assertEqual(rq["design_status"], "ready")
        self.assertEqual([d["design"] for d in rq["dimensions"]], DESIGNS)
        self.assertEqual(model.payloads[1]["solution"], SOLUTION)
        self.assertEqual(model.payloads[1]["harness"], HARNESS)
        for text in ("Overall", "Diagnostic", "Ablation", "rationale", "evidence_refs", "README", "removed-component"):
            self.assertIn(text, model.systems[0])
        self.assertIn("method names prove nothing", model.systems[1])

    def test_model_cannot_invent_harness_resources_or_units(self):
        for field, values in (("conditions", ["unimplemented"]), ("methods", ["extra-baseline"]),
                              ("datasets", ["external-benchmark"]), ("metrics", [{"id": "utility", "unit": "percent"}])):
            def edit(reply):
                reply["dimensions"][1]["design"][field] = values
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "unsupported " + field):
                generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))
        harness = copy.deepcopy(HARNESS)
        del harness["conditions"]
        with self.assertRaisesRegex(ValueError, "unsupported conditions"):
            generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel())

    def test_single_dataset_default_diagnostic_is_explicit_capability_gap(self):
        harness = dict(HARNESS, datasets=["user-corpus"])
        del harness["conditions"]
        def edit(reply):
            reply["dimensions"][1]["design"]["conditions"] = ["default"]
            reply["dimensions"][1]["design"]["rationale"] = "SP2 requires retrieval variation, but the harness exposes neither varied conditions nor another corpus."
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel(edit))
        self.assertEqual(rq["status"], "ready_for_confirmation")
        self.assertEqual(rq["design_status"], "needs_design")
        self.assertEqual(rq["dimensions"][1]["design_status"], "needs_design")
        gap = rq["design_gaps"][0]
        self.assertEqual((gap["rq_id"], gap["code"]), ("RQ2", "diagnostic_requires_variation"))
        self.assertEqual(gap["available"], {"conditions": ["default"], "datasets": ["user-corpus"]})
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(CONFIG, datasets=["user-corpus"]))
        self.assertEqual(plan["status"], "needs_design")
        self.assertEqual(plan["design_gaps"], rq["design_gaps"])
        self.assertEqual(plan["cells"], [])
        plan["status"], plan["design_gaps"] = "ready", []
        seal(plan, "plan_sha256")
        with self.assertRaisesRegex(ValueError, "needs_design"):
            generate_preexperiment_paper("domain", PROBLEM, SOLUTION, rq, plan, model=FakePaperModel())

    def test_undeclared_resources_produce_gaps_not_fictitious_executability(self):
        def edit(reply):
            for dim in reply["dimensions"]:
                dim["design"].update(methods=[], datasets=[], metrics=[], conditions=["default"],
                                     rationale="The cited experiment requires controls and data not yet declared by this harness.")
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, {}, model=FakeRQModel(edit))
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(CONFIG, methods=[], datasets=[], metrics=[]))
        self.assertEqual(plan["status"], "needs_design")
        self.assertEqual(plan["cells"], [])
        self.assertTrue({"missing_methods", "missing_datasets", "missing_metrics"}.issubset({g["code"] for g in plan["design_gaps"]}))
        self.assertEqual(rq["paper_count"], 3)

    def test_semantically_unjustified_removal_keeps_counts_but_blocks_plan(self):
        audit = {"duplicate_question_ids": [], "unsupported_dimension_ids": [],
                 "design_issues": [{"rq_id": "RQ3", "detail": "The rationale does not establish a matched removal control from the source and method facts."}]}
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(audit=audit))
        self.assertEqual(rq["dimensions"][2]["count"], 1)
        self.assertEqual(rq["design_status"], "needs_design")
        for config in (CONFIG, dict(CONFIG, rq_designs=[dict(DESIGNS[2], rq_id="RQ3")])):
            plan = build_experiment_plan(rq, rq["default_selected_ids"], config)
            self.assertEqual(plan["status"], "needs_design")
            self.assertEqual(plan["design_gaps"][0]["code"], "semantic_design_issue")
        for issues in (None, [{"rq_id": "unknown", "detail": "bad"}], [{"rq_id": "RQ3"}]):
            with self.subTest(issues=issues), self.assertRaises(ValueError):
                generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(audit=dict(audit, design_issues=issues)))

    def test_single_component_baseline_control_uses_rationale_not_method_name(self):
        solution = {"components": ["Archive store"], "mechanism": "Add only an archive store to an otherwise unchanged baseline."}
        harness = dict(HARNESS, methods=["variant-X", "variant-Y"],
                       method_facts={"variant-X": "Complete baseline plus archive store", "variant-Y": "Unchanged baseline without archive store"})
        def edit(reply):
            for dimension in reply["dimensions"]:
                dimension["design"]["methods"] = ["variant-X"] if dimension["kind"] == "diagnostic" else ["variant-X", "variant-Y"]
            reply["dimensions"][2]["design"]["rationale"] = "SP1-copy tests archive removal. The sole addition is the archive store; variant-Y is the baseline with that component removed and all other logic fixed."
        rq = generate_rq_matrix(literature(), PROBLEM, solution, harness, model=FakeRQModel(edit))
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(CONFIG, methods=harness["methods"]))
        self.assertEqual(plan["status"], "ready")
        self.assertIn("sole addition", plan["rq_designs"][2]["rationale"])
        paper = generate_preexperiment_paper("domain", PROBLEM, solution, rq, plan, model=FakePaperModel())
        self.assertEqual(fill_working_draft(paper, plan, receipt_for(plan, paper))["status"], "filled_unpublished")

    def test_abstract_and_foreign_paper_refs_rejected(self):
        for pid, ref in (("source:S3", "SP3"), ("doi:10.1234/archive", "SP2"), ("missing", "SP1"), ("doi:10.1234/archive", "FAKE")):
            with self.subTest(pid=pid, ref=ref):
                def edit(reply):
                    reply["dimensions"][0]["supports"] = [{"paper_id": pid, "evidence_refs": [ref]}]
                with self.assertRaises(ValueError):
                    generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))

    def test_two_rqs_and_duplicate_kinds_allowed_but_empty_supports_rejected(self):
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS,
                                    model=FakeRQModel(lambda reply: reply["dimensions"].pop()))
        self.assertEqual(len(result["dimensions"]), 2)
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS,
                                    model=FakeRQModel(lambda reply: reply["dimensions"][2].update(kind="diagnostic")))
        self.assertEqual(len(result["dimensions"]), 3)
        with self.assertRaises(ValueError):
            generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS,
                               model=FakeRQModel(lambda reply: reply["dimensions"][0].update(supports=[])))

    def test_model_semantic_rq_audit_rejects_synonyms_or_unsupported_purposes(self):
        class SemanticFailure(FakeRQModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload["task"] == "audit_rq_matrix":
                    return json.dumps({"duplicate_question_ids": ["RQ1", "RQ3"], "unsupported_dimension_ids": [], "design_issues": []})
                return super().complete(messages, json_mode=json_mode)
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=SemanticFailure())
        self.assertTrue(result["semantic_audit"]["checks"]["question_fallback"])
        self.assertEqual(result["semantic_audit"]["checks"]["duplicate_audit_status"],
                         "model_reported_duplicates_after_structured_fallback")

    def test_full_context_after_tenth_span_and_page_order(self):
        lit = literature()
        lit["spans"].extend({"span_id": "LONG-%02d" % index, "source_id": "S1", "section": "Discussion", "page": 8,
                             "start": index * 20, "text": "Context slice %d explains an observed evaluation boundary." % index}
                            for index in reversed(range(25)))
        model = FakeRQModel()
        result = generate_rq_matrix(lit, PROBLEM, SOLUTION, HARNESS, model=model)
        context = model.payloads[0]["contexts"]["doi:10.1234/archive"]
        self.assertEqual(context[-1]["ref"], "LONG-24")
        self.assertEqual(len(context), 27)
        self.assertFalse(result["input_coverage"]["truncated"])

    def test_truncation_discloses_omissions_and_does_not_imply_absence(self):
        lit = literature()
        lit["spans"].append({"span_id": "OMITTED", "source_id": "S2", "section": "Discussion", "page": 9,
                             "text": "long context " * 100})
        with patch(MODULE + ".MAX_PAPER_CHARS", 250):
            result = generate_rq_matrix(lit, PROBLEM, SOLUTION, HARNESS, model=FakeRQModel())
        self.assertTrue(result["input_coverage"]["truncated"])
        paper = next(p for p in result["papers"] if p["paper_id"] == "doi:10.1234/diagnostic")
        self.assertIn("OMITTED", paper["coverage"]["omitted_refs"])
        row = next(r for r in result["matrix"] if r["paper_id"] == paper["paper_id"] and r["dimension_id"] == "RQ1")
        self.assertEqual(row["status"], "unknown")

    def test_saved_body_supplies_page_evidence_without_counting_partial_absence(self):
        lit = literature()
        lit["documents"] = [{"source_id": "S2", "full_text": True, "sections": [
            {"page": 1, "name": "Page 1", "text": "Introduction background. " * 25},
            {"page": 8, "name": "Page 8", "text": "3.3 Evaluation Metrics\nThe study compares dense and sparse queries."},
        ]}]
        def use_page(reply):
            reply["dimensions"][1]["supports"][0]["evidence_refs"] = ["S2-P8-DOC0002"]

        model = FakeRQModel(use_page)
        with patch(MODULE + ".MAX_PAPER_CHARS", 250):
            result = generate_rq_matrix(lit, PROBLEM, SOLUTION, HARNESS, model=model)
        paper_id = "doi:10.1234/diagnostic"
        context = model.payloads[0]["contexts"][paper_id]
        self.assertEqual([(row["ref"], row["page"]) for row in context], [("S2-P8-DOC0002", 8)])
        paper = next(row for row in result["papers"] if row["paper_id"] == paper_id)
        self.assertEqual(paper["coverage"]["state"], "partial")
        self.assertEqual(paper["coverage"]["omitted_refs"], ["S2-P1-DOC0001"])
        self.assertEqual({row["dimension_id"]: row["status"] for row in result["matrix"] if row["paper_id"] == paper_id},
                         {"RQ1": "unknown", "RQ2": "present", "RQ3": "unknown"})

    def test_omitted_ref_cannot_be_cited(self):
        lit = literature()
        lit["spans"].append({"span_id": "OMITTED", "source_id": "S1", "section": "Discussion", "page": 9,
                             "text": "long context " * 100})
        def edit(reply):
            reply["dimensions"][0]["supports"][0]["evidence_refs"] = ["OMITTED"]
        with patch(MODULE + ".MAX_PAPER_CHARS", 250), self.assertRaises(ValueError):
            generate_rq_matrix(lit, PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))

    def test_titles_do_not_merge_unresolved_sources(self):
        lit = literature()
        lit["hits"].append({"source_id": "S4", "title": "Abstract clue", "full_text": False})
        result = generate_rq_matrix(lit, PROBLEM, SOLUTION, HARNESS, model=FakeRQModel())
        self.assertEqual(result["paper_count"], 4)
        self.assertEqual(sum(not p["identity_resolved"] for p in result["papers"]), 2)

    def test_ambiguous_refs_conflicting_identity_and_no_fulltext_fail(self):
        for mode in ("ref", "identity", "fulltext", "orphan"):
            lit = literature()
            if mode == "ref":
                lit["spans"].append(dict(lit["spans"][0], text="different"))
            elif mode == "identity":
                lit["hits"].append(dict(lit["hits"][0], doi="10.1234/other"))
            elif mode == "orphan":
                lit["spans"][0]["source_id"] = "missing"
            else:
                for hit in lit["hits"]:
                    hit["full_text"] = False
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                generate_rq_matrix(lit, PROBLEM, SOLUTION, HARNESS, model=FakeRQModel())

    def test_no_model_and_pending_never_become_template(self):
        with patch(MODULE + ".default_model_for", return_value=(None, "none")) as resolver:
            with self.assertRaises(ModelRequiredError):
                generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS)
            self.assertEqual(resolver.call_args[0], ("experiment",))
            self.assertTrue(resolver.call_args[1]["strict"])
        with self.assertRaises(ModelTurnPending) as caught:
            generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=PendingModel())
        self.assertEqual(caught.exception.turn_id, "MT-test")


class ResearchFlowPlanTest(unittest.TestCase):
    def setUp(self):
        self.matrix = matrix()

    def test_model_designs_produce_different_cells_not_global_cartesian_repeats(self):
        plan = build_experiment_plan(self.matrix, ["RQ1", "RQ2", "RQ3"], CONFIG)
        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["design_gaps"], [])
        self.assertEqual(len(plan["cells"]), 8)
        self.assertEqual(plan["seeds"], [3, 7])
        self.assertEqual(len({c["cell_id"] for c in plan["cells"]}), 8)
        by_rq = {rid: [c for c in plan["cells"] if c["rq_id"] == rid] for rid in plan["rq_ids"]}
        self.assertEqual([len(by_rq[rid]) for rid in plan["rq_ids"]], [4, 2, 2])
        self.assertEqual({c["method"] for c in by_rq["RQ1"]}, {"baseline", "archive"})
        self.assertEqual({c["method"] for c in by_rq["RQ2"]}, {"archive"})
        self.assertEqual({c["condition"] for c in by_rq["RQ2"]}, {"default", "sparse-query"})
        self.assertEqual({c["method"] for c in by_rq["RQ3"]}, {"archive", "no-archive"})
        self.assertTrue(all(c["condition"] == "default" for c in by_rq["RQ1"] + by_rq["RQ3"]))
        self.assertTrue(all(c["dataset"] == "user-corpus" for c in plan["cells"]))
        self.assertTrue(all(c["statistic"] == "mean" for c in plan["cells"]))
        self.assertEqual(plan["rq_designs"], [dict(d, rq_id="RQ%d" % (i + 1), splits=["default"]) for i, d in enumerate(DESIGNS)])
        self.assertEqual(plan["matrix_sha256"], self.matrix["matrix_sha256"])
        self.assertEqual(plan["plan_sha256"], canonical_sha256({k: v for k, v in plan.items() if k != "plan_sha256"}))
        self.assertEqual(build_experiment_plan(self.matrix, plan["rq_ids"], plan), plan)

    def test_partial_config_design_override_and_user_budget(self):
        revised = dict(copy.deepcopy(DESIGNS[1]), rq_id="RQ2", datasets=["user-corpus", "held-out-corpus"],
                       conditions=["default"], rationale="SP2: inspect retrieval failures across the two declared corpora under fixed conditions.")
        config = dict(CONFIG, rq_designs=[revised], seeds=[2, 4, 6], budget_seconds=900)
        plan = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], config)
        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["rq_designs"][1], dict(revised, splits=["default"]))
        self.assertEqual(plan["rq_designs"][0], dict(DESIGNS[0], rq_id="RQ1", splits=["default"]))
        self.assertEqual((plan["seeds"], plan["budget_seconds"]), ([2, 4, 6], 900))
        self.assertNotEqual(plan["plan_sha256"], build_experiment_plan(self.matrix, plan["rq_ids"], CONFIG)["plan_sha256"])
        paper = generate_preexperiment_paper("domain", PROBLEM, SOLUTION, self.matrix, plan, model=FakePaperModel())
        result = fill_working_draft(paper, plan, receipt_for(plan, paper))
        self.assertEqual(result["status"], "filled_unpublished")
        self.assertEqual({c["dataset"] for c in plan["cells"] if c["rq_id"] == "RQ2"}, set(revised["datasets"]))

    def test_question_override_at_confirmation_preserves_evidence_and_changes_plan(self):
        revised = "Which sparse-query conditions explain archive retrieval failures?"
        plan = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"],
                                     dict(CONFIG, rq_questions={"RQ2": revised}))
        self.assertEqual(plan["questions"][1]["question"], revised)
        self.assertEqual(plan["matrix_sha256"], self.matrix["matrix_sha256"])
        self.assertEqual(build_experiment_plan(self.matrix, plan["rq_ids"], plan), plan)
        self.assertNotEqual(plan["plan_sha256"], build_experiment_plan(self.matrix, plan["rq_ids"], CONFIG)["plan_sha256"])
        with self.assertRaisesRegex(ValueError, "rq_questions"):
            build_experiment_plan(self.matrix, self.matrix["default_selected_ids"],
                                  dict(CONFIG, rq_questions={"RQ99": revised}))

    def test_legacy_plan_without_rq_questions_round_trips(self):
        plan = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], CONFIG)
        legacy = {key: value for key, value in plan.items() if key not in ("rq_questions", "plan_sha256")}
        legacy["plan_sha256"] = canonical_sha256(legacy)
        self.assertEqual(build_experiment_plan(self.matrix, plan["rq_ids"], legacy), legacy)

    def test_question_override_is_deep_copied_and_config_type_checked(self):
        config = dict(CONFIG, rq_questions={"RQ2": "Which conditions explain archive failures?"})
        plan = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], config)
        config["rq_questions"]["RQ2"] = "mutated"
        self.assertEqual(plan["rq_questions"]["RQ2"], "Which conditions explain archive failures?")
        self.assertEqual(plan["plan_sha256"], canonical_sha256({k: v for k, v in plan.items() if k != "plan_sha256"}))
        with self.assertRaisesRegex(ValueError, "experiment config"):
            build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], None)

    def test_design_outside_global_or_harness_allowlist_is_rejected(self):
        for field, values in (("methods", ["invented"]), ("datasets", ["imaginary"]),
                              ("metrics", [{"id": "utility", "unit": "percent"}]), ("conditions", ["invented"])):
            override = dict(copy.deepcopy(DESIGNS[0]), rq_id="RQ1")
            override[field] = values
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "unsupported " + field):
                build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], dict(CONFIG, rq_designs=[override]))
            config = dict(CONFIG, **{field: values})
            with self.subTest(global_field=field), self.assertRaisesRegex(ValueError, "unsupported " + field):
                build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], config)
        with self.assertRaisesRegex(ValueError, "unsupported methods"):
            build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], dict(CONFIG, methods=["archive"]))

    def test_answerability_required_columns_must_be_executable(self):
        def edit(reply):
            answerability = reply["dimensions"][0]["design"]["answerability"]
            answerability["required_columns"].append("group_name")
            answerability["result_table"]["columns"].append({"key": "group_name", "label": "Group", "role": "dimension"})
            answerability["result_table"]["row_key"].append("group_name")
        model = FakeRQModel(edit)
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        gaps = [gap for gap in rq["design_gaps"] if gap["rq_id"] == "RQ1"]
        self.assertTrue(any(gap["code"] == "unsupported_answerability_columns" and gap["missing_columns"] == ["group_name"] for gap in gaps))
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        self.assertEqual(plan["status"], "needs_design")

    def test_selected_metrics_missing_from_answerability_are_added_as_background(self):
        class EditModel(FakeRQModel):
            def complete(self, messages, json_mode=True):
                reply = super().complete(messages, json_mode=json_mode)
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "rq_designs_for_brief":
                    body = json.loads(reply)
                    body["designs"][0]["answerability"]["result_table"] = {"columns": [
                        {"key": "method", "label": "Method", "role": "dimension"},
                        {"key": "mean_utility", "label": "Mean utility", "role": "metric", "purpose": "effect",
                         "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
                    ], "row_key": ["method"]}
                    return json.dumps(body)
                return reply
        prior = [{"candidate_id": "RQ1", "question": "Q1?", "kind": "overall",
                  "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1"}]}]
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=EditModel(), rq_brief=prior)
        design = rq["dimensions"][0]["design"]
        columns = design["answerability"]["result_table"]["columns"]
        self.assertTrue(any(column.get("binding", {}).get("metric") == "cost" and column.get("purpose") == "background"
                            for column in columns))
        self.assertIn(("cost", "seconds"), design["answerability_metric_completions"])
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        self.assertIn(("cost", "seconds"), plan["rq_designs"][0]["answerability_metric_completions"])

    def test_result_table_schema_defines_required_columns(self):
        def edit(reply):
            answerability = reply["dimensions"][0]["design"]["answerability"]
            answerability["required_columns"] = ["method", "mean"]
            answerability["result_table"] = {"columns": [
                {"key": "method", "label": "Method", "role": "dimension"},
                {"key": "mean_utility", "label": "Mean utility", "role": "metric",
                 "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
            ]}
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))
        self.assertEqual(rq["dimensions"][0]["design"]["answerability"]["required_columns"], ["method", "mean_utility"])

    def test_result_table_templates_expand_to_one_schema(self):
        for template, source, expected_role in (("mean", {"metric": "utility", "unit": "points"}, "metric"),
                                                 ("count", {"field": "value"}, "count"),
                                                 ("value", {"field": "benign_count"}, "value")):
            with self.subTest(template=template):
                def edit(reply):
                    answerability = reply["dimensions"][0]["design"]["answerability"]
                    answerability["required_columns"] = ["ignored"]
                    answerability["result_table"] = {"template": template, "dimensions": ["method", "condition"],
                                                     "source": source, "row_key": ["method", "condition"]}
                rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))
                answerability = rq["dimensions"][0]["design"]["answerability"]
                self.assertEqual([row["key"] for row in answerability["result_table"]["columns"]],
                                 ["method", "condition", template])
                self.assertEqual(answerability["required_columns"], ["method", "condition", template])
                self.assertEqual(answerability["result_table"]["columns"][-1]["role"], expected_role)
                self.assertEqual(answerability["result_table"]["row_key"], ["method", "condition"])

    def test_method_invariant_metrics_cannot_be_overall_effects(self):
        def edit(reply):
            reply["dimensions"][0]["design"]["answerability"]["result_table"]["columns"].append(
                {"key": "mean_cost", "label": "Mean cost", "role": "metric", "purpose": "effect",
                 "binding": {"metric": "cost", "unit": "seconds", "aggregation": "mean"}})
        harness = dict(HARNESS, method_dependent_metrics=["utility"], method_invariant_metrics=["cost"])
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel(edit))
        self.assertTrue(any(gap["rq_id"] == "RQ1" and gap["code"] == "method_invariant_metric_used_as_effect"
                            and gap["selected"] == ["cost"] for gap in rq["design_gaps"]))
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        self.assertEqual(plan["status"], "needs_design")

    def test_method_invariant_metric_is_allowed_as_background_column(self):
        def edit(reply):
            answerability = reply["dimensions"][0]["design"]["answerability"]
            answerability["result_table"] = {"row_key": ["method"], "columns": [
                {"key": "method", "label": "Method", "role": "dimension"},
                {"key": "mean_utility", "label": "Mean utility", "role": "metric", "purpose": "effect",
                 "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
                {"key": "mean_cost", "label": "Mean cost", "role": "metric", "purpose": "background",
                 "binding": {"metric": "cost", "unit": "seconds", "aggregation": "mean"}},
            ]}
        harness = dict(HARNESS, method_dependent_metrics=["utility"], method_invariant_metrics=["cost"])
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel(edit))
        self.assertFalse(any(gap["code"] == "method_invariant_metric_used_as_effect" for gap in rq["design_gaps"]))

    def test_expected_groups_without_extra_dimension_are_ignored(self):
        def edit(reply):
            answerability = reply["dimensions"][0]["design"]["answerability"]
            answerability["result_table"]["expected_coverage"] = {"seeds": "all_planned", "allow_empty_groups": False, "groups": ["A"]}
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))
        self.assertEqual(rq["dimensions"][0]["design"]["answerability"]["result_table"]["expected_coverage"]["groups"], [])

    def test_answerability_binding_must_match_selected_metrics_and_conditions(self):
        def edit(reply):
            design = reply["dimensions"][0]["design"]
            design["answerability"] = {
                "expected_observation": "Cost is reported.",
                "disconfirming_observation": "Cost is unavailable.",
                "required_columns": ["method", "mean_cost"],
                "result_table": {"columns": [
                    {"key": "method", "label": "Method", "role": "dimension"},
                    {"key": "mean_cost", "label": "Mean cost", "role": "metric",
                     "binding": {"metric": "cost", "unit": "seconds", "conditions": ["sparse-query"], "aggregation": "mean"}},
                ]},
            }
            design["metrics"] = [dict(HARNESS["metrics"][0])]
            design["conditions"] = ["default"]
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))
        codes = {gap["code"] for gap in rq["design_gaps"] if gap["rq_id"] == "RQ1"}
        self.assertIn("answerability_metric_not_selected", codes)
        self.assertIn("answerability_condition_not_selected", codes)

    def test_diagnostic_can_use_supported_within_dataset_grouping(self):
        design = copy.deepcopy(DESIGNS[1])
        design["conditions"] = ["default"]
        design["answerability"] = {
            "expected_observation": "False positives concentrate in one group.",
            "disconfirming_observation": "False positives are evenly distributed.",
            "required_columns": ["group_name", "mean"],
            "result_table": {"columns": [
                {"key": "group_name", "label": "Group", "role": "dimension"},
                {"key": "mean", "label": "Mean utility", "role": "metric",
                 "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
            ]},
        }
        model = FakeRQModel(lambda reply: reply["dimensions"][1].__setitem__("design", design))
        harness = dict(HARNESS, output_columns=DEFAULT_OUTPUT_COLUMNS + ["group_name"])
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=model)
        codes = {gap["code"] for gap in rq["design_gaps"] if gap["rq_id"] == "RQ2"}
        self.assertNotIn("diagnostic_requires_variation", codes)
        self.assertNotIn("unsupported_answerability_columns", codes)

        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        codes = {gap["code"] for gap in rq["design_gaps"] if gap["rq_id"] == "RQ2"}
        self.assertIn("diagnostic_requires_variation", codes)
        self.assertIn("unsupported_answerability_columns", codes)

    def test_answerability_is_preserved_in_confirmed_plan(self):
        rq, plan, _ = artifacts()
        self.assertEqual(plan["rq_designs"][0]["answerability"], DESIGNS[0]["answerability"])
        self.assertNotIn("missing_answerability", {gap["code"] for gap in plan["design_gaps"]})

    def test_missing_design_never_defaults_even_for_fixture(self):
        model = FakeRQModel(lambda reply: [row.pop("design") for row in reply["dimensions"]])
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        self.assertEqual(rq["status"], "ready_for_confirmation")
        self.assertEqual(rq["design_status"], "needs_design")
        self.assertEqual(rq["dimensions"][0]["count"], 1)
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        self.assertTrue(plan["fixture_mode"])
        self.assertEqual(plan["status"], "needs_design")
        self.assertEqual(plan["rq_designs"], [])
        self.assertEqual(plan["cells"], [])
        self.assertEqual([gap["code"] for gap in plan["design_gaps"]], ["missing_design"] * 3)
        self.assertTrue(all("needs_design" in warning for warning in plan["warnings"]))
        with self.assertRaisesRegex(ValueError, "needs_design"):
            generate_preexperiment_paper("domain", PROBLEM, SOLUTION, rq, plan, model=FakePaperModel())
        explicit = dict(CONFIG, rq_designs=[dict(d, rq_id="RQ%d" % (i + 1)) for i, d in enumerate(DESIGNS)])
        self.assertEqual(build_experiment_plan(rq, rq["default_selected_ids"], explicit)["status"], "ready")

    def test_overall_and_ablation_require_real_declared_comparisons(self):
        for index in (0, 2):
            override = dict(copy.deepcopy(DESIGNS[index]), rq_id="RQ%d" % (index + 1), methods=["archive"])
            plan = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], dict(CONFIG, rq_designs=[override]))
            self.assertEqual(plan["status"], "needs_design")
            self.assertEqual(plan["cells"], [])
            self.assertTrue(plan["design_gaps"][0]["code"].endswith("requires_two_methods"))
            plan["status"], plan["design_gaps"] = "ready", []
            seal(plan, "plan_sha256")
            with self.assertRaisesRegex(ValueError, "needs_design"):
                generate_preexperiment_paper("domain", PROBLEM, SOLUTION, self.matrix, plan, model=FakePaperModel())

    def test_unknown_duplicate_and_malformed_design_overrides_rejected(self):
        valid = dict(DESIGNS[0], rq_id="RQ1")
        for overrides in ({}, [dict(valid, rq_id="unknown")], [valid, valid], [None], [dict(valid, rationale="")],
                          [dict(valid, conditions=["default", "default"])], [dict(valid, methods="archive")]):
            with self.subTest(overrides=overrides), self.assertRaises(ValueError):
                build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], dict(CONFIG, rq_designs=overrides))

    def test_cell_limit_counts_conditions_in_each_rq_not_unused_global_options(self):
        harness = copy.deepcopy(HARNESS)
        harness["conditions"] = ["condition-%d" % i for i in range(20)]
        def edit(reply):
            for dimension in reply["dimensions"]:
                dimension["design"]["conditions"] = harness["conditions"]
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel(edit))
        with self.assertRaisesRegex(ValueError, "120 cells"):
            build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)

    def test_one_to_three_rqs_allowed_but_unknown_duplicate_or_empty_rejected(self):
        self.assertEqual(build_experiment_plan(self.matrix, ["RQ1", "RQ2"], CONFIG)["status"], "ready")
        for selected in (["RQ1", "RQ2", "unknown"], ["RQ1", "RQ2", "RQ3", "RQ1"], []):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                build_experiment_plan(self.matrix, selected, CONFIG)

    def test_high_text_similarity_does_not_approve_a_new_outcome(self):
        revised = self.matrix["dimensions"][0]["question"] + " after one year?"
        rid = self.matrix["dimensions"][0]["id"]
        plan = build_experiment_plan(self.matrix, [rid], dict(CONFIG, rq_questions={rid: revised}))
        self.assertEqual(plan["status"], "needs_design")
        self.assertEqual(plan["question_override_audit"][0]["audit_source"], "review_required")

    def test_question_override_target_change_requires_review(self):
        matrix = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel())
        config = dict(CONFIG, rq_questions={"RQ1": "Does the method improve long-term memory retention after one year?"})
        plan = build_experiment_plan(matrix, ["RQ1"], config)
        self.assertEqual(plan["status"], "needs_design")
        self.assertTrue(any(gap["code"] == "question_override_requires_review" for gap in plan["design_gaps"]))

    def test_valid_semantic_audit_allows_operationalization(self):
        matrix = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel())
        original = matrix["dimensions"][0]["question"]
        revised = "Does the method improve long-term memory retention after one year?"
        design = matrix["dimensions"][0]["design"]
        binding_design = {key: design.get(key) for key in ("methods", "datasets", "metrics", "conditions",
                          "rationale", "decision_criteria", "answerability")}
        binding = canonical_sha256({"original_question": original, "revised_question": revised,
                                    "design": binding_design, "harness_sha256": matrix["input_sha256"]["harness"]})
        config = dict(CONFIG, rq_questions={"RQ1": revised}, question_override_audit={"RQ1": {
            "revision_level": "operationalization", "ok": True, "binding_sha256": binding,
            "issues": [], "summary": "The revised design includes longitudinal observation."}})
        plan = build_experiment_plan(matrix, ["RQ1"], config)
        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["question_override_audit"][0]["audit_source"], "semantic_review")

    def test_brief_frequency_marks_unassessed_papers(self):
        prior = [{"candidate_id": "RQ1", "question": "Does the complete method beat the baseline?",
                  "kind": "overall", "evidence_for": [{"paper_id": "doi:10.1234/archive", "evidence_ref": "SP1"}]}]
        result = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(), rq_brief=prior)
        dimension = result["dimensions"][0]
        self.assertEqual(dimension["candidate_evidence_count"], 1)
        self.assertEqual(dimension["unassessed_count"], 2)
        self.assertIsNone(dimension["domain_frequency"])

    def test_claim_scope_is_bound_into_experiment_plan(self):
        base = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], CONFIG)
        question_hash, design_hash = _claim_scope_binding(base["questions"], base["rq_designs"])
        scope = {"coherent": True, "affects_main_claim": False, "allowed_scope": "main_claim",
                 "missing_comparison": "", "summary": "Matched controls support the main claim.",
                 "reviewed_rq_ids": self.matrix["default_selected_ids"],
                 "reviewed_questions_sha256": question_hash, "reviewed_design_sha256": design_hash}
        scope["sha256"] = canonical_sha256(scope)
        plan = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], dict(CONFIG, claim_scope=scope))
        self.assertEqual(plan["status"], "ready")
        self.assertEqual(plan["claim_scope"], scope)
        self.assertNotEqual(plan["plan_sha256"], build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], CONFIG)["plan_sha256"])

    def test_claim_scope_can_block_main_claim(self):
        base = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], CONFIG)
        question_hash, design_hash = _claim_scope_binding(base["questions"], base["rq_designs"])
        scope = {"coherent": False, "affects_main_claim": True, "allowed_scope": "none",
                 "missing_comparison": "The matched control is missing.", "summary": "The main claim is unsupported.",
                 "reviewed_rq_ids": self.matrix["default_selected_ids"],
                 "reviewed_questions_sha256": question_hash, "reviewed_design_sha256": design_hash}
        scope["sha256"] = canonical_sha256(scope)
        plan = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], dict(CONFIG, claim_scope=scope))
        self.assertEqual(plan["status"], "needs_design")
        self.assertTrue(any(gap["code"] == "claim_scope_blocks_main_claim" for gap in plan["design_gaps"]))

    def test_claim_scope_rejects_stale_question_or_design_fingerprint(self):
        base = build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], CONFIG)
        question_hash, design_hash = _claim_scope_binding(base["questions"], base["rq_designs"])
        for field in ("reviewed_questions_sha256", "reviewed_design_sha256"):
            scope = {"coherent": True, "affects_main_claim": False, "allowed_scope": "main_claim",
                     "missing_comparison": "", "summary": "Matched controls support the main claim.",
                     "reviewed_rq_ids": self.matrix["default_selected_ids"],
                     "reviewed_questions_sha256": question_hash, "reviewed_design_sha256": design_hash}
            scope[field] = "f" * 64
            scope["sha256"] = canonical_sha256(scope)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "fingerprint"):
                build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], dict(CONFIG, claim_scope=scope))

    def test_config_missing_not_inferred(self):
        for field in CONFIG:
            config = copy.deepcopy(CONFIG)
            del config[field]
            with self.subTest(field=field), self.assertRaises(ValueError):
                build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], config)

    def test_invalid_and_unbounded_configuration(self):
        variants = [{"seeds": [True]}, {"seeds": [0]}, {"seeds": [1.0]}, {"seeds": list(range(1, 22))},
                    {"seeds": []}, {"budget_seconds": 86401}, {"budget_seconds": -1},
                    {"budget_seconds": True}, {"metrics": [{"id": "x", "unit": ""}]},
                    {"methods": ["x", "x"]}, {"datasets": []}, {"methods": ["{{RESULT:FAKE}}"]},
                    {"datasets": ["d%d" % i for i in range(20)], "methods": ["a", "b", "c"]}]
        for update in variants:
            config = copy.deepcopy(CONFIG)
            config.update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                build_experiment_plan(self.matrix, self.matrix["default_selected_ids"], config)

    def test_matrix_drift_rejected(self):
        self.matrix["dimensions"][0]["question"] = "changed"
        with self.assertRaisesRegex(ValueError, "hash drift"):
            build_experiment_plan(self.matrix, ["RQ1", "RQ2", "RQ3"], CONFIG)


class ResearchFlowPaperTest(unittest.TestCase):
    def test_styled_markdown_preserves_pending_slots_in_grouped_rows(self):
        from research_agent.paper_tables import render_table_markdown

        table = {"caption": "Comparison", "headers": ["Method", "Accuracy"],
                 "rows": [{"group": "Overall", "values": ["Baseline", "xxx"], "cell_ids": ["a"]},
                          {"group": "Overall", "values": ["Proposed", "xxx"], "cell_ids": ["b"]}]}
        slots = [{"cell_id": cell, "token": "{{RESULT:" + cell + "}}"} for cell in ("a", "b")]
        markdown = render_table_markdown(table, slots)
        self.assertEqual(markdown.count("**Overall**"), 1)
        for slot in slots:
            self.assertEqual(markdown.count(slot["token"]), 1)

    def test_claim_scope_reaches_outline_sections_and_audit(self):
        rq, plan, _ = artifacts()
        model = FakePaperModel()
        scope = {"allowed_scope": "narrowed", "affects_main_claim": False,
                 "missing_comparison": "No matched history-only control exists.",
                 "summary": "Only complete-strategy differences can be claimed."}
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=model,
                                             claim_scope=scope)
        relevant = [payload for payload in model.payloads if payload["task"] in
                    ("paper_outline", "paper_section", "audit_preexperiment", "audit_preexperiment_missing")]
        self.assertTrue(relevant)
        self.assertTrue(all(payload.get("claim_scope") == scope for payload in relevant))

    def test_paper_inherits_claim_scope_from_plan(self):
        rq = matrix()
        base = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        question_hash, design_hash = _claim_scope_binding(base["questions"], base["rq_designs"])
        scope = {"coherent": True, "affects_main_claim": False, "allowed_scope": "main_claim",
                 "missing_comparison": "", "summary": "Matched controls support the main claim.",
                 "reviewed_rq_ids": rq["default_selected_ids"],
                 "reviewed_questions_sha256": question_hash, "reviewed_design_sha256": design_hash}
        scope["sha256"] = canonical_sha256(scope)
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(CONFIG, claim_scope=scope))
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=FakePaperModel())
        self.assertEqual(paper["claim_scope"], scope)

    def test_full_paper_sections_budget_tables_and_escaped_svg(self):
        model = FakePaperModel()
        rq, plan, paper = artifacts(model)
        self.assertEqual([section["id"] for section in paper["sections"]], list(SECTIONS))
        self.assertEqual(len(model.payloads), 8)
        self.assertEqual(paper["status"], "ready_for_confirmation")
        self.assertFalse(paper["submission_ready"])
        self.assertTrue(paper["audit"]["ok"])
        self.assertTrue(paper["fixture_mode"])
        for section in paper["sections"]:
            self.assertLessEqual(section["budget_min"], section["word_count"])
            self.assertLessEqual(section["word_count"], section["budget_max"])
        counts = {s["id"]: s["word_count"] for s in paper["sections"]}
        self.assertGreater(counts["method"] + counts["experiments"], sum(counts.values()) / 2)
        self.assertEqual(len(paper["slots"]), len(plan["cells"]))
        self.assertEqual(len(paper["tables"]), 3)
        self.assertEqual([table["caption"] for table in paper["tables"]], [
            "RQ1: Overall comparison", "RQ2: Within-method diagnostic", "RQ3: Ablation or configuration contrast"])
        self.assertIn("RQ2: Within-method diagnostic", paper["latex"])
        table_cell_ids = [cell_id for table in paper["tables"] for cell_id in table["cell_ids"]]
        self.assertEqual(set(table_cell_ids), {cell["cell_id"] for cell in plan["cells"]})
        self.assertEqual(len(table_cell_ids), len(plan["cells"]))
        self.assertEqual(paper["experiment_plan_sha256"], plan["plan_sha256"])
        self.assertIn("Sentence 3", model.payloads[0]["section_requirements"])
        self.assertIn("This work", paper["markdown"])
        self.assertEqual(len(paper["contributions"]), 1)
        self.assertTrue(paper["latex"].startswith(r"\documentclass[sigconf,anonymous,review]{acmart}"))
        self.assertLess(paper["latex"].index(r"\end{abstract}"), paper["latex"].index(r"\maketitle"))
        self.assertIn(r"\begin{table*}", paper["latex"])
        self.assertNotIn(r"\begin{longtable}", paper["latex"])
        self.assertIn(r"\cite{REF-01}", paper["latex"])
        self.assertIn(r"\begin{tikzpicture}", paper["latex"])
        self.assertIn("Experiment settings", paper["latex"])
        self.assertEqual(paper["experiment_settings"]["seeds"], plan["seeds"])
        self.assertEqual(paper["experiment_settings"]["rq_designs"], plan["rq_designs"])
        self.assertGreaterEqual(paper["latex"].count(" & xxx"), len(plan["cells"]))
        self.assertEqual(paper["markdown"].count("{{RESULT:"), len(plan["cells"]))
        self.assertIn("| RQ | Dataset | Method |", paper["markdown"])
        for slot in paper["slots"]:
            self.assertEqual(paper["markdown"].count(slot["token"]), 1)
            self.assertEqual(slot["status"], "pending_evidence")
        figure = paper["figures"][0]
        ET.fromstring(figure["svg"])
        self.assertIn("&lt;store&gt; &amp;", figure["svg"])
        self.assertEqual(sum(f["kind"] == "result_placeholder" for f in paper["figures"]), 3)
        self.assertTrue(paper["layout"]["budget_policy"]["references_tables_figures_included"])
        self.assertFalse(paper["layout"]["budget_policy"]["physical_page_count_guaranteed"])
        self.assertEqual(paper["paper_sha256"], canonical_sha256({k: v for k, v in paper.items() if k != "paper_sha256"}))

    def test_answerability_table_supports_group_and_count_columns(self):
        plan = {"rq_designs": [{"rq_id": "RQ1", "methods": ["baseline"], "datasets": ["data"],
                                "conditions": ["default"], "metrics": [{"id": "false_positive_rate", "unit": "ratio"}],
                                "splits": ["default"], "answerability": {"result_table": {"columns": [
                                    {"key": "group_name", "label": "Group", "role": "dimension"},
                                    {"key": "benign_count", "label": "Benign requests", "role": "count", "binding": {"field": "benign_count", "aggregation": "sum"}},
                                    {"key": "false_positive_count", "label": "False positives", "role": "count", "binding": {"field": "false_positive_count", "aggregation": "sum"}},
                                    {"key": "false_positive_rate", "label": "False positive rate", "role": "metric", "binding": {"metric": "false_positive_rate", "unit": "ratio", "aggregation": "mean"}},
                                ]}}}]}
        table = _answerability_tables(plan)[0]
        self.assertIn("| Group | Benign requests | False positives | False positive rate |", table["markdown"])
        self.assertEqual(table["rows"][0]["group_name"], "pending")
        self.assertEqual(table["rows"][0]["benign_count"], "xxx")

    def test_answerability_result_table_reaches_m5_markdown_and_latex(self):
        _, _, paper = artifacts()
        table = paper["answerability_tables"][0]
        self.assertEqual([column["key"] for column in table["columns"]], ["method", "metric", "mean", "std"])
        self.assertIn("| Method | Metric | Mean | Sample SD |", paper["markdown"])
        self.assertIn("answerability table", paper["latex"])
        self.assertTrue(all(row["mean"] == "xxx" for row in table["rows"]))

    def test_float_layout_uses_answerability_as_default_without_duplicate_slot_table(self):
        _, plan, paper = artifacts()
        self.assertEqual(paper["asset_rendering"]["float_layout"], "v1")
        self.assertNotIn("RQ1: Overall comparison", paper["markdown"])
        self.assertNotIn("RQ1: Overall comparison", paper["latex"])
        self.assertLess(paper["markdown"].index("RQ1 answerability table"),
                        paper["markdown"].index("RQ2: Within-method diagnostic"))
        self.assertEqual(paper["markdown"].count("{{RESULT:"), len(plan["cells"]))
        self.assertEqual(paper["markdown"].count("\n<!-- {{RESULT:"), len(paper["tables"][0]["cell_ids"]))

    def test_float_layout_replaces_answerability_with_optimized_table_except_extra_groups(self):
        from research_agent.paper_tables import build_tables

        _, plan, paper = artifacts()
        design = {"labels": {}, "captions": {}, "layouts": {}}
        tables = build_tables(plan, paper["slots"], design, paper["layout"]["language"])
        optimized = apply_table_design(paper, design, tables)
        self.assertNotIn("RQ1 answerability table", optimized["markdown"])
        self.assertNotIn("RQ1 answerability table", optimized["latex"])
        self.assertEqual(optimized["markdown"].count("{{RESULT:"), len(plan["cells"]))

        grouped = copy.deepcopy(paper)
        answerability = grouped["answerability_tables"][0]
        answerability["row_key"].append("group_name")
        answerability["columns"].append({"key": "group_name", "label": "Group", "role": "dimension"})
        for row in answerability["rows"]:
            row["group_name"] = "pending"
        answerability["markdown"] = _answerability_markdown(answerability)
        optimized_grouped = apply_table_design(grouped, design, tables)
        self.assertEqual(optimized_grouped["markdown"].count("RQ1 answerability table"), 1)
        self.assertEqual(optimized_grouped["latex"].count("RQ1 answerability table"), 1)

    def test_float_layout_legacy_render_and_m6_fill_stay_compatible(self):
        from research_agent.research_flow_latex import render_working_latex

        _, plan, paper = artifacts()
        legacy = copy.deepcopy(paper)
        legacy["asset_rendering"].pop("float_layout")
        if not legacy["asset_rendering"]:
            legacy.pop("asset_rendering")
        legacy["markdown"] = _render(legacy)
        legacy["latex"] = render_working_latex(legacy)
        legacy.pop("paper_sha256")
        seal(legacy, "paper_sha256")
        self.assertEqual(_render(legacy), legacy["markdown"])
        self.assertEqual(render_working_latex(legacy), legacy["latex"])
        self.assertIn("RQ1: Overall comparison", legacy["markdown"])
        self.assertIn("RQ1 answerability table", legacy["markdown"])

        relaid_out = relayout_paper(legacy)
        self.assertEqual(relaid_out["asset_rendering"]["float_layout"], "v1")
        self.assertTrue(relaid_out["audit"]["relayout"])
        self.assertNotIn("RQ1: Overall comparison", relaid_out["markdown"])
        for field in ("sections", "slots", "tables", "answerability_tables", "figures", "layout"):
            self.assertEqual(relaid_out[field], legacy[field], field)
        filled = fill_working_draft(legacy, plan, receipt_for(plan, legacy))
        self.assertEqual(filled["status"], "filled_unpublished")
        self.assertNotIn("{{RESULT:", filled["markdown"])

    def test_single_column_layout_uses_content_width_and_legacy_rule(self):
        from research_agent.paper_tables import render_table_latex, table_single_column

        table = {"id": "short", "caption": "Short table", "note": "note", "pending": "Pending",
                 "headers": ["Method", "A", "B", "C"], "label_columns": 1, "metric_groups": [],
                 "primary_columns": [], "rows": [{"values": ["short", "1", "2", "3"]}], "single_column": False}
        self.assertTrue(table_single_column(table, True))
        self.assertFalse(table_single_column(table, False))
        rendered = render_table_latex(table, float_layout=True)
        self.assertIn(r"\begin{table}[t]", rendered)
        self.assertIn(r"\begin{tabularx}{\columnwidth}", rendered)
        self.assertNotIn(r"\begin{table*}", rendered)
        self.assertFalse(table_single_column(dict(table, headers=["Method", "A", "B", "C", "D"]), True))
        self.assertTrue(table_single_column(dict(table, rows=[{"values": ["x" * 61, "1", "2", "3"]}]), True))
        self.assertFalse(table_single_column(dict(table, rows=[{"values": ["x" * 62, "1", "2", "3"]}]), True))

    def test_twocol_float_layout_tunes_floats_and_barriers_only_before_references(self):
        _, _, paper = artifacts(layout={"profile_id": "icml_10p_en", "language": "en", "target_pages": 10})
        latex = paper["latex"]
        self.assertIn(r"\renewcommand{\topfraction}{0.8}", latex)
        self.assertIn(r"\setcounter{topnumber}{1}", latex)
        self.assertEqual(latex.count(r"\FloatBarrier"), 1)
        self.assertGreater(latex.index(r"\FloatBarrier"), latex.index(r"\section{Discussion}"))
        self.assertLess(latex.index(r"\FloatBarrier"), latex.index(r"\begin{thebibliography}"))

    def test_targeted_rewrite_reuses_other_sections(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        facts = {"code_sha256": HARNESS["code_sha256"], "entry_paths": []}
        first = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=FakePaperModel(),
                                             method_facts=facts)
        model = FakePaperModel()
        second = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                              layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=model,
                                              method_facts=facts, previous_paper=first,
                                              rewrite_sections=["introduction"])
        drafted = [payload["section_id"] for payload in model.payloads if payload.get("task") == "paper_section"]
        self.assertEqual(drafted, ["introduction"])
        self.assertFalse(any(payload.get("task") == "paper_outline" for payload in model.payloads))
        self.assertEqual(second["sections"][1]["text"], first["sections"][1]["text"])

    def test_eight_page_profile_gives_introduction_and_related_work_more_share(self):
        _, _, legacy = artifacts(layout={"profile_id": "meeting_6p", "language": "en", "target_pages": 6})
        _, _, extended = artifacts(layout={"profile_id": "meeting_8p", "language": "en", "target_pages": 8})
        layout = extended["layout"]
        self.assertEqual(layout["target_pages"], 8)
        for section in ("introduction", "related_work"):
            self.assertGreater(layout["section_weights"][section], legacy["layout"]["section_weights"][section])
        self.assertEqual(sum(layout["section_weights"].values()), 100)
        self.assertTrue(layout["budget_policy"]["references_tables_figures_included"])

    def test_chinese_budget_uses_characters(self):
        _, _, paper = artifacts(layout={"language": "zh", "target_pages": 6})
        self.assertEqual(paper["layout"]["budget_policy"]["unit"], "han_characters_plus_latin_words")
        self.assertGreater(sum(s["word_count"] for s in paper["sections"]), 3000)

    def test_meeting_six_page_profile_keeps_method_and_experiments_majority(self):
        _, _, paper = artifacts(layout={"profile_id": "meeting_6p", "language": "zh", "target_pages": 6})
        self.assertEqual(paper["layout"]["profile_id"], "meeting_6p")
        self.assertIn("方法", paper["layout"]["profile_note"])
        budgets = paper["layout"]["section_budgets"]
        major = budgets["method"]["max"] + budgets["experiments"]["max"]
        other = sum(budgets[key]["max"] for key in SECTIONS if key not in ("method", "experiments"))
        self.assertGreater(major, other)
        self.assertFalse(paper["layout"]["budget_policy"]["physical_page_count_guaranteed"])

    def test_budget_repaired_once_and_never_padded_by_program(self):
        def edit(payload, reply):
            if payload["section_id"] == "method" and "repair" not in payload:
                reply["text"] = "Too short."
        model = FakePaperModel(edit)
        _, _, paper = artifacts(model)
        methods = [p for p in model.payloads if p.get("section_id") == "method"]
        self.assertEqual(len(methods), 2)
        self.assertIn("repair", methods[1])
        self.assertNotIn("Too short", paper["markdown"])

    def test_budget_deviation_is_reported_after_one_repair(self):
        for longer in (False, True):
            def edit(payload, reply):
                if payload["section_id"] == "abstract":
                    reply["text"] = ("protocol. " * (payload["budget"]["max"] + 10)
                                     if longer else "A brief design summary.") + " [REF-01]."
            with self.subTest(longer=longer):
                model = FakePaperModel(edit)
                _, plan, paper = artifacts(model)
                attempts = [row for row in model.payloads if row.get("section_id") == "abstract"]
                self.assertEqual(len(attempts), 2)
                self.assertIn("repair", attempts[1])
                self.assertTrue(paper["audit"]["ok"])
                self.assertEqual(paper["status"], "ready_for_confirmation")
                if longer:
                    self.assertTrue(paper["audit"]["checks"]["section_budgets"])
                    self.assertEqual(paper["audit"]["budget_deviations"], [])
                else:
                    self.assertFalse(paper["audit"]["checks"]["section_budgets"])
                    note, = paper["audit"]["budget_deviations"]
                    self.assertEqual(note["section_id"], "abstract")
                    self.assertFalse(note["min"] <= note["actual"] <= note["max"])
                self.assertGreaterEqual(paper["latex"].count(" & xxx"), len(plan["cells"]))

    def test_null_semantic_audit_lists_are_supplemented(self):
        audit = {"unmeasured_effect_claims": None, "unsupported_result_numbers": [],
                 "duplicate_questions": [], "section_structure_gaps": [], "editorial_suggestions": []}
        _, _, paper = artifacts(FakePaperModel(audit=audit))
        self.assertTrue(paper["audit"]["ok"])
        self.assertEqual(paper["audit"]["checks"]["model_semantic_review"]["audit_supplement"]["missing_fields"],
                         ["unmeasured_effect_claims"])

    def test_missing_semantic_audit_lists_remain_not_evaluated(self):
        class IncompleteAuditModel(FakePaperModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "audit_preexperiment_missing":
                    return json.dumps({field: None for field in payload["missing_fields"]})
                return super().complete(messages, json_mode=json_mode)

        audit = {"unmeasured_effect_claims": None, "unsupported_result_numbers": [],
                 "duplicate_questions": [], "section_structure_gaps": [], "editorial_suggestions": []}
        _, _, paper = artifacts(IncompleteAuditModel(audit=audit))
        self.assertEqual(paper["status"], "needs_input")
        self.assertFalse(paper["audit"]["ok"])
        self.assertEqual(paper["audit"]["not_evaluated_fields"], ["unmeasured_effect_claims"])
        self.assertIn("semantic_audit_incomplete", paper["audit"]["readiness_blockers"])

    def test_optional_editorial_review_does_not_block_the_paper(self):
        fields = ("unmeasured_effect_claims", "unsupported_result_numbers", "duplicate_questions", "section_structure_gaps")
        audit = {key: [] for key in fields}
        audit["editorial_suggestions"] = ["Consider shortening the opening paragraph."]
        _, _, paper = artifacts(FakePaperModel(audit=audit))
        self.assertTrue(paper["audit"]["ok"])
        self.assertEqual(paper["audit"]["editorial_suggestions"], audit["editorial_suggestions"])

    def test_code_excerpt_numbers_are_valid_method_sources(self):
        rq, plan, paper = artifacts()
        _check_prose("The threshold is 0.05.", "method", paper["references"], plan, rq["contexts"], "text",
                     [{"path": "gate.py", "text": "threshold = 0.05"}])

    def test_metric_cutoff_names_are_not_prose_result_numbers(self):
        rq, plan, paper = artifacts()
        _check_prose("We evaluate Evidence Recall@10 on the final context.", "introduction",
                     paper["references"], plan, rq["contexts"], "text")

    def test_numeric_error_includes_sentence_and_source_hint(self):
        rq, plan, paper = artifacts()
        contexts = copy.deepcopy(rq["contexts"])
        contexts["doi:10.1234/archive"].append({"ref": "SP-NUM", "source_id": "S1", "page": 9,
                                                "section": "Methods", "start": 0, "text": "The prior threshold was 0.8."})
        with self.assertRaisesRegex(ValueError, "sentence: The prior threshold was 0.8.*available sources: 0.8: REF-01"):
            _check_prose("The prior threshold was 0.8.", "method", paper["references"], plan, contexts, "text")

    def test_prose_number_check_defaults_off_and_preserves_other_guards(self):
        def edit(payload, reply):
            if payload["section_id"] == "abstract":
                reply["text"] += " We measured 27.5% accuracy."
        model = FakePaperModel(edit)
        _, _, paper = artifacts(model, check_numbers=None)
        self.assertFalse(paper["layout"]["check_prose_numbers"])
        self.assertFalse(paper["audit"]["checks"]["prose_number_check_enabled"])
        self.assertFalse(paper["audit"]["checks"]["no_prewritten_effects"])
        self.assertTrue(paper["audit"]["ok"])
        self.assertIn("27.5% accuracy", paper["markdown"])
        self.assertTrue(any("unregistered prose number" in warning and "27.5%" in warning
                            for warning in paper["warnings"]))
        with self.assertRaisesRegex(ValueError, "unregistered prose number"):
            artifacts(FakePaperModel(edit), check_numbers=True)
        bad_citation = FakePaperModel(lambda payload, reply: reply.update(text=reply["text"] + " [REF-99]"))
        with self.assertRaisesRegex(ValueError, "illegal citation"):
            artifacts(bad_citation, check_numbers=None)
        with self.assertRaisesRegex(ValueError, "check_prose_numbers must be boolean"):
            artifacts(layout={"language": "en", "target_pages": 6, "check_prose_numbers": "false"}, check_numbers=None)

    def test_registered_guardrail_criteria_allow_hypothetical_rate(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(
            CONFIG, rq_designs=[dict(copy.deepcopy(DESIGNS[0]), rq_id="RQ1",
                                     decision_criteria=["Support requires marginal_fpr <= 0.05."])]))
        sentence = ("A marginal FPR at or below the 0.05 guardrail in the registered decision criteria would pass "
                    "this rule while the affected stratum experiences a far higher block rate, and the evidence "
                    "score—built from the same features that define the failing regime—gives no warning.")
        _check_prose(sentence, "introduction", [], plan, {}, "text")
        for observed in ("The measured marginal FPR would pass the 0.05 guardrail.",
                         "The accuracy was 0.05 and would pass the guardrail."):
            with self.subTest(observed=observed):
                with self.assertRaisesRegex(ValueError, "unregistered prose number"):
                    _check_prose(observed, "introduction", [], plan, {}, "text")
        with self.assertRaisesRegex(ValueError, "unregistered prose number"):
            _check_prose(sentence.replace("0.05", "0.06"), "method", [], plan, {}, "text")

    def test_background_numbers_outside_method_are_left_to_semantic_review(self):
        def edit(payload, reply):
            if payload["section_id"] == "introduction":
                reply["text"] += " Prior work evaluated a 1% threshold [REF-01]."
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertIn("1% threshold", paper["markdown"])

    def test_measured_result_numbers_remain_blocked_outside_method(self):
        def edit(payload, reply):
            if payload["section_id"] == "introduction":
                reply["text"] += " We achieved 90% accuracy."
        with self.assertRaisesRegex(ValueError, "unregistered prose number"):
            artifacts(FakePaperModel(edit))

    def test_measured_zero_or_one_is_not_treated_as_math_constant(self):
        for sentence in ("The observed error was 0.", "The measured gain was 1.", "The error was 0.",
                         "The score was 1.", "We obtained 0.", "The metric was 1.",
                         "Set indicator = 1; the observed error was 0.",
                         "Between zero and one, the measured error was 0.",
                         "The measured gain was between 0 and 1.", "The observed errors were 0 and 1.",
                         "The observed accuracy = 99.7.", "The measured score = 42.", "The observed error = 0%.",
                         "The result = 0.", "The loss = 1.", "The error = 0.", "The outcome was between 0 and 1.",
                         "The measurement = 0.", "The observation = 1.", "The failure rate = 1.", "The performance = 0.",
                         "The result vector = 0.", "The result vector was between 0 and 1.",
                         "The output = 0.", "The response = 1.", "The prediction = 0.", "The reading = 1.",
                         "The measured accuracy was at the threshold of 0.8.",
                         "The observed error was below the threshold of 0.",
                         "The measured gain was 1 at the target threshold.",
                         "The computed finding = 0.", "The empirical finding = 0.", "The recorded finding = 0.",
                         "The assay = 0.", "The calculated number = 1."):
            with self.subTest(sentence=sentence):
                def edit(payload, reply):
                    if payload["section_id"] == "method":
                        reply["text"] += " " + sentence
                with self.assertRaisesRegex(ValueError, "unregistered prose number"):
                    artifacts(FakePaperModel(edit))

    def test_math_zero_one_indicators_are_allowed(self):
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " The result vector uses 0 and 1 as indicators."
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertIn("uses 0 and 1 as indicators", paper["markdown"])

    def test_unthreshold_rationale_number_is_not_globally_allowed(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(
            CONFIG, rq_designs=[dict(copy.deepcopy(DESIGNS[0]), rq_id="RQ1",
                                     rationale="SP1 uses threshold 99.7.")]))
        model = FakePaperModel(lambda p, r: r.update(text=r["text"] + " The prior threshold was 99.7."))
        with self.assertRaisesRegex(ValueError, "unregistered prose number"):
            generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                         layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=model)

    def test_explicit_source_code_threshold_remains_a_design_number(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(
            CONFIG, rq_designs=[dict(copy.deepcopy(DESIGNS[0]), rq_id="RQ1",
                                     rationale="The source code uses threshold 0.8.",
                                     decision_criteria=["threshold 0.8"])]))
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " The threshold is 0.8."
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True},
                                             model=FakePaperModel(edit))
        self.assertIn("threshold is 0.8", paper["markdown"])

    def test_decision_criteria_numbers_do_not_allow_measured_claims(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(
            CONFIG, rq_designs=[dict(copy.deepcopy(DESIGNS[0]), rq_id="RQ1",
                                     decision_criteria=["threshold 0.8"])]))
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " The measured accuracy was 0.8."
        with self.assertRaisesRegex(ValueError, "unregistered prose number"):
            generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                         layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=FakePaperModel(edit))

    def test_decision_criteria_ignore_ids_and_parse_scientific_numbers(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(
            CONFIG, rq_designs=[dict(copy.deepcopy(DESIGNS[0]), rq_id="RQ1",
                                     decision_criteria=["Compare RQ1 and RQ2", "threshold 1e-3", "threshold .5"])]))
        self.assertEqual(plan["rq_designs"][0]["decision_criteria"], ["Compare RQ1 and RQ2", "threshold 1e-3", "threshold .5"])
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " The thresholds are 1e-3 and .5."
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=FakePaperModel(edit))
        self.assertIn("thresholds are 1e-3 and .5", paper["markdown"])

    def test_decision_criteria_numbers_normalize_and_allow_design_context(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(
            CONFIG, rq_designs=[dict(copy.deepcopy(DESIGNS[0]), rq_id="RQ1",
                                     decision_criteria=["threshold 0.50", "threshold .5", "threshold 1E-3"])]))
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " The threshold value is 0.5, the maximum rate is 0.5, the target value is 1, and the scientific threshold is 1e-3."
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=FakePaperModel(edit))
        self.assertIn("threshold value is 0.5", paper["markdown"])
        self.assertIn("scientific threshold is 1e-3", paper["markdown"])

    def test_number_normalization_preserves_precision_units_and_bounds_exponents(self):
        self.assertEqual(_normalize_number("0.123456789012345678901234567890"), "0.12345678901234567890123456789")
        self.assertEqual(_normalize_number("50%"), "50%")
        self.assertNotEqual(_normalize_number("50%"), _normalize_number("50"))
        self.assertEqual(_normalize_number("1e100000"), "1e100000")
        self.assertEqual(_normalize_number("0.0"), "0")
        self.assertEqual(_normalize_number("0E+3"), "0")
        self.assertEqual(_normalize_number("0.0%"), "0%")

    def test_english_trimming_preserves_sentence_spaces(self):
        trimmed = _trim_to_budget("First sentence. Second sentence. Third sentence.", "en", 4)
        self.assertEqual(trimmed, "First sentence. Second sentence.")

    def test_missing_planned_citation_is_editorial_not_blocking(self):
        class MissingCitationModel(FakePaperModel):
            def complete(self, messages, json_mode=True):
                reply = json.loads(super().complete(messages, json_mode=json_mode))
                if json.loads(messages[-1]["content"])["task"] == "paper_outline":
                    reply["sections"]["related_work"] = "Compare the closest archive evaluation work."
                return json.dumps(reply)

        model = MissingCitationModel(citation_plan={"related_work": ["REF-01", "REF-02"]})
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=model,
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        self.assertEqual(paper["status"], "ready_for_confirmation", paper["audit"]["citation_coverage"])
        self.assertTrue(paper["audit"]["ok"])
        self.assertIn("missing_planned_citations_by_section", paper["audit"]["editorial_issues"])

    def test_budget_deviation_is_editorial_not_blocking(self):
        def edit(payload, reply):
            if payload["section_id"] == "conclusion":
                reply["text"] = "Short."
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertEqual(paper["status"], "ready_for_confirmation")
        self.assertTrue(paper["audit"]["ok"])
        self.assertIn("section_budget_deviations", paper["audit"]["editorial_issues"])

    def test_planned_pending_language_is_not_a_placeholder(self):
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " The implementation awaits follow-up experiments."
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertIn("awaits follow-up experiments", paper["markdown"])
        rq, plan, _ = artifacts()
        _check_prose("具体实现待补实验验证。", "method", paper["references"], plan, rq["contexts"], "text")

    def test_unknown_citations_placeholders_and_unverified_numbers_rejected(self):
        bad = ["[REF-99]", "[1]", "{{RESULT:unknown}}", "{{FIGURE:new}}", "TODO", "待补", "[REF-01](https://evil.test)",
               "We achieve accuracy of 90%."]
        for suffix in bad:
            model = FakePaperModel(lambda p, r: r.update(text=r["text"] + " " + suffix))
            with self.subTest(suffix=suffix), self.assertRaises(ValueError):
                artifacts(model)

    def test_unregistered_numbers_in_experiments_cannot_avoid_summary_checks(self):
        for phrase in ("Utility is 0.93.", "A measurement of 987654 points.", "utility is 3."):
            def edit(payload, reply):
                if payload["section_id"] == "experiments":
                    reply["text"] = reply["text"].replace("[REF-01]", "") + " " + phrase
            with self.subTest(phrase=phrase), self.assertRaises(ValueError):
                artifacts(FakePaperModel(edit))

    def test_unregistered_number_repairs_only_the_affected_section(self):
        def edit(payload, reply):
            if payload["section_id"] == "introduction" and "repair" not in payload:
                reply["contributions"] = ["We observe a gain of 987654 points."]

        model = FakePaperModel(edit)
        _, _, paper = artifacts(model)
        intro = [call for call in model.payloads if call.get("section_id") == "introduction"]
        self.assertEqual(len(intro), 2)
        self.assertIn("introduction.contributions[1]", intro[1]["repair"]["error"])
        self.assertIn("987654", intro[1]["repair"]["error"])
        self.assertEqual(sum(call.get("section_id") == "abstract" for call in model.payloads), 1)
        self.assertNotIn("987654", paper["markdown"])

    def test_repeated_unregistered_number_identifies_the_field_and_stops(self):
        def edit(payload, reply):
            if payload["section_id"] == "abstract":
                reply["text"] += " We measured 27.5% accuracy."

        model = FakePaperModel(edit)
        with self.assertRaisesRegex(ValueError, r"abstract\.text.*27\.5%"):
            artifacts(model)
        self.assertEqual([call["section_id"] for call in model.payloads], ["abstract", "abstract"])

    def test_design_seed_numbers_remain_usable(self):
        def edit(payload, reply):
            if payload["section_id"] == "experiments":
                reply["text"] += " The protocol uses 3 and 7 as seeds."
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertIn("uses 3 and 7 as seeds", paper["markdown"])

    def test_cited_domain_and_technology_numbers_remain_usable_without_repair(self):
        source = literature()
        source["spans"][0]["text"] += " The authors evaluated 37 queries."
        rq = generate_rq_matrix(source, PROBLEM, SOLUTION, HARNESS, model=FakeRQModel())
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        technology = {
            "fixture_mode": True,
            "hits": [{"source_id": "TECH", "title": "Transfer mechanism", "full_text": True}],
            "spans": [{"span_id": "TECH-01", "source_id": "TECH", "section": "Evaluation",
                       "text": "The cross-domain study evaluated 42 traces."}],
        }

        def edit(payload, reply):
            if payload["section_id"] == "introduction":
                ref = next(row["reference_id"] for row in payload["references"] if "technology" in row["evidence_pool"])
                reply["contributions"] = [
                    "The earlier study evaluated 37 queries [REF-01].",
                    "The transfer study evaluated 42 traces [%s]." % ref,
                ]

        model = FakePaperModel(edit)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                            layout={"language": "en"}, model=model, technology=technology)
        self.assertIn("37 queries [REF-01]", paper["markdown"])
        self.assertIn("42 traces", paper["markdown"])
        self.assertFalse(any("repair" in call for call in model.payloads))

    def test_evaluation_question_is_not_a_preclaimed_effect(self):
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " We test whether archive retrieval improves robustness under the specified conditions."
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertIn("We test whether", paper["markdown"])

    def test_semantic_review_accepts_description_without_phrase_matching(self):
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " We show how the design consumes retrieved candidates."
        model = FakePaperModel(edit)
        _, _, paper = artifacts(model)
        self.assertIn("We show how the design", paper["markdown"])
        self.assertEqual(model.payloads[-1]["task"], "audit_preexperiment")
        self.assertTrue(paper["writing_policy_sha256"])

    def test_citation_plan_repairs_missing_planned_reference(self):
        class CitationModel(FakePaperModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "citation_repair":
                    section = payload["sections"][0]
                    count = (section["budget_min"] + section["budget_max"]) // 2 - 3
                    words = ("Related work compares archive evaluation and diagnostic evidence under matched conditions ".split() * count)[:count]
                    text = " ".join(words) + " [REF-01] [REF-02]"
                    return json.dumps({"sections": {"related_work": {
                        "title": "Related Work", "text": text,
                        "comparisons": [
                            {"reference_id": "REF-01", "approach": "Archive retrieval",
                             "gap": "Evaluation under matched conditions"},
                        ],
                    }}})
                return super().complete(messages, json_mode=json_mode)

        def edit(payload, reply):
            if payload["section_id"] == "introduction":
                reply["text"] += " [REF-02]"

        model = CitationModel(
            edit=edit,
            citation_plan={"introduction": ["REF-02"], "related_work": ["REF-01", "REF-02"]},
        )
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=model,
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        coverage = paper["audit"]["citation_coverage"]
        self.assertTrue(coverage["repair"]["attempted"])
        self.assertTrue(coverage["repair"]["applied"], coverage)
        self.assertEqual(coverage["planned_reference_count"], 2)
        self.assertEqual(coverage["cited_planned_reference_count"], 2)
        self.assertEqual(coverage["missing_planned_by_section"], {})
        self.assertIn("[REF-02]", paper["markdown"])

    def test_combined_citations_are_split_before_validation(self):
        def edit(payload, reply):
            if payload["section_id"] == "related_work":
                reply["text"] = reply["text"].replace("[REF-01]", "[REF-01, REF-02, REF-01]")
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertIn("[REF-01][REF-02][REF-01]", paper["markdown"])
        self.assertNotIn("[REF-01, REF-02, REF-01]", paper["markdown"])

    def test_chinese_comma_citations_are_split_before_validation(self):
        def edit(payload, reply):
            if payload["section_id"] == "related_work":
                reply["text"] = reply["text"].replace("[REF-01]", "[REF-01，REF-02]")
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertIn("[REF-01][REF-02]", paper["markdown"])
        self.assertNotIn("[REF-01，REF-02]", paper["markdown"])

    def test_introduction_can_be_prose_without_contribution_list(self):
        def edit(payload, reply):
            if payload["section_id"] == "introduction":
                reply.pop("contributions", None)
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertEqual(paper["contributions"], [])
        self.assertEqual(paper["status"], "ready_for_confirmation")

    def test_related_work_comparison_rows_count_as_citations(self):
        def edit(payload, reply):
            if payload["section_id"] == "related_work":
                reply["text"] = reply["text"].replace("[REF-01]", "")
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertEqual(paper["status"], "ready_for_confirmation")
        self.assertTrue(any(row["reference_id"] == "REF-01" for row in paper["comparison_rows"]))

    def test_related_work_can_be_prose_without_comparison_table(self):
        def edit(payload, reply):
            if payload["section_id"] == "related_work":
                reply.pop("comparisons", None)
        _, _, paper = artifacts(FakePaperModel(edit))
        related = next(row for row in paper["sections"] if row["id"] == "related_work")
        self.assertEqual(related["comparisons"], [])
        self.assertEqual(paper["status"], "ready_for_confirmation")
        self.assertNotIn("| Work | Approach | Motivation |", paper["markdown"])

    def test_overlong_section_is_trimmed_and_related_work_rows_survive_repair(self):
        calls = {"related_work": 0}

        def edit(payload, reply):
            if payload["section_id"] == "related_work":
                calls["related_work"] += 1
                if calls["related_work"] == 1:
                    reply["text"] = reply["text"] * 3
                else:
                    reply.pop("comparisons", None)

        _, _, paper = artifacts(FakePaperModel(edit))
        related = next(row for row in paper["sections"] if row["id"] == "related_work")
        self.assertLessEqual(related["word_count"], related["budget_max"])
        self.assertTrue(related["comparisons"])
        self.assertFalse(any(row["section_id"] == "related_work" for row in paper["audit"]["budget_deviations"]))

    def test_eight_page_profile_requires_preferred_structures_after_repair(self):
        def edit(payload, reply):
            if payload["section_id"] == "introduction":
                reply.pop("contributions", None)
            if payload["section_id"] == "related_work":
                reply.pop("comparisons", None)
        with self.assertRaisesRegex(ValueError, "meeting_8p"):
            artifacts(FakePaperModel(edit), layout={"profile_id": "meeting_8p", "language": "en", "target_pages": 8})

    def test_simple_parameter_angle_brackets_are_normalized(self):
        def edit(payload, reply):
            if payload["section_id"] == "method":
                reply["text"] += " Run python experiment.py <experiment_plan.json> <output_dir>."
        _, _, paper = artifacts(FakePaperModel(edit))
        self.assertIn("experiment_plan.json output_dir", paper["markdown"])
        self.assertNotIn("<experiment_plan.json>", paper["markdown"])

    def test_uncited_reference_expansion_adds_only_relevant_sources(self):
        class CitationModel(FakePaperModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload.get("task") == "citation_repair":
                    section = payload["sections"][0]
                    count = (section["budget_min"] + section["budget_max"]) // 2 - 3
                    words = ("Related work compares archive evaluation and diagnostic evidence under matched conditions ".split() * count)[:count]
                    return json.dumps({"sections": {"related_work": {
                        "title": "Related Work", "text": " ".join(words) + " [REF-01] [REF-02]",
                        "comparisons": [{"reference_id": "REF-01", "approach": "Archive retrieval",
                                         "gap": "Evaluation under matched conditions"}],
                    }}})
                return super().complete(messages, json_mode=json_mode)

        model = CitationModel(citation_plan={"related_work": ["REF-01"]})
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=model,
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        coverage = paper["audit"]["citation_coverage"]
        self.assertEqual(coverage["repair"]["uncited_before"], ["REF-02"])
        self.assertEqual(coverage["repair"]["uncited_after"], [], coverage)
        self.assertIn("[REF-02]", paper["markdown"])

    def test_language_mismatch_is_rejected(self):
        with self.assertRaises(ValueError):
            artifacts(FakePaperModel(lambda p, r: r.update(text=r["text"] + " 中文")))

    def test_related_work_without_citations_warns_instead_of_blocking(self):
        def remove_all_related_citations(payload, reply):
            if payload["section_id"] == "related_work":
                reply["text"] = reply["text"].replace("[REF-01]", "")
                reply["comparisons"] = []
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True},
                                             model=FakePaperModel(remove_all_related_citations),
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        self.assertEqual(paper["status"], "ready_for_confirmation")
        self.assertTrue(any("related work" in warning and "no registered citations" in warning
                            for warning in paper["writing_inputs"]["warnings"]))

    def test_semantic_audit_blocks_effects_without_trigger_words_and_duplicate_rqs(self):
        fields = ("unmeasured_effect_claims", "unsupported_result_numbers", "duplicate_questions", "section_structure_gaps")
        for field in fields:
            audit = {key: [] for key in fields}
            audit[field] = ["flagged"]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "semantic audit failed"):
                artifacts(FakePaperModel(audit=audit))
        _, _, paper = artifacts(FakePaperModel(audit={}))
        self.assertTrue(paper["audit"]["ok"])
        self.assertEqual(paper["audit"]["checks"]["model_semantic_review"]["audit_supplement"]["missing_fields"], list(fields))

    def test_missing_model_and_pending_are_not_finished_papers(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        with patch(MODULE + ".default_model_for", return_value=(None, "none")) as resolver:
            with self.assertRaises(ModelRequiredError):
                generate_preexperiment_paper("domain", PROBLEM, SOLUTION, rq, plan)
            self.assertEqual(resolver.call_args[0], ("paper",))
            self.assertTrue(resolver.call_args[1]["strict"])
        with self.assertRaises(ModelTurnPending):
            generate_preexperiment_paper("domain", PROBLEM, SOLUTION, rq, plan, model=PendingModel())

    def test_layout_cannot_fake_page_length_or_method_majority(self):
        layouts = [{"language": "de"}, {"target_pages": 0}, {"target_pages": True},
                   {"section_budgets": {"appendix": {"min": 1, "max": 200}}},
                   {"section_budgets": {s: {"min": 30, "max": 40} for s in SECTIONS}},
                   {"section_budgets": {"method": {"min": 30, "max": 40}}},
                   {"section_budgets": {"abstract": {"min": 3000, "max": 4000}}}]
        for layout in layouts:
            with self.subTest(layout=layout), self.assertRaises(ValueError):
                artifacts(layout=layout)

    def test_resealed_question_cannot_detach_from_matrix(self):
        rq, plan, _ = artifacts()
        plan["questions"][0]["question"] = "A different but well-formed question?"
        seal(plan, "plan_sha256")
        with self.assertRaisesRegex(ValueError, "no longer matches"):
            generate_preexperiment_paper("domain", PROBLEM, SOLUTION, rq, plan, model=FakePaperModel())

    def test_unknown_tokens_in_metadata_also_block_ready(self):
        lit = literature()
        lit["hits"][0]["title"] = "Title {{RESULT:invented}}"
        rq = generate_rq_matrix(lit, PROBLEM, SOLUTION, HARNESS, model=FakeRQModel())
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        with self.assertRaisesRegex(ValueError, "slot token"):
            generate_preexperiment_paper("domain", PROBLEM, SOLUTION, rq, plan, model=FakePaperModel())

    def test_plan_problem_and_solution_hash_drift_block_generation(self):
        rq, plan, _ = artifacts()
        for kind in ("plan", "matrix", "problem", "solution"):
            m, p = copy.deepcopy(rq), copy.deepcopy(plan)
            problem, solution = copy.deepcopy(PROBLEM), copy.deepcopy(SOLUTION)
            if kind == "plan":
                p["budget_seconds"] += 1
            elif kind == "matrix":
                m["paper_count"] += 1
            elif kind == "problem":
                problem["statement"] = "changed"
            else:
                solution["components"].append("new")
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                generate_preexperiment_paper("domain", problem, solution, m, p, model=FakePaperModel())


class ResearchFlowFillTest(unittest.TestCase):
    def test_fill_works_without_overall_rq(self):
        def edit(reply):
            for dimension in reply["dimensions"]:
                dimension["kind"] = "diagnostic"
                dimension["design"]["conditions"] = ["default", "sparse-query"]
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6, "check_prose_numbers": True}, model=FakePaperModel())
        filled = fill_working_draft(paper, plan, receipt_for(plan, paper))
        self.assertEqual(filled["status"], "filled_unpublished")



    @classmethod
    def setUpClass(cls):
        cls.rq, cls.plan, cls.paper = artifacts()

    def setUp(self):
        self.receipt = receipt_for(self.plan, self.paper)

    def test_answerability_columns_do_not_mix_metrics_or_units(self):
        design = copy.deepcopy(DESIGNS[0])
        design["answerability"] = {
            "expected_observation": "Utility and cost remain distinct.",
            "disconfirming_observation": "Either metric changes unexpectedly.",
            "required_columns": ["method", "mean_utility", "mean_cost"],
            "result_table": {"columns": [
                {"key": "method", "label": "Method", "role": "dimension"},
                {"key": "mean_utility", "label": "Mean utility", "role": "metric",
                 "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
                {"key": "mean_cost", "label": "Mean cost", "role": "metric",
                 "binding": {"metric": "cost", "unit": "seconds", "aggregation": "mean"}},
            ]},
        }
        model = FakeRQModel(lambda reply: reply["dimensions"][0].__setitem__("design", design))
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6}, model=FakePaperModel(),
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        rows = []
        for cell in plan["cells"]:
            for seed in plan["seeds"]:
                row = {key: cell[key] for key in ("rq_id", "method", "dataset", "condition", "split_id", "metric", "unit")}
                row.update(seed=seed, value=1.0 if cell["metric"] == "utility" else 100.0)
                rows.append(row)
        receipt = {"verified": True, "purpose": "confirmatory", "plan_sha256": plan["plan_sha256"],
                   "bindings": {"experiment_plan_sha256": plan["plan_sha256"], "paper_sha256": paper["paper_sha256"]},
                   "code_sha256": HARNESS["code_sha256"], "execution_sha256": "e" * 64, "metrics": {"rows": rows}}
        result = fill_working_draft(paper, plan, receipt)
        table = result["answerability_tables"][0]
        baseline = next(row for row in table["rows"] if row["method"] == "baseline")
        self.assertTrue(baseline["mean_utility"].startswith("1 "))
        self.assertTrue(baseline["mean_cost"].startswith("100 "))
        self.assertNotIn("50.5", table["markdown"])

    def test_missing_group_dimension_keeps_answerability_table_pending(self):
        design = copy.deepcopy(DESIGNS[0])
        design["answerability"] = {
            "expected_observation": "One group has higher utility.",
            "disconfirming_observation": "Utility is equal across groups.",
            "required_columns": ["group_name", "mean_utility"],
            "result_table": {"columns": [
                {"key": "group_name", "label": "Group", "role": "dimension"},
                {"key": "mean_utility", "label": "Mean utility", "role": "metric",
                 "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
            ]},
        }
        harness = dict(HARNESS, output_columns=DEFAULT_OUTPUT_COLUMNS + ["group_name"])
        model = FakeRQModel(lambda reply: reply["dimensions"][0].__setitem__("design", design))
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=model)
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6}, model=FakePaperModel(),
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        rows = []
        for cell in plan["cells"]:
            for seed in plan["seeds"]:
                row = {key: cell[key] for key in ("rq_id", "method", "dataset", "condition", "split_id", "metric", "unit")}
                row.update(seed=seed, value=1.0)
                rows.append(row)
        receipt = {"verified": True, "purpose": "confirmatory", "plan_sha256": plan["plan_sha256"],
                   "bindings": {"experiment_plan_sha256": plan["plan_sha256"], "paper_sha256": paper["paper_sha256"]},
                   "code_sha256": HARNESS["code_sha256"], "execution_sha256": "e" * 64, "metrics": {"rows": rows}}
        result = fill_working_draft(paper, plan, receipt)
        table = result["answerability_tables"][0]
        self.assertEqual(table["rows"][0]["group_name"], "pending")
        self.assertEqual(table["rows"][0]["mean_utility"], "xxx")
        self.assertIn({"rq_id": "RQ1", "column": "group_name", "reason": "missing_group_rows"},
                      result["answerability_pending"])

    def test_group_rows_keep_zero_id_and_missing_denominator_pending(self):
        design = copy.deepcopy(DESIGNS[0])
        design["metrics"] = [dict(HARNESS["metrics"][0])]
        design["answerability"] = {
            "expected_observation": "Groups have distinct utility and denominators.",
            "disconfirming_observation": "Groups are merged or a missing denominator is invented.",
            "required_columns": [],
            "result_table": {"row_key": ["group_name"], "columns": [
                {"key": "group_name", "label": "Group", "role": "dimension"},
                {"key": "benign_count", "label": "Benign requests", "role": "value",
                 "binding": {"field": "benign_count", "aggregation": "value"}},
                {"key": "false_positive_count", "label": "False positives", "role": "value",
                 "binding": {"field": "false_positive_count", "aggregation": "value"}},
                {"key": "mean_utility", "label": "Mean utility", "role": "metric",
                 "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
            ]},
        }
        harness = dict(HARNESS, output_columns=DEFAULT_OUTPUT_COLUMNS + ["group_name", "benign_count", "false_positive_count"])
        model = FakeRQModel(lambda reply: reply["dimensions"][0].__setitem__("design", design))
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=model)
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6}, model=FakePaperModel(),
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        rows = []
        for cell in plan["cells"]:
            for seed in plan["seeds"]:
                base = {key: cell[key] for key in ("rq_id", "method", "dataset", "condition", "split_id", "metric", "unit")}
                base.update(seed=seed, value=1.0)
                rows.append(base)
                if cell["rq_id"] != "RQ1":
                    continue
                for group, benign_count, false_positives in ((0, 100, 1), ("A", 200, 2), ("B", None, 0)):
                    grouped = dict(base, group_name=group, value=2.0, false_positive_count=false_positives)
                    if benign_count is not None:
                        grouped["benign_count"] = benign_count
                    rows.append(grouped)
        receipt = {"verified": True, "purpose": "confirmatory", "plan_sha256": plan["plan_sha256"],
                   "bindings": {"experiment_plan_sha256": plan["plan_sha256"], "paper_sha256": paper["paper_sha256"]},
                   "code_sha256": HARNESS["code_sha256"], "execution_sha256": "e" * 64, "metrics": {"rows": rows}}
        result = fill_working_draft(paper, plan, receipt)
        table = result["answerability_tables"][0]
        by_group = {row["group_name"]: row for row in table["rows"]}
        self.assertEqual(set(by_group), {"0", "A", "B"})
        self.assertEqual(by_group["0"]["benign_count"], "100")
        self.assertEqual(by_group["B"]["benign_count"], "xxx")
        self.assertTrue(all(slot["status"] == "filled" for slot in result["slots"]))
        self.assertTrue(any(item["rq_id"] == "RQ1" and item["column"] == "benign_count"
                            and item["reason"] == "missing_or_inconsistent_bound_values"
                            and item.get("dimension_values", {}).get("group_name") == "B"
                            for item in result["answerability_pending"]))
        duplicate = copy.deepcopy(receipt)
        duplicate["metrics"]["rows"].append(copy.deepcopy(next(row for row in rows if row.get("group_name") == 0)))
        with self.assertRaisesRegex(ValueError, "duplicate answerability row_key"):
            fill_working_draft(paper, plan, duplicate)
        missing_seed = copy.deepcopy(receipt)
        missing_seed["metrics"]["rows"] = [row for row in missing_seed["metrics"]["rows"]
                                            if not (row.get("group_name") == "A" and row.get("seed") == 7)]
        incomplete = fill_working_draft(paper, plan, missing_seed)
        group_a = next(row for row in incomplete["answerability_tables"][0]["rows"] if row["group_name"] == "A")
        self.assertEqual(group_a["benign_count"], "xxx")
        self.assertEqual(group_a["false_positive_count"], "xxx")
        self.assertEqual(group_a["mean_utility"], "xxx")
        self.assertTrue(any(item["reason"] == "missing_group_seeds" and item["missing_seeds"] == [7]
                            and item["dimension_values"].get("group_name") == "A"
                            for item in incomplete["answerability_pending"]))

    def test_observed_group_coverage_allows_natural_empty_groups(self):
        design = copy.deepcopy(DESIGNS[0])
        design["metrics"] = [dict(HARNESS["metrics"][0])]
        design["answerability"] = {"expected_observation": "Groups differ.", "disconfirming_observation": "Groups do not differ.",
                                   "required_columns": [], "result_table": {"row_key": ["group_name"],
                                       "expected_coverage": {"seeds": "observed", "allow_empty_groups": True, "groups": ["A", "B"]},
                                       "columns": [
                                           {"key": "group_name", "label": "Group", "role": "dimension"},
                                           {"key": "mean_utility", "label": "Mean utility", "role": "metric",
                                            "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
                                       ]}}
        harness = dict(HARNESS, output_columns=DEFAULT_OUTPUT_COLUMNS + ["group_name"])
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness,
                                model=FakeRQModel(lambda reply: reply["dimensions"][0].__setitem__("design", design)))
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6}, model=FakePaperModel(),
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        receipt = receipt_for(plan, paper)
        rows = list(receipt["metrics"]["rows"])
        for row in list(rows):
            if row["rq_id"] == "RQ1" and row["seed"] == 3:
                rows.append(dict(row, value=2.0, group_name="A"))
        receipt["metrics"]["rows"] = rows
        result = fill_working_draft(paper, plan, receipt)
        table = {row["group_name"]: row for row in result["answerability_tables"][0]["rows"]}
        self.assertTrue(table["A"]["mean_utility"].startswith("2"))
        self.assertEqual(table["B"]["mean_utility"], "no sample")
        self.assertEqual(result["answerability_pending"], [])

    def test_multiple_rq_group_tables_are_isolated_and_order_independent(self):
        def build(selected_ids):
            def edit(reply):
                for index in (0, 1):
                    design = reply["dimensions"][index]["design"]
                    design["metrics"] = [dict(HARNESS["metrics"][0])]
                    design["answerability"] = {"expected_observation": "Groups differ.", "disconfirming_observation": "Groups do not differ.",
                                               "required_columns": [], "result_table": {"row_key": ["group_name"], "columns": [
                                                   {"key": "group_name", "label": "Group", "role": "dimension"},
                                                   {"key": "mean_utility", "label": "Mean utility", "role": "metric",
                                                    "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
                                               ]}}
            harness = dict(HARNESS, output_columns=DEFAULT_OUTPUT_COLUMNS + ["group_name"])
            rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel(edit))
            plan = build_experiment_plan(rq, selected_ids, CONFIG)
            paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                                 layout={"language": "en", "target_pages": 6}, model=FakePaperModel(),
                                                 method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
            return plan, paper
        plan, paper = build(["RQ1", "RQ2", "RQ3"])
        reversed_plan, reversed_paper = build(["RQ3", "RQ2", "RQ1"])
        first = fill_working_draft(paper, plan, receipt_for_groups(plan, paper, "group_name", {"RQ1", "RQ2"}))
        second = fill_working_draft(reversed_paper, reversed_plan,
                                    receipt_for_groups(reversed_plan, reversed_paper, "group_name", {"RQ1", "RQ2"}))
        first_rows = {table["rq_id"]: table["rows"] for table in first["answerability_tables"]}
        second_rows = {table["rq_id"]: table["rows"] for table in second["answerability_tables"]}
        self.assertEqual(first_rows, second_rows)
        self.assertEqual({row["group_name"] for row in first_rows["RQ1"]}, {"A", "B"})
        self.assertEqual({row["group_name"] for row in first_rows["RQ2"]}, {"A", "B"})
        self.assertEqual(first["answerability_pending"], [])

    def test_rq_specific_group_dimensions_do_not_require_other_rq_fields(self):
        def edit(reply):
            for index, dimension in ((0, "group_name"), (1, "time_window")):
                design = reply["dimensions"][index]["design"]
                design["metrics"] = [dict(HARNESS["metrics"][0])]
                design["answerability"] = {"expected_observation": "Groups differ.", "disconfirming_observation": "Groups do not differ.",
                                           "required_columns": [], "result_table": {"row_key": [dimension], "columns": [
                                               {"key": dimension, "label": dimension, "role": "dimension"},
                                               {"key": "mean_utility", "label": "Mean utility", "role": "metric",
                                                "binding": {"metric": "utility", "unit": "points", "aggregation": "mean"}},
                                           ]}}
        harness = dict(HARNESS, output_columns=DEFAULT_OUTPUT_COLUMNS + ["group_name", "time_window"])
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, harness, model=FakeRQModel(edit))
        plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
        paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                             layout={"language": "en", "target_pages": 6}, model=FakePaperModel(),
                                             method_facts={"code_sha256": HARNESS["code_sha256"], "entry_paths": []})
        receipt = receipt_for(plan, paper)
        rows = list(receipt["metrics"]["rows"])
        for row in list(rows):
            if row["rq_id"] == "RQ1":
                rows.extend(dict(row, value=2.0, group_name=group) for group in ("A", "B"))
            elif row["rq_id"] == "RQ2":
                rows.extend(dict(row, value=3.0, time_window=group) for group in ("A", "B"))
        receipt["metrics"]["rows"] = rows
        result = fill_working_draft(paper, plan, receipt)
        tables = {table["rq_id"]: table for table in result["answerability_tables"]}
        self.assertEqual({row["group_name"] for row in tables["RQ1"]["rows"]}, {"A", "B"})
        self.assertEqual({row["time_window"] for row in tables["RQ2"]["rows"]}, {"A", "B"})
        self.assertEqual(result["answerability_pending"], [])

    def test_answerability_table_is_filled_from_receipt(self):
        result = fill_working_draft(self.paper, self.plan, self.receipt)
        table = result["answerability_tables"][0]
        self.assertTrue(table["rows"])
        utility_rows = [row for row in table["rows"] if row["metric"] == "utility"]
        self.assertTrue(utility_rows)
        self.assertTrue(all(row["mean"] != "xxx" and row["std"] != "xxx" for row in utility_rows))
        self.assertTrue(result["bindings"]["answerability_tables"])

    def test_negative_results_mean_sample_std_and_immutable_inputs(self):
        original = copy.deepcopy((self.plan, self.paper, self.receipt))
        with patch(MODULE + "._complete_json", side_effect=AssertionError("must not call model")):
            result = fill_working_draft(self.paper, self.plan, self.receipt)
        self.assertEqual((self.plan, self.paper, self.receipt), original)
        self.assertEqual(result["phase"], "observational_working_draft")
        self.assertEqual(result["status"], "filled_unpublished")
        self.assertFalse(result["submission_ready"])
        self.assertIn("-3 (SD", result["markdown"])
        self.assertNotIn("{{RESULT:", result["markdown"])
        self.assertIn("Interpretation pending", result["result_notes"]["abstract"])
        self.assertNotIn("measured mean", result["result_notes"]["abstract"])
        self.assertTrue(any("-3" in result["result_notes"][rq] for rq in self.plan["rq_ids"]))
        self.assertTrue(all(rq in result["result_notes"] for rq in self.plan["rq_ids"]))
        self.assertNotIn("result-figure placeholder", result["latex"])
        self.assertIn("representative observations under matched conditions", result["latex"])
        self.assertTrue(all(s["status"] == "filled" for s in result["slots"]))
        for binding in result["bindings"]["cells"]:
            self.assertEqual(binding["raw_values"], [-4.0, -2.0])
            self.assertEqual(binding["seeds"], [3, 7])
            self.assertEqual(binding["mean"], -3.0)
            self.assertAlmostEqual(binding["std"], math.sqrt(2))
            self.assertEqual(binding["receipt_sha256"], canonical_sha256(self.receipt))
        self.assertEqual(result["bindings"]["source_paper_sha256"], self.paper["paper_sha256"])
        self.assertNotEqual(result["paper_sha256"], self.paper["paper_sha256"])
        for key in ("claim", "ea", "signature", "signed"):
            self.assertNotIn(key, result)
        with self.assertRaises(ValueError):
            fill_working_draft(result, self.plan, self.receipt)

    def test_fill_uses_the_latex_template_frozen_in_the_approved_draft(self):
        with patch("research_agent.research_flow_latex.load_working_latex_template",
                   side_effect=AssertionError("must not reread the active template")):
            filled = fill_working_draft(self.paper, self.plan, self.receipt)
        self.assertEqual(filled["latex_template_source"], self.paper["latex_template_source"])
        self.assertTrue(filled["latex"].startswith(r"\documentclass[sigconf,anonymous,review]{acmart}"))

    def test_single_seed_std_is_not_made_up_zero(self):
        config = dict(CONFIG, seeds=[3])
        plan = build_experiment_plan(self.rq, self.rq["default_selected_ids"], config)
        paper = generate_preexperiment_paper("domain", PROBLEM, SOLUTION, self.rq, plan, model=FakePaperModel())
        result = fill_working_draft(paper, plan, receipt_for(plan, paper))
        self.assertIsNone(result["slots"][0]["std"])
        self.assertIn("not estimable; n=1", result["markdown"])

    def test_unknown_missing_duplicate_wrong_unit_condition_seed_rejected(self):
        variants = [lambda rows: rows.pop(), lambda rows: rows.append(dict(rows[0])),
                    lambda rows: rows.__setitem__(1, dict(rows[0])),
                    lambda rows: rows[0].update(unit="percent"), lambda rows: rows[0].update(condition="test"),
                    lambda rows: rows[0].update(rq_id="RQ99"), lambda rows: rows[0].update(method="unknown"),
                    lambda rows: rows[0].update(dataset="other"), lambda rows: rows[0].update(metric="other"),
                    lambda rows: rows[0].update(seed=9), lambda rows: rows[0].update(seed=True),
                    lambda rows: rows[0].update(seed=3.0)]
        for edit in variants:
            receipt = copy.deepcopy(self.receipt)
            edit(receipt["metrics"]["rows"])
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                fill_working_draft(self.paper, self.plan, receipt)

    def test_split_id_is_part_of_cell_identity(self):
        rq = matrix()
        plan = build_experiment_plan(rq, rq["default_selected_ids"], dict(CONFIG, splits=["default", "holdout"]))
        self.assertTrue(all(cell.get("split_id") for cell in plan["cells"]))
        self.assertEqual({cell["split_id"] for cell in plan["cells"]}, {"default", "holdout"})
        keys = [tuple(cell[key] for key in ("rq_id", "method", "dataset", "condition", "metric", "unit", "split_id"))
                for cell in plan["cells"]]
        self.assertEqual(len(keys), len(set(keys)))
        paper = generate_preexperiment_paper("domain", PROBLEM, SOLUTION, rq, plan, model=FakePaperModel())
        self.assertTrue(all(slot.get("split_id") for slot in paper["slots"]))
        receipt = receipt_for(plan, paper)
        filled = fill_working_draft(paper, plan, receipt)
        self.assertEqual(filled["status"], "filled_unpublished")

    def test_result_figures_come_only_from_verified_bindings(self):
        result = fill_working_draft(self.paper, self.plan, self.receipt)
        plots = [figure for figure in result["figures"] if figure["kind"] == "data_result_plot"]
        expected = {(cell["rq_id"], cell["metric"], cell["unit"]) for cell in self.plan["cells"]}
        self.assertEqual(len(plots), len(expected))
        self.assertEqual({(figure["rq_id"], figure["metric"], figure["unit"]) for figure in plots}, expected)
        self.assertFalse(any(figure["kind"] == "result_placeholder" for figure in result["figures"]))
        for figure in plots:
            self.assertFalse(figure["schematic"])
            self.assertTrue(figure["svg"].startswith("<svg"))
            self.assertEqual(figure["receipt_sha256"], canonical_sha256(self.receipt))
            self.assertTrue(figure["cell_ids"])
        self.assertTrue(result["audit"]["checks"]["data_result_figures_from_receipt"])

    def test_only_finite_real_numbers(self):
        for value in (None, True, "0.8", float("nan"), float("inf"), float("-inf"), 10 ** 1000):
            receipt = copy.deepcopy(self.receipt)
            receipt["metrics"]["rows"][0]["value"] = value
            with self.subTest(value=str(value)[:50]), self.assertRaises(ValueError):
                fill_working_draft(self.paper, self.plan, receipt)

    def test_receipt_trust_binding_purpose_and_hashes_required(self):
        variants = [{"verified": False}, {"verified": 1}, {"purpose": "validation"}, {"purpose": "exploratory"},
                    {"bindings": {}}, {"bindings": dict(self.receipt["bindings"], paper_sha256="f" * 64)},
                    {"bindings": dict(self.receipt["bindings"], experiment_plan_sha256="f" * 64)},
                    {"code_sha256": "f" * 64}, {"code_sha256": ""}, {"execution_sha256": ""}, {"plan_sha256": ""}]
        for update in variants:
            receipt = copy.deepcopy(self.receipt)
            receipt.update(update)
            with self.subTest(update=update), self.assertRaises(ValueError):
                fill_working_draft(self.paper, self.plan, receipt)

    def test_paper_and_plan_hash_drift(self):
        paper = copy.deepcopy(self.paper)
        paper["sections"][0]["text"] += " changed"
        with self.assertRaisesRegex(ValueError, "hash drift"):
            fill_working_draft(paper, self.plan, self.receipt)
        plan = copy.deepcopy(self.plan)
        plan["cells"][0]["unit"] = "other"
        with self.assertRaisesRegex(ValueError, "hash drift"):
            fill_working_draft(self.paper, plan, self.receipt)

    def test_resealed_slot_mutation_and_unknown_markdown_token_fail_structurally(self):
        for kind in ("unit", "token", "missing", "markdown", "duplicate", "table"):
            paper, receipt = copy.deepcopy(self.paper), copy.deepcopy(self.receipt)
            if kind == "unit":
                paper["slots"][0]["unit"] = "other"
            elif kind == "token":
                paper["slots"][0]["token"] = "{{RESULT:fake}}"
            elif kind == "missing":
                paper["slots"].pop()
            elif kind == "duplicate":
                paper["slots"].append(dict(paper["slots"][0]))
            elif kind == "table":
                paper["tables"][0]["markdown"] = "no slots"
            else:
                paper["markdown"] += "{{RESULT:unknown}}"
            seal(paper, "paper_sha256")
            receipt["bindings"]["paper_sha256"] = paper["paper_sha256"]
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                fill_working_draft(paper, self.plan, receipt)

    def test_resealed_plan_cell_mapping_drift_fails(self):
        plan = copy.deepcopy(self.plan)
        plan["cells"][0]["statistic"] = "max"
        seal(plan, "plan_sha256")
        with self.assertRaisesRegex(ValueError, "cells/questions/seeds drift"):
            fill_working_draft(self.paper, plan, self.receipt)


if __name__ == "__main__":
    unittest.main()
