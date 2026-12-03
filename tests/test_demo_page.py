"""Demo replay pages: main full-chain version plus the 24-source frontier variant."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")


class DemoPagesTest(unittest.TestCase):
    def test_chain_builder_never_stitches_another_run(self):
        from scripts.build_ese_chain_page import build

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run = root / "frontier"
            project = root / "project"
            review = root / "review"
            _write(run / "demo.json", {"run_id": "RUN-FRONTIER"})
            _write(run / "literature.json", {"hits": [], "query_plan": {}})
            _write(project / "runs" / "RUN-OTHER" / "writing-pack.json", {"run_id": "RUN-OTHER"})
            _write(project / "runs" / "RUN-OTHER" / "innovation-review.json", {"run_id": "RUN-OTHER", "status": "accepted"})
            _write(project / "runs" / "RUN-OTHER" / "manuscript.json", {"title": "other run"})
            _write(review / "manuscript-review.json", {"run_id": "RUN-OTHER", "status": "accepted"})
            _write(review / "final-audit.json", {"run_id": "RUN-OTHER", "status": "ready"})
            data = build(run, project, "RUN-FRONTIER", review)
            self.assertEqual(data["writing_status"], "not_run")
            self.assertEqual(data["innovation"]["status"], "not_run")
            self.assertEqual(data["manuscript"]["status"], "not_run")
            self.assertEqual(data["review"]["status"], "not_run")
            self.assertTrue(data["audit"]["status"].startswith("not_run"))
            self.assertIn("未与本次运行拼接", data["audit"]["status"])
            names = {item[0] for item in data["artifacts"]}
            self.assertFalse(names & {"writing-pack", "innovation-review", "manuscript", "manuscript-review", "final-audit"})

    def test_chain_builder_rejects_mismatched_demo_run(self):
        from scripts.build_ese_chain_page import build

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write(root / "run" / "demo.json", {"run_id": "RUN-A"})
            with self.assertRaises(ValueError):
                build(root / "run", root / "project", "RUN-B", root / "review")

    def test_demo_page_is_a_generated_run_replay(self):
        page = (ROOT / "demo" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-dl-page="demo"', page)
        self.assertIn("data-demo-run=", page)
        self.assertIn("demo-legibility.js", page)
        self.assertIn("输入", page)
        self.assertIn("产物", page)
        self.assertNotIn("sim-badge", page)

    def test_frontier_variant_is_generated_and_linked(self):
        page = (ROOT / "demo" / "frontier" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-dl-page="demo"', page)
        self.assertIn("data-demo-run=", page)
        self.assertIn("24", page)
        self.assertIn("候选", page)
        main = (ROOT / "demo" / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="frontier/"', main)

    def test_frontier_case_renders_glue_without_promoting_references(self):
        from scripts.build_demo_run_page import build, render

        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp)
            _write(run / "demo.json", {
                "run_id": "RUN-FRONTIER",
                "gates": [{"gate": "G1", "status": "needs_human"}],
            })
            _write(run / "idea.json", {"candidates": [{
                "idea_id": "IDEA-01",
                "title": "A < B",
                "falsification": "Reject if the direction reverses.",
                "evidence_refs": ["SPAN-FULL", "SPAN-ABS", "SPAN-FIXTURE", "SPAN-MISSING"],
            }]})
            _write(run / "literature.json", {
                "hits": [
                    {"source_id": "A", "title": "Paper & tests", "full_text": True},
                    {"source_id": "B", "title": "Abstract only", "full_text": False},
                ],
                "spans": [
                    {"span_id": "SPAN-FULL", "source_id": "A", "page": 3, "text": "Unpublished body"},
                    {"span_id": "SPAN-ABS", "source_id": "B", "page": 1},
                    {"span_id": "SPAN-FIXTURE", "source_id": "A", "page": 1, "fixture": True},
                ],
            })
            data = build(run, run, run)

        page = render(data, "", prefix="../../", frontier=True)
        self.assertIn('data-replay-fixture="false"', page)
        self.assertIn("待人工选择假设", page)
        self.assertIn("G1=needs_human", page)
        self.assertIn("S5 实验未执行", page)
        self.assertIn("A &lt; B", page)
        self.assertIn("Reject if the direction reverses.", page)
        self.assertIn("Paper &amp; tests", page)
        self.assertIn("第 3 页 · <code>SPAN-FULL</code>", page)
        self.assertNotIn("Unpublished body", page)
        self.assertNotIn("Abstract only", page)
        self.assertEqual(page.count("未定位到可展示的全文片段"), 3)

    def test_chain_page_shows_end_to_end_provenance(self):
        page = (ROOT / "demo" / "run" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-dl-page="demo"', page)
        self.assertIn("data-demo-chain=", page)
        self.assertIn("来龙去脉", page)
        self.assertIn("S1 文献证据", page)
        self.assertIn("成稿审计", page)
        self.assertIn("REAL RUN", page)
        self.assertIn("../../assets/demo-legibility.css", page)
        replay = (ROOT / "demo" / "index.html").read_text(encoding="utf-8")
        self.assertIn('href="run/"', replay)

    def test_frontier_chain_page_shows_breadth_variant(self):
        page = (ROOT / "demo" / "run-frontier" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-dl-page="demo"', page)
        self.assertIn("24 sources", page)
        self.assertIn("6 条", page)
        self.assertIn("not_run", page)
        self.assertIn("../run-frontier/", page)
        main = (ROOT / "demo" / "run" / "index.html").read_text(encoding="utf-8")
        self.assertIn("../run-frontier/", main)
        frontier_replay = (ROOT / "demo" / "frontier" / "index.html").read_text(encoding="utf-8")
        self.assertIn("run-frontier/", frontier_replay)

    def test_ese_study_page_states_the_chain_honestly(self):
        page = (ROOT / "demo" / "ese-ms-03" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-dl-page="demo"', page)
        self.assertIn('data-demo-chain="ESE-MS-20261118-03"', page)
        self.assertIn("demo-legibility.js", page)
        self.assertIn("缺陷修复提交是否更常触碰测试", page)
        self.assertIn("5132", page)
        self.assertIn("-0.007", page)
        self.assertIn("closure ese-check", page)
        self.assertIn("closure ese-sign", page)
        # The page must never claim a signature that the disk does not have.
        signed = 'class="badge ok">SIGNED' in page
        awaiting = "AWAITING HUMAN SIGNATURE" in page
        self.assertTrue(signed or awaiting)

    def test_ese_study_copy_matches(self):
        source = (ROOT / "demo" / "ese-ms-03" / "index.html").read_text(encoding="utf-8")
        copied = (ROOT / "site" / "demo" / "ese-ms-03" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(source, copied)

    def test_frontier_chain_copy_matches(self):
        source = (ROOT / "demo" / "run-frontier" / "index.html").read_text(encoding="utf-8")
        copied = (ROOT / "site" / "demo" / "run-frontier" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(source, copied)

    def test_chain_copy_matches(self):
        source = (ROOT / "demo" / "run" / "index.html").read_text(encoding="utf-8")
        copied = (ROOT / "site" / "demo" / "run" / "index.html").read_text(encoding="utf-8")
        self.assertEqual(source, copied)

    def test_site_copy_matches_generated_tree(self):
        for relative in ("index.html", "frontier/index.html", "frontier/replay.css"):
            source = (ROOT / "demo" / relative).read_text(encoding="utf-8")
            copied = (ROOT / "site" / "demo" / relative).read_text(encoding="utf-8")
            self.assertEqual(source, copied, relative)

    def test_old_agent_workbench_is_replaced_by_a_redirect(self):
        page = (ROOT / "site" / "agent" / "index.html").read_text(encoding="utf-8")
        self.assertIn('data-dl-page="agent"', page)
        self.assertIn("../app/", page)
        self.assertIn("已合并到真实工作台", page)
        self.assertFalse((ROOT / "site" / "agent" / "agent.js").exists())
        self.assertFalse((ROOT / "site" / "agent" / "agent.css").exists())

    def test_legacy_demo_artifacts_are_gone(self):
        self.assertFalse((ROOT / "demo" / "dist").exists())
        legacy = list((ROOT / "demo").glob("*.qoder.site"))
        self.assertEqual(legacy, [])


if __name__ == "__main__":
    unittest.main()
