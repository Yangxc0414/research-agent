import json
import tempfile
import unittest
from pathlib import Path

from scripts.prepare_local_demo import prepare_demo


class LocalWorkbenchDemoTest(unittest.TestCase):
    def test_prepares_real_corpus_project_without_crossing_human_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            summary = prepare_demo(project, "RUN-LOCAL-TEST")
            self.assertFalse(summary["fixture_mode"])
            self.assertEqual(summary["source_scope"], ["real"])
            run = project / "runs" / "RUN-LOCAL-TEST"
            for name in ("demo.json", "literature-ledger.json", "idea.json", "paper.md", "manuscript-draft.md", "writing-pack.json"):
                self.assertTrue((run / name).is_file(), name)
            demo = json.loads((run / "demo.json").read_text(encoding="utf-8"))
            gates = {item["gate"]: item["status"] for item in demo["gates"]}
            self.assertEqual(gates["Q0"], "pass")
            self.assertEqual(gates["G1"], "needs_human")
            self.assertEqual(gates["G2"], "needs_human")
            self.assertFalse((run / "claim" / "claim.json").exists())
            pack = json.loads((run / "writing-pack.json").read_text(encoding="utf-8"))
            self.assertEqual(pack["writing_contract"]["paper_template"]["profile"], "review")
            draft = (run / "manuscript-draft.md").read_text(encoding="utf-8")
            self.assertIn("| 维度 | 已有研究 | 本文综述 |", draft)
            self.assertIn("有效性威胁", draft)
            again = prepare_demo(project, "RUN-LOCAL-TEST")
            self.assertEqual(again["status"], "already_prepared")


if __name__ == "__main__":
    unittest.main()
