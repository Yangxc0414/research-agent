# coding: utf-8
"""ScientistTwo-style autonomous research loop.

This module reproduces the *mechanism* described by ScientistTwo: limitation
extraction, seed ideas, subset/full-set evaluation, idea evolution, ablation,
drafting, peer-review/rebuttal and meta-review. It does not reproduce private
prompts, data or the paper's reported SOTA results.
"""
import copy
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import time
import uuid
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from .adapters.research_models import _json_object
from .canonical import canonical_sha256
from .storage import now_iso, read_json, write_json_atomic
from .scientist_two_search import LocalNoveltySearch
from .scientist_two_latex import write_iclr_latex
from .scientist_two_pdf import compile_latex

SCHEMA = "scientist-two-run-0.1"
PROMPT_DIR = Path(__file__).resolve().parents[1] / "modules" / "scientist-two" / "prompts"
EXCLUDED = {".git", ".venv", "venv", "node_modules", "__pycache__", ".cache", ".pytest_cache"}


class ScientistTwoError(RuntimeError):
    pass


def _seal(value: dict, hash_field: str = "sha256") -> dict:
    result = copy.deepcopy(value)
    result.pop(hash_field, None)
    result[hash_field] = canonical_sha256(result)
    return result


def _text(value: Any, name: str, limit: int = 4000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ScientistTwoError("%s must be nonempty text" % name)
    return value.strip()


def _list(value: Any, name: str, limit: int = 100) -> list:
    if not isinstance(value, list) or len(value) > limit:
        raise ScientistTwoError("%s must be a bounded list" % name)
    return value


def _score(value: Any, name: str, low: float = 0.0, high: float = 1.0) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise ScientistTwoError("%s must be numeric in [%s,%s]" % (name, low, high))
    return float(value)


@dataclass
class ScientistTwoConfig:
    problem: str
    repository_path: str
    subset_command: List[str]
    full_command: List[str]
    metrics_file: str = "metrics.json"
    primary_metrics: List[str] = field(default_factory=lambda: ["score"])
    metric_directions: Dict[str, str] = field(default_factory=lambda: {"score": "max"})
    original_sota_metrics: Dict[str, float] = field(default_factory=dict)
    seeds: List[int] = field(default_factory=lambda: [1, 2, 3])
    max_limitation_rounds: int = 16
    max_experiment_rounds: int = 4
    candidates_per_round: int = 2
    max_successful_ideas: int = 4
    max_engineering_rounds: int = 2
    max_ablation_refinements: int = 1
    min_ablations: int = 5
    max_ablations: int = 6
    max_peer_review_rounds: int = 2
    review_threshold: float = 8.0
    reviewer_style: str = "scholarpeer"
    heldout_reviewer_style: str = "stanford_agentic"
    in_distribution_reviewer_url: str = ""
    heldout_reviewer_url: str = ""
    allow_reviewer_network: bool = False
    max_meta_rounds: int = 2
    timeout_seconds: int = 600
    allow_execute: bool = False
    reference_papers: List[Dict[str, str]] = field(default_factory=list)
    frontier_context: List[Dict[str, Any]] = field(default_factory=list)
    role_profiles: Dict[str, str] = field(default_factory=dict)
    protected_paths: List[str] = field(default_factory=lambda: ["run_experiment.py"])
    benchmark_grid: List[Dict[str, Any]] = field(default_factory=list)
    input_token_price_per_million: float = 0.0
    output_token_price_per_million: float = 0.0
    vm_cost_per_hour: float = 0.0
    compile_pdf: bool = False
    latex_compiler: str = "pdflatex"
    latex_template: str = "iclr-like"

    def __post_init__(self):
        if not 2 <= len(self.problem.strip()) <= 4000:
            raise ScientistTwoError("problem must contain 2..4000 characters")
        if not self.repository_path:
            raise ScientistTwoError("repository_path is required")
        if not self.subset_command or not self.full_command:
            raise ScientistTwoError("subset_command and full_command are required")
        if not isinstance(self.benchmark_grid, list) or len(self.benchmark_grid) > 50:
            raise ScientistTwoError("benchmark_grid must be a bounded list")
        seen_datasets = set()
        for row in self.benchmark_grid:
            if not isinstance(row, dict) or not isinstance(row.get("dataset"), str) or not row["dataset"].strip():
                raise ScientistTwoError("benchmark grid rows need a dataset id")
            if row["dataset"] in seen_datasets:
                raise ScientistTwoError("duplicate benchmark dataset id")
            seen_datasets.add(row["dataset"])
            if not isinstance(row.get("command", self.subset_command), list) or not row.get("command", self.subset_command):
                raise ScientistTwoError("benchmark grid rows need a command")
        if not self.primary_metrics or any(metric not in self.metric_directions for metric in self.primary_metrics):
            raise ScientistTwoError("primary metrics need declared directions")
        if any(direction not in ("max", "min") for direction in self.metric_directions.values()):
            raise ScientistTwoError("metric directions must be max or min")
        if not self.seeds or any(type(seed) is not int or seed < 0 for seed in self.seeds):
            raise ScientistTwoError("seeds must be nonnegative integers")
        if self.candidates_per_round != 2:
            raise ScientistTwoError("ScientistTwo configuration uses two candidates per experiment round")
        if not 1 <= self.max_limitation_rounds <= 16:
            raise ScientistTwoError("max_limitation_rounds must be 1..16")
        if any(isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0
               for value in (self.input_token_price_per_million, self.output_token_price_per_million, self.vm_cost_per_hour)):
            raise ScientistTwoError("cost prices must be nonnegative numbers")
        if self.latex_template not in ("iclr-like", "scientisttwo"):
            raise ScientistTwoError("latex_template must be iclr-like or scientisttwo")

    @classmethod
    def from_dict(cls, value: dict) -> "ScientistTwoConfig":
        if not isinstance(value, dict):
            raise ScientistTwoError("config must be an object")
        allowed = {key for key in cls.__dataclass_fields__}
        return cls(**{key: value[key] for key in value if key in allowed})


class LocalRunner:
    """Hash-bound local command runner. This is not an OS sandbox."""

    def __init__(self, source_root: Path):
        self.source_root = Path(source_root).resolve()

    def _repo(self, repository_path: str) -> Path:
        path = Path(repository_path)
        if not path.is_absolute():
            path = self.source_root / path
        path = path.resolve()
        if not path.is_dir():
            raise ScientistTwoError("repository does not exist: %s" % path)
        return path

    def prepare(self, repository_path: str, workspace: Path) -> Dict[str, str]:
        source = self._repo(repository_path)
        workspace = Path(workspace).resolve()
        if workspace.exists():
            raise ScientistTwoError("workspace already exists")
        workspace.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(str(source), str(workspace), ignore=shutil.ignore_patterns(*EXCLUDED))
        return self.snapshot(workspace)

    def snapshot(self, workspace: Path) -> Dict[str, str]:
        workspace = Path(workspace).resolve()
        result = {}
        for path in sorted(workspace.rglob("*")):
            if path.is_file() and not any(part in EXCLUDED for part in path.relative_to(workspace).parts):
                result[path.relative_to(workspace).as_posix()] = hashlib.sha256(path.read_bytes()).hexdigest()
        return result

    def reset(self, workspace: Path, snapshot: Dict[str, str]) -> None:
        workspace = Path(workspace).resolve()
        if workspace.exists():
            shutil.rmtree(str(workspace))
        # Files are restored from the run's baseline copy.
        baseline = workspace.parent / "baseline"
        if baseline.is_dir() and self.snapshot(baseline) == snapshot:
            shutil.copytree(str(baseline), str(workspace), ignore=shutil.ignore_patterns(*EXCLUDED))
            return
        raise ScientistTwoError("baseline snapshot is unavailable for reset")

    def restore(self, source: Path, workspace: Path) -> None:
        source, workspace = Path(source).resolve(), Path(workspace).resolve()
        if not source.is_dir():
            raise ScientistTwoError("restore source is unavailable")
        if workspace.exists():
            shutil.rmtree(str(workspace))
        shutil.copytree(str(source), str(workspace), ignore=shutil.ignore_patterns(*EXCLUDED))

    def apply_writes(self, workspace: Path, writes: list) -> None:
        workspace = Path(workspace).resolve()
        for row in _list(writes, "coding files", 200):
            if not isinstance(row, dict):
                raise ScientistTwoError("coding file must be an object")
            relative = _text(row.get("path"), "coding path", 500)
            pure = Path(relative)
            if pure.is_absolute() or ".." in pure.parts or ":" in relative:
                raise ScientistTwoError("coding path escapes workspace")
            content = row.get("content")
            if not isinstance(content, str) or len(content) > 2_000_000:
                raise ScientistTwoError("coding content must be bounded text")
            target = (workspace / pure).resolve()
            try:
                target.relative_to(workspace)
            except ValueError:
                raise ScientistTwoError("coding path escapes workspace")
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(content)

    def run(self, command: List[str], workspace: Path, output_dir: Path, timeout: int,
            metrics_file: str = "metrics.json") -> dict:
        if not self_allow_execute_global:
            raise ScientistTwoError("local execution requires explicit --allow-execute")
        workspace, output_dir = Path(workspace).resolve(), Path(output_dir).resolve()
        output_dir.mkdir(parents=True, exist_ok=True)
        variables = {"workspace": str(workspace), "output_dir": str(output_dir), "python": os.sys.executable}
        argv = []
        for item in command:
            if not isinstance(item, str):
                raise ScientistTwoError("command argv must contain strings")
            for key, value in variables.items():
                item = item.replace("{" + key + "}", value)
            argv.append(item)
        if not argv:
            raise ScientistTwoError("empty command")
        env = {key: os.environ[key] for key in
               ("PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE", "LANG", "LC_ALL")
               if key in os.environ}
        started = time.monotonic()
        try:
            completed = subprocess.run(argv, cwd=str(workspace), env=env, capture_output=True,
                                       text=True, timeout=max(1, int(timeout)), check=False)
            ok = completed.returncode == 0
            stdout, stderr = completed.stdout, completed.stderr
            returncode = completed.returncode
        except subprocess.TimeoutExpired as exc:
            ok = False
            stdout = exc.stdout or ""
            stderr = (exc.stderr or "") + "\nTIMEOUT"
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf-8", errors="replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf-8", errors="replace")
            returncode = -1
        (output_dir / "stdout.log").write_text(stdout, encoding="utf-8")
        (output_dir / "stderr.log").write_text(stderr, encoding="utf-8")
        metrics_path = output_dir / metrics_file
        metrics = read_json(metrics_path) if metrics_path.is_file() else {}
        receipt = {"ok": ok, "returncode": returncode, "argv": argv,
                   "elapsed_seconds": round(time.monotonic() - started, 3),
                   "stdout_sha256": hashlib.sha256(stdout.encode("utf-8")).hexdigest(),
                   "stderr_sha256": hashlib.sha256(stderr.encode("utf-8")).hexdigest(),
                   "metrics": metrics if isinstance(metrics, dict) else {}}
        write_json_atomic(output_dir / "execution-receipt.json", _seal(receipt))
        if not ok:
            raise ScientistTwoError("experiment command failed with return code %s" % returncode)
        if not isinstance(metrics, dict) or not metrics:
            raise ScientistTwoError("experiment did not produce metrics.json")
        return receipt


self_allow_execute_global = False


def set_execution_authorized(value: bool) -> None:
    global self_allow_execute_global
    self_allow_execute_global = bool(value)


class ScientistTwoOrchestrator:
    def __init__(self, output_dir: Path, config: ScientistTwoConfig, model=None, models: Optional[Dict[str, Any]] = None,
                 runner: Optional[LocalRunner] = None, source_root: Optional[Path] = None,
                 novelty_searcher=None, reviewer_router=None):
        self.output_dir = Path(output_dir).resolve()
        self.config = config
        self.model = model
        self.models = models or {}
        self.runner = runner or LocalRunner(source_root or Path.cwd())
        self.novelty_searcher = novelty_searcher or LocalNoveltySearch(config.reference_papers)
        self.reviewer_router = reviewer_router
        self.run_id = "SCIENTIST-" + uuid.uuid4().hex[:12]
        self.run_dir = self.output_dir / self.run_id
        self.workspace = self.run_dir / "workspace"
        self.baseline_workspace = self.run_dir / "baseline"
        self.state: Dict[str, Any] = {
            "schema_version": SCHEMA, "run_id": self.run_id, "problem": config.problem,
            "repository_path": config.repository_path, "status": "running", "current_stage": "limitations",
            "config": asdict(config), "created_at": now_iso(), "updated_at": now_iso(),
            "limitations": [], "limitation_rounds": [], "ideas": [], "novelty_searches": [], "traces": [], "best_idea": None, "ablation_report": None,
            "manuscript": None, "reviews": [], "heldout_reviews": [], "rebuttals": [], "meta_reviews": [], "integrity": None,
            "artifacts": [], "model_calls": [], "errors": [],
            "cost_ledger": {"model_calls": 0, "model_latency_ms": 0, "estimated_input_tokens": 0,
                            "estimated_output_tokens": 0, "execution_seconds": 0.0,
                            "estimated_cost_usd": 0.0, "cost_status": "not_configured"},
        }
        self.baseline_snapshot: Dict[str, str] = {}

    @classmethod
    def resume(cls, run_dir: Path, *, model=None, models: Optional[Dict[str, Any]] = None,
               runner: Optional[LocalRunner] = None, source_root: Optional[Path] = None,
               novelty_searcher=None, reviewer_router=None):
        run_dir = Path(run_dir).resolve()
        state = read_json(run_dir / "scientist-two-state.json")
        if not isinstance(state, dict):
            raise ScientistTwoError("cannot resume a missing run state")
        config = ScientistTwoConfig.from_dict(state["config"])
        obj = cls(run_dir.parent, config, model=model, models=models, runner=runner,
                  source_root=source_root, novelty_searcher=novelty_searcher, reviewer_router=reviewer_router)
        obj.run_id = state["run_id"]
        obj.run_dir = run_dir
        obj.workspace = run_dir / "workspace"
        obj.baseline_workspace = run_dir / "baseline"
        obj.state = state
        if obj.baseline_workspace.is_dir():
            obj.baseline_snapshot = obj.runner.snapshot(obj.baseline_workspace)
        return obj

    def _done(self, stage: str) -> bool:
        return any(row.get("stage") == stage for row in self.state.get("artifacts", []))

    def _save(self, stage: str, artifact: Any = None, status: str = "running") -> None:
        self.state["current_stage"] = stage
        self.state["status"] = status
        self.state["updated_at"] = now_iso()
        ledger = self.state["cost_ledger"]
        token_cost = (ledger["estimated_input_tokens"] * self.config.input_token_price_per_million
                      + ledger["estimated_output_tokens"] * self.config.output_token_price_per_million) / 1_000_000
        vm_cost = ledger["execution_seconds"] * self.config.vm_cost_per_hour / 3600.0
        ledger["estimated_cost_usd"] = round(token_cost + vm_cost, 6)
        ledger["cost_status"] = "estimated" if token_cost or vm_cost else "not_configured"
        if artifact is not None:
            sealed = _seal({"stage": stage, "run_id": self.run_id, "payload": artifact})
            path = self.run_dir / "artifacts" / (stage + "-" + sealed["sha256"][:16] + ".json")
            write_json_atomic(path, sealed)
            self.state["artifacts"].append({"stage": stage, "path": path.name, "sha256": sealed["sha256"]})
        write_json_atomic(self.run_dir / "scientist-two-state.json", self.state)

    def _port(self, role: str):
        if role in self.models:
            return self.models[role]
        if self.model is None:
            raise ScientistTwoError("no model configured for role %s" % role)
        return self.model

    def _call(self, role: str, prompt_name: str, payload: dict) -> dict:
        prompt = (PROMPT_DIR / prompt_name).read_text(encoding="utf-8")
        body = dict(payload, task=prompt_name)
        messages = [{"role": "system", "content": prompt},
                    {"role": "user", "content": json.dumps(body, ensure_ascii=False)}]
        reply = None
        for attempt in range(2):
            started = time.monotonic()
            raw = self._port(role).complete(messages, json_mode=True)
            elapsed_ms = int((time.monotonic() - started) * 1000)
            ledger = self.state["cost_ledger"]
            ledger["model_calls"] += 1
            ledger["model_latency_ms"] += elapsed_ms
            ledger["estimated_input_tokens"] += max(1, len(json.dumps(messages, ensure_ascii=False)) // 4)
            ledger["estimated_output_tokens"] += max(1, len(str(raw or "")) // 4)
            reply = _json_object(str(raw or ""))
            if isinstance(reply, dict):
                break
            messages = messages + [{"role": "assistant", "content": str(raw or "")[:4000]},
                {"role": "user", "content": "Your previous reply was not a JSON object. Return only one valid JSON object, with no Markdown or explanation."}]
        if not isinstance(reply, dict):
            raise ScientistTwoError("agent %s did not return a JSON object" % role)
        self.state["model_calls"].append({"role": role, "task": prompt_name,
            "request_sha256": canonical_sha256(payload), "response": reply})
        return reply

    def _repo_context(self) -> dict:
        files = self.runner.snapshot(self.workspace)
        contents = {}
        for name in list(files)[:80]:
            path = self.workspace / name
            if path.suffix.lower() in {".py", ".md", ".txt", ".json", ".yaml", ".yml", ".toml"}:
                text = path.read_text(encoding="utf-8", errors="replace")
                contents[name] = text[:12000]
        return {"files": files, "contents": contents}

    def _apply_model_writes(self, reply: dict) -> dict:
        writes = _list(reply.get("files"), "coding files", 200)
        protected = {str(path).replace("\\", "/") for path in self.config.protected_paths}
        allowed_writes, blocked_writes = [], []
        for row in writes:
            path = str(row.get("path", "")).strip().replace("\\", "/") if isinstance(row, dict) else ""
            invalid = not path or path.startswith("/") or ".." in Path(path).parts or ":" in path
            if invalid or path in protected:
                blocked_writes.append(path or "invalid-path")
            else:
                allowed_writes.append(row)
        self.runner.apply_writes(self.workspace, allowed_writes)
        return {"writes": len(allowed_writes), "blocked_writes": blocked_writes,
                "summary": _text(reply.get("summary") or "Coding agent updated the repository.", "coding summary")}

    def _apply_idea(self, idea: dict, label: str) -> dict:
        self.runner.reset(self.workspace, self.baseline_snapshot)
        reply = self._call("coding", "coding-agent.md", {
            "problem": self.config.problem, "idea": idea, "repository": self._repo_context(),
            "instruction": "Implement the idea for the %s experiment. Preserve the evaluation protocol." % label,
        })
        return self._apply_model_writes(reply)

    def _run_experiment(self, command: List[str], label: str) -> dict:
        grid = self.config.benchmark_grid or [{"dataset": "default", "command": command}]
        dataset_metrics, raw_by_dataset, receipts = {}, {}, []
        for row in grid:
            dataset = row["dataset"]
            slug = re.sub(r"[^A-Za-z0-9_.-]+", "_", dataset).strip("._") or "dataset"
            output = self.run_dir / "experiments" / label / slug
            receipt = self.runner.run(row.get("command", command), self.workspace, output, self.config.timeout_seconds,
                                      metrics_file=row.get("metrics_file", self.config.metrics_file))
            metrics = receipt["metrics"]
            normalized = {}
            for metric in self.config.primary_metrics:
                if metric not in metrics:
                    raise ScientistTwoError("missing primary metric %s for dataset %s" % (metric, dataset))
                normalized[metric] = _score(metrics[metric], "metric." + metric, -1e12, 1e12)
            dataset_metrics[dataset] = normalized
            raw_by_dataset[dataset] = metrics
            receipts.append({"dataset": dataset, "receipt": receipt})
        aggregated = {metric: sum(values[metric] for values in dataset_metrics.values()) / len(dataset_metrics)
                      for metric in self.config.primary_metrics}
        snapshot = self.runner.snapshot(self.workspace)
        for protected in self.config.protected_paths:
            if snapshot.get(protected) != self.baseline_snapshot.get(protected):
                raise ScientistTwoError("protected evaluation file changed: " + protected)
        receipt = {"ok": all(row["receipt"]["ok"] for row in receipts), "runs": receipts,
                   "elapsed_seconds": sum(float(row["receipt"].get("elapsed_seconds", 0.0)) for row in receipts)}
        self.state["cost_ledger"]["execution_seconds"] += receipt["elapsed_seconds"]
        return {"label": label, "metrics": aggregated, "dataset_metrics": dataset_metrics,
                "raw_metrics": raw_by_dataset, "code_sha256": canonical_sha256(snapshot),
                "execution_receipt": receipt}

    def _compare(self, baseline: dict, candidate: dict) -> bool:
        for metric in self.config.primary_metrics:
            direction = self.config.metric_directions[metric]
            left, right = baseline["metrics"][metric], candidate["metrics"][metric]
            if direction == "max" and right <= left:
                return False
            if direction == "min" and right >= left:
                return False
        return True

    def _prepare_repository(self) -> None:
        if self.baseline_snapshot:
            return
        self.runner.prepare(self.config.repository_path, self.baseline_workspace)
        self.baseline_snapshot = self.runner.snapshot(self.baseline_workspace)
        if self.workspace.exists():
            shutil.rmtree(str(self.workspace))
        shutil.copytree(str(self.baseline_workspace), str(self.workspace), ignore=shutil.ignore_patterns(*EXCLUDED))

    def extract_limitations(self) -> list:
        context = self._repo_context()
        limitations = []
        for round_index in range(self.config.max_limitation_rounds):
            reply = self._call("limitation", "limitation-extractor.md", {
                "problem": self.config.problem, "repository": context,
                "existing_limitations": limitations, "frontier_context": self.config.frontier_context,
            })
            rows = _list(reply.get("limitations"), "limitations", 100)
            if not rows:
                raise ScientistTwoError("limitation extractor returned no limitations")
            for index, row in enumerate(rows, 1):
                if not isinstance(row, dict):
                    raise ScientistTwoError("limitation must be an object")
                limitations.append({"id": "L%03d" % (len(limitations) + 1),
                    "title": _text(row.get("title"), "limitation.title"),
                    "evidence": _text(row.get("evidence"), "limitation.evidence"),
                    "actionable_change": _text(row.get("actionable_change"), "limitation.actionable_change"),
                    "expected_observation": _text(row.get("expected_observation"), "limitation.expected_observation")})
            verdict = self._call("limitation", "limitation-verifier.md", {
                "problem": self.config.problem, "limitations": limitations, "repository": context,
            })
            self.state["limitation_rounds"].append({"round": round_index, "limitations": copy.deepcopy(limitations),
                                                    "verdict": verdict})
            self._save("limitations", {"round": round_index, "limitations": limitations, "verdict": verdict})
            if verdict.get("verdict") == "accept":
                self.state["limitations"] = limitations
                self._save("limitations", limitations)
                return limitations
            if verdict.get("verdict") != "refine":
                raise ScientistTwoError("invalid limitation verdict")
        raise ScientistTwoError("limitation verification did not converge")

    def generate_ideas(self) -> list:
        reply = self._call("idea", "idea-generator.md", {
            "problem": self.config.problem, "limitations": self.state["limitations"],
            "repository": self._repo_context(), "frontier_context": self.config.frontier_context,
        })
        rows = _list(reply.get("ideas"), "ideas", 30)
        if not rows:
            raise ScientistTwoError("idea generator returned no ideas")
        ideas = []
        for index, row in enumerate(rows, 1):
            if not isinstance(row, dict):
                raise ScientistTwoError("idea must be an object")
            idea = {"id": "H%03d" % index, "title": _text(row.get("title"), "idea.title"),
                    "hypothesis": _text(row.get("hypothesis"), "idea.hypothesis"),
                    "baseline": _text(row.get("baseline"), "idea.baseline"),
                    "mechanism": _text(row.get("mechanism"), "idea.mechanism"),
                    "implementation_steps": _list(row.get("implementation_steps"), "idea.steps", 30),
                    "expected_observation": _text(row.get("expected_observation"), "idea.expected"),
                    "falsifier": _text(row.get("falsifier"), "idea.falsifier")}
            try:
                references = self.novelty_searcher.search(idea["title"] + ". " + idea["hypothesis"], limit=2)
                search_error = ""
            except Exception as exc:
                references = list(self.config.reference_papers)
                search_error = type(exc).__name__
            self.state["novelty_searches"].append({"idea_id": idea["id"], "query": idea["title"] + ". " + idea["hypothesis"],
                "references": references, "error": search_error})
            novelty = self._call("idea", "novelty-checker.md", {
                "idea": idea, "reference_papers": references,
            })
            idea["novelty_score"] = _score(novelty.get("novelty_score"), "novelty_score")
            idea["novelty_verdict"] = novelty.get("verdict")
            idea["novelty_references"] = references
            ideas.append(idea)
        ideas.sort(key=lambda row: row["novelty_score"], reverse=True)
        self.state["ideas"] = ideas
        self._save("seed_ideas", ideas)
        return ideas

    def _evaluate_candidate(self, idea: dict, stage: str, baseline_metrics: dict) -> dict:
        command = self.config.subset_command if stage == "subset" else self.config.full_command
        engineering = 0
        while True:
            implementation = self._apply_idea(idea, stage)
            experiment = self._run_experiment(command, "%s-%s-%d" % (stage, idea["id"], engineering))
            validation = self._call("integrity", "validation-filter.md", {
                "idea": idea, "stage": stage, "metrics": experiment["metrics"],
                "code_sha256": experiment["code_sha256"], "protected_paths": self.config.protected_paths,
                "repository": self._repo_context(),
            })
            if validation.get("compliant") is not True:
                trace = {"idea_id": idea["id"], "stage": stage, "verdict": "Bad",
                         "feedback": "specification validation rejected the solution", "metrics": experiment["metrics"],
                         "code_sha256": experiment["code_sha256"], "engineering_round": engineering,
                         "execution_receipt": experiment["execution_receipt"], "validation": validation}
                self.state["traces"].append(trace)
                return trace
            critic_prompt = "subset-critic.md" if stage == "subset" else "full-critic.md"
            verdict = self._call("critic", critic_prompt, {
                "idea": idea, "baseline_metrics": baseline_metrics, "candidate_metrics": experiment["metrics"],
                "candidate_dataset_metrics": experiment.get("dataset_metrics", {}),
                "original_sota_metrics": self.config.original_sota_metrics,
                "implementation": implementation, "stage": stage,
            })
            decision = verdict.get("verdict")
            if decision not in ("Bad", "Good", "Engineer"):
                raise ScientistTwoError("invalid experiment verdict")
            trace = {"idea_id": idea["id"], "stage": stage, "verdict": decision,
                     "feedback": verdict.get("feedback", ""), "metrics": experiment["metrics"],
                     "dataset_metrics": experiment.get("dataset_metrics", {}),
                     "code_sha256": experiment["code_sha256"], "engineering_round": engineering,
                     "execution_receipt": experiment["execution_receipt"], "validation": validation}
            self.state["traces"].append(trace)
            if decision != "Engineer":
                return trace
            engineering += 1
            if engineering > self.config.max_engineering_rounds:
                trace["verdict"] = "Bad"
                return trace
            engineer_prompt = "subset-engineer.md" if stage == "subset" else "full-engineer.md"
            engineered = self._call("engineering", engineer_prompt, {
                "idea": idea, "critic_feedback": verdict.get("feedback", ""),
                "repository": self._repo_context(), "stage": stage,
            })
            idea = copy.deepcopy(idea)
            updates = engineered.get("idea_updates") if isinstance(engineered.get("idea_updates"), dict) else {}
            for key in ("hypothesis", "mechanism", "implementation_steps"):
                if key in updates:
                    idea[key] = updates[key]
            idea["engineering_feedback"] = verdict.get("feedback", "")
            idea["engineering_guidance"] = engineered.get("summary", "")

    def _baseline_experiment(self, command: List[str], label: str) -> dict:
        result = None
        try:
            result = self._run_experiment(command, label)
            audit = self._call("coding", "baseline-auditor.md", {
                "problem": self.config.problem, "stage": label, "metrics": result["metrics"],
                "dataset_metrics": result.get("dataset_metrics", {}), "repository": self._repo_context(),
            })
            if audit.get("reproduced") is True:
                return result
        except ScientistTwoError as exc:
            if "allow-execute" in str(exc):
                raise
        self.runner.reset(self.workspace, self.baseline_snapshot)
        reply = self._call("coding", "baseline-coder.md", {
            "problem": self.config.problem, "repository": self._repo_context(),
            "command": command, "instruction": "Repair baseline execution without changing the evaluation protocol.",
        })
        self._apply_model_writes(reply)
        result = self._run_experiment(command, label + "-repaired")
        if self.baseline_workspace.exists():
            shutil.rmtree(str(self.baseline_workspace))
        shutil.copytree(str(self.workspace), str(self.baseline_workspace), ignore=shutil.ignore_patterns(*EXCLUDED))
        self.baseline_snapshot = self.runner.snapshot(self.baseline_workspace)
        return result

    def evaluate_ideas(self) -> list:
        self._prepare_repository()
        subset_baseline = self._baseline_experiment(self.config.subset_command, "baseline-subset")
        full_baseline = self._baseline_experiment(self.config.full_command, "baseline-full")
        successful = []
        top = self.state["ideas"][:self.config.candidates_per_round]
        for idea in top:
            trace = self._evaluate_candidate(idea, "subset", subset_baseline["metrics"])
            if trace["verdict"] == "Good":
                full = self._evaluate_candidate(idea, "full", full_baseline["metrics"])
                if full["verdict"] == "Good":
                    successful.append(idea["id"])
        self._save("subset_full_evaluation", {"subset_baseline": subset_baseline, "full_baseline": full_baseline,
                                               "successful_idea_ids": successful})
        return successful

    def evolve_ideas(self) -> Optional[dict]:
        successful = [trace for trace in self.state["traces"] if trace["stage"] == "full" and trace["verdict"] == "Good"]
        if len(successful) >= self.config.max_successful_ideas:
            return self._select_best(successful)
        evaluated = {trace["idea_id"] for trace in self.state["traces"]}
        unevaluated = [idea for idea in self.state["ideas"] if idea["id"] not in evaluated]
        for round_index in range(self.config.max_experiment_rounds):
            if len(successful) >= self.config.max_successful_ideas:
                break
            reply = self._call("idea", "idea-evolver.md", {
                "problem": self.config.problem, "traces": self.state["traces"],
                "seed_ideas": unevaluated[:self.config.candidates_per_round],
                "frontier_context": self.config.frontier_context,
            })
            rows = _list(reply.get("ideas"), "evolved ideas", 20)
            evolved = []
            for index, row in enumerate(rows[:1], 1):
                if not isinstance(row, dict):
                    raise ScientistTwoError("evolved idea must be an object")
                idea = {"id": "HE%03d-%03d" % (round_index + 1, index),
                        "title": _text(row.get("title"), "evolved.title"),
                        "hypothesis": _text(row.get("hypothesis"), "evolved.hypothesis"),
                        "baseline": _text(row.get("baseline"), "evolved.baseline"),
                        "mechanism": _text(row.get("mechanism"), "evolved.mechanism"),
                        "implementation_steps": _list(row.get("implementation_steps"), "evolved.steps", 30),
                        "expected_observation": _text(row.get("expected_observation"), "evolved.expected"),
                        "falsifier": _text(row.get("falsifier"), "evolved.falsifier"),
                        "parent_idea_id": row.get("parent_idea_id")}
                evolved.append(idea)
            self.state["ideas"].extend(evolved)
            candidates = evolved + unevaluated[:1]
            if not candidates:
                break
            for idea in candidates:
                subset = self._evaluate_candidate(idea, "subset", self._baseline_metrics("baseline-subset"))
                if subset["verdict"] == "Good":
                    full = self._evaluate_candidate(idea, "full", self._baseline_metrics("baseline-full"))
                    if full["verdict"] == "Good":
                        successful.append(full)
            unevaluated = unevaluated[1:]
        if not successful:
            return None
        return self._select_best(successful)

    def _baseline_metrics(self, label: str) -> dict:
        for artifact in reversed(self.state["artifacts"]):
            if artifact["stage"] == "subset_full_evaluation":
                payload = read_json(self.run_dir / "artifacts" / artifact["path"])["payload"]
                return payload["subset_baseline" if label.endswith("subset") else "full_baseline"]["metrics"]
        raise ScientistTwoError("baseline metrics unavailable")

    def _select_best(self, successful: list) -> dict:
        ideas = {idea["id"]: idea for idea in self.state["ideas"]}
        for trace in self.state["traces"]:
            if trace["idea_id"] not in ideas and trace["stage"] == "full":
                ideas[trace["idea_id"]] = {"id": trace["idea_id"], "title": trace["idea_id"]}
        candidates = [{"idea": ideas.get(row["idea_id"], {"id": row["idea_id"]}), "trace": row} for row in successful]
        reply = self._call("selector", "selector.md", {"candidates": candidates, "metric_directions": self.config.metric_directions})
        idea_id = _text(reply.get("idea_id"), "selected idea id")
        if idea_id not in {row["idea_id"] for row in successful}:
            raise ScientistTwoError("selector chose an unsuccessful idea")
        best = ideas[idea_id]
        self._apply_idea(best, "best-reproduction")
        best_workspace = self.run_dir / "best-workspace"
        if best_workspace.exists():
            shutil.rmtree(str(best_workspace))
        shutil.copytree(str(self.workspace), str(best_workspace), ignore=shutil.ignore_patterns(*EXCLUDED))
        self.state["best_workspace"] = best_workspace.name
        self.state["best_idea"] = best
        self._save("idea_selection", {"idea": best, "reason": reply.get("reason", "")})
        return best

    def run_ablations(self) -> dict:
        if not self.state["best_idea"]:
            raise ScientistTwoError("no best idea")
        for refinement in range(self.config.max_ablation_refinements + 1):
            if self.state.get("best_workspace"):
                self.runner.restore(self.run_dir / self.state["best_workspace"], self.workspace)
            reply = self._call("ablation", "ablation-planner.md", {
                "idea": self.state["best_idea"], "repository": self._repo_context(),
                "traces": self.state["traces"],
            })
            plans = _list(reply.get("plans"), "ablation plans", 30)
            if not plans:
                raise ScientistTwoError("ablation planner returned no plans")
            if not self.config.min_ablations <= len(plans) <= self.config.max_ablations:
                raise ScientistTwoError("ablation planner must return %d..%d plans" %
                                        (self.config.min_ablations, self.config.max_ablations))
            results = []
            for index, plan in enumerate(plans, 1):
                if not isinstance(plan, dict):
                    raise ScientistTwoError("ablation plan must be an object")
                plan = dict(plan, id="AB%03d" % index)
                self._apply_idea({"id": plan["id"], "title": plan.get("component", plan["id"]),
                                  "hypothesis": plan.get("change", ""), "baseline": self.state["best_idea"]["id"],
                                  "mechanism": plan.get("change", ""), "implementation_steps": plan.get("implementation_steps", []),
                                  "expected_observation": plan.get("expected_observation", ""), "falsifier": ""}, "ablation")
                experiment = self._run_experiment(self.config.full_command, "ablation-%s-r%d" % (plan["id"], refinement))
                results.append({"plan": plan, "metrics": experiment["metrics"],
                                "dataset_metrics": experiment.get("dataset_metrics", {}),
                                "code_sha256": experiment["code_sha256"],
                                "execution_receipt": experiment["execution_receipt"]})
            verdict = self._call("ablation", "ablation-critic.md", {
                "idea": self.state["best_idea"], "main_traces": [row for row in self.state["traces"] if row["idea_id"] == self.state["best_idea"]["id"]],
                "ablation_results": results,
            })
            report = {"plans": plans, "results": results, "verdict": verdict.get("verdict"),
                      "feedback": verdict.get("feedback", ""), "reason": verdict.get("reason", ""),
                      "refinement_round": refinement}
            self.state["ablation_report"] = report
            self._save("ablation", report)
            if verdict.get("verdict") == "Good" or refinement >= self.config.max_ablation_refinements:
                return report
            engineered = self._call("engineering", "full-engineer.md", {
                "idea": self.state["best_idea"], "critic_feedback": verdict.get("feedback", ""),
                "ablation_results": results, "repository": self._repo_context(), "stage": "ablation_refinement",
            })
            self.runner.reset(self.workspace, self.baseline_snapshot)
            self._apply_model_writes(engineered)
            experiment = self._run_experiment(self.config.full_command, "ablation-refine-%d" % refinement)
            previous = [row["metrics"] for row in self.state["traces"]
                        if row["idea_id"] == self.state["best_idea"]["id"] and row["stage"] == "full"]
            comparison = self._call("selector", "result-comparison.md", {
                "previous_metrics": previous, "new_metrics": experiment["metrics"],
                "metric_directions": self.config.metric_directions,
            })
            if comparison.get("preferred") != "new":
                report["refinement_rejected"] = comparison
                self._save("ablation", report)
                return report
            updates = engineered.get("idea_updates") if isinstance(engineered.get("idea_updates"), dict) else {}
            self.state["best_idea"] = dict(self.state["best_idea"], **updates)
            best_workspace = self.run_dir / "best-workspace"
            if best_workspace.exists():
                shutil.rmtree(str(best_workspace))
            shutil.copytree(str(self.workspace), str(best_workspace), ignore=shutil.ignore_patterns(*EXCLUDED))
            self.state["traces"].append({"idea_id": self.state["best_idea"]["id"], "stage": "full", "verdict": "Good",
                "feedback": "ablation refinement", "metrics": experiment["metrics"],
                "code_sha256": experiment["code_sha256"], "engineering_round": refinement + 1})
        return self.state["ablation_report"]

    def _render_pdf(self) -> dict:
        receipt = compile_latex(self.run_dir / "manuscript.tex", self.run_dir / "pdf",
                                compiler=self.config.latex_compiler, timeout=self.config.timeout_seconds)
        self.state["pdf_receipt"] = receipt
        self._save("pdf", receipt)
        return receipt

    def _write_latex(self) -> None:
        path = write_iclr_latex(self.run_dir, self.state["manuscript"], self.state, template=self.config.latex_template)
        self.state["manuscript_latex"] = path.name
        self._save("manuscript_latex", {"path": path.name})

    def draft(self) -> dict:
        if not self.state["best_idea"] or not self.state["ablation_report"]:
            raise ScientistTwoError("idea and ablations are required before drafting")
        if self.state.get("best_workspace"):
            self.runner.restore(self.run_dir / self.state["best_workspace"], self.workspace)
        reply = self._call("writing", "initial-drafter.md", {
            "problem": self.config.problem, "idea": self.state["best_idea"],
            "traces": [row for row in self.state["traces"] if row["idea_id"] == self.state["best_idea"]["id"]],
            "ablation_report": self.state["ablation_report"], "reference_papers": self.config.reference_papers,
        })
        manuscript = {"title": _text(reply.get("title"), "manuscript.title"),
                      "markdown": _text(reply.get("markdown"), "manuscript.markdown", 200000),
                      "claims": _list(reply.get("claims") or [], "manuscript claims", 100)}
        self.state["manuscript"] = manuscript
        self._save("manuscript", manuscript)
        self._write_latex()
        return manuscript

    def _review(self, payload: dict, *, held_out: bool = False) -> dict:
        style = self.config.heldout_reviewer_style if held_out else self.config.reviewer_style
        reviewer = self.reviewer_router.for_style(style, held_out=held_out) if self.reviewer_router else None
        if reviewer is None:
            result = self._call("review", "peer-reviewer.md", dict(payload, reviewer_style=style))
            source = "model_role"
        else:
            result = reviewer.review(dict(payload, reviewer_style=style))
            source = "external_service"
        return dict(result, reviewer_style=style, reviewer_source=source)

    def _heldout_review(self) -> dict:
        if self.state["heldout_reviews"]:
            return self.state["heldout_reviews"][-1]
        review = self._review({
            "manuscript": self.state["manuscript"], "traces": self.state["traces"],
            "ablation_report": self.state["ablation_report"], "threshold": self.config.review_threshold,
        }, held_out=True)
        review = dict(review, score=_score(review.get("score"), "heldout review score", 1, 10),
                      reviewer_style=self.config.heldout_reviewer_style)
        self.state["heldout_reviews"].append(review)
        self._save("heldout_review", self.state["heldout_reviews"])
        return review

    def peer_review(self) -> dict:
        review_round = len([row for row in self.state["reviews"] if row.get("reviewer_style") == self.config.reviewer_style])
        rebuttal_round = len(self.state["rebuttals"])
        while True:
            review = self._review({
                "manuscript": self.state["manuscript"], "traces": self.state["traces"],
                "ablation_report": self.state["ablation_report"], "threshold": self.config.review_threshold,
            })
            score = _score(review.get("score"), "review score", 1, 10)
            review = dict(review, score=score, round=review_round, reviewer_style=self.config.reviewer_style)
            self.state["reviews"].append(review)
            if score >= self.config.review_threshold or review_round >= self.config.max_peer_review_rounds:
                self._save("peer_review", self.state["reviews"])
                self._heldout_review()
                return review
            if rebuttal_round >= 1:
                self._save("peer_review", self.state["reviews"])
                self._heldout_review()
                return review
            tasks = self._call("rebuttal", "rebuttal-planner.md", {
                "manuscript": self.state["manuscript"], "review": review,
            })
            task_rows = _list(tasks.get("tasks"), "rebuttal tasks", 20)
            results = []
            for index, task in enumerate(task_rows, 1):
                if not isinstance(task, dict):
                    raise ScientistTwoError("rebuttal task must be an object")
                task = dict(task, id="RT%03d" % index)
                self._apply_idea({"id": task["id"], "title": task.get("question", task["id"]),
                                  "hypothesis": task.get("experiment", ""), "baseline": self.state["best_idea"]["id"],
                                  "mechanism": task.get("experiment", ""), "implementation_steps": task.get("implementation_steps", []),
                                  "expected_observation": "", "falsifier": ""}, "rebuttal")
                results.append(self._run_experiment(self.config.full_command, "rebuttal-" + task["id"]))
            self.state["rebuttals"].append({"tasks": task_rows, "results": results})
            enhanced = self._call("writing", "paper-enhancer.md", {
                "manuscript": self.state["manuscript"], "review": review, "rebuttal_results": results,
            })
            self.state["manuscript"] = {"title": _text(enhanced.get("title"), "enhanced title"),
                "markdown": _text(enhanced.get("markdown"), "enhanced markdown", 200000),
                "claims": _list(enhanced.get("claims") or [], "enhanced claims", 100)}
            rebuttal_round += 1
            review_round += 1

    def meta_review(self) -> dict:
        for round_index in range(len(self.state["meta_reviews"]), self.config.max_meta_rounds):
            review = self._call("meta", "meta-critic.md", {
                "manuscript": self.state["manuscript"], "peer_reviews": self.state["reviews"],
                "traces": self.state["traces"], "ablation_report": self.state["ablation_report"],
            })
            if review.get("decision") not in ("Accept", "Refine"):
                raise ScientistTwoError("invalid meta-review decision")
            review = dict(review, round=round_index)
            self.state["meta_reviews"].append(review)
            if review["decision"] == "Accept":
                self._save("meta_review", self.state["meta_reviews"])
                return review
            if round_index + 1 >= self.config.max_meta_rounds:
                break
            refined_reply = self._call("meta", "idea-refiner.md", {
                "idea": self.state["best_idea"], "meta_feedback": review.get("feedback", ""),
                "manuscript": self.state["manuscript"], "repository": self._repo_context(),
            })
            refined_idea = refined_reply.get("idea") if isinstance(refined_reply.get("idea"), dict) else {}
            refined = dict(self.state["best_idea"], **refined_idea)
            self.runner.reset(self.workspace, self.baseline_snapshot)
            self._apply_model_writes(refined_reply)
            experiment = self._run_experiment(self.config.full_command, "meta-refine-%d" % round_index)
            comparison = self._call("selector", "result-comparison.md", {
                "previous_metrics": [row["metrics"] for row in self.state["traces"] if row["idea_id"] == refined["id"] and row["stage"] == "full"],
                "new_metrics": experiment["metrics"], "metric_directions": self.config.metric_directions,
            })
            if comparison.get("preferred") == "new":
                self.state["best_idea"] = refined
                best_workspace = self.run_dir / "best-workspace"
                if best_workspace.exists():
                    shutil.rmtree(str(best_workspace))
                shutil.copytree(str(self.workspace), str(best_workspace), ignore=shutil.ignore_patterns(*EXCLUDED))
                self.state["traces"].append({"idea_id": refined["id"], "stage": "full", "verdict": "Good",
                    "feedback": "meta-review refinement", "metrics": experiment["metrics"],
                    "code_sha256": experiment["code_sha256"], "engineering_round": 0})
                self.run_ablations()
                self.draft()
        self._save("meta_review", self.state["meta_reviews"])
        return self.state["meta_reviews"][-1]

    def _reference_search(self) -> dict:
        manuscript = self.state.get("manuscript") or {}
        queries = [manuscript.get("title", "")] + list(manuscript.get("claims") or [])[:5]
        results, errors = [], []
        for query in queries:
            if not query:
                continue
            try:
                hits = self.novelty_searcher.search(query, limit=2)
                results.append({"query": query, "references": hits})
            except Exception as exc:
                errors.append({"query": query, "type": type(exc).__name__})
        payload = {"queries": queries, "results": results, "errors": errors}
        self.state["reference_searches"] = payload
        return payload

    def _verify_scores(self) -> dict:
        expected_rows = [row for row in self.state["traces"]
                         if row["idea_id"] == self.state["best_idea"]["id"] and row["stage"] == "full"]
        if not expected_rows or not self.state.get("best_workspace"):
            return {"ok": False, "reason": "missing best trace or workspace"}
        expected = expected_rows[-1]
        self.runner.restore(self.run_dir / self.state["best_workspace"], self.workspace)
        rerun = self._run_experiment(self.config.full_command, "integrity-rerun")
        aggregated_ok = all(math.isclose(float(expected["metrics"][metric]), float(rerun["metrics"][metric]),
                                         rel_tol=1e-9, abs_tol=1e-12) for metric in self.config.primary_metrics)
        expected_datasets = expected.get("dataset_metrics", {})
        actual_datasets = rerun.get("dataset_metrics", {})
        datasets_ok = set(expected_datasets) == set(actual_datasets) and all(
            math.isclose(float(expected_datasets[dataset][metric]), float(actual_datasets[dataset][metric]),
                         rel_tol=1e-9, abs_tol=1e-12)
            for dataset in expected_datasets for metric in self.config.primary_metrics)
        code_ok = expected.get("code_sha256") == rerun.get("code_sha256")
        ablations_ok = all(row.get("execution_receipt", {}).get("ok") is True
                           for row in self.state["ablation_report"].get("results", []))
        rebuttals_ok = all(result.get("execution_receipt", {}).get("ok") is True
                           for rebuttal in self.state["rebuttals"] for result in rebuttal.get("results", []))
        return {"ok": all((aggregated_ok, datasets_ok, code_ok, ablations_ok, rebuttals_ok)),
                "aggregated_metrics": aggregated_ok, "dataset_metrics": datasets_ok,
                "code_sha256": code_ok, "ablation_receipts": ablations_ok,
                "rebuttal_receipts": rebuttals_ok, "rerun_label": rerun["label"]}

    def integrity_audit(self) -> dict:
        validation = self._call("integrity", "validation-filter.md", {
            "idea": self.state["best_idea"], "traces": self.state["traces"],
            "ablation_report": self.state["ablation_report"], "protected_paths": self.config.protected_paths,
            "repository": self._repo_context(), "reviews": self.state["reviews"], "rebuttals": self.state["rebuttals"],
        })
        references = self._call("integrity", "reference-verifier.md", {
            "manuscript": self.state["manuscript"], "reference_papers": self.config.reference_papers,
            "search_results": self._reference_search(),
            "traces": self.state["traces"], "ablation_report": self.state["ablation_report"],
            "reviews": self.state["reviews"], "rebuttals": self.state["rebuttals"], "repository": self._repo_context(),
        })
        if references.get("verified") is not True:
            repaired = self._call("writing", "paper-enhancer.md", {
                "manuscript": self.state["manuscript"], "review": {"weaknesses": references.get("issues", [])},
                "rebuttal_results": {"reference_audit": references},
            })
            self.state["manuscript"] = {"title": _text(repaired.get("title"), "repaired title"),
                "markdown": _text(repaired.get("markdown"), "repaired markdown", 200000),
                "claims": _list(repaired.get("claims") or [], "repaired claims", 100)}
            references = self._call("integrity", "reference-verifier.md", {
                "manuscript": self.state["manuscript"], "reference_papers": self.config.reference_papers,
                "search_results": self._reference_search(),
                "traces": self.state["traces"], "ablation_report": self.state["ablation_report"],
                "reviews": self.state["reviews"], "rebuttals": self.state["rebuttals"], "repository": self._repo_context(),
            })
        alignment = self._call("coding", "method-code-auditor.md", {
            "manuscript": self.state["manuscript"], "repository": self._repo_context(),
            "idea": self.state["best_idea"], "traces": self.state["traces"],
            "ablation_report": self.state["ablation_report"], "reviews": self.state["reviews"],
            "rebuttals": self.state["rebuttals"],
        })
        if alignment.get("aligned") is not True:
            repaired = self._call("writing", "paper-enhancer.md", {
                "manuscript": self.state["manuscript"], "review": {"weaknesses": alignment.get("issues", [])},
                "rebuttal_results": {"method_code_audit": alignment},
            })
            self.state["manuscript"] = {"title": _text(repaired.get("title"), "repaired title"),
                "markdown": _text(repaired.get("markdown"), "repaired markdown", 200000),
                "claims": _list(repaired.get("claims") or [], "repaired claims", 100)}
            alignment = self._call("coding", "method-code-auditor.md", {
                "manuscript": self.state["manuscript"], "repository": self._repo_context(),
                "idea": self.state["best_idea"], "traces": self.state["traces"],
                "ablation_report": self.state["ablation_report"], "reviews": self.state["reviews"],
                "rebuttals": self.state["rebuttals"],
            })
        score_details = self._verify_scores()
        score_verification = score_details["ok"]
        checks = {"score_verification": score_verification,
                  "spec_compliance": validation.get("compliant") is True,
                  "reference_verification": references.get("verified") is True,
                  "method_code_alignment": alignment.get("aligned") is True}
        issues = []
        for row in (validation, references, alignment):
            issues.extend(_list(row.get("issues"), "integrity issues", 100))
        report = {"checks": checks, "ok": all(checks.values()), "issues": issues,
                  "score_details": score_details, "reference_searches": self.state.get("reference_searches"),
                  "summary": "score/spec/reference/method-code audits completed"}
        self.state["integrity"] = report
        self._write_latex()
        self._save("integrity", report, status="completed")
        return report

    def export_frontier_context(self) -> Path:
        if not self.state.get("best_idea"):
            raise ScientistTwoError("cannot export frontier without a best idea")
        traces = [row for row in self.state["traces"]
                  if row["idea_id"] == self.state["best_idea"]["id"] and row["stage"] == "full"]
        payload = {"schema_version": "scientist-two-frontier-0.1", "source_run_id": self.run_id,
                   "created_at": now_iso(), "idea": copy.deepcopy(self.state["best_idea"]),
                   "metrics": traces[-1]["metrics"] if traces else {},
                   "dataset_metrics": traces[-1].get("dataset_metrics", {}) if traces else {},
                   "code": {"workspace": self.state.get("best_workspace"),
                            "sha256": traces[-1].get("code_sha256") if traces else None},
                   "manuscript": {"latex": self.state.get("manuscript_latex"),
                                  "sha256": canonical_sha256(self.state["manuscript"]) if self.state.get("manuscript") else None},
                   "reviews": {"in_distribution": self.state.get("reviews", []),
                               "held_out": self.state.get("heldout_reviews", [])},
                   "integrity": self.state.get("integrity"), "cost_ledger": self.state.get("cost_ledger")}
        path = self.run_dir / "frontier-context.json"
        write_json_atomic(path, _seal(payload))
        self._save("frontier_context", payload)
        return path

    def run(self) -> dict:
        resuming = bool(self.state.get("artifacts"))
        self.run_dir.mkdir(parents=True, exist_ok=resuming)
        try:
            self._prepare_repository()
            if not self._done("limitations"):
                self.extract_limitations()
            if not self._done("seed_ideas"):
                self.generate_ideas()
            if not self._done("subset_full_evaluation"):
                self.state["traces"] = []
                self.evaluate_ideas()
            if not self._done("idea_selection"):
                seed_ids = {row["id"] for row in self.state["ideas"] if row["id"].startswith("H")}
                self.state["traces"] = [row for row in self.state["traces"] if row["idea_id"] in seed_ids]
                best = self.evolve_ideas()
                if not best:
                    raise ScientistTwoError("no successful idea after bounded experimentation")
            if not self._done("ablation"):
                self.run_ablations()
            if not self._done("manuscript"):
                self.draft()
            if not self._done("peer_review"):
                self.peer_review()
            if not self._done("meta_review"):
                self.meta_review()
            if not self._done("integrity"):
                self.integrity_audit()
            if self.config.compile_pdf and not self._done("pdf"):
                self._render_pdf()
            if not self._done("frontier_context"):
                self.export_frontier_context()
            self.state["status"] = "completed"
            self._save("completed", status="completed")
            return self.state
        except Exception as exc:
            self.state["status"] = "failed"
            self.state["errors"].append({"type": type(exc).__name__, "message": str(exc), "at": now_iso()})
            self._save(self.state["current_stage"], status="failed")
            raise
