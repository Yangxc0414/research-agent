"""Domain-agnostic tests for the research frame review engine.

Frames here are built by hand with non-security domain content on purpose: the
engine must work for any four-space research frame, not only security arms.
"""

import hashlib
import json
import unittest

from research_agent import research_frame_review
from research_agent.frontier_radar import compile_frontier_plan
from research_agent.research_frame_review import (
    compile_frame_from_frontier_selection,
    iterate_frame_after_review,
    load_review_contract,
    review_research_frame,
)


def _sha(frame):
    frame.pop("frame_sha256", None)
    return hashlib.sha256(json.dumps(frame, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def _frame(covers=False, idea_placeholder=False):
    candidates = [
        {
            "candidate_id": "FRC-aaa",
            "score": 0.8,
            "concept": "学习曲线诊断 + 自适应题库",
            "technical_combination": {
                "mechanism": "待人工补全作用机制" if idea_placeholder else "先用诊断模型定位薄弱点，再对选题做自适应推送。",
                "expected_observation": "固定预算下正确率提升",
                "baselines": [] if idea_placeholder else ["随机题库", "顺序题库"],
                "nearest_work": (
                    [{"solution_id": "SOL-COVER", "relation": "covers"}]
                    if covers else [{"solution_id": "SOL-ADJ", "relation": "adjacent"}]
                ),
            },
        },
        {
            "candidate_id": "FRC-bbb",
            "score": 0.6,
            "concept": "错因聚类 + 复习调度",
            "technical_combination": {
                "mechanism": "对错题聚类并按遗忘曲线调度复习。",
                "expected_observation": "复习后保持率提高",
                "baselines": ["随机复习"],
                "nearest_work": [{"solution_id": "SOL-ADJ2", "relation": "adjacent"}],
            },
        },
    ]
    frame = {
        "schema_version": "generic-research-frame-test",
        "selected_candidate_id": "FRC-aaa",
        "selected_idea_id": "IDEA-1",
        "execution_plan": {"metrics": ["accuracy"], "baseline_requirements": ["随机题库"]},
        "problem_space": {"problems": [{"id": "P-1", "statement": "自适应题库是否优于固定题库"}],
                          "nearest_work": [{"id": "SOL-ADJ"}]},
        "solution_space": {"candidates": candidates},
        "idea_candidates": [{
            "idea_id": "IDEA-1",
            "candidate_id": "FRC-aaa",
            "hypothesis": "待人工补全作用机制" if idea_placeholder else "诊断-推送机制将提升固定预算下的正确率",
            "baselines": [] if idea_placeholder else ["随机题库"],
            "boundary": "advisory idea frame",
        }, {
            "idea_id": "IDEA-2",
            "candidate_id": "FRC-bbb",
            "hypothesis": "错因聚类-调度复习机制将提高保持率",
            "baselines": ["随机复习"],
            "boundary": "advisory idea frame",
        }],
        "requires_human_g1": True,
        "fixture_mode": True,
        "boundary": "advisory frame; not Claims",
    }
    frame["frame_sha256"] = _sha(frame)
    return frame


class ResearchFrameReviewTest(unittest.TestCase):
    def test_review_contract_loads_from_general_registry(self):
        contract = load_review_contract()
        self.assertEqual(contract["schema"], "research-frame-review-contract-0.1")
        ids = [item["id"] for item in contract["dimensions"]]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(all(isinstance(item["penalty"], (int, float)) for item in contract["dimensions"]))
        self.assertIn("composition_novelty", ids)

    def test_engine_module_has_no_domain_specific_imports(self):
        with open(research_frame_review.__file__, "r", encoding="utf-8") as handle:
            for line in handle:
                stripped = line.strip()
                if stripped.startswith(("from .", "import ")) and "research_frame_review" not in stripped:
                    self.assertNotIn("security", stripped, "engine must stay domain-agnostic: %s" % stripped)

    def test_frontier_selection_projects_into_common_four_space_frame(self):
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        ledger = json.loads((root / "demo" / "autoresearch" / "ledger.json").read_text(encoding="utf-8"))
        plan = compile_frontier_plan(ledger)
        candidate = plan["candidates"][0]
        frame = compile_frame_from_frontier_selection({
            "selection": {"candidate_id": candidate["candidate_id"]},
            "plan": plan,
        })
        self.assertEqual(frame["selected_candidate_id"], candidate["candidate_id"])
        self.assertTrue(frame["signal_space"]["assessments"])
        self.assertTrue(frame["problem_space"]["problems"])
        self.assertTrue(frame["solution_space"]["technical_combinations"])
        self.assertEqual(frame["idea_candidates"][0]["candidate_id"], candidate["candidate_id"])
        self.assertEqual(frame["idea_candidates"][0]["novelty_status"], "unverified")
        self.assertTrue(frame["requires_human_g1"])
        self.assertTrue(frame["fixture_mode"])

    def test_passing_frame_review_is_deterministic(self):
        frame = _frame()
        first = review_research_frame(frame, manuscript_text="## 相关工作\n对比已有题库系统")
        second = review_research_frame(frame, manuscript_text="## 相关工作\n对比已有题库系统")
        self.assertEqual(first, second)
        self.assertFalse(first["needs_revision"])
        self.assertEqual(
            {item["dimension"] for item in first["dimensions"]},
            {"challenge_alignment", "quantitative_evidence", "composition_novelty",
             "related_work_contrast", "boundary_honesty"},
        )
        self.assertTrue(first["review_sha256"])

    def test_failures_penalize_covered_and_placeholder_candidates(self):
        frame = _frame(covers=True, idea_placeholder=True)
        review = review_research_frame(frame, manuscript_text="## 方法\n（全文没有出现对比章节）")
        verdicts = {item["dimension"]: item["verdict"] for item in review["dimensions"]}
        self.assertEqual(verdicts["challenge_alignment"], "needs_revision")
        self.assertEqual(verdicts["composition_novelty"], "needs_revision")
        adjusted = review["candidate_adjustments"]["FRC-aaa"]
        self.assertIn("composition_novelty", adjusted["dimensions"])
        self.assertIn("challenge_alignment", adjusted["dimensions"])
        self.assertGreater(adjusted["penalty"], 1.5)
        self.assertIn("related_work_contrast", review["global_flags"])

    def test_evidence_summary_gates_quantitative_dimension(self):
        frame = _frame()
        bad = review_research_frame(frame, evidence_summary={"metrics": [0.5]})
        self.assertEqual(
            [item["verdict"] for item in bad["dimensions"] if item["dimension"] == "quantitative_evidence"][0],
            "needs_revision",
        )
        good = review_research_frame(frame, evidence_summary={
            "metrics": [0.5],
            "metric_definitions": {"accuracy": "correct / total"},
            "unavailable_metrics": {"latency": "not measured"},
        })
        self.assertEqual(
            [item["verdict"] for item in good["dimensions"] if item["dimension"] == "quantitative_evidence"][0],
            "pass",
        )

    def test_iteration_reranks_candidates_and_chains_history(self):
        frame = _frame(covers=True, idea_placeholder=True)
        review = review_research_frame(frame, manuscript_text="")
        iteration = iterate_frame_after_review(frame, review)
        ranked = iteration["solution_space"]["candidates"]
        scores = [item["review_adjustment"]["adjusted_score"] for item in ranked]
        self.assertEqual(scores, sorted(scores, reverse=True))
        self.assertEqual(ranked[0]["candidate_id"], "FRC-bbb")
        self.assertEqual(iteration["selected_candidate_id"], "FRC-bbb")
        self.assertEqual(iteration["selected_idea_id"], "IDEA-2")
        self.assertEqual(iteration["previous_frame_sha256"], frame["frame_sha256"])
        self.assertEqual(iteration["iteration"], 2)
        self.assertEqual(iteration["selection_mode"], "review_adjusted_advisory")
        self.assertEqual(iteration["selection_history"][0]["selected_candidate_id"], "FRC-aaa")
        self.assertEqual(
            [idea["candidate_id"] for idea in iteration["idea_candidates"]],
            [candidate["candidate_id"] for candidate in ranked],
        )
        self.assertNotEqual(iteration["frame_sha256"], frame["frame_sha256"])

    def test_frame_without_candidates_keeps_history(self):
        frame = _frame()
        frame["solution_space"]["candidates"] = []
        frame["idea_candidates"] = []
        frame["selected_candidate_id"] = ""
        frame["selected_idea_id"] = ""
        frame["frame_sha256"] = _sha(frame)
        review = review_research_frame(frame)
        self.assertTrue(review["needs_revision"])
        self.assertEqual(review["candidate_adjustments"], {})
        iteration = iterate_frame_after_review(frame, review)
        self.assertEqual(iteration["selected_candidate_id"], "")
        self.assertEqual(iteration["iteration"], 2)
        self.assertTrue(iteration["selection_history"])

    def test_iterate_rejects_review_from_another_frame(self):
        frame = _frame()
        other = _frame(covers=True)  # different content -> different frame_sha256
        review = review_research_frame(frame)
        self.assertNotEqual(frame["frame_sha256"], other["frame_sha256"])
        with self.assertRaises(ValueError):
            iterate_frame_after_review(other, review)


if __name__ == "__main__":
    unittest.main()
