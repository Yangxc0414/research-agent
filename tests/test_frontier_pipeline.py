import json
import tempfile
import unittest
from pathlib import Path

from research_agent.frontier_radar import compile_frontier_plan
from research_agent.frontier_review import frontier_review_context
from research_agent.pipeline import PipelineRequest, PipelineRunner, write_pipeline_artifacts

ROOT = Path(__file__).resolve().parents[1]


class FrontierPipelineTest(unittest.TestCase):
    def test_selected_frontier_candidate_drives_frame_design_and_manuscript(self):
        ledger = json.loads((ROOT / "demo" / "autoresearch" / "ledger.json").read_text(encoding="utf-8"))
        plan = compile_frontier_plan(ledger)
        candidate = plan["candidates"][0]
        context = frontier_review_context({
            "selection": {
                "candidate_id": candidate["candidate_id"],
                "plan_sha256": plan["plan_sha256"],
                "fixture_mode": plan["fixture_mode"],
                "title": candidate["technical_combination"]["proposal_id"],
                "method_id": candidate["method_id"],
            },
            "plan": plan,
        })
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            result = PipelineRunner(run_output_dir=root / "run").run(PipelineRequest(
                topic="Can existing test changes protect the targeted fix?",
                language="en",
                venue_type="en_conference",
                run_dataset="iris",
                run_seeds=2,
                frontier_context=context,
                flow_mode="review",
                run_id="RUN-FRONTIER-PIPE",
            ))
            self.assertEqual(result.modules["research_frame"]["selected_candidate_id"], candidate["candidate_id"])
            self.assertTrue(result.modules["idea"]["research_candidates"])
            self.assertEqual(result.modules["frontier_plan"]["status"], "composed")
            self.assertIn(candidate["technical_combination"]["mechanism"], result.modules["experiment"]["hypothesis"])
            paths = write_pipeline_artifacts(result, root / "artifacts")
            self.assertTrue(Path(paths["research_frame"]).is_file())
            manuscript = Path(paths["manuscript"]).read_text(encoding="utf-8")
            self.assertIn("Problem space", manuscript)
            self.assertIn("solution space", manuscript)
            self.assertIn("Candidate idea", manuscript)


if __name__ == "__main__":
    unittest.main()
