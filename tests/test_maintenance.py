import hashlib
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from research_agent.closure import ClosureAgent
from research_agent.maintenance import MaintenanceAgent, MaintenanceError
from research_agent.lineage import LineageAgent, write_manifest

REPO = Path(__file__).resolve().parents[1]
CLOSED = REPO / "research_agent" / "web" / "data" / "closed-loop"
CHANGED = REPO / "research_agent" / "web" / "data" / "closed-loop-changed"


def _write(path: Path, payload) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _bundle(root: Path) -> Path:
    bundle = root / "bundle"
    _write(bundle / "run" / "run-capsule.json", {
        "schema_version": "run-capsule-0.1", "run_id": "RUN-MNT", "status": "completed",
        "dataset_sha256": "a" * 64, "code_sha256": "b" * 64, "seeds": [1],
    })
    _write(bundle / "run" / "ea.json", {
        "schema_version": "ea-0.1", "artifact_id": "EA-MNT", "scope": "S5/demo/iris",
    })
    _write(bundle / "claim" / "claim.json", {
        "claim_id": "CLM-MNT", "status": "approved", "statement": "accuracy is stable",
        "evidence_refs": ["EA-MNT"],
    })
    _write(bundle / "bound" / "demo.json", {"schema_version": "demo-0.1"})
    return bundle


class MaintenanceTaskTest(unittest.TestCase):
    def test_plan_emits_hash_bound_topological_tasks(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = _bundle(root)
            manifest = LineageAgent().build(bundle)
            baseline = write_manifest(manifest, root / "baseline")
            capsule_path = bundle / "run" / "run-capsule.json"
            capsule = json.loads(capsule_path.read_text(encoding="utf-8"))
            capsule["dataset_sha256"] = "c" * 64
            _write(capsule_path, capsule)

            plan = MaintenanceAgent().plan(
                baseline, bundle, actor="author", reason="dataset changed", output_dir=root / "plan",
            )["plan"]
            tasks = plan["tasks"]
            self.assertEqual([task["action"] for task in tasks], ["recheck", "recheck", "rerun", "rerun", "recheck"])
            self.assertEqual(plan["task_counts"], {"recheck": 3, "rerun": 2})
            self.assertTrue(all(task["input_sha256"] for task in tasks))
            by_kind = {task["target_kind"]: task for task in tasks}
            self.assertEqual(by_kind["claim"]["target_path"].replace("\\", "/"), "claim/claim.json")
            self.assertTrue(by_kind["claim"]["human_review_required"])
            self.assertEqual(by_kind["claim"]["depends_on"], [by_kind["evidence"]["task_id"]])
            self.assertEqual(by_kind["evidence"]["depends_on"], [by_kind["run"]["task_id"]])
            self.assertEqual(len(by_kind["run"]["depends_on"]), 1)
            claim_hash = hashlib.sha256((bundle / "claim" / "claim.json").read_bytes()).hexdigest()
            self.assertEqual(plan["claim_sha256"], claim_hash)

    def test_reclose_rejects_claim_changed_after_plan(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = _bundle(root)
            baseline = write_manifest(LineageAgent().build(bundle), root / "baseline")
            capsule_path = bundle / "run" / "run-capsule.json"
            capsule = json.loads(capsule_path.read_text(encoding="utf-8"))
            capsule["dataset_sha256"] = "c" * 64
            _write(capsule_path, capsule)
            planned = MaintenanceAgent().plan(
                baseline, bundle, actor="author", reason="dataset changed", output_dir=root / "plan",
            )
            claim_path = bundle / "claim" / "claim.json"
            claim = json.loads(claim_path.read_text(encoding="utf-8"))
            claim["statement"] = "changed after planning"
            _write(claim_path, claim)
            with self.assertRaisesRegex(MaintenanceError, "claim does not match"):
                MaintenanceAgent().reclose(
                    Path(planned["path"]), bundle, bundle / "bound" / "demo.json", claim_path,
                    root / "reclose",
                )


class MaintenanceTest(unittest.TestCase):
    @unittest.skipIf(
        not CLOSED.is_dir(),
        "research_agent/web/data is a local-only tree, not part of the release bundle",
    )
    def test_planned_data_change_blocks_reclosure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            agent = MaintenanceAgent()
            planned = agent.plan(
                CLOSED / "lineage" / "lineage.json",
                CHANGED,
                actor="author",
                reason="dataset snapshot changed",
                output_dir=root / "plan",
            )
            plan = planned["plan"]
            self.assertEqual(plan["status"], "blocked_pending_work")
            self.assertFalse(plan["auto_reclose_allowed"])
            self.assertFalse(plan["export_allowed"])
            self.assertGreaterEqual(plan["action_counts"].get("rerun", 0), 1)
            self.assertGreaterEqual(plan["action_counts"].get("rewrite", 0), 1)
            result = agent.reclose(
                Path(planned["path"]),
                CHANGED,
                CHANGED / "bound" / "demo.json",
                CHANGED / "claim" / "claim.json",
                root / "reclose",
            )
            self.assertEqual(result["status"], "blocked_pending_work")
            self.assertFalse(result["signed"])
            self.assertFalse((root / "reclose" / "closure-report.json").exists())

    @unittest.skipIf(
        not CLOSED.is_dir(),
        "research_agent/web/data is a local-only tree, not part of the release bundle",
    )
    def test_recheck_only_reclosure_then_human_sign_and_publish(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            bundle = root / "bundle"
            shutil.copytree(CLOSED, bundle)
            signature_path = bundle / "signature" / "signature.json"
            signature = json.loads(signature_path.read_text(encoding="utf-8"))
            signature["human_reason"] = "simulated metadata-only change"
            signature_path.write_text(json.dumps(signature), encoding="utf-8")
            demo = bundle / "bound" / "demo.json"
            claim = bundle / "claim" / "claim.json"
            agent = MaintenanceAgent()
            planned = agent.plan(
                CLOSED / "lineage" / "lineage.json",
                bundle,
                actor="author",
                reason="signature metadata changed",
                output_dir=root / "plan",
            )
            self.assertEqual(planned["plan"]["status"], "ready_for_reclosure")
            self.assertTrue(planned["plan"]["auto_reclose_allowed"])
            self.assertFalse(planned["plan"]["export_allowed"])
            with self.assertRaises(MaintenanceError):
                agent.reclose(
                    Path(planned["path"]), bundle,
                    CLOSED / "bound" / "demo.json", claim, root / "bad-reclose",
                )
            reclosure = agent.reclose(
                Path(planned["path"]), bundle, demo, claim, root / "reclose",
            )
            self.assertEqual(reclosure["report"]["status"], "ready_for_resign")
            self.assertFalse(reclosure["report"]["signed"])
            self.assertFalse((root / "reclose" / "signature.json").exists())
            from research_agent.signers import SignerStore

            signers = SignerStore(root / "signers.json")
            signer = signers.create("maintenance-test")
            signed = ClosureAgent().sign(
                Path(reclosure["report"]["closure_report_path"]),
                demo,
                claim,
                "maintenance re-sign after metadata change",
                root / "signed",
                signer_store=signers,
                signer_id=signer["signer_id"],
            )
            published = ClosureAgent().publish(
                Path(signed["manifest"]), root / "published", signer_store=signers
            )
            self.assertTrue(published["signed"])
            self.assertEqual(
                ClosureAgent().verify_bundle(
                    Path(published["bundle"]), signer_store=signers
                )["status"],
                "clean",
            )

    def test_plan_requires_actor_and_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(MaintenanceError):
                MaintenanceAgent().plan(
                    CLOSED / "lineage" / "lineage.json", CLOSED,
                    actor="", reason="", output_dir=Path(tmp),
                )


if __name__ == "__main__":
    unittest.main()
