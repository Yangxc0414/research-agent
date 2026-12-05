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
    build_experiment_plan,
    fill_working_draft,
    generate_preexperiment_paper,
    generate_rq_matrix,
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
    def __init__(self, edit=None, audit=None):
        self.payloads = []
        self.edit = edit
        self.audit = audit

    def complete(self, messages, json_mode=True):
        payload = json.loads(messages[-1]["content"])
        self.payloads.append(payload)
        if payload["task"] == "paper_outline":
            return json.dumps({"sections": {"method": "Explain the verified experiment entry."},
                               "code_reads": [{"path": "experiment.py", "start_line": 1, "end_line": 8}]})
        if payload["task"] == "audit_preexperiment":
            return json.dumps(self.audit if self.audit is not None else {
                "unmeasured_effect_claims": [], "unsupported_result_numbers": [], "duplicate_questions": [],
                "section_structure_gaps": []})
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


def artifacts(model=None, layout=None):
    rq = matrix()
    plan = build_experiment_plan(rq, rq["default_selected_ids"], CONFIG)
    paper = generate_preexperiment_paper("Archive retrieval", PROBLEM, SOLUTION, rq, plan,
                                         layout=layout or {"language": "en", "target_pages": 6},
                                         model=model or FakePaperModel())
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


class ResearchFlowRQTest(unittest.TestCase):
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

    def test_model_receives_kind_specific_design_contract_and_audit_context(self):
        model = FakeRQModel()
        rq = generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=model)
        self.assertEqual(len(model.payloads), 2)
        self.assertEqual(rq["harness_capabilities"], {key: HARNESS[key] for key in ("methods", "datasets", "metrics", "conditions")})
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

    def test_insufficient_or_duplicate_questions_rejected(self):
        edits = [lambda r: r["dimensions"].pop(),
                 lambda r: r["dimensions"][2].update(kind="diagnostic"),
                 lambda r: r["dimensions"][2].update(question=r["dimensions"][0]["question"]),
                 lambda r: [row.update(semantic_key="same meaning") for row in r["dimensions"]],
                 lambda r: r["dimensions"][0].update(supports=[])]
        for edit in edits:
            with self.subTest(edit=edit), self.assertRaises(ValueError):
                generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=FakeRQModel(edit))

    def test_model_semantic_rq_audit_rejects_synonyms_or_unsupported_purposes(self):
        class SemanticFailure(FakeRQModel):
            def complete(self, messages, json_mode=True):
                payload = json.loads(messages[-1]["content"])
                if payload["task"] == "audit_rq_matrix":
                    return json.dumps({"duplicate_question_ids": ["RQ1", "RQ3"], "unsupported_dimension_ids": []})
                return super().complete(messages, json_mode=json_mode)
        with self.assertRaisesRegex(ValueError, "RQ semantic audit failed"):
            generate_rq_matrix(literature(), PROBLEM, SOLUTION, HARNESS, model=SemanticFailure())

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

    def test_all_three_kinds_and_only_known_ids_required(self):
        for selected in (["RQ1", "RQ2"], ["RQ1", "RQ2", "unknown"], ["RQ1", "RQ2", "RQ3", "RQ1"], []):
            with self.subTest(selected=selected), self.assertRaises(ValueError):
                build_experiment_plan(self.matrix, selected, CONFIG)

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
        self.assertEqual(paper["latex"].count(" & xxx"), len(plan["cells"]))
        self.assertEqual(paper["markdown"].count("xxx <!--"), len(plan["cells"]))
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
                    reply["text"] = ("protocol " * (payload["budget"]["max"] + 10)
                                     if longer else "A brief design summary.") + " [REF-01]"
            with self.subTest(longer=longer):
                model = FakePaperModel(edit)
                _, plan, paper = artifacts(model)
                attempts = [row for row in model.payloads if row.get("section_id") == "abstract"]
                self.assertEqual(len(attempts), 2)
                self.assertIn("repair", attempts[1])
                self.assertTrue(paper["audit"]["ok"])
                self.assertFalse(paper["audit"]["checks"]["section_budgets"])
                note, = paper["audit"]["budget_deviations"]
                self.assertEqual(note["section_id"], "abstract")
                self.assertFalse(note["min"] <= note["actual"] <= note["max"])
                self.assertEqual(paper["latex"].count(" & xxx"), len(plan["cells"]))

    def test_optional_editorial_review_does_not_block_the_paper(self):
        fields = ("unmeasured_effect_claims", "unsupported_result_numbers", "duplicate_questions", "section_structure_gaps")
        audit = {key: [] for key in fields}
        audit["editorial_suggestions"] = ["Consider shortening the opening paragraph."]
        _, _, paper = artifacts(FakePaperModel(audit=audit))
        self.assertTrue(paper["audit"]["ok"])
        self.assertEqual(paper["audit"]["editorial_suggestions"], audit["editorial_suggestions"])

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

    def test_language_and_related_work_citations_are_checked(self):
        variants = [lambda p, r: r.update(text=r["text"] + " 中文"),
                    lambda p, r: r.update(text=r["text"].replace("[REF-01]", ""))]
        for edit in variants:
            with self.assertRaises(ValueError):
                artifacts(FakePaperModel(edit))

    def test_semantic_audit_blocks_effects_without_trigger_words_and_duplicate_rqs(self):
        fields = ("unmeasured_effect_claims", "unsupported_result_numbers", "duplicate_questions", "section_structure_gaps")
        for field in fields:
            audit = {key: [] for key in fields}
            audit[field] = ["flagged"]
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "semantic audit failed"):
                artifacts(FakePaperModel(audit=audit))
        with self.assertRaisesRegex(ValueError, "semantic audit failed"):
            artifacts(FakePaperModel(audit={}))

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
    @classmethod
    def setUpClass(cls):
        cls.rq, cls.plan, cls.paper = artifacts()

    def setUp(self):
        self.receipt = receipt_for(self.plan, self.paper)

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
        self.assertIn("measured mean", result["result_notes"]["abstract"])
        self.assertIn("-3", result["result_notes"]["abstract"])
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
        self.assertEqual(len(plots), len(self.plan["rq_ids"]))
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
