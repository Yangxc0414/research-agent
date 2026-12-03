import hashlib
import io
import json
import shutil
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

from research_agent.cli import build_parser
from research_agent.evidence_graph import (
    EvidenceGraphError,
    audit_evidence_graph,
    build_evidence_graph,
)
from research_agent.flow import design_sha256
from research_agent.mcp_server import ResearchMCPService
from research_agent.project import init_project


def _write(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _text_sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class EvidenceGraphTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.project = Path(self.tmp.name).resolve()
        init_project(self.project, name="evidence-graph")
        self.run_id = "RUN-TEST"
        self.internal_run_id = "RUN-INTERNAL"
        self.run_dir = self.project / "runs" / self.run_id
        self.source_text = "A full-text source records the frozen protocol and its boundary conditions."
        self.span_text = "The protocol freezes the baseline, metric and stopping rule before execution."
        self.source_sha = _text_sha(self.source_text)
        self.span_sha = _text_sha(self.span_text)
        _write(self.run_dir / "literature-ledger.json", {
            "sources": [{
                "source_id": "SRC-1",
                "title": "Protocol source",
                "full_text": True,
                "content_sha256": self.source_sha,
                "fixture": False,
            }]
        })
        _write(self.run_dir / "literature.json", {
            "spans": [{
                "span_id": "SPAN-1",
                "source_id": "SRC-1",
                "text": self.span_text,
                "text_sha256": self.span_sha,
                "doc_sha256": self.source_sha,
                "start": 0,
                "end": len(self.span_text),
                "section": "Method",
                "page": 2,
            }]
        })
        _write(self.run_dir / "idea.json", {
            "candidates": [{
                "idea_id": "IDEA-1",
                "title": "Frozen protocol hypothesis",
                "hypothesis": "The frozen protocol is followed.",
                "evidence_refs": ["SPAN-1"],
                "prior_art_refs": [],
                "contrast_refs": [],
                "falsification": "The run deviates from the protocol.",
            }]
        })
        self.design = {
            "design_id": "DESIGN-1",
            "question": "Does the run follow the protocol?",
            "hypothesis": "The frozen protocol is followed.",
            "baseline": "baseline",
            "primary_metric": "accuracy",
            "controls": ["baseline"],
            "seeds": [1, 2],
            "budget": "2 seeds",
            "stopping_rule": "Stop after two seeds.",
            "evidence_refs": ["SPAN-1"],
            "idea_id": "IDEA-1",
            "status": "ready_for_g2",
        }
        _write(self.run_dir / "experiment.json", self.design)
        self.design_sha = design_sha256(self.design)
        _write(self.run_dir / "protocol" / "protocol-card.json", {
            "protocol_id": "PROT-1",
            "design_sha256": self.design_sha,
            "capsule_sha256": "",
            "hypothesis": self.design["hypothesis"],
            "baseline": "baseline",
            "primary_metric": "accuracy",
            "controls": ["baseline"],
            "seeds": 2,
            "limitation": "test only",
            "human_reason": "checked",
            "status": "frozen",
        })
        self.metrics = self.run_dir / "run" / "metrics.json"
        _write(self.metrics, [{"accuracy": 0.9}])
        self.capsule_path = self.run_dir / "run" / "run-capsule.json"
        _write(self.capsule_path, {
            "run_id": self.internal_run_id,
            "protocol_id": "P-RUN",
            "protocol_sha256": "RUN-PROTOCOL-HASH",
            "dataset_id": "test",
            "dataset_sha256": "a" * 64,
            "code_sha256": "b" * 64,
            "seeds": [1, 2],
            "metric_name": "accuracy",
            "metrics_by_seed": [{"seed": 1, "accuracy": 0.9}, {"seed": 2, "accuracy": 0.9}],
            "status": "completed",
        })
        _write(self.run_dir / "run" / "ea.json", {
            "artifact_id": "EA-1",
            "run_id": self.internal_run_id,
            "path": str(self.metrics),
            "sha256": _sha(self.metrics),
            "source": "run",
            "immutable": True,
            "scope": "S5/test",
        })
        _write(self.run_dir / "protocol-binding.json", {
            "protocol_id": "PROT-1",
            "design_sha256": self.design_sha,
            "capsule_sha256": _sha(self.capsule_path),
            "ea_artifact_id": "EA-1",
            "run_id": self.internal_run_id,
        })
        self.claim_path = self.run_dir / "claim" / "claim.json"
        _write(self.claim_path, {
            "claim_id": "CLM-1",
            "statement": "Accuracy is at least 0.8.",
            "status": "supported",
            "claim_type": "numerical",
            "evidence_refs": ["EA-1"],
            "scope": "S5/test",
            "assertions": [{"metric": "accuracy", "status": "pass"}],
            "verification": {"run_id": self.internal_run_id, "ea_id": "EA-1"},
        })
        _write(self.run_dir / "paper.json", {
            "title": "Test manuscript",
            "claims": ["CLM-1"],
            "slots": [{"slot_id": "result.primary", "status": "bound_claim", "section": "Results"}],
            "draft": [],
        })

    def tearDown(self):
        self.tmp.cleanup()

    def test_complete_chain_is_clean_and_read_only(self):
        before = {str(path.relative_to(self.project)): path.read_bytes() for path in self.project.rglob("*") if path.is_file()}
        graph = build_evidence_graph(self.project, self.run_id)
        audit = audit_evidence_graph(self.project, self.run_id, graph)
        after = {str(path.relative_to(self.project)): path.read_bytes() for path in self.project.rglob("*") if path.is_file()}
        self.assertEqual(audit["status"], "clean", audit)
        self.assertEqual(audit["summary"]["unsupported_claims"], 0)
        self.assertEqual(audit["summary"]["unresolved_refs"], 0)
        kinds = {node["kind"] for node in graph["nodes"]}
        self.assertTrue({"source_document", "span", "idea", "design", "protocol", "run", "ea", "claim", "manuscript_slot"}.issubset(kinds))
        self.assertEqual(before, after)

    def test_foreign_run_claim_is_blocked(self):
        claim = json.loads(self.claim_path.read_text(encoding="utf-8"))
        claim["verification"]["run_id"] = "RUN-OTHER"
        _write(self.claim_path, claim)
        audit = audit_evidence_graph(self.project, self.run_id)
        self.assertEqual(audit["status"], "blocked")
        self.assertTrue(any(item["ref"] == "RUN-OTHER" for item in audit["unresolved_refs"]))

    def test_missing_ea_reference_is_blocked(self):
        claim = json.loads(self.claim_path.read_text(encoding="utf-8"))
        claim["evidence_refs"] = ["EA-MISSING"]
        claim["verification"]["ea_id"] = "EA-MISSING"
        _write(self.claim_path, claim)
        audit = audit_evidence_graph(self.project, self.run_id)
        self.assertEqual(audit["status"], "blocked")
        self.assertEqual(audit["summary"]["unsupported_claims"], 1)

    def test_counterevidence_is_preserved_and_requires_review(self):
        claim = json.loads(self.claim_path.read_text(encoding="utf-8"))
        claim["counterevidence"] = ["SPAN-1"]
        _write(self.claim_path, claim)
        graph = build_evidence_graph(self.project, self.run_id)
        audit = audit_evidence_graph(self.project, self.run_id, graph)
        self.assertEqual(audit["status"], "needs_review")
        self.assertEqual(audit["summary"]["counterevidence"], 1)
        self.assertEqual(audit["counterevidence"][0]["relation"], "refutes")

    def test_tampered_metrics_are_blocked(self):
        self.metrics.write_text('[{"accuracy": 0.1}]', encoding="utf-8")
        audit = audit_evidence_graph(self.project, self.run_id)
        self.assertEqual(audit["status"], "blocked")
        self.assertTrue(any(item["code"] == "hash_mismatch" for item in audit["issues"]))

    def test_cli_and_mcp_return_the_same_audit_projection(self):
        args = build_parser().parse_args([
            "evidence", "graph", "audit",
            "--project", str(self.project), "--run-id", self.run_id,
        ])
        buffer = io.StringIO()
        with redirect_stdout(buffer):
            code = args.func(args)
        cli_payload = json.loads(buffer.getvalue())
        mcp_result = ResearchMCPService(self.project.parent).evidence_graph({
            "project_dir": self.project.name,
            "run_id": self.run_id,
            "action": "audit",
        })
        self.assertFalse(mcp_result["isError"])
        mcp_payload = mcp_result["structuredContent"]
        self.assertEqual(code, 0)
        self.assertEqual(cli_payload["status"], mcp_payload["status"])
        self.assertEqual(cli_payload["summary"], mcp_payload["summary"])
        self.assertEqual(cli_payload["graph_sha256"], mcp_payload["graph_sha256"])
        self.assertEqual(cli_payload["provenance"], mcp_payload["provenance"])

    def test_direct_runtime_job_directory_is_supported(self):
        jobs = self.project / "jobs"
        copied = jobs / self.run_id
        shutil.copytree(self.run_dir, copied)
        ea_path = copied / "run" / "ea.json"
        ea = json.loads(ea_path.read_text(encoding="utf-8"))
        ea["path"] = str(copied / "run" / "metrics.json")
        _write(ea_path, ea)
        audit = audit_evidence_graph(jobs, self.run_id)
        self.assertEqual(audit["status"], "clean", audit)

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(EvidenceGraphError):
            build_evidence_graph(self.project, "../RUN-TEST")


if __name__ == "__main__":
    unittest.main()
