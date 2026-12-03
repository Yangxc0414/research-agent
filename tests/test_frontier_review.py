import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

from research_agent.contracts import SourceHit, Span
from research_agent.frontier_radar import compile_frontier_plan
from research_agent.frontier_review import build_frontier_review, frontier_review_context
from research_agent.pipeline import PipelineRequest, PipelineRunner, write_pipeline_artifacts
from tests.test_frontier_radar import technical_payload


def selected_context(method=None):
    ledger = technical_payload()
    if method:
        for problem in ledger["problems"]:
            problem["method_candidates"] = [method]
    plan = compile_frontier_plan(ledger)
    candidate = plan["candidates"][0]
    return frontier_review_context({
        "plan": plan,
        "selection": {
            "candidate_id": candidate["candidate_id"], "plan_sha256": plan["plan_sha256"],
            "fixture_mode": plan["fixture_mode"], "title": "按需补历史样例",
        },
    })


def hit(source_id, url, title="历史样例检索"):
    return SourceHit(source_id, title, 2026, "test", None, "abstract", True, "test", False, url)


class FrontierReviewTest(unittest.TestCase):
    def test_scoped_lookup_excludes_related_reposts_and_keeps_full_text_separate(self):
        context = selected_context()
        agent = Mock()
        agent.run.return_value = SimpleNamespace(hits=[
            hit("known-neighbour", "https://arxiv.org/pdf/2512.01356v3.pdf"),
            hit("s1-copy", "https://doi.org/10.0000/s1"),
            hit("new-full", "https://example.org/full"),
            hit("new-abstract", "https://example.org/abstract"),
            hit("unrelated", "https://example.org/materials", "Interface passivation and humidity stability"),
        ], spans=[Span("FR-NEW", "new-full", "method", "Comparable mechanism", 0, 20)])
        report = build_frontier_review(context, [{"source_id": "S1", "doi": "10.0000/s1"}], agent, ["local"], "zh")
        request = agent.run.call_args[0][0]
        self.assertIn(context["concepts"][0], request.question)
        self.assertIn(context["problem"], request.question)
        self.assertEqual(request.source_scope, ["local"])
        self.assertFalse(request.followup_plan)
        self.assertEqual(report["status"], "found")
        self.assertEqual(report["excluded_sources"], 2)
        self.assertEqual(report["off_topic_sources"], 1)
        self.assertEqual([row["full_text"] for row in report["hits"]], [True, False])
        self.assertEqual(report["novelty_status"], "unverified")
        self.assertTrue(context["fixture_mode"])

    def test_lookup_failure_preserves_neighbours(self):
        context = selected_context()
        agent = Mock()
        agent.run.side_effect = TimeoutError("unavailable")
        report = build_frontier_review(context, [], agent, ["openalex"], "zh")
        self.assertEqual(report["status"], "search_failed")
        self.assertEqual(report["error_type"], "TimeoutError")
        self.assertEqual(report["context"]["known_neighbours"], context["known_neighbours"])
        self.assertFalse(report["hits"])

    def test_pipeline_reports_comparison_even_if_a_benchmark_stops_at_q0(self):
        with tempfile.TemporaryDirectory() as temp:
            out = Path(temp)
            context = selected_context()
            result = PipelineRunner(run_output_dir=out / "run").run(PipelineRequest(
                topic=context["problem"], method_id=context["method"], flow_mode="strict",
                frontier_context=context,
            ))
            self.assertEqual(result.stopped_at, "Q0")
            self.assertFalse(result.modules.get("idea"))
            paths = write_pipeline_artifacts(result, out)
            receipt = json.loads(Path(paths["frontier_review"]).read_text(encoding="utf-8"))
            self.assertEqual(receipt["context"]["candidate_id"], context["candidate_id"])
            self.assertEqual(receipt["source_scope"], ["fixture"])
            self.assertEqual(receipt["status"], "no_additional")

    def test_classic_and_dynamic_s2_carry_advisory_context_without_new_evidence_ids(self):
        for dynamic in (False, True):
            context = selected_context("controlled-experiment" if dynamic else "ml-iterative-experiment")
            captured = []

            def propose(payload):
                captured.append(payload)
                return [{
                    "title": "A testable comparison",
                    "hypothesis": "The mechanisms differ under a fixed comparison.",
                    "falsification": "Reject if the fixed comparison shows no difference.",
                    "evidence_refs": [payload["evidence"][0]["ref"], "UNVERIFIED-LEAD"],
                }]

            with self.subTest(dynamic=dynamic), tempfile.TemporaryDirectory() as temp:
                result = PipelineRunner(run_output_dir=Path(temp) / "run", idea_proposer=propose).run(
                    PipelineRequest(
                        topic="钙钛矿 界面 钝化 稳定性", method_id=context["method"],
                        dynamic_workflow=dynamic, frontier_context=context, flow_mode="strict",
                    )
                )
                self.assertEqual(result.stopped_at, "G1")
                self.assertTrue(captured)
                report = result.modules["frontier_review"]
                self.assertEqual(captured[0]["frontier_advisory"], report)
                self.assertEqual(report["context"]["plan_sha256"], context["plan_sha256"])
                card = result.modules["idea"]["candidates"][0]
                self.assertEqual(card["evidence_refs"], [captured[0]["evidence"][0]["ref"]])
                self.assertEqual(card["novelty_status"], "unverified")
