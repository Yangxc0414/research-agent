import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from research_agent.local_broker import Approval, BrokerError, LocalBroker, create_app


class LocalBrokerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "notes").mkdir()
        (self.root / "notes" / "idea.md").write_bytes(b"# Idea\n")
        self.client = TestClient(create_app(self.root))

    def tearDown(self):
        self.tmp.cleanup()

    def test_status_and_read_only_file_operations(self):
        status = self.client.get("/api/status")
        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json()["root_name"], self.root.name)
        listing = self.client.get("/api/fs/list", params={"path": "notes"}).json()
        self.assertEqual(listing["entries"][0]["path"], "notes/idea.md")
        read = self.client.get("/api/fs/read", params={"path": "notes/idea.md"}).json()
        self.assertEqual(read["content"], "# Idea\n")

    def test_path_escape_and_absolute_paths_are_refused(self):
        for path in ("../outside.txt", "notes/../../outside.txt", "C:/Windows/win.ini", "/etc/passwd", ".research-agent/broker-audit.jsonl"):
            response = self.client.get("/api/fs/read", params={"path": path})
            self.assertEqual(response.status_code, 400, path)

    def test_write_requires_exact_plan_approval(self):
        plan = self.client.post("/api/fs/plan", json={"op": "write", "path": "notes/new.md", "content": "new"}).json()
        refused = self.client.post("/api/execute", json={"plan_id": plan["plan_id"], "plan_sha256": "0" * 64, "reason": "checked"})
        self.assertEqual(refused.status_code, 400)
        receipt = self.client.post("/api/execute", json={"plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"], "reason": "checked"}).json()
        self.assertEqual(receipt["status"], "written")
        self.assertEqual((self.root / "notes" / "new.md").read_text(encoding="utf-8"), "new")
        replay = self.client.post("/api/execute", json={"plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"], "reason": "checked"})
        self.assertEqual(replay.status_code, 400)

    def test_expired_plan_cannot_be_executed(self):
        broker = LocalBroker(self.root)
        plan = broker.make_plan("file", {"op": "write", "path": "expired.txt", "content": "x"})
        broker.plans[plan["plan_id"]]["created_at"] = "2000-01-01T00:00:00+00:00"
        with self.assertRaises(BrokerError):
            broker.approve(Approval(plan_id=plan["plan_id"], plan_sha256=plan["plan_sha256"], reason="too late"))
        self.assertFalse((self.root / "expired.txt").exists())

    def test_audit_failure_prevents_execution(self):
        broker = LocalBroker(self.root)
        plan = broker.make_plan("file", {"op": "write", "path": "not-written.txt", "content": "x"})
        def fail_audit(record):
            raise OSError("audit directory is read-only")
        broker.audit = fail_audit
        with self.assertRaises(OSError):
            broker.approve(Approval(plan_id=plan["plan_id"], plan_sha256=plan["plan_sha256"], reason="checked"))
        self.assertFalse((self.root / "not-written.txt").exists())

    def test_process_execution_is_disabled_by_default(self):
        response = self.client.post("/api/command/plan", json={"argv": ["python", "--version"], "cwd": "", "timeout_sec": 10})
        self.assertEqual(response.status_code, 403)

    def test_command_allowlist_shell_and_research_gates_are_refused(self):
        client = TestClient(create_app(self.root, allow_process=True, allow_executables=["python", "cmd", "bash"]))
        for argv in (["cmd", "/c", "dir"], ["bash", "-c", "ls"], ["python", "-m", "research_agent", "run", "claim"],
                     ["python", "-m", "research_agent", "flow", "g1"], ["python", "-m", "research_agent", "rsi", "admit"],
                     ["python", "-m", "research_agent", "experiment", "approve"], ["python", "-m", "research_agent", "closure", "sign"]):
            response = client.post("/api/command/plan", json={"argv": argv, "cwd": "", "timeout_sec": 10})
            self.assertEqual(response.status_code, 403, argv)
        plan = client.post("/api/command/plan", json={"argv": ["python", "-c", "print('ok')"], "cwd": "", "timeout_sec": 10}).json()
        receipt = client.post("/api/execute", json={"plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"], "reason": "local smoke"}).json()
        self.assertEqual(receipt["status"], "completed")
        self.assertIn("ok", receipt["stdout"]["text"])
        audit = client.get("/api/audit").json()["records"]
        self.assertTrue(any(row["event"] == "executed" and row["plan_id"] == plan["plan_id"] for row in audit))

    def test_local_and_sweep_approval_commands_are_blocked(self):
        broker = LocalBroker(self.root, allow_process=True, allow_executables=[sys.executable])
        for action in ("local-approve", "sweep-approve"):
            with self.subTest(action=action):
                with self.assertRaises(BrokerError):
                    broker.make_plan("command", {"argv": [sys.executable, "-m", "research_agent", "experiment", action]})
        for call in ("approve_local_experiment", "approve_sweep"):
            with self.assertRaises(BrokerError):
                broker.validate_command([sys.executable, "-c", "from research_agent.local_exec import " + call + "; " + call + "()"])
        # Ordinary six-task execution uses the existing command plan, not a gate bypass.
        plan = broker.make_plan("command", {"argv": [sys.executable, "-m", "research_agent", "research-flow", "execute",
                                                       "--allow-execute"], "cwd": "."})
        self.assertEqual(plan["kind"], "command")

    def test_file_api_cannot_write_or_delete_known_research_authority(self):
        for name in ("claims/CL-1.json", "notes/claim.json", "gate.json", "gates/G1.json", "g1-decision.json",
                     "closure/closure-signature.json", "signature.json", "autopilot-policy.json",
                     "notes/AUTOPILOT-POLICY.JSON", "local-approval.json", "sweep-approval.json", "signers.json"):
            for op in ("write", "delete"):
                with self.subTest(name=name, op=op):
                    response = self.client.post("/api/fs/plan", json={"op": op, "path": name, "content": "{}"})
                    self.assertEqual(response.status_code, 400)
        (self.root / "claim.json").write_bytes(b"{}")
        self.assertEqual(self.client.get("/api/fs/read", params={"path": "claim.json"}).status_code, 200)
        broker = LocalBroker(self.root)
        plan = broker.make_plan("file", {"op": "write", "path": "notes/safe.json", "content": "{}"})
        # Recheck at execution, not only while presenting a plan.
        broker.plans[plan["plan_id"]]["payload"]["path"] = "claim.json"
        with self.assertRaises(BrokerError):
            broker.approve(Approval(plan_id=plan["plan_id"], plan_sha256=plan["plan_sha256"], reason="test recheck"))

    def test_file_alias_cannot_overwrite_claim(self):
        target = self.root / "claim.json"
        target.write_bytes(b"{}")
        alias = self.root / "notes" / "ordinary.json"
        try:
            alias.symlink_to(target)
        except OSError:
            self.skipTest("OS does not permit symlinks")
        response = self.client.post("/api/fs/plan", json={"op": "write", "path": "notes/ordinary.json", "content": "bad"})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(target.read_bytes(), b"{}")

    def test_executable_basename_does_not_authorize_cwd_impostor(self):
        broker = LocalBroker(self.root, allow_process=True, allow_executables=[sys.executable])
        impostor = self.root / Path(sys.executable).name
        impostor.write_bytes(b"not executable")
        with self.assertRaises(BrokerError):
            broker.validate_command([str(impostor), "--version"])
        with self.assertRaises(BrokerError):
            broker.validate_command(["./" + impostor.name, "--version"])
        plan = broker.make_plan("command", {"argv": [Path(sys.executable).name, "--version"], "cwd": "."})
        self.assertEqual(Path(plan["payload"]["argv"][0]), Path(sys.executable).resolve())

    def test_path_lookup_does_not_prepend_current_directory(self):
        impostor = self.root / Path(sys.executable).name
        impostor.write_bytes(b"not executable")
        with patch.dict(os.environ, {"PATH": os.pathsep.join([".", str(Path(sys.executable).parent)])}), patch("pathlib.Path.cwd", return_value=self.root):
            broker = LocalBroker(self.root, allow_process=True, allow_executables=["python"])
        plan = broker.make_plan("command", {"argv": ["python", "--version"], "cwd": "."})
        self.assertEqual(Path(plan["payload"]["argv"][0]), Path(sys.executable).resolve())

    def test_research_timeout_limit_includes_receipt_grace(self):
        client = TestClient(create_app(self.root, allow_process=True, allow_executables=[sys.executable]))
        command = {"argv": [sys.executable, "--version"], "cwd": ".", "timeout_sec": 3660}
        planned = client.post("/api/command/plan", json=command)
        self.assertEqual(planned.status_code, 200, planned.text)
        plan = planned.json()
        self.assertEqual(plan["payload"]["timeout_sec"], 3660)
        with patch("research_agent.local_broker.subprocess.Popen") as start:
            start.return_value.communicate.return_value = ("ok", "")
            start.return_value.returncode = 0
            finished = client.post("/api/execute", json={"plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"],
                                                          "reason": "controlled timeout limit test"})
            self.assertEqual(finished.status_code, 200, finished.text)
            start.return_value.communicate.assert_called_once_with(timeout=3660)
        self.assertEqual(client.post("/api/command/plan", json=dict(command, timeout_sec=3661)).status_code, 422)

    def test_broker_root_is_injected_into_child_environment(self):
        broker = LocalBroker(self.root, allow_process=True, allow_executables=[sys.executable])
        plan = broker.make_plan("command", {"argv": [sys.executable, "-c", "import os; print(os.environ['RESEARCH_FLOW_BROKER_ROOT'])"],
                                           "cwd": ".", "timeout_sec": 10})
        receipt = broker.approve(Approval(plan_id=plan["plan_id"], plan_sha256=plan["plan_sha256"], reason="controlled env test"))
        self.assertEqual(receipt["status"], "completed")
        self.assertIn(str(self.root.resolve()), receipt["stdout"]["text"])


if __name__ == "__main__":
    unittest.main()
