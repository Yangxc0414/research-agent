"""Local command broker with an approved root, plan confirmation and audit trail.

This process is intentionally separate from the research runtime. It never signs,
approves research gates, publishes or exports evidence. A human confirms each
write or command plan in the workbench; the broker only executes the exact plan
whose SHA-256 was confirmed.
"""

import argparse
import hashlib
import hmac
import json
import os
import platform
import re
import subprocess
import tempfile
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from .experiment_runner import ENV_ALLOWLIST
from .research_flow_execution import MAX_BUDGET_SECONDS, RECEIPT_GRACE_SECONDS


BROKER_SCHEMA = "local-broker-0.1"
MAX_LIST_ENTRIES = 500
MAX_READ_BYTES = 512 * 1024
MAX_WRITE_BYTES = 1024 * 1024
MAX_OUTPUT_BYTES = 256 * 1024
MAX_COMMAND_TIMEOUT_SEC = MAX_BUDGET_SECONDS + RECEIPT_GRACE_SECONDS
PLAN_TTL_SEC = 600
LOOPBACK = ("127.0.0.1", "localhost", "::1", "testclient")
WINDOWS_DRIVE = re.compile(r"^[A-Za-z]:[\\/]")
FORBIDDEN_EXECUTABLES = {"cmd", "cmd.exe", "powershell", "powershell.exe", "pwsh", "pwsh.exe", "bash", "sh", "zsh", "wsl", "wsl.exe"}
FORBIDDEN_INSTALLERS = {"pip", "pip3", "pip.exe", "conda", "conda.exe", "uv", "uv.exe", "npm", "npm.cmd", "yarn", "yarn.cmd", "pnpm", "pnpm.cmd"}
FORBIDDEN_RESEARCH_ARGS = {"claim", "sign", "approve", "freeze", "publish", "export", "admit", "reject", "revoke", "rollback", "g1", "g2", "g5", "s5b"}
FORBIDDEN_RESEARCH_PAIRS = {
    ("flow", "g1"), ("flow", "g2"), ("flow", "g5"),
    ("rsi", "admit"), ("rsi", "reject"), ("rsi", "revoke"), ("rsi", "confirm"), ("rsi", "activate"),
    ("experiment", "approve"), ("experiment", "claim"), ("experiment", "sign"),
    ("experiment", "local-approve"), ("experiment", "sweep-approve"),
    ("closure", "sign"), ("closure", "publish"), ("closure", "export"),
    ("run", "claim"), ("study", "claim"), ("study", "closure"), ("study", "sign"),
    ("protocol", "freeze"),
}


class BrokerError(Exception):
    pass


class FilePlan(BaseModel):
    op: str = Field(pattern=r"^(write|mkdir|delete)$")
    path: str = Field(min_length=1, max_length=1000)
    content: str = Field(default="", max_length=MAX_WRITE_BYTES)


class CommandPlan(BaseModel):
    argv: List[str] = Field(min_items=1, max_items=64)
    cwd: str = Field(default="", max_length=1000)
    timeout_sec: int = Field(default=60, ge=5, le=MAX_COMMAND_TIMEOUT_SEC)


class Approval(BaseModel):
    plan_id: str = Field(min_length=1, max_length=100)
    plan_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    reason: str = Field(min_length=2, max_length=1000)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _digest(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()


def _safe_path(root: Path, raw: str) -> Path:
    value = str(raw or "").strip()
    if not value or WINDOWS_DRIVE.match(value) or Path(value).is_absolute() or ".." in Path(value).parts:
        raise BrokerError("path must be relative and stay inside the approved root")
    if ".research-agent" in Path(value).parts:
        raise BrokerError("broker audit directory is not editable through the file API")
    candidate = (root / value).resolve()
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise BrokerError("path escapes the approved root") from exc
    return candidate


def _protect_research_file(root: Path, raw: str, resolved: Path) -> None:
    # Check both spelling and resolved aliases (including Windows case folding).
    for value in (str(raw).replace("\\", "/"), resolved.relative_to(root).as_posix()):
        parts = [part.lower().rstrip(" .") for part in value.split("/")]
        for part in parts:
            stem = Path(part).stem
            if (part in {"claims", "claim", "gates", "gate", "signatures", "signature", "approvals"} or
                    re.search(r"(^|[-_])(claim|signature|approval|gate)([-_.]|$)", part) or
                    part.startswith("autopilot-policy") or part == "signers.json" or
                    stem in {"g1-decision", "g2-decision", "g5-decision", "s5b-decision", "human-decision", "protocol-card", "protocol-binding"}):
                raise BrokerError("research Claim/gate/signature/approval/policy files are not editable through the broker")


def _display(path: Path, root: Path) -> str:
    return path.relative_to(root).as_posix()


def _truncate(value: Any, limit: int = MAX_OUTPUT_BYTES) -> Dict[str, Any]:
    text = value or ""
    if isinstance(text, bytes):
        text = text.decode("utf-8", errors="replace")
    encoded = text.encode("utf-8")
    return {"text": encoded[:limit].decode("utf-8", errors="ignore"), "truncated": len(encoded) > limit, "bytes": len(encoded)}


class LocalBroker:
    def __init__(self, root: Path, *, allow_process: bool = False, allow_executables: Optional[List[str]] = None,
                 token: str = "", allow_remote: bool = False) -> None:
        self.root = Path(root).resolve()
        if not self.root.is_dir():
            raise BrokerError("broker root must be an existing directory")
        self.allow_process = bool(allow_process)
        self.allow_executables = sorted({str(item).lower() for item in (allow_executables or [])})
        safe_path = os.pathsep.join(item for item in os.environ.get("PATH", "").split(os.pathsep)
                                    if item and Path(item).is_absolute() and
                                    Path(item).resolve() not in (self.root, Path.cwd().resolve()))
        self.executable_paths = {}
        for item in allow_executables or []:
            candidate = Path(item)
            found = str(candidate) if candidate.is_absolute() and candidate.is_file() else ""
            if not candidate.is_absolute() and "/" not in item and "\\" not in item:
                for directory in safe_path.split(os.pathsep):
                    if directory:
                        extensions = [""] + (os.environ.get("PATHEXT", ".EXE;.COM").split(os.pathsep) if os.name == "nt" else [])
                        for extension in extensions:
                            path = Path(directory) / (item + extension)
                            if path.is_file() and os.access(str(path), os.X_OK):
                                found = str(path)
                                break
                        if found:
                            break
            if found:
                trusted = Path(found).resolve()
                entry = (trusted, hashlib.sha256(trusted.read_bytes()).hexdigest())
                self.executable_paths[Path(item).name.lower()] = entry
                self.executable_paths[trusted.name.lower()] = entry
        self.token = str(token or "")
        self.allow_remote = bool(allow_remote)
        self.plans: Dict[str, Dict[str, Any]] = {}
        self.audit_path = self.root / ".research-agent" / "broker-audit.jsonl"

    def authenticate(self, request: Request, authorization: str) -> None:
        host = request.client.host if request.client else ""
        if self.token:
            if not hmac.compare_digest(str(authorization or ""), "Bearer " + self.token):
                raise HTTPException(status_code=401, detail="invalid local broker token")
            return
        if host not in LOOPBACK:
            raise HTTPException(status_code=403, detail="local broker is loopback-only")

    def audit(self, record: Dict[str, Any]) -> None:
        self.audit_path.parent.mkdir(parents=True, exist_ok=True)
        with self.audit_path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps({"schema_version": BROKER_SCHEMA, "created_at": _now(), **record}, ensure_ascii=False) + "\n")

    def status(self) -> Dict[str, Any]:
        return {
            "schema_version": BROKER_SCHEMA,
            "root_name": self.root.name,
            "allow_process": self.allow_process,
            "allow_executables": self.allow_executables,
            "remote_allowed": self.allow_remote,
            "limits": {"list": MAX_LIST_ENTRIES, "read_bytes": MAX_READ_BYTES, "write_bytes": MAX_WRITE_BYTES,
                       "output_bytes": MAX_OUTPUT_BYTES, "plan_ttl_sec": PLAN_TTL_SEC},
            "boundary": "approved root for broker file APIs; process execution is not a sandbox; known research gate CLI patterns are blocked but arbitrary script semantics cannot be proven; no shell; no research gate authority",
        }

    def list_files(self, raw: str) -> Dict[str, Any]:
        path = _safe_path(self.root, raw or ".")
        if not path.is_dir():
            raise BrokerError("directory not found")
        entries = []
        truncated = False
        for item in sorted(path.iterdir(), key=lambda value: value.name.lower()):
            if item.name == ".research-agent":
                continue
            if len(entries) >= MAX_LIST_ENTRIES:
                truncated = True
                break
            try:
                item.resolve().relative_to(self.root)
            except ValueError:
                continue
            entries.append({"name": item.name, "path": _display(item, self.root), "kind": "directory" if item.is_dir() else "file",
                            "bytes": item.stat().st_size if item.is_file() else 0})
        return {"path": _display(path, self.root), "entries": entries, "truncated": truncated}

    def read_file(self, raw: str) -> Dict[str, Any]:
        path = _safe_path(self.root, raw)
        if not path.is_file():
            raise BrokerError("file not found")
        size = path.stat().st_size
        with path.open("rb") as handle:
            data = handle.read(MAX_READ_BYTES + 1)
        truncated = len(data) > MAX_READ_BYTES
        return {"path": _display(path, self.root), "bytes": size, "truncated": truncated,
                "content": data[:MAX_READ_BYTES].decode("utf-8", errors="replace")}

    def make_plan(self, kind: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        payload = dict(payload)
        if kind == "file":
            path = _safe_path(self.root, payload["path"])
            _protect_research_file(self.root, payload["path"], path)
        elif kind == "command":
            self.validate_command(payload.get("argv") or [])
            payload["argv"] = [str(self._executable(payload["argv"][0]))] + list(payload["argv"][1:])
        plan_id = "PLAN-" + uuid.uuid4().hex[:16]
        plan = {"plan_id": plan_id, "kind": kind, "payload": payload, "created_at": _now()}
        plan["plan_sha256"] = _digest(plan)
        self.plans[plan_id] = plan
        return {"plan_id": plan_id, "plan_sha256": plan["plan_sha256"], "kind": kind, "payload": payload,
                "expires_in_sec": PLAN_TTL_SEC, "boundary": "plan only; execution requires the exact hash and a human reason"}

    def approve(self, payload: Approval) -> Dict[str, Any]:
        plan = self.plans.get(payload.plan_id)
        if not plan:
            raise BrokerError("plan not found or broker restarted")
        created = datetime.fromisoformat(plan["created_at"])
        if (datetime.now(timezone.utc) - created).total_seconds() > PLAN_TTL_SEC:
            self.plans.pop(payload.plan_id, None)
            raise BrokerError("plan expired; create a new plan")
        if not hmac.compare_digest(str(plan["plan_sha256"]), payload.plan_sha256):
            raise BrokerError("plan hash mismatch")
        self.plans.pop(payload.plan_id, None)
        self.audit({"event": "approved", "plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"],
                    "kind": plan["kind"], "reason": payload.reason})
        started = time.time()
        try:
            receipt = self._execute(plan)
        except Exception as exc:
            self.audit({"event": "execution_failed", "plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"],
                        "kind": plan["kind"], "reason": payload.reason, "error": str(exc)})
            raise
        receipt.update({"plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"], "human_reason": payload.reason,
                        "duration_sec": round(time.time() - started, 3)})
        try:
            self.audit({"event": "executed", "plan_id": plan["plan_id"], "plan_sha256": plan["plan_sha256"],
                        "kind": plan["kind"], "reason": payload.reason, "status": receipt.get("status"),
                        "duration_sec": receipt["duration_sec"]})
        except OSError as exc:
            receipt["audit_error"] = str(exc)
        return receipt

    def _execute(self, plan: Dict[str, Any]) -> Dict[str, Any]:
        if plan["kind"] == "file":
            return self._execute_file(plan["payload"])
        if plan["kind"] == "command":
            return self._execute_command(plan["payload"])
        raise BrokerError("unknown plan kind")

    def _execute_file(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        op = payload["op"]
        path = _safe_path(self.root, payload["path"])
        _protect_research_file(self.root, payload["path"], path)
        if op == "write":
            if path.exists() and not path.is_file():
                raise BrokerError("write target is not a file")
            if not path.parent.is_dir():
                raise BrokerError("parent directory does not exist")
            content = str(payload.get("content") or "").encode("utf-8")
            if len(content) > MAX_WRITE_BYTES:
                raise BrokerError("file content exceeds broker limit")
            fd, temporary = tempfile.mkstemp(prefix=".broker-", dir=str(path.parent))
            try:
                with os.fdopen(fd, "wb") as handle:
                    handle.write(content)
                os.replace(temporary, path)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
            return {"status": "written", "path": _display(path, self.root), "bytes": len(content), "sha256": hashlib.sha256(content).hexdigest()}
        if op == "mkdir":
            path.mkdir(parents=False, exist_ok=False)
            return {"status": "created", "path": _display(path, self.root)}
        if op == "delete":
            if not path.is_file():
                raise BrokerError("delete target must be an existing file")
            path.unlink()
            return {"status": "deleted", "path": _display(path, self.root)}
        raise BrokerError("unsupported file operation")

    def _executable(self, raw: str) -> Path:
        candidate = Path(raw)
        trusted = self.executable_paths.get(candidate.name.lower())
        if not trusted:
            raise BrokerError("executable is unavailable or not in the broker allowlist")
        path, digest = trusted
        if (candidate.is_absolute() and candidate.resolve() != path) or (not candidate.is_absolute() and ("/" in raw or "\\" in raw)):
            raise BrokerError("executable path is not the approved executable; basename alone is insufficient")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            raise BrokerError("approved executable changed; restart broker to review its environment")
        return path

    def validate_command(self, argv: List[str]) -> None:
        if not argv or any(not item for item in argv):
            raise BrokerError("argv must contain non-empty strings")
        executable = Path(argv[0]).name.lower()
        if executable in FORBIDDEN_EXECUTABLES or executable.endswith((".cmd", ".bat")):
            raise BrokerError("shell execution is not allowed")
        if executable in FORBIDDEN_INSTALLERS or any(str(item).lower() == "install" for item in argv[1:]):
            raise BrokerError("dependency installation is not allowed")
        self._executable(argv[0])
        research_tokens = []
        for index, item in enumerate(argv):
            if item in ("research_agent", "research_agent.cli") and index > 0 and argv[index - 1] == "-m":
                research_tokens = argv[index + 1:]
                break
        if not research_tokens and Path(argv[0]).name.lower() in ("research_agent", "research_agent.exe"):
            research_tokens = argv[1:]
        if research_tokens:
            command = research_tokens[0].lower()
            action = research_tokens[1].lower() if len(research_tokens) > 1 else ""
            if command in FORBIDDEN_RESEARCH_ARGS or (command, action) in FORBIDDEN_RESEARCH_PAIRS:
                raise BrokerError("research gate and signature commands are not allowed in the broker")
        for index, item in enumerate(argv):
            if item in ("-c", "--command") and index + 1 < len(argv):
                code = argv[index + 1]
                if "research_agent" in code and re.search(r"\b(claim|sign|approve|freeze|publish|export|admit|revoke|approve_local_experiment|approve_sweep)\b", code):
                    raise BrokerError("research gate and signature calls are not allowed in inline code")

    def _execute_command(self, payload: Dict[str, Any]) -> Dict[str, Any]:
        if not self.allow_process:
            raise BrokerError("process execution is disabled; restart broker with --allow-process")
        argv = [str(item) for item in payload.get("argv") or []]
        self.validate_command(argv)
        argv[0] = str(self._executable(argv[0]))
        cwd = _safe_path(self.root, payload.get("cwd") or ".")
        if not cwd.is_dir():
            raise BrokerError("command cwd does not exist")
        timeout = max(5, min(int(payload.get("timeout_sec") or 60), MAX_COMMAND_TIMEOUT_SEC))
        env = {name: os.environ[name] for name in ENV_ALLOWLIST if name in os.environ}
        # The execution helper consumes this server-owned fence, not a request override.
        env["RESEARCH_FLOW_BROKER_ROOT"] = str(self.root)
        started = time.time()
        try:
            process = subprocess.Popen(argv, cwd=str(cwd), env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       text=True, encoding="utf-8", errors="replace",
                                       creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
        except OSError as exc:
            raise BrokerError("command could not start: " + str(exc)) from exc
        try:
            stdout, stderr = process.communicate(timeout=timeout)
            status = "completed" if process.returncode == 0 else "failed"
            returncode = process.returncode
        except subprocess.TimeoutExpired:
            if platform.system() == "Windows":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(process.pid)], capture_output=True, timeout=10)
            else:
                os.killpg(process.pid, 9)
            stdout, stderr = process.communicate()
            status, returncode = "timeout", -1
        return {"status": status, "returncode": returncode, "argv": argv, "cwd": _display(cwd, self.root),
                "duration_sec": round(time.time() - started, 3), "stdout": _truncate(stdout), "stderr": _truncate(stderr),
                "boundary": "local operation record only; not a RunCapsule, EA, Claim or gate decision"}


def create_app(root: Path, *, allow_process: bool = False, allow_executables: Optional[List[str]] = None,
               token: str = "", allow_remote: bool = False) -> FastAPI:
    broker = LocalBroker(root, allow_process=allow_process, allow_executables=allow_executables,
                         token=token, allow_remote=allow_remote)
    app = FastAPI(title="Research Agent Local Broker")
    app.add_middleware(CORSMiddleware, allow_origins=["http://127.0.0.1:5173", "http://localhost:5173",
                                                    "http://127.0.0.1:4173", "http://localhost:4173",
                                                    "http://127.0.0.1:4175", "http://localhost:4175"],
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type", "Authorization"])

    def guard(request: Request, authorization: str) -> None:
        broker.authenticate(request, authorization)

    @app.get("/api/status")
    def status(request: Request, authorization: str = Header(default="")) -> Dict[str, Any]:
        guard(request, authorization)
        return broker.status()

    @app.get("/api/fs/list")
    def list_files(request: Request, path: str = Query(default=""), authorization: str = Header(default="")) -> Dict[str, Any]:
        guard(request, authorization)
        try:
            return broker.list_files(path)
        except BrokerError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/fs/read")
    def read_file(request: Request, path: str = Query(min_length=1), authorization: str = Header(default="")) -> Dict[str, Any]:
        guard(request, authorization)
        try:
            return broker.read_file(path)
        except BrokerError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/fs/plan")
    def file_plan(payload: FilePlan, request: Request, authorization: str = Header(default="")) -> Dict[str, Any]:
        guard(request, authorization)
        try:
            return broker.make_plan("file", payload.dict())
        except BrokerError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.post("/api/command/plan")
    def command_plan(payload: CommandPlan, request: Request, authorization: str = Header(default="")) -> Dict[str, Any]:
        guard(request, authorization)
        if not broker.allow_process:
            raise HTTPException(status_code=403, detail="process execution is disabled")
        argv = [str(item) for item in payload.argv]
        try:
            broker.validate_command(argv)
        except BrokerError as exc:
            raise HTTPException(status_code=403, detail=str(exc))
        return broker.make_plan("command", payload.dict())

    @app.post("/api/execute")
    def execute(payload: Approval, request: Request, authorization: str = Header(default="")) -> Dict[str, Any]:
        guard(request, authorization)
        try:
            return broker.approve(payload)
        except BrokerError as exc:
            raise HTTPException(status_code=400, detail=str(exc))

    @app.get("/api/audit")
    def audit(request: Request, limit: int = Query(default=50, ge=1, le=200), authorization: str = Header(default="")) -> Dict[str, Any]:
        guard(request, authorization)
        records = []
        if broker.audit_path.is_file():
            for line in broker.audit_path.read_text(encoding="utf-8", errors="replace").splitlines()[-limit:]:
                try:
                    records.append(json.loads(line))
                except ValueError:
                    continue
        return {"records": records, "boundary": "append-only local operation audit; no API keys or model prompts are recorded"}

    return app


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="Local file and command broker for the research workbench")
    sub = parser.add_subparsers(dest="command", required=True)
    serve = sub.add_parser("serve")
    serve.add_argument("--root", required=True)
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8793)
    serve.add_argument("--allow-process", action="store_true")
    serve.add_argument("--allow-executable", action="append", default=[])
    serve.add_argument("--allow-remote", action="store_true")
    serve.add_argument("--token", default=os.environ.get("LOCAL_BROKER_TOKEN", ""))
    args = parser.parse_args(argv)
    if args.host not in LOOPBACK and not args.allow_remote:
        parser.error("non-loopback bind requires --allow-remote")
    if args.host not in LOOPBACK and not args.token:
        parser.error("non-loopback bind requires LOCAL_BROKER_TOKEN or --token")
    import uvicorn
    app = create_app(Path(args.root), allow_process=args.allow_process, allow_executables=args.allow_executable,
                     token=args.token, allow_remote=args.allow_remote)
    uvicorn.run(app, host=args.host, port=args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
