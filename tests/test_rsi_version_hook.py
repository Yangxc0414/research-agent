"""Platform<->self-evolution version hook: episodes bind platform fingerprint + candidate version."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from research_agent.paths import build_fingerprint
from research_agent.rsi import Candidate, EvalEvidence, RSIController, RSIPolicyError, StepLedger


class VersionHookTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.ledger_path = Path(self._tmp.name) / "ledger.json"

    def tearDown(self):
        self._tmp.cleanup()

    def test_propose_binds_platform_fingerprint_and_candidate_version(self):
        ledger = StepLedger(self.ledger_path)
        controller = RSIController(ledger)
        cand = Candidate(
            kind="skill", target="literature.query_planner", patch="p", rationale="r",
            predicted_effect="e", version="v1.2.3",
        )
        record = controller.propose(cand)
        self.assertEqual(record.platform_fingerprint, build_fingerprint())
        self.assertEqual(record.candidate.version, "v1.2.3")
        self.assertTrue(ledger.verify_events()["ok"])

    def test_version_and_fingerprint_persist_across_reload(self):
        ledger = StepLedger(self.ledger_path)
        controller = RSIController(ledger)
        record = controller.propose(Candidate(
            kind="skill", target="t", patch="p", rationale="r", predicted_effect="e",
            version="v2.0",
        ))
        reloaded = StepLedger.load(self.ledger_path)
        found = reloaded.find(record.episode_id)
        self.assertEqual(found.candidate.version, "v2.0")
        self.assertEqual(found.platform_fingerprint, build_fingerprint())

    def test_admission_rejects_cross_build_episode_or_evidence(self):
        controller = RSIController(StepLedger(self.ledger_path))
        with mock.patch("research_agent.rsi.build_fingerprint", return_value="a" * 16):
            record = controller.propose(Candidate(
                kind="skill", target="literature.query_planner", patch="p", rationale="r", predicted_effect="e",
            ), dry_run_ref="DRY-VERSION")
        evidence = EvalEvidence(
            split="public", status="passed", artifact_ref="public.json", code_fingerprint="b" * 16,
        )
        with mock.patch("research_agent.rsi.build_fingerprint", return_value="b" * 16):
            with self.assertRaisesRegex(RSIPolicyError, "different platform build"):
                controller.admit(record.episode_id, evidence, evidence, "reason", "S1/test")

    def test_default_version_empty_and_fingerprint_still_set(self):
        controller = RSIController(StepLedger(self.ledger_path))
        record = controller.propose(Candidate(
            kind="skill", target="t", patch="p", rationale="r", predicted_effect="e",
        ))
        self.assertEqual(record.candidate.version, "")
        self.assertTrue(record.platform_fingerprint)


if __name__ == "__main__":
    unittest.main()