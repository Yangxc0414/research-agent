import hashlib
import io
import json
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from research_agent.cli import build_parser
from research_agent.kernel_audit import KernelAuditError, audit_run
from research_agent.mcp_server import ResearchMCPService
from research_agent.project import init_project
from research_agent.signers import SIGNATURE_SCHEME, SignerStore, canonical_payload


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


class KernelAuditTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name).resolve()
        init_project(self.project, name="kernel-audit")
        self.run_id = "RUN-TEST"
        self.run_dir = self.project / "runs" / self.run_id
        self.internal_run_id = "RUN-INTERNAL"
        self.metrics = self.run_dir / "run" / "metrics.json"
        _write(self.metrics, [{"accuracy": 0.9}])
        self.ea_path = self.run_dir / "run" / "ea.json"
        _write(self.ea_path, {
            "artifact_id": "EA-1",
            "run_id": self.internal_run_id,
            "immutable": True,
            "source": "run",
            "path": str(self.metrics),
            "sha256": _sha(self.metrics),
            "scope": "S5/test/iris",
        })
        self.capsule_path = self.run_dir / "run" / "run" / "run-capsule.json"
        _write(self.capsule_path, {"run_id": self.internal_run_id, "status": "completed"})
        self.claim_path = self.run_dir / "run" / "claim" / "claim.json"
        _write(self.claim_path, {
            "claim_id": "CLM-1",
            "statement": "Accuracy is at least 0.8.",
            "status": "supported",
            "claim_type": "numerical",
            "evidence_refs": ["EA-1"],
            "scope": "S5/test/iris",
            "assertions": [{"metric": "accuracy", "status": "pass"}],
            "verification": {"run_id": self.internal_run_id, "ea_id": "EA-1"},
        })
        self.closure_path = self.run_dir / "closure" / "closure-report.json"
        closure_checks = [{"name": "fixture", "status": "pass", "detail": "ok"}]
        _write(self.closure_path, {
            "report_id": "CLR-1",
            "status": "ready",
            "closure_profile": "canonical_run",
            "checks": closure_checks,
        })
        self.manifest_path = self.run_dir / "closure-signature" / "export-manifest.json"
        _write(self.manifest_path, {
            "report_id": "CLR-1",
            "submission": False,
            "closure_profile": "canonical_run",
            "closure_checks_sha256": hashlib.sha256(
                json.dumps(closure_checks, sort_keys=True, ensure_ascii=False).encode("utf-8")
            ).hexdigest(),
            "source_roots": [str(self.project)],
            "files": {
                str(path): _sha(path)
                for path in (
                    self.metrics, self.ea_path, self.capsule_path,
                    self.claim_path, self.closure_path,
                )
            },
        })
        self.signature_path = self.run_dir / "closure-signature" / "signature.json"
        self.signers_path = self.project / "signers.json"
        self.store = SignerStore(self.signers_path)
        self.signer = self.store.create("auditor")
        self._sign()

    def tearDown(self):
        self.tmp.cleanup()

    def _sign(self):
        payload = {
            "schema_version": "closure-signature-0.2",
            "report_id": "CLR-1",
            "closure_profile": "canonical_run",
            "export_manifest_sha256": _sha(self.manifest_path),
            "human_reason": "checked by auditor",
            "submission": False,
        }
        signature = {
            "report_id": "CLR-1",
            "human_reason": "checked by auditor",
            "submission": False,
            "signature_scheme": SIGNATURE_SCHEME,
            "signed_payload_sha256": hashlib.sha256(canonical_payload(payload)).hexdigest(),
            **self.store.sign(self.signer["signer_id"], payload),
        }
        _write(self.signature_path, signature)

    def _status(self, check_id):
        result = audit_run(self.project, self.run_id, self.store)
        return next(item["status"] for item in result["checks"] if item["id"] == check_id)

    def test_clean_run_is_clean_and_read_only(self):
        before = {str(path.relative_to(self.project)): path.read_bytes() for path in self.project.rglob("*") if path.is_file()}
        result = audit_run(self.project, self.run_id, self.store)
        after = {str(path.relative_to(self.project)): path.read_bytes() for path in self.project.rglob("*") if path.is_file()}
        self.assertEqual(result["status"], "clean")
        self.assertTrue(result["read_only"])
        self.assertEqual(before, after)

    def test_blocked_closure_cannot_pass_with_valid_signature(self):
        closure = json.loads(self.closure_path.read_text(encoding="utf-8"))
        closure["status"] = "blocked"
        _write(self.closure_path, closure)
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        manifest["files"][str(self.closure_path)] = _sha(self.closure_path)
        _write(self.manifest_path, manifest)
        self._sign()
        result = audit_run(self.project, self.run_id, self.store)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self._status("closure_signature"), "fail")

    def test_export_manifest_tampering_is_blocked(self):
        manifest = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        manifest["note"] = "tampered after signing"
        _write(self.manifest_path, manifest)
        result = audit_run(self.project, self.run_id, self.store)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self._status("closure_signature"), "fail")

    def test_signature_without_signer_store_is_unknown(self):
        result = audit_run(self.project, self.run_id)
        self.assertEqual(result["status"], "needs_review")
        status = next(item["status"] for item in result["checks"] if item["id"] == "closure_signature")
        self.assertEqual(status, "unknown")

    def test_foreign_run_claim_is_blocked(self):
        claim = json.loads(self.claim_path.read_text(encoding="utf-8"))
        claim["verification"]["run_id"] = "RUN-OTHER"
        _write(self.claim_path, claim)
        result = audit_run(self.project, self.run_id, self.store)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self._status("claim_run_binding"), "fail")

    def test_numerical_claim_without_assertions_is_blocked(self):
        claim = json.loads(self.claim_path.read_text(encoding="utf-8"))
        claim["assertions"] = []
        _write(self.claim_path, claim)
        result = audit_run(self.project, self.run_id, self.store)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self._status("structured_assertions"), "fail")

    def test_tampered_metrics_are_blocked(self):
        self.metrics.write_text('[{"accuracy": 0.1}]', encoding="utf-8")
        result = audit_run(self.project, self.run_id, self.store)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self._status("ea_metrics_hash"), "fail")

    def test_scope_mismatch_is_blocked(self):
        claim = json.loads(self.claim_path.read_text(encoding="utf-8"))
        claim["scope"] = "S5/other/iris"
        _write(self.claim_path, claim)
        result = audit_run(self.project, self.run_id, self.store)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self._status("claim_scope_binding"), "fail")

    def test_tampered_signature_is_blocked(self):
        signature = json.loads(self.signature_path.read_text(encoding="utf-8"))
        signature["signature_hmac"] = "0" * 64
        _write(self.signature_path, signature)
        result = audit_run(self.project, self.run_id, self.store)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self._status("closure_signature"), "fail")

    def test_cli_and_mcp_return_the_same_audit_projection(self):
        args = build_parser().parse_args([
            "kernel", "audit", "--project", str(self.project), "--run-id", self.run_id,
        ])
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = args.func(args)
        cli_payload = json.loads(buffer.getvalue())
        mcp_result = ResearchMCPService(self.project.parent).kernel_audit({
            "project_dir": self.project.name,
            "run_id": self.run_id,
        })
        self.assertFalse(mcp_result["isError"])
        mcp_payload = mcp_result["structuredContent"]
        self.assertEqual(code, 0)
        self.assertEqual(cli_payload["status"], mcp_payload["status"])
        self.assertEqual(cli_payload["summary"], mcp_payload["summary"])
        self.assertEqual(
            [(item["id"], item["status"]) for item in cli_payload["checks"]],
            [(item["id"], item["status"]) for item in mcp_payload["checks"]],
        )
        self.assertEqual(cli_payload["provenance"], mcp_payload["provenance"])

    def test_empty_signature_report_id_is_blocked(self):
        _write(self.manifest_path, {"report_id": "", "submission": False})
        self._sign()
        signature = json.loads(self.signature_path.read_text(encoding="utf-8"))
        signature["report_id"] = ""
        _write(self.signature_path, signature)
        result = audit_run(self.project, self.run_id, self.store)
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(self._status("closure_signature"), "fail")

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(KernelAuditError):
            audit_run(self.project, "../RUN-TEST", self.store)

    def test_metrics_outside_project_are_blocked(self):
        outside = self.project.parent / ("outside-" + Path(self.tmp.name).name + ".json")
        outside.write_text("[]", encoding="utf-8")
        try:
            ea = json.loads(self.ea_path.read_text(encoding="utf-8"))
            ea["path"] = str(outside)
            ea["sha256"] = _sha(outside)
            _write(self.ea_path, ea)
            result = audit_run(self.project, self.run_id, self.store)
            self.assertEqual(result["status"], "blocked")
            self.assertEqual(self._status("ea_metrics_hash"), "fail")
        finally:
            outside.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
