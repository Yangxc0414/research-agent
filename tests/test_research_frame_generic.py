import json
import unittest
from copy import deepcopy
from unittest.mock import Mock

from research_agent.canonical import canonical_sha256
from research_agent.models import ModelRequiredError, ModelTurnPending
from research_agent.research_frame_generic import (
    FRAME_SCHEMA,
    MAX_EVIDENCE_SPANS,
    MAX_EXCERPT_CHARS,
    CombinationError,
    build_solution_space,
    build_user_combination,
    compile_generic_research_frame,
)


def _span(span_id="S1", source_id="A", text=None, **extra):
    return dict({
        "span_id": span_id, "source_id": source_id, "section": "Page 1", "page": 1,
        "text": text or "Static analysis remains limited to a single file and cannot trace remote calls.",
    }, **extra)


def _literature(spans=None, hits=None, gaps=None, fixture=False, query="domain task"):
    spans = [_span()] if spans is None else spans
    if hits is None:
        hits = [{"source_id": source, "title": "Study " + source, "year": 2026, "full_text": True}
                for source in dict.fromkeys(span["source_id"] for span in spans)]
    return {
        "run_id": "RUN-T", "fixture_mode": fixture, "hits": hits, "spans": spans,
        "brief": {"gaps": gaps or []}, "query_plan": {"question": query},
    }


def _technology(**kwargs):
    return _literature([_span(source_id="B", text="Graph message passing aggregates neighbouring states.")],
                       query="technology task", **kwargs)


def _problem(**kwargs):
    return dict({"statement": "Remote-call context is not tracked.", "problem_stage": "context propagation",
                 "evidence_refs": ["P:S1"]}, **kwargs)


def _frame(**kwargs):
    return compile_generic_research_frame("remote calls", _literature(), "RUN-T", **kwargs)


def _proposal(**kwargs):
    return dict({
        "components": ["graph message passing"], "mechanism": "Propagate call-context states along graph edges.",
        "adaptation": "Represent files as nodes and remote calls as typed edges.",
        "implementation_steps": ["Construct a call graph.", "Propagate state on its edges."],
        "expected_observation": "Previously disconnected contexts become reachable in the held-out call graph.",
        "baselines": ["Existing single-file static analysis"],
        "simple_alternative": "Use the existing single-file analysis without graph propagation.",
        "transfer_assumptions": ["Remote calls form a stable graph."],
        "complexity_cost": "Requires call-graph construction and typed edges.",
        "failure_conditions": ["No stable call graph"],
        "blocking_gaps": [], "target_domain_evidence_refs": ["P:S1"],
        "problem_evidence_refs": ["P:S1"], "technology_evidence_refs": ["T:S1"],
    }, **kwargs)


def _solve(frame=None, technology=None, **kwargs):
    return build_solution_space(
        frame if frame is not None else _frame(), technology if technology is not None else _technology(),
        problem_id="GP-01", problem_stage="context propagation", **kwargs
    )


class GenericFrameTest(unittest.TestCase):
    def test_initial_frame_only_has_unreviewed_excerpts_and_separate_gaps(self):
        lit = _literature(gaps=["No full text for the survey facet"])
        frame = compile_generic_research_frame("remote calls", lit, "RUN-T")
        self.assertEqual(frame["schema_version"], FRAME_SCHEMA)
        space = frame["problem_space"]
        self.assertEqual(space["source"], "excerpts_only")
        self.assertEqual(space["coverage_gaps"], lit["brief"]["gaps"])
        self.assertEqual(space["selected_problem_id"], "")
        self.assertEqual(space["problems"][0]["statement"], lit["spans"][0]["text"])
        self.assertEqual(space["problems"][0]["source"], "unreviewed_limitation_excerpt")
        self.assertEqual(space["problems"][0]["problem_stage"], "")
        self.assertEqual(space["problems"][0]["evidence_refs"], ["P:S1"])
        self.assertEqual(frame["solution_space"]["status"], "needs_technology_sources")
        self.assertEqual(frame["solution_space"]["technical_combinations"], [])
        self.assertEqual(frame["component_pool"], [])
        self.assertEqual(frame["idea_candidates"], [])
        self.assertTrue(frame["requires_human_g1"])
        self.assertTrue(all(row["difference"] == "" for row in space["nearest_work"]))
        self.assertEqual(frame["source_pools"]["problem"]["query"], "domain task")

    def test_coverage_gaps_never_become_problems(self):
        for spans in ([], [_span(text="The storage layer keeps fragments of logs for replay.")]):
            with self.subTest(spans=spans):
                frame = compile_generic_research_frame("logs", _literature(spans, gaps=["Missing methods"]), "R")
                self.assertEqual(frame["problem_space"]["problems"], [])
                self.assertEqual(frame["problem_space"]["source"], "needs_evidence")
                self.assertEqual(frame["status"], "needs_evidence")
                self.assertNotIn("retrieval augmentation", str(frame["problem_space"]["nearest_work"]))

    def test_problem_model_extracts_only_from_domain_evidence(self):
        calls = []

        def propose(payload):
            calls.append(payload)
            return [_problem()]

        frame = compile_generic_research_frame("remote calls", _literature(gaps=["Missing survey"]), "R",
                                               problem_proposer=propose, language="zh")
        self.assertEqual(frame["problem_space"]["source"], "model")
        self.assertEqual(frame["problem_space"]["problems"][0]["problem_stage"], "context propagation")
        self.assertEqual(calls[0]["language"], "zh")
        self.assertEqual(calls[0]["evidence"], frame["problem_evidence"])
        self.assertNotIn("Missing survey", json.dumps(calls[0]))
        self.assertNotIn("technology_evidence", calls[0])
        self.assertEqual(frame["solution_space"]["technical_combinations"], [])

    def test_problem_evidence_is_bounded_fair_and_reaches_late_pages(self):
        spans = [_span("A%d" % i, "A", "Plain background text on this page.", page=i, section="Page %d" % i)
                 for i in range(90)]
        spans[80]["text"] = "Remote-call analysis remains limited by the missing context."
        spans[85]["section"] = "Discussion"
        spans[87]["section"] = "Experiments"
        spans += [_span("B1", "B", "Independent domain context on the smaller source.")]
        proposer = Mock(return_value=[])
        frame = compile_generic_research_frame("q", _literature(spans), "R", problem_proposer=proposer)
        evidence = proposer.call_args[0][0]["evidence"]
        self.assertLessEqual(len(evidence), MAX_EVIDENCE_SPANS)
        self.assertEqual({row["source_id"] for row in evidence}, {"A", "B"})
        index = {row["ref"]: row for row in evidence}
        self.assertTrue({"P:A80", "P:A85", "P:A87", "P:B1"}.issubset(index))
        self.assertEqual(index["P:A80"]["section"], "Page 80")
        self.assertEqual(index["P:A80"]["page"], 80)
        self.assertGreater(frame["problem_evidence_selection"]["omitted_span_count"], 0)
        self.assertIn("truncated", str(frame["warnings"]))

    def test_long_span_keeps_a_limitation_window_and_records_offsets(self):
        text = "background " * 500 + "The limitation concerns remote context. " + "context " * 500
        frame = compile_generic_research_frame("q", _literature([_span(text=text)]), "R")
        evidence = frame["problem_evidence"][0]
        self.assertLessEqual(len(evidence["text"]), MAX_EXCERPT_CHARS)
        self.assertIn("limitation", evidence["text"])
        self.assertTrue(evidence["truncated"])
        self.assertGreater(evidence["text_start"], 0)
        self.assertEqual(evidence["text"], text[evidence["text_start"]:evidence["text_end"]])
        self.assertEqual(evidence["original_text_length"], len(text))
        self.assertEqual(frame["problem_evidence_selection"]["truncated_refs"], ["P:S1"])

    def test_model_problem_rejects_any_unknown_ref_or_missing_stage(self):
        proposer = Mock(return_value=[
            _problem(evidence_refs=["P:S1", "P:invented"]), _problem(evidence_refs=["S1"]),
            _problem(evidence_refs="P:S1"), _problem(problem_stage=""), _problem(statement=" "), _problem(),
        ])
        frame = _frame(problem_proposer=proposer)
        self.assertEqual(len(frame["problem_space"]["problems"]), 1)
        self.assertEqual(frame["problem_space"]["problems"][0]["evidence_refs"], ["P:S1"])
        self.assertEqual(len(frame["warnings"]), 5)

    def test_problem_model_errors_are_explicit_and_sanitized_without_fallback(self):
        for returned, status in (([], "needs_evidence"), (None, "model_error"), ({"problems": []}, "model_error")):
            with self.subTest(returned=returned):
                frame = _frame(problem_proposer=Mock(return_value=returned))
                self.assertEqual(frame["problem_space"]["source"], status)
                self.assertEqual(frame["problem_space"]["problems"], [])
        frame = _frame(problem_proposer=Mock(side_effect=RuntimeError("api_key=SECRET")))
        self.assertEqual(frame["problem_space"]["source"], "model_error")
        self.assertIn("RuntimeError", str(frame["warnings"]))
        self.assertNotIn("SECRET", json.dumps(frame))

    def test_model_pending_and_required_errors_propagate_from_both_phases(self):
        for error in (ModelTurnPending("waiting", turn_id="MT-1"), ModelRequiredError("strict failure")):
            with self.subTest(error=type(error).__name__):
                with self.assertRaises(type(error)) as raised:
                    _frame(problem_proposer=Mock(side_effect=error))
                self.assertIs(raised.exception, error)
                with self.assertRaises(type(error)) as raised:
                    _solve(solution_proposer=Mock(side_effect=error))
                self.assertIs(raised.exception, error)

    def test_legacy_solution_argument_never_generates_an_initial_solution(self):
        legacy = Mock(side_effect=AssertionError("must not run"))
        frame = _frame(solution_proposer=legacy)
        legacy.assert_not_called()
        self.assertEqual(frame["solution_space"]["technical_combinations"], [])
        self.assertIn("ignored", str(frame["warnings"]))

    def test_full_text_false_cannot_be_rescued_by_fake_spans(self):
        hits = [{"source_id": "A", "title": "Abstract only", "full_text": False}]
        proposer = Mock(return_value=[_problem()])
        frame = compile_generic_research_frame("q", _literature(hits=hits), "R", problem_proposer=proposer)
        proposer.assert_not_called()
        self.assertEqual(frame["problem_evidence"], [])
        self.assertEqual(frame["problem_space"]["problems"], [])
        self.assertEqual(frame["source_pools"]["problem"]["source_count"], 1)
        self.assertEqual(frame["source_pools"]["problem"]["span_count"], 0)
        with self.assertRaises(CombinationError):
            _solve(technology=_literature(hits=hits))

    def test_duplicate_papers_and_spans_are_counted_once(self):
        hit = {"source_id": "A", "title": "A paper", "full_text": True}
        frame = compile_generic_research_frame("q", _literature([_span(), _span()], [hit, dict(hit)]), "R")
        self.assertEqual(frame["source_pools"]["problem"]["source_count"], 1)
        self.assertEqual(frame["source_pools"]["problem"]["span_count"], 1)
        self.assertEqual(len(frame["signal_space"]["signals"]), 1)
        with self.assertRaises(CombinationError):
            compile_generic_research_frame("q", _literature([_span(), _span(source_id="B")]), "R")

    def test_duplicate_metadata_cannot_override_known_full_text_false(self):
        hits = [{"source_id": "A", "full_text": True}, {"source_id": "A", "full_text": False}]
        frame = compile_generic_research_frame("q", _literature(hits=hits), "R")
        self.assertEqual(frame["problem_evidence"], [])

    def test_frame_hash_binds_the_snapshot_and_uses_canonical_numbers(self):
        first = _frame()
        second = _frame()
        self.assertEqual(first, second)
        unsigned = {key: value for key, value in first.items() if key != "frame_sha256"}
        self.assertEqual(first["frame_sha256"], canonical_sha256(unsigned))
        changed = compile_generic_research_frame("remote calls", _literature([_span(text="A different limitation.")]), "RUN-T")
        self.assertNotEqual(first["frame_sha256"], changed["frame_sha256"])
        as_float = compile_generic_research_frame("remote calls", _literature([_span(page=1.0)]), "RUN-T")
        self.assertEqual(first["frame_sha256"], as_float["frame_sha256"])
        first["problem_evidence"][0]["text"] = "tampered"
        with self.assertRaisesRegex(CombinationError, "hash"):
            _solve(frame=first)

    def test_model_cannot_mutate_the_problem_snapshot(self):
        def propose(payload):
            payload["evidence"][0]["text"] = "mutated input"
            return [_problem()]
        frame = _frame(problem_proposer=propose)
        self.assertNotIn("mutated", json.dumps(frame))

    def test_legacy_user_combination_refuses_missing_problem_or_technology(self):
        with self.assertRaisesRegex(CombinationError, "technology"):
            build_user_combination(_frame(), "C-01", "C-02", "rationale")
        empty = compile_generic_research_frame("q", _literature([]), "R")
        with self.assertRaisesRegex(CombinationError, "problem"):
            build_user_combination(empty, "C-01", "C-02")


class SolutionSpaceTest(unittest.TestCase):
    def test_independent_pools_single_component_and_exact_output_contract(self):
        calls = []
        frame = _frame(problem_proposer=Mock(return_value=[_problem()]))
        original = deepcopy(frame)
        tech = _technology()
        tech["problems"] = [_problem(statement="TECHNOLOGY MUST NOT GENERATE DOMAIN PROBLEMS")]

        def propose(payload):
            calls.append(payload)
            return [_proposal(repository="https://github.com/unverified/project")]

        result = _solve(frame=frame, technology=tech, solution_proposer=propose, language="zh")
        self.assertEqual(result["status"], "candidate_needs_human")
        self.assertEqual(set(result), {
            "schema_version", "status", "problem_id", "problem_stage", "problem_frame_sha256",
            "source_pools", "technical_combinations", "warnings", "fixture_mode", "requires_human_g1", "boundary",
        })
        self.assertEqual(result["schema_version"], "research-solution-space-0.1")
        self.assertEqual(result["problem_frame_sha256"], frame["frame_sha256"])
        row = result["technical_combinations"][0]
        self.assertEqual(set(row), set(_proposal()) | {"proposal_id", "validation_status"})
        self.assertEqual(len(row["components"]), 1)
        self.assertNotIn("repository", json.dumps(result))
        self.assertEqual(calls[0]["language"], "zh")
        self.assertEqual(calls[0]["problem"]["statement"], _problem()["statement"])
        self.assertNotIn("TECHNOLOGY MUST", json.dumps(calls[0]))
        self.assertEqual({r["ref"] for r in calls[0]["problem_evidence"]}, {"P:S1"})
        self.assertEqual({r["source_id"] for r in calls[0]["problem_evidence"]}, {"A"})
        self.assertEqual({r["ref"] for r in calls[0]["technology_evidence"]}, {"T:S1"})
        self.assertEqual({r["source_id"] for r in calls[0]["technology_evidence"]}, {"B"})
        self.assertEqual(result["source_pools"]["technology"]["query"], "technology task")
        self.assertEqual(result["source_pools"]["overlap_source_ids"], [])
        self.assertNotIn("cross_direction", json.dumps(result))
        self.assertEqual(frame, original)
        self.assertTrue(result["requires_human_g1"])

    def test_overlap_is_disclosed_not_rejected_or_claimed_cross_domain(self):
        tech = _literature([_span()], query="independent technology retrieval")
        result = _solve(technology=tech, solution_proposer=Mock(return_value=[_proposal()]))
        self.assertEqual(result["status"], "candidate_needs_human")
        self.assertEqual(result["source_pools"]["overlap_source_ids"], ["A"])
        self.assertEqual(result["source_pools"]["problem"]["source_count"], 1)
        self.assertEqual(result["source_pools"]["technology"]["source_count"], 1)
        self.assertIn("overlap", str(result["warnings"]))

    def test_cross_domain_proposal_preserves_transfer_and_simple_alternative_contract(self):
        proposal = _proposal(simple_alternative="Use the existing single-file analysis without graph propagation.",
            transfer_assumptions=["Remote calls form a stable graph."], validation_status="proxy",
            complexity_cost="Requires call-graph construction and typed edges.",
            abandoned_requirements=["Dynamic reflection"], failure_conditions=["No stable call graph"])
        result = _solve(technology=_technology(), solution_proposer=Mock(return_value=[proposal]))
        row = result["technical_combinations"][0]
        self.assertEqual(row["simple_alternative"], proposal["simple_alternative"])
        self.assertEqual(row["transfer_assumptions"], proposal["transfer_assumptions"])
        self.assertEqual(row["validation_status"], "direct")
        self.assertEqual(row["abandoned_requirements"], ["Dynamic reflection"])
        self.assertEqual(row["failure_conditions"], ["No stable call graph"])

    def test_validation_status_is_derived_from_evidence_and_blocking_gaps(self):
        fixture_frame = compile_generic_research_frame("remote calls", _literature(fixture=True), "RUN-T")
        fixture_result = _solve(frame=fixture_frame, technology=_technology(fixture=True),
                                solution_proposer=Mock(return_value=[_proposal()]))
        self.assertEqual(fixture_result["technical_combinations"][0]["validation_status"], "proxy")
        direct_result = _solve(technology=_technology(), solution_proposer=Mock(return_value=[_proposal()]))
        self.assertEqual(direct_result["technical_combinations"][0]["validation_status"], "direct")
        deferred_result = _solve(technology=_technology(), solution_proposer=Mock(return_value=[_proposal(blocking_gaps=["Missing target data"])]))
        self.assertEqual(deferred_result["technical_combinations"][0]["validation_status"], "deferred")

    def test_missing_problem_stage_and_technology_fail_before_model(self):
        proposer = Mock(return_value=[_proposal()])
        for problem_id, stage, tech in (("foreign", "stage", _technology()),
                                        ("GP-01", "  ", _technology()),
                                        ("GP-01", "stage", _literature([])),
                                        ("GP-01", "stage", _literature([_span(text=" ")]))):
            with self.subTest(problem_id=problem_id, stage=stage, tech=tech):
                with self.assertRaises(CombinationError):
                    build_solution_space(_frame(), tech, problem_id=problem_id, problem_stage=stage,
                                         solution_proposer=proposer)
        empty = compile_generic_research_frame("q", _literature([]), "R")
        with self.assertRaises(CombinationError):
            _solve(frame=empty, solution_proposer=proposer)
        proposer.assert_not_called()

    def test_no_model_empty_and_bad_responses_never_fall_back_to_a_template(self):
        self.assertEqual(_solve()["status"], "needs_model")
        for raw, status in (([], "needs_evidence"), (None, "model_error"), ({}, "model_error")):
            with self.subTest(raw=raw):
                result = _solve(solution_proposer=Mock(return_value=raw))
                self.assertEqual(result["status"], status)
                self.assertEqual(result["technical_combinations"], [])
        result = _solve(solution_proposer=Mock(side_effect=ValueError("Authorization: SECRET")))
        self.assertEqual(result["status"], "model_error")
        self.assertIn("ValueError", str(result["warnings"]))
        self.assertNotIn("SECRET", json.dumps(result))

    def test_dual_refs_reject_unknown_refs_instead_of_filtering(self):
        bad_fields = [
            {"problem_evidence_refs": []}, {"technology_evidence_refs": []},
            {"problem_evidence_refs": ["P:S1", "P:fake"]},
            {"technology_evidence_refs": ["T:S1", "T:fake"]},
            {"problem_evidence_refs": ["T:S1"]}, {"technology_evidence_refs": ["P:S1"]},
            {"problem_evidence_refs": ["S1"]}, {"technology_evidence_refs": "T:S1"},
            {"problem_evidence_refs": [None]}, {"technology_evidence_refs": [{}]},
        ]
        for bad in bad_fields:
            with self.subTest(bad=bad):
                result = _solve(solution_proposer=Mock(return_value=[_proposal(**bad)]))
                self.assertEqual(result["status"], "needs_evidence")
                self.assertEqual(result["technical_combinations"], [])

    def test_each_required_field_is_checked_without_fabricated_defaults(self):
        bad_fields = [
            {"mechanism": ""}, {"adaptation": " "}, {"expected_observation": None},
            {"implementation_steps": []}, {"implementation_steps": [""]},
            {"baselines": []}, {"baselines": "baseline"},
            {"components": []}, {"components": ["a", "b", "c", "d", "e"]},
            {"components": ["a", "a"]}, {"components": [{"name": "a"}]},
        ]
        for bad in bad_fields:
            with self.subTest(bad=bad):
                result = _solve(solution_proposer=Mock(return_value=[_proposal(**bad)]))
                self.assertEqual(result["technical_combinations"], [])
        result = _solve(solution_proposer=Mock(return_value=[_proposal(components=["a", "b", "c", "d"])]))
        self.assertEqual(len(result["technical_combinations"][0]["components"]), 4)

    def test_unverified_repository_in_steps_is_not_published(self):
        for url in ("https://github.com/fake/repository", "github.com/fake/repository"):
            result = _solve(solution_proposer=Mock(return_value=[_proposal(implementation_steps=["Clone " + url])]))
            self.assertEqual(result["technical_combinations"], [])
            self.assertNotIn(url, json.dumps(result))

    def test_source_backed_link_can_be_used_without_creating_repository_metadata(self):
        url = "https://github.com/research/example"
        tech = _literature([_span(source_id="B", text="Implementation: " + url)], query="technology")
        result = _solve(technology=tech, solution_proposer=Mock(return_value=[
            _proposal(implementation_steps=["Inspect " + url], repository=url)
        ]))
        self.assertEqual(result["status"], "candidate_needs_human")
        self.assertNotIn("repository", result["technical_combinations"][0])

    def test_only_the_selected_problem_evidence_can_ground_solutions(self):
        lit = _literature([_span(), _span("S2", "C", "Another challenge concerns labels.")])
        frame = compile_generic_research_frame("q", lit, "R", problem_proposer=Mock(return_value=[
            _problem(), _problem(statement="A label problem", evidence_refs=["P:S2"])
        ]))
        result = _solve(frame=frame, solution_proposer=Mock(return_value=[_proposal(problem_evidence_refs=["P:S2"])]))
        self.assertEqual(result["technical_combinations"], [])

    def test_omitted_technology_spans_are_not_allowed_refs(self):
        spans = [_span("T%d" % i, "B", "Graph propagation step.") for i in range(70)]
        calls = []
        def propose(payload):
            calls.append(payload)
            shown = {row["ref"] for row in payload["technology_evidence"]}
            omitted = next("T:T%d" % i for i in range(70) if "T:T%d" % i not in shown)
            return [_proposal(technology_evidence_refs=[next(iter(shown)), omitted])]
        result = _solve(technology=_literature(spans), solution_proposer=propose)
        self.assertEqual(result["technical_combinations"], [])
        self.assertIn("truncated", str(result["warnings"]))
        self.assertEqual(calls[0]["technology_evidence_selection"]["omitted_span_count"], 70 - MAX_EVIDENCE_SPANS)

    def test_mixed_fixture_modes_within_or_between_pools_are_rejected(self):
        mixed = _literature([_span(fixture=True)], fixture=False)
        with self.assertRaises(CombinationError):
            compile_generic_research_frame("q", mixed, "R")
        with self.assertRaises(CombinationError):
            _solve(technology=mixed)
        with self.assertRaises(CombinationError):
            _solve(technology=_technology(fixture=True))
        fixture_frame = compile_generic_research_frame("q", _literature(fixture=True), "R")
        with self.assertRaises(CombinationError):
            _solve(frame=fixture_frame)
        result = _solve(frame=fixture_frame, technology=_technology(fixture=True),
                        solution_proposer=Mock(return_value=[_proposal()]))
        self.assertTrue(result["fixture_mode"])
        self.assertEqual(result["status"], "candidate_needs_human")
        self.assertIn("fixture_mode", str(result["warnings"]))

    def test_model_cannot_mutate_saved_problem_or_source_pools(self):
        frame = _frame()
        def propose(payload):
            payload["problem"]["statement"] = "changed"
            payload["source_pools"]["problem"]["sources"] = []
            return [_proposal()]
        result = _solve(frame=frame, solution_proposer=propose)
        self.assertEqual(len(result["source_pools"]["problem"]["sources"]), 1)
        self.assertNotEqual(frame["problem_space"]["problems"][0]["statement"], "changed")

    def test_combination_limit_is_applied_after_validation(self):
        frame = _frame(max_model_combinations=2)
        result = _solve(frame=frame, solution_proposer=Mock(return_value=[
            _proposal(technology_evidence_refs=["T:fake"]), _proposal(), _proposal(), _proposal(),
        ]))
        self.assertEqual([row["proposal_id"] for row in result["technical_combinations"]], ["GM-01", "GM-02"])


if __name__ == "__main__":
    unittest.main()
