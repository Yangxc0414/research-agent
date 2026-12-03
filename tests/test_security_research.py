import tempfile
import unittest
from pathlib import Path

from research_agent.research_frame_review import REVIEW_SCHEMA
from research_agent.security_research import (
    build_frontier_ledger,
    compile_security_research,
    iterate_after_review,
    review_security_research,
)

ROOT = Path(__file__).resolve().parents[1]
EXAMPLES = ROOT / "modules" / "security-assessment" / "examples"


class SecurityResearchTest(unittest.TestCase):
    def test_frontier_ledger_is_fixture_marked_and_hashed(self):
        ledger = build_frontier_ledger("waf", "Evaluate WAF rule composition")
        self.assertEqual(ledger["domain"], "WAF 安全测评")
        self.assertTrue(ledger["saturation_evidence_complete"])
        self.assertTrue(all(signal["fixture"] for signal in ledger["signals"]))
        self.assertTrue(all(len(signal["source_sha256"]) == 64 for signal in ledger["signals"]))

    def test_each_domain_compiles_four_spaces_and_an_idea(self):
        cases = (
            ("waf", "waf-cases.json", "waf-authorization.json"),
            ("ai-security", "ai-cases.json", "ai-authorization.json"),
            ("software-security", "software-security", "software-authorization.json"),
        )
        for domain, input_name, authorization_name in cases:
            with self.subTest(domain=domain):
                frame = compile_security_research(
                    domain,
                    "Evaluate an authorized security research question",
                    EXAMPLES / input_name,
                    EXAMPLES / authorization_name,
                    "RUN-SEC-RESEARCH",
                )
                self.assertEqual(frame["status"], "candidate_needs_evidence")
                self.assertEqual(frame["frontier_plan"]["status"], "composed")
                self.assertTrue(frame["signal_space"]["signals"])
                self.assertTrue(frame["problem_space"]["problems"])
                self.assertTrue(frame["solution_space"]["technical_combinations"])
                self.assertEqual(len(frame["idea_candidates"]), 1)
                self.assertEqual(frame["idea_candidates"][0]["status"], "candidate_needs_evidence")
                self.assertEqual(frame["idea_candidates"][0]["novelty_status"], "unverified")
                self.assertEqual(frame["blueprint"]["status"], "needs_evidence")
                self.assertTrue(frame["requires_human_g1"])
                self.assertTrue(frame["fixture_mode"])
                self.assertIn("not Claims", frame["boundary"])

    def test_missing_authorization_is_refused_before_research_compilation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth = root / "auth.json"
            auth.write_text("{}", encoding="utf-8")
            with self.assertRaises(ValueError):
                compile_security_research(
                    "waf",
                    "WAF question",
                    EXAMPLES / "waf-cases.json",
                    auth,
                    "RUN-SEC-REFUSED",
                )

    def test_review_keeps_qualified_covered_and_evidence_gap_cases(self):
        frame = compile_security_research(
            "waf",
            "WAF question",
            EXAMPLES / "waf-cases.json",
            EXAMPLES / "waf-authorization.json",
            "RUN-SEC-REVIEW",
        )
        statuses = {
            item["proposal"]["proposal_id"]: item["status"]
            for item in frame["frontier_plan"]["review"]["technical_combinations"]
        }
        self.assertEqual(statuses["规则编排加风险分层回放"], "ready_for_method_review")
        self.assertEqual(statuses["规则直接合并"], "nearest_work_covers")
        self.assertEqual(statuses["未声明近邻的规则堆叠"], "needs_nearest_work")

    def _waf_frame(self):
        return compile_security_research(
            "waf",
            "WAF question",
            EXAMPLES / "waf-cases.json",
            EXAMPLES / "waf-authorization.json",
            "RUN-SEC-ITERATE",
        )

    def test_review_wraps_domain_agnostic_engine_and_iterates(self):
        frame = self._waf_frame()
        review = review_security_research(frame, manuscript_text="## 相关工作\n对比现有规则编排方案")
        self.assertEqual(review["schema_version"], REVIEW_SCHEMA)
        self.assertEqual(review["reviewed_frame_sha256"], frame["frame_sha256"])
        self.assertEqual(len(review["dimensions"]), 5)
        iteration = iterate_after_review(frame, review)
        self.assertEqual(iteration["iteration"], 2)
        self.assertEqual(iteration["previous_frame_sha256"], frame["frame_sha256"])
        self.assertTrue(iteration["selection_history"])
        self.assertNotEqual(iteration["frame_sha256"], frame["frame_sha256"])

    def test_review_flags_missing_metric_definitions_from_assessment_result(self):
        frame = self._waf_frame()
        bad = review_security_research(
            frame,
            manuscript_text="## 相关工作\n对比",
            assessment_result={"status": "completed", "evidence": {"metrics": [0.5]}},
        )
        quantitative = [item for item in bad["dimensions"] if item["dimension"] == "quantitative_evidence"][0]
        self.assertEqual(quantitative["verdict"], "needs_revision")
        good = review_security_research(
            frame,
            manuscript_text="## 相关工作\n对比",
            assessment_result={"status": "completed", "evidence": {
                "metrics": [0.5],
                "metric_definitions": {"detection_rate": "detected / total malicious"},
                "unavailable_metrics": {"false_positive_rate": "no benign cases in this snapshot"},
            }},
        )
        quantitative = [item for item in good["dimensions"] if item["dimension"] == "quantitative_evidence"][0]
        self.assertEqual(quantitative["verdict"], "pass")


if __name__ == "__main__":
    unittest.main()
