import json
import tempfile
import unittest
from pathlib import Path

from research_agent.manuscript_writer import _offline_draft
from research_agent.project import ProjectError
from research_agent.support_audit import audit_pack_support
from research_agent.writing_pack import (
    _selected_spans,
    _span_score,
    _span_score_breakdown,
    bind_text_to_pack,
    build_writing_pack,
    render_writing_pack,
)
from tests.writing_support import RUN_ID, SOURCE_ID, make_writing_project


class WritingPackTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_pack_selects_clean_spans_and_real_reference_fields(self):
        project = make_writing_project(self.root)
        pack = build_writing_pack(project, RUN_ID)

        references = pack["literature"]["references"]
        self.assertEqual(references[0]["ref_id"], "REF-01")
        self.assertEqual(references[0]["title"], "Learning Curves for Decision Making: A Survey")
        self.assertEqual(references[0]["authors"], ["A. Researcher", "B. Researcher"])
        self.assertEqual(references[0]["arxiv_id"], "2401.00001")
        self.assertIn("Learning curves describe model performance", references[0]["abstract"])
        self.assertIn(references[0]["ref_id"], pack["evidence_map"])

        selected = pack["literature"]["selected_spans"][SOURCE_ID]
        texts = [item["text"] for item in selected]
        self.assertTrue(any("unified framework" in text for text in texts))
        self.assertFalse(any("Instruction:" in text for text in texts))
        self.assertFalse(any("Natalia" in text for text in texts))
        self.assertFalse(any("Figure 2" in text for text in texts))
        self.assertTrue(all(item["score"] >= 4 for item in selected))
        self.assertEqual(pack["writing_contract"]["allowed_result_numbers"], [])
        self.assertEqual(pack["claim"]["status"], "draft_needs_human")
        self.assertTrue(any("claim is not signed" in item for item in pack["warnings"]))
        self.assertGreater(pack["token_estimate"], 0)

        rendered = render_writing_pack(pack)
        self.assertIn("REF-01", rendered)
        self.assertIn("draft_needs_human", rendered)
        json.dumps(pack, ensure_ascii=False)

    def test_a_short_chinese_span_is_not_dropped_as_trivial(self):
        literature = {
            "spans": [
                {
                    "span_id": "S-1",
                    "source_id": "FX-1",
                    "text": "在湿热老化条件下，只有记录完整时钝化与对照的寿命差异才可能被判定。",
                },
                {
                    "span_id": "S-2",
                    "source_id": "FX-2",
                    "text": "该数值仅用于测试流程，不是真实实验结果。",
                },
                {"span_id": "S-3", "source_id": "FX-3", "text": "太短"},
            ]
        }
        selected = _selected_spans(literature, 3)
        # A 32-CJK-char sentence and an 18-char disclaimer are both evidence; the old
        # 60-character English threshold dropped every short Chinese fixture span.
        self.assertEqual([item["span_id"] for item in selected["FX-1"]], ["S-1"])
        self.assertEqual([item["span_id"] for item in selected["FX-2"]], ["S-2"])
        self.assertNotIn("FX-3", selected)

    def test_the_research_question_lifts_on_topic_spans_above_generic_intro(self):
        literature = {
            "query_plan": {"question": "How do self-improving coding agents use archives?"},
            "spans": [
                {
                    "span_id": "S-INTRO",
                    "source_id": "FX-1",
                    "section": "1 Introduction",
                    "page": 1,
                    "text": "These insights show that scientific progress is cumulative and open-ended, with each breakthrough standing on prior work.",
                },
                {
                    "span_id": "S-ARCHIVE",
                    "source_id": "FX-1",
                    "section": "3 Method",
                    "page": 1,
                    "text": "The agent maintains an archive of generated coding agents and adds every evaluated variant to that archive over time.",
                },
            ],
        }
        plain = _selected_spans(literature, 2)
        self.assertEqual(len(plain["FX-1"]), 2)
        selected = _selected_spans(literature, 1, "How do self-improving coding agents use archives?")
        self.assertEqual(selected["FX-1"][0]["span_id"], "S-ARCHIVE")
        self.assertGreaterEqual(selected["FX-1"][0]["topic_hits"], 1)
        self.assertIn("topic_relevance", selected["FX-1"][0]["score_breakdown"])
        self.assertIn("selection priority", selected["FX-1"][0]["score_semantics"])

    def test_span_score_ignores_page_and_positive_wording_bias(self):
        positive = "We present strong results showing that the method improves accuracy and outperforms the baseline."
        boundary = "The method does not improve accuracy on the held-out dataset, so the claim remains unsupported."
        self.assertEqual(
            _span_score(positive, page=1, section="Results"),
            _span_score(positive, page=12, section="Results"),
        )
        self.assertGreaterEqual(
            _span_score_breakdown(boundary, "Discussion")["stance_clarity"],
            2,
        )
        self.assertEqual(
            _span_score_breakdown("New results confirm the baseline.", "Results")["specificity"],
            _span_score_breakdown("Recent results confirm the baseline.", "Results")["specificity"],
        )

    def test_valid_low_score_spans_are_not_silently_discarded(self):
        literature = {
            "spans": [
                {
                    "span_id": "S-HIGH",
                    "source_id": "FX-1",
                    "section": "Results",
                    "text": "The experiment results show a significant improvement over the baseline dataset.",
                },
                {
                    "span_id": "S-LOW-1",
                    "source_id": "FX-1",
                    "text": "This paragraph records the item placement and order used by the archive.",
                },
                {
                    "span_id": "S-LOW-2",
                    "source_id": "FX-1",
                    "text": "Another paragraph records the item placement and order used by the archive.",
                },
            ]
        }
        selected = _selected_spans(literature, 3)["FX-1"]
        self.assertEqual({item["span_id"] for item in selected}, {"S-HIGH", "S-LOW-1", "S-LOW-2"})
        self.assertTrue(all("score_breakdown" in item for item in selected))

    def _numeric_reference_block(self, pack):
        refs = pack["literature"]["references"]
        # Deliberately reverse the pack order: [1] is not REF-01, so index mapping would be
        # wrong; only title matching can resolve it.
        return refs, "[1] %s\n[2] %s\n" % (refs[1]["title"], refs[0]["title"]), [
            refs[1]["ref_id"], refs[0]["ref_id"]
        ]

    def test_bind_accepts_numeric_citations_from_the_generated_manuscript(self):
        project = make_writing_project(self.root)
        pack = build_writing_pack(project, RUN_ID)
        refs, block, expected = self._numeric_reference_block(pack)
        result = bind_text_to_pack(
            "# 稿\n\n钝化提高稳定性[1]，协议需要完整记录[2]。\n\n## 参考文献\n\n" + block, pack
        )
        self.assertEqual(result["numbered_refs"], [1, 2])
        self.assertEqual(result["resolved_refs"], expected)
        self.assertIn("writing-pack", result["text"])

        with self.assertRaises(ValueError):
            bind_text_to_pack("# 稿\n\n越界引用[9]。", pack)

    def test_support_items_accept_numeric_citations(self):
        project = make_writing_project(self.root)
        pack = build_writing_pack(project, RUN_ID)
        refs, block, expected = self._numeric_reference_block(pack)
        draft = self.root / "numeric-draft.md"
        draft.write_text(
            "# 稿\n\n## 摘要\n\n钝化层提高湿热稳定性[1]，但记录缺项时只能标为未判定[2]。\n\n## 参考文献\n\n"
            + block,
            encoding="utf-8",
        )
        report = audit_pack_support(draft, pack, collect_only=True)
        self.assertTrue(report["items"])
        modes = {item["citation_mode"] for item in report["items"]}
        self.assertIn("numeric_ref", modes)
        cited = {ref for item in report["items"] for ref in item["refs"]}
        self.assertEqual(cited, set(expected))
        self.assertTrue(any(item["evidence"] for item in report["items"]))

    def test_claim_plan_binds_each_claim_to_one_ref_and_span(self):
        project = make_writing_project(self.root)
        pack = build_writing_pack(project, RUN_ID)
        plan = pack["claim_plan"]
        self.assertEqual(plan["schema_version"], "claim-plan-0.1")
        self.assertTrue(plan["claims"])
        for claim in plan["claims"]:
            self.assertTrue(claim["ref_id"])
            self.assertTrue(claim["span_id"])
            self.assertGreaterEqual(len(claim["quote"]), 20)
        self.assertIn("Claim plan", render_writing_pack(pack))

    def test_signed_claim_publishes_only_traceable_numbers(self):
        project = make_writing_project(self.root, signed=True)
        pack = build_writing_pack(project, RUN_ID)

        self.assertEqual(pack["claim"]["status"], "signed")
        self.assertEqual(pack["writing_contract"]["article_type"], "reproduction")
        allowed = pack["writing_contract"]["allowed_result_numbers"]
        # Raw values plus the 4/6-decimal renderings the paper prints.
        for value in ("0.0123", "0.1438", "0.187", "0.143800", "0.187000"):
            self.assertIn(value, allowed)
        self.assertFalse(any("claim is not signed" in item for item in pack["warnings"]))

    def test_review_pack_has_no_reproduction_contract(self):
        project = make_writing_project(self.root, with_run=False)
        pack = build_writing_pack(project, RUN_ID)

        self.assertEqual(pack["writing_contract"]["article_type"], "review")
        self.assertEqual(pack["claim"]["status"], "missing")
        self.assertEqual(pack["writing_contract"]["allowed_result_numbers"], [])

    def test_empirical_pack_carries_declarative_paper_template(self):
        project = make_writing_project(self.root, signed=True)
        pack = build_writing_pack(project, RUN_ID)
        template = pack["writing_contract"]["paper_template"]
        self.assertEqual(template["profile"], "empirical")
        self.assertEqual(
            template["section_order"],
            ["摘要", "引言", "相关工作", "方法", "实验设计", "结果", "讨论", "结论", "参考文献"],
        )
        self.assertGreaterEqual(len(template["abstract_moves"]), 5)
        self.assertTrue(template["comparison_table"]["required"])
        self.assertIn("本文工作", template["comparison_table"]["columns"])
        self.assertEqual(
            template["experiment_design_order"],
            ["为什么", "RQ", "数据集", "评估指标", "baseline", "结果表", "回答 RQ"],
        )
        rendered = render_writing_pack(pack)
        self.assertIn("Paper template", rendered)
        self.assertIn("摘要写作链", rendered)

    def test_review_pack_uses_review_template_without_fake_experiment(self):
        project = make_writing_project(self.root, with_run=False)
        pack = build_writing_pack(project, RUN_ID)
        template = pack["writing_contract"]["paper_template"]
        self.assertEqual(template["profile"], "review")
        self.assertEqual(template["experiment_design_order"], [])
        self.assertIn("结果", template["section_moves"])
        self.assertTrue(any("不报告未签署的实验数值" in move for move in template["section_moves"]["结果"]))

    def test_review_offline_draft_uses_evidence_synthesis_template(self):
        project = make_writing_project(self.root, with_run=False)
        pack = build_writing_pack(project, RUN_ID)
        draft = _offline_draft(pack)
        self.assertIn("## 实验", draft)
        self.assertIn("## 结果", draft)
        self.assertNotIn("## 实验设计", draft)
        self.assertIn("| 维度 | 已有研究 | 本文综述 |", draft)
        self.assertIn("不执行新实验", draft)
        self.assertIn("有效性威胁", draft)

    def test_unknown_run_is_rejected(self):
        project = make_writing_project(self.root)
        with self.assertRaises(ProjectError):
            build_writing_pack(project, "RUN-NOT-FOUND")

    def test_pack_is_bounded_by_max_sources_and_spans(self):
        project = make_writing_project(self.root)
        pack = build_writing_pack(project, RUN_ID, max_sources=1, max_spans_per_source=1)

        self.assertEqual(len(pack["literature"]["references"]), 1)
        self.assertEqual(len(pack["literature"]["selected_spans"][SOURCE_ID]), 1)


if __name__ == "__main__":
    unittest.main()
