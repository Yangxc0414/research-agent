"""Hash-bound local execution receipts, not an OS sandbox or publication authority."""

import ast
import hashlib
import io
import json
import math
import os
import platform
import re
import shutil
import signal
import stat
import subprocess
import threading
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import Any, Dict, List, Optional
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from .canonical import canonical_sha256
from .project import open_project, run_dir
from .storage import now_iso, read_json, write_json_atomic

SCHEMA = "research-flow-execution-0.1"
MAX_BUDGET_SECONDS = 3600
RECEIPT_GRACE_SECONDS = 60
MAX_JSON_BYTES = 4 * 1024 * 1024
MAX_FILE_BYTES = 128 * 1024 * 1024
MAX_TREE_BYTES = 512 * 1024 * 1024
MAX_TREE_FILES = 10000
MAX_TREE_ENTRIES = 30000
MAX_LOG_BYTES = 256 * 1024
EXCLUDED_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".cache",
                 ".pytest_cache", ".mypy_cache", ".ruff_cache"}
BASE_ENV = {"PATH", "SYSTEMROOT", "WINDIR", "TEMP", "TMP", "HOME", "USERPROFILE",
            "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "LANG", "LC_ALL"}
MODEL_ENV = {"OPENAI_API_KEY", "OPENAI_BASE_URL", "ANTHROPIC_API_KEY", "ANTHROPIC_BASE_URL",
             "DEEPSEEK_API_KEY", "GOOGLE_API_KEY", "GEMINI_API_KEY", "OPENROUTER_API_KEY"}
DENIED_EXECUTABLES = {"cmd", "powershell", "pwsh", "bash", "sh", "zsh", "wsl",
                      "pip", "pip3", "npm", "yarn", "pnpm", "conda", "uv"}
BOUNDARY = ("Local execution receipt only; not RunCapsule, EA, Claim, gate or signature. "
            "Path checks and filtered environments are not an OS/network sandbox; "
            "processes retain the user's OS permissions. No dependencies are installed.")


class ResearchFlowExecutionError(ValueError):
    pass


def _hash(value: Any) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")).hexdigest()


def _unsigned(value: dict, field: str) -> str:
    return _hash({key: item for key, item in value.items() if key != field})


def _experiment_digest(plan: dict) -> str:
    digest = canonical_sha256({key: value for key, value in plan.items() if key != "plan_sha256"})
    if plan.get("plan_sha256") != digest:
        raise ResearchFlowExecutionError("experiment plan hash drift")
    return digest


def _file_hash(path: Path, allow_hardlinks: bool = False) -> str:
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or (info.st_nlink > 1 and not allow_hardlinks):
        raise ResearchFlowExecutionError("only regular, non-hardlinked files are supported: " + str(path))
    if info.st_size > MAX_FILE_BYTES:
        raise ResearchFlowExecutionError("file exceeds fingerprint limit: " + str(path))
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _json(path: Path) -> dict:
    if path.stat().st_size > MAX_JSON_BYTES:
        raise ResearchFlowExecutionError("JSON exceeds size limit: " + path.name)
    def reject(value):
        raise ResearchFlowExecutionError("non-finite JSON value: " + value)
    value = json.loads(path.read_text(encoding="utf-8"), parse_constant=reject)
    if not isinstance(value, dict):
        raise ResearchFlowExecutionError("JSON must be an object: " + path.name)
    return value


def _inside(root: Path, path: Path) -> Path:
    """Reject symlinks/junctions in every existing component, not just the leaf."""
    root = Path(root).absolute()
    path = Path(path).absolute()
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        raise ResearchFlowExecutionError("path escapes authorized root")
    current = root
    for part in ("",) + parts:
        current = current / part
        if current.is_symlink() or (current.exists() and current.resolve() != current):
            raise ResearchFlowExecutionError("symlink/junction paths are not supported")
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        raise ResearchFlowExecutionError("path escapes authorized root")
    return path


def _relative(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value or "\x00" in value:
        raise ResearchFlowExecutionError("artifact path must be a relative POSIX path")
    parts = PurePosixPath(value).parts
    if PurePosixPath(value).is_absolute() or PureWindowsPath(value).is_absolute() or ".." in parts or value == ".":
        raise ResearchFlowExecutionError("artifact path escapes its root")
    if any(part.rstrip(" .") != part for part in parts):
        raise ResearchFlowExecutionError("ambiguous artifact path")
    return value


def _path(root: Path, value: str) -> Path:
    return _inside(root, root / _relative(value))


def workspace_root_path(value: str) -> Path:
    if not isinstance(value, str) or not Path(value).is_absolute() or not Path(value).is_dir():
        raise ResearchFlowExecutionError("实验工作目录不存在，请在设置中重新选择目录")
    return Path(value).resolve()


def _plan_workspace(project: Path, plan: dict) -> Path:
    value = plan["paths"]["workspace"]
    if plan.get("workspace_root"):
        root = workspace_root_path(plan["workspace_root"])
        if plan.get("reuse_workspace"):
            return _inside(root, Path(value))
        owner = plan["attempt_id"] if plan["purpose"] == "validation" else plan["validation"]["attempt_id"]
        expected = _inside(root, root / plan["run_id"] / owner / "workspace")
        if Path(value) != expected:
            raise ResearchFlowExecutionError("external workspace path drift")
        return expected
    return _path(project, value)


def _context(project: Path, run_id: str, purpose: str):
    if purpose not in ("validation", "confirmatory"):
        raise ResearchFlowExecutionError("purpose must be validation or confirmatory")
    project = Path(project).absolute()
    _inside(project, project / "project.json")
    open_project(project)
    run = _inside(project, run_dir(project, run_id))
    # run_dir resolves paths; inspect the original components as well.
    _inside(project, project / "runs" / run_id)
    if not run.is_dir():
        raise ResearchFlowExecutionError("run directory does not exist")
    return project, run, _inside(project, run / "execution" / purpose)


def _tree(root: Path, exclude_caches: bool = True) -> dict:
    if not root.is_dir():
        raise ResearchFlowExecutionError("repository/workspace directory is missing")
    files = {}
    total = 0
    entries = 0
    for directory, dirs, names in os.walk(str(root), followlinks=False):
        directory = Path(directory)
        entries += len(dirs) + len(names)
        if entries > MAX_TREE_ENTRIES:
            raise ResearchFlowExecutionError("repository exceeds entry limit; narrow the authorized repository")
        for name in dirs + names:
            _inside(root, directory / name)
        dirs[:] = sorted(name for name in dirs if not exclude_caches or name not in EXCLUDED_DIRS)
        for name in sorted(names):
            path = directory / name
            total += path.stat().st_size
            if len(files) >= MAX_TREE_FILES or total > MAX_TREE_BYTES:
                raise ResearchFlowExecutionError("repository exceeds fingerprint/copy limits; no partial fingerprint accepted")
            files[path.relative_to(root).as_posix()] = _file_hash(path)
    return {"sha256": _hash(files), "files": files, "bytes": total}


def _argv(value: Any) -> List[str]:
    if (not isinstance(value, list) or not 1 <= len(value) <= 128 or
            any(not isinstance(item, str) or not item or len(item) > 16384 or "\x00" in item for item in value)):
        raise ResearchFlowExecutionError("command must be a bounded, non-empty argv list (no shell)")
    name = Path(value[0]).name.lower()
    if Path(name).stem in DENIED_EXECUTABLES or name.endswith((".cmd", ".bat", ".ps1", ".sh")):
        raise ResearchFlowExecutionError("shells and dependency installers are not supported")
    if any(item == "install" for item in value[1:]):
        raise ResearchFlowExecutionError("dependency installation is not supported")
    for index, item in enumerate(value):
        if item in ("research_agent", "research_agent.cli") and index and value[index - 1] == "-m":
            actions = value[index + 1:]
            if any(action in {"claim", "sign", "approve", "local-approve", "sweep-approve", "freeze",
                              "publish", "export", "g1", "g2", "g5", "admit", "activate"} for action in actions[:2]):
                raise ResearchFlowExecutionError("research gate/signature commands are not execution adapters")
        if item in ("-c", "--command") and index + 1 < len(value):
            code = value[index + 1]
            if "research_agent" in code and re.search(r"\b(claim|sign|approve|freeze|publish|approve_local_experiment|approve_sweep)\b", code):
                raise ResearchFlowExecutionError("research gate/signature calls are not execution adapters")
    return list(value)


def _resolve_executable(raw: str) -> str:
    # Only absolute PATH entries; never search cwd or a workspace-relative binary.
    path = Path(raw)
    if path.is_absolute():
        found = str(path) if path.is_file() else ""
    elif "/" in raw or "\\" in raw or PureWindowsPath(raw).drive:
        raise ResearchFlowExecutionError("executable must be absolute or resolved from absolute PATH entries")
    else:
        safe = os.pathsep.join(item for item in os.environ.get("PATH", "").split(os.pathsep)
                               if item and Path(item).is_absolute() and Path(item).resolve() != Path.cwd().resolve())
        found = ""
        for directory in safe.split(os.pathsep):
            if directory:
                # Python 3.8 which() either prepends cwd or skips PATHEXT for
                # absolute paths, so enumerate absolute candidates ourselves.
                extensions = [""] + (os.environ.get("PATHEXT", ".EXE;.COM").split(os.pathsep) if os.name == "nt" else [])
                for extension in extensions:
                    candidate = Path(directory) / (raw + extension)
                    if candidate.is_file() and os.access(str(candidate), os.X_OK):
                        found = str(candidate)
                        break
                if found:
                    break
    return str(Path(found).resolve()) if found else ""


def _expand(argv: list, variables: dict) -> list:
    result = []
    for item in _argv(argv):
        for key, value in variables.items():
            item = item.replace("{" + key + "}", str(value))
        if re.search(r"\{(?:task_file|workspace|output_dir|experiment_plan|python)\}", item):
            raise ResearchFlowExecutionError("unavailable command variable")
        result.append(item)
    _argv(result)
    executable = _resolve_executable(result[0])
    if not executable:
        raise ResearchFlowExecutionError("executable unavailable: " + result[0])
    result[0] = executable
    return _argv(result)


def _command_paths(argv: list, workspace: Path, attempt: Path) -> None:
    """Fence declared path arguments, not arbitrary program semantics."""
    for index, raw in enumerate(argv[1:], 1):
        if argv[index - 1] in ("-c", "--command"):
            continue  # Inline programs retain user OS permissions; not a sandbox.
        value = raw.split("=", 1)[1] if raw.startswith("-") and "=" in raw else raw
        path = Path(value)
        if ".." in path.parts or ".." in PureWindowsPath(value).parts:
            raise ResearchFlowExecutionError("command path argument escapes workspace")
        if path.is_absolute():
            try:
                _inside(workspace, path)
            except ResearchFlowExecutionError:
                _inside(attempt, path)


def _dsh_launch(settings: dict):
    if not isinstance(settings, dict) or not isinstance(settings.get("executable"), str):
        raise ResearchFlowExecutionError("DSH requires a configured executable")
    command = [settings["executable"]]
    files = {}
    for field in ("entry", "overlay"):
        value = settings.get(field)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or not Path(value).is_absolute() or not Path(value).is_file():
            raise ResearchFlowExecutionError("DSH %s must be an existing absolute file" % field)
        files[field] = str(Path(value).resolve())
    if "entry" in files:
        command.append(files["entry"])
    command.extend(["--profile", "headless"])
    if "overlay" in files:
        command.extend(["--patch", files["overlay"]])
    command.extend(["--permission-mode", "workspace-write", "--approval-policy", "never", "-"])
    return _argv(command), files


def _harness(value: dict, *, legacy_validation: bool = True) -> dict:
    _argv(value.get("experiment_command"))
    if legacy_validation:
        _argv(value.get("validation_command"))
        outputs = value.get("validation_outputs")
        if not isinstance(outputs, list) or not 1 <= len(outputs) <= 100:
            raise ResearchFlowExecutionError("harness requires validation_outputs relative to output_dir")
        for item in outputs:
            _relative(item)
        if len(set(outputs)) != len(outputs):
            raise ResearchFlowExecutionError("duplicate validation output")
    _relative(value.get("result_file"))
    for key in ("methods", "datasets"):
        items = value.get(key)
        if not isinstance(items, list) or not 1 <= len(items) <= 20 or any(not isinstance(x, str) or not x.strip() for x in items):
            raise ResearchFlowExecutionError("harness requires measurable " + key)
        if len(set(items)) != len(items):
            raise ResearchFlowExecutionError("harness has duplicate " + key)
    conditions = value.get("conditions", ["default"])
    if (not isinstance(conditions, list) or not 1 <= len(conditions) <= 20
            or any(not isinstance(item, str) or not item.strip() for item in conditions)
            or len(set(conditions)) != len(conditions)):
        raise ResearchFlowExecutionError("harness conditions must be distinct supported labels")
    metrics = value.get("metrics")
    if not isinstance(metrics, list) or not metrics or len(metrics) > 100:
        raise ResearchFlowExecutionError("harness requires measurable metrics")
    for metric in metrics:
        if not isinstance(metric, dict) or any(not isinstance(metric.get(k), str) or not metric[k].strip() for k in ("id", "unit")):
            raise ResearchFlowExecutionError("each harness metric requires id and unit")
    if len({metric["id"] for metric in metrics}) != len(metrics):
        raise ResearchFlowExecutionError("duplicate harness metric id")
    analysis = value.get("analysis_capabilities")
    if analysis is not None:
        if not isinstance(analysis, dict) or not isinstance(analysis.get("methods", {}), dict):
            raise ResearchFlowExecutionError("analysis_capabilities.methods must be an object")
        derived_fields = analysis.get("derived_fields", {})
        if not isinstance(derived_fields, dict) or any(not isinstance(name, str) or not name
                or not isinstance(source, str) or not source for name, source in derived_fields.items()):
            raise ResearchFlowExecutionError("analysis_capabilities.derived_fields must map names to sources")
        data_fields = set()
        contracts = value.get("data_contracts") if isinstance(value.get("data_contracts"), dict) else {}
        for contract in contracts.values():
            if isinstance(contract, dict) and isinstance(contract.get("required_fields"), list):
                data_fields.update(field for field in contract["required_fields"] if isinstance(field, str))
        allowed_fields = data_fields | {row["id"] for row in metrics} | set(derived_fields)
        for method, spec in analysis.get("methods", {}).items():
            if method not in value["methods"] or not isinstance(spec, dict):
                raise ResearchFlowExecutionError("analysis capability references an unknown method")
            for field in ("features", "outcomes", "covariates"):
                items = spec.get(field, [])
                if not isinstance(items, list) or any(not isinstance(item, str) or not item for item in items):
                    raise ResearchFlowExecutionError("analysis capability %s must be a string list" % field)
                unknown = sorted(set(items) - allowed_fields)
                if unknown:
                    raise ResearchFlowExecutionError("analysis capability references undeclared fields: " + ", ".join(unknown))
            for field in ("supports_unclassifiable", "requires_fit"):
                if field in spec and type(spec[field]) is not bool:
                    raise ResearchFlowExecutionError("analysis capability %s must be boolean" % field)
        metric_specs = analysis.get("metrics", {})
        if not isinstance(metric_specs, dict):
            raise ResearchFlowExecutionError("analysis_capabilities.metrics must be an object")
        for metric_id, spec in metric_specs.items():
            if metric_id not in {row["id"] for row in metrics} or not isinstance(spec, dict):
                raise ResearchFlowExecutionError("analysis capability references an unknown metric")
            if spec.get("role") not in ("effect", "guardrail", "diagnostic"):
                raise ResearchFlowExecutionError("analysis metric role must be effect, guardrail or diagnostic")
    return value


REPLAY_DATASET = "coraza_shadow_replay_v1"
HOLDOUT_METRICS = {"marginal_fpr", "marginal_coverage", "false_positive_count", "min_stratum_coverage",
                   "mean_evidence_score", "worst_stratum_fpr", "stratum_fpr_dispersion"}


def replay_data_input(harness, experiment, workspace, directory=""):
    if harness.get("datasets") != [REPLAY_DATASET] or harness.get("data_contracts"):
        return None
    if not directory and (workspace / "data" / "datasets.json").is_file():
        return None
    metrics = {cell.get("metric") for cell in experiment.get("cells", [])}
    names = ["train.jsonl", "holdout.jsonl"]
    if not metrics or not metrics.issubset(HOLDOUT_METRICS):
        names.append("suite.jsonl")
    data = {"dataset_id": REPLAY_DATASET, "directory": directory or "",
            "required_files": names, "missing_files": []}
    root = Path(directory) if directory else workspace / "data" / REPLAY_DATASET
    try:
        if directory and (not root.is_absolute() or workspace.resolve() in (root.resolve(), *root.resolve().parents)):
            data["error"] = "请选择实验工作副本之外的绝对数据目录"
            return data
        data["missing_files"] = [name for name in names if not (root / name).is_file() or not (root / name).stat().st_size]
        if not data["missing_files"]:
            data["directory"] = str(root.resolve())
    except OSError as exc:
        data["error"] = str(exc)
    return data


def _replay_manifest(data_input):
    root = Path(data_input["directory"])
    splits = {Path(name).stem: str(root / name) for name in data_input["required_files"]}
    return {"datasets": {data_input["dataset_id"]: splits}}


def _replay_files(data_input):
    root = Path(data_input["directory"])
    return {name: _file_hash(_inside(root, root / name)) for name in data_input["required_files"]}


def _data_readiness(workspace: Path, harness: dict) -> dict:
    declared = harness.get("dataset_paths") if isinstance(harness.get("dataset_paths"), dict) else {}
    datasets = []
    for dataset in harness.get("datasets", []):
        relative = declared.get(dataset, "data/" + dataset + ".json")
        try:
            path = _inside(workspace, workspace / _relative(relative))
        except ResearchFlowExecutionError:
            datasets.append({"dataset_id": dataset, "path": str(relative), "present": False,
                             "status": "invalid_path", "contract_status": "not_declared",
                             "sha256": "", "bytes": 0})
            continue
        present = path.is_file()
        contracts = harness.get("data_contracts") if isinstance(harness.get("data_contracts"), dict) else {}
        datasets.append({"dataset_id": dataset, "path": path.relative_to(workspace).as_posix(),
                         "present": present, "status": "present_unvalidated" if present else "missing",
                         "contract_status": "declared" if isinstance(contracts.get(dataset), dict) else "not_declared",
                         "validation_status": "not_checked", "sha256": _file_hash(path) if present else "",
                         "bytes": path.stat().st_size if present else 0})
    missing = [row["dataset_id"] for row in datasets if not row["present"]]
    return {"datasets": datasets, "ready": False, "files_present": not missing,
            "validation_status": "not_checked", "missing_dataset_ids": missing,
            "impact": ("confirmatory execution is blocked for missing datasets" if missing else
                       "files are present but fields, labels and splits still require validation before confirmatory execution"),
            "experiment_executed": False}


def _validate_data_contract(workspace: Path, harness: dict) -> dict:
    contracts = harness.get("data_contracts")
    if not isinstance(contracts, dict):
        return {"status": "not_declared", "ok": True, "datasets": [], "errors": []}
    results = []
    for dataset in harness.get("datasets", []):
        contract = contracts.get(dataset)
        if not isinstance(contract, dict):
            results.append({"dataset_id": dataset, "status": "missing_contract", "errors": ["data contract is not declared"]})
            continue
        relative = contract.get("path", "data/" + dataset + ".json")
        try:
            path = _inside(workspace, workspace / _relative(relative))
            payload = _json(path)
        except (ResearchFlowExecutionError, OSError, ValueError, TypeError) as exc:
            results.append({"dataset_id": dataset, "status": "invalid", "errors": [str(exc)]})
            continue
        rows = payload.get("records") if isinstance(payload, dict) else payload
        if not isinstance(rows, list) or not rows:
            results.append({"dataset_id": dataset, "status": "invalid", "errors": ["dataset records must be a nonempty list"]})
            continue
        required_fields = contract.get("required_fields", [])
        if not isinstance(required_fields, list) or any(not isinstance(item, str) or not item for item in required_fields):
            results.append({"dataset_id": dataset, "status": "invalid", "errors": ["required_fields must be a string list"]})
            continue
        missing = sorted({field for row in rows if isinstance(row, dict) for field in required_fields if field not in row})
        errors = ["missing required fields: " + ", ".join(missing)] if missing else []
        split_field = contract.get("split_field", "split_id")
        required_splits = contract.get("required_splits", [])
        if not isinstance(required_splits, list) or any(not isinstance(item, str) or not item for item in required_splits):
            errors.append("required_splits must be a string list")
        else:
            seen_splits = {row.get(split_field) for row in rows if isinstance(row, dict)}
            absent = [split for split in required_splits if split not in seen_splits]
            if absent:
                errors.append("missing required splits: " + ", ".join(absent))
        unique_field = contract.get("unique_field")
        if unique_field is not None:
            if not isinstance(unique_field, str) or not unique_field:
                errors.append("unique_field must be a nonempty string")
            else:
                values = [row.get(unique_field) for row in rows if isinstance(row, dict)]
                if any(value in (None, "") for value in values) or len(set(values)) != len(values):
                    errors.append("unique_field values must be nonempty and unique: " + unique_field)
        disjoint_field = contract.get("disjoint_field")
        if disjoint_field is not None:
            if not isinstance(disjoint_field, str) or not disjoint_field:
                errors.append("disjoint_field must be a nonempty string")
            else:
                values_by_split = {}
                for row in rows:
                    if not isinstance(row, dict):
                        continue
                    values_by_split.setdefault(row.get(split_field), set()).add(row.get(disjoint_field))
                splits = sorted(values_by_split, key=lambda value: str(value))
                for index, left in enumerate(splits):
                    for right in splits[index + 1:]:
                        overlap = values_by_split[left] & values_by_split[right]
                        if overlap:
                            errors.append("split overlap on %s between %s and %s: %s" %
                                          (disjoint_field, left, right, ", ".join(sorted(map(str, overlap)))))
        results.append({"dataset_id": dataset, "status": "invalid" if errors else "validated",
                        "record_count": len(rows), "errors": errors})
    errors = [error for row in results for error in row["errors"]]
    return {"status": "validated" if not errors else "invalid", "ok": not errors,
            "datasets": results, "errors": errors}


def _harness_command_keys(plan):
    if plan["purpose"] == "validation" and plan.get("validation_mode") != "static":
        return ("validation_command", "experiment_command")
    return ("experiment_command",)


def _local_python_imports(path, workspace):
    tree = ast.parse(path.read_bytes(), filename=str(path))
    modules = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                base = path.parent
                for _ in range(node.level - 1):
                    base = base.parent
                try:
                    prefix = base.relative_to(workspace).parts
                except ValueError:
                    continue
                module_parts = prefix + tuple(node.module.split(".")) if node.module else prefix
                modules.add(".".join(module_parts))
                modules.update(".".join(module_parts + (alias.name,)) for alias in node.names)
            else:
                if node.module:
                    modules.add(node.module)
                modules.update((node.module + "." if node.module else "") + alias.name for alias in node.names)
    found = []
    for module in modules:
        parts = module.split(".")
        candidates = [workspace.joinpath(*parts).with_suffix(".py"), workspace.joinpath(*parts) / "__init__.py"]
        for candidate in candidates:
            if candidate.is_file():
                found.append(_inside(workspace, candidate))
                break
    return found


def _check_python_entries(argv, workspace):
    entries = []
    for argument in argv[1:]:
        if argument.startswith("-") or not argument.lower().endswith(".py"):
            continue
        path = _inside(workspace, workspace / argument)
        if not path.is_file() or path.stat().st_size > MAX_JSON_BYTES:
            raise ResearchFlowExecutionError("Python entry script missing or too large: " + argument)
        entries.append(path)
    checked, queue, seen = [], list(entries), set()
    while queue and len(seen) < 200:
        path = queue.pop(0)
        if path in seen:
            continue
        seen.add(path)
        relative = path.relative_to(workspace).as_posix()
        try:
            compile(path.read_bytes(), relative, "exec", dont_inherit=True)
        except SyntaxError as exc:
            label = "Python entry syntax error" if path in entries else "Python module syntax error"
            raise ResearchFlowExecutionError("%s: %s:%s" % (label, relative, exc.lineno)) from None
        checked.append(relative)
        queue.extend(_local_python_imports(path, workspace))
    return sorted(checked)


def _metrics(path: Path, experiment_plan=None, harness=None) -> dict:
    payload = _json(path)
    rows = payload.get("rows")
    if not isinstance(rows, list) or not rows or len(rows) > 100000:
        raise ResearchFlowExecutionError("metrics requires non-empty bounded rows")
    base_fields = ("rq_id", "method", "dataset", "condition", "metric", "unit")
    for row in rows:
        if not isinstance(row, dict) or any(key not in row for key in
                ("rq_id", "method", "dataset", "condition", "metric", "unit", "seed", "value")):
            raise ResearchFlowExecutionError("metric row is missing required fields")
        if "split_id" in row and (not isinstance(row["split_id"], str) or not row["split_id"]):
            raise ResearchFlowExecutionError("metric row split_id must be a non-empty string")
        value = row["value"]
        try:
            finite = not isinstance(value, bool) and isinstance(value, (int, float)) and math.isfinite(value)
        except OverflowError:
            finite = False
        if not finite:
            raise ResearchFlowExecutionError("metric value must be a finite number")
    if isinstance(experiment_plan, dict) and experiment_plan.get("cells"):
        allowed = set()
        for cell in experiment_plan["cells"]:
            allowed.add(tuple(cell.get(field, "default" if field == "split_id" else "") for field in
                              ("rq_id", "method", "dataset", "condition", "split_id", "metric", "unit")))
        seeds = set(experiment_plan.get("seeds") or [])
        extra_by_rq = {}
        for design in experiment_plan.get("rq_designs", []):
            table = ((design.get("answerability") or {}).get("result_table") or {})
            extra_by_rq[design.get("rq_id")] = [key for key in table.get("row_key", [])
                                                if key not in base_fields and key not in ("split_id", "seed")]
        seen = set()
        for row in rows:
            key = tuple(row.get(field, "default" if field == "split_id" else "") for field in
                        ("rq_id", "method", "dataset", "condition", "split_id", "metric", "unit"))
            if key not in allowed:
                raise ResearchFlowExecutionError("metric row is outside the confirmed experiment plan: " + str(key))
            if type(row.get("seed")) is not int or row["seed"] not in seeds:
                raise ResearchFlowExecutionError("metric row seed is outside the confirmed experiment plan")
            extra = extra_by_rq.get(row["rq_id"], [])
            duplicate_key = key + (row["seed"],) + tuple(row.get(field) for field in extra)
            if duplicate_key in seen:
                raise ResearchFlowExecutionError("duplicate metric row for cell/seed/group")
            seen.add(duplicate_key)
    if isinstance(harness, dict):
        declared = set(harness.get("output_columns") or [])
        actual = {key for row in rows for key in row}
        missing = sorted(declared - actual)
        if missing:
            raise ResearchFlowExecutionError("declared output_columns are missing from metric rows: " + ", ".join(missing))
    return {"rows": rows}


def _url(value: str) -> str:
    parsed = urlsplit(value)
    if (parsed.scheme != "https" or parsed.netloc != "github.com" or parsed.query or parsed.fragment or
            not re.fullmatch(r"/[A-Za-z0-9][A-Za-z0-9_.-]*/[A-Za-z0-9][A-Za-z0-9_.-]*(?:\.git)?/?", parsed.path)):
        raise ResearchFlowExecutionError("repository_url must be an explicit public https://github.com/owner/repo URL")
    return value


def _baseline_cache(root: Path, url: str) -> Path:
    owner, repo = urlsplit(_url(url)).path.strip("/").lower().split("/")
    if repo.endswith(".git"):
        repo = repo[:-4]
    return _inside(root, root / ".baselines" / owner / repo)


def _cached_baseline(cache: Path) -> Optional[dict]:
    current = read_json(cache / "current.json")
    if current is None:
        return None
    if (not isinstance(current, dict) or not re.fullmatch(r"ATT-[0-9a-f]{32}", current.get("id", "")) or
            not re.fullmatch(r"[0-9a-f]{40}", current.get("commit", ""))):
        raise ResearchFlowExecutionError("baseline cache record is invalid; request a refresh")
    source = _inside(cache, cache / current["id"])
    return current if (source / "HEAD").is_file() else None


def _budget(config: dict) -> int:
    timeout = config.get("timeout_seconds", 600)
    if type(timeout) is not int or not 10 <= timeout <= MAX_BUDGET_SECONDS:
        raise ResearchFlowExecutionError("timeout_seconds must be an integer between 10 and %d" % MAX_BUDGET_SECONDS)
    return timeout


def _broker_scope(project: Path, source_root: Path) -> None:
    raw = os.environ.get("RESEARCH_FLOW_BROKER_ROOT")
    if raw:
        approved = Path(raw).resolve()
        _inside(approved, project)
        _inside(approved, source_root)


def prepare_execution(project: Path, run_id: str, purpose: str, config: dict,
                      bindings: dict, task: dict, *, source_root: Optional[Path] = None) -> dict:
    """Prepare a bounded attempt without starting a process or accessing the network."""
    project, run, base = _context(project, run_id, purpose)
    if not all(isinstance(item, dict) for item in (config, bindings, task)):
        raise ResearchFlowExecutionError("config, bindings and task must be objects")
    # JSON round-trip prevents caller mutations after prepare.
    config, bindings, task = json.loads(json.dumps([config, bindings, task], allow_nan=False))
    timeout = _budget(config)
    static_validation = purpose == "validation" and config.get("validation_mode") == "static"
    backend = config.get("backend", "command")
    if backend not in ("opencode", "dsh-headless", "command"):
        raise ResearchFlowExecutionError("unsupported execution backend")
    if type(config.get("allow_network", False)) is not bool:
        raise ResearchFlowExecutionError("allow_network must be a boolean")
    env_names = config.get("headless_env_names", [])
    if not isinstance(env_names, list) or any(name not in MODEL_ENV for name in env_names):
        raise ResearchFlowExecutionError("headless_env_names contains unsupported model environment variables")
    source_root = Path(source_root if source_root is not None else project).absolute()
    _inside(source_root, source_root)
    if not source_root.is_dir():
        raise ResearchFlowExecutionError("authorized source_root is missing")
    _broker_scope(project, source_root)
    attempt_id = "ATT-" + uuid.uuid4().hex
    attempt = _inside(project, base / attempt_id)
    output = attempt / "output"
    workspace = attempt / "workspace"
    workspace_root = None
    reuse = config.get("reuse_workspace") if purpose == "validation" else None
    if reuse is not None:
        if not static_validation or not isinstance(reuse, dict) or not isinstance(reuse.get("path"), str) or not re.fullmatch(r"[0-9a-f]{64}", str(reuse.get("sha256", ""))):
            raise ResearchFlowExecutionError("reuse_workspace requires a static validation path and sha256")
        workspace_root = workspace_root_path(config.get("workspace_root"))
        workspace = _inside(workspace_root, Path(reuse["path"]))
        if _tree(workspace)["sha256"] != reuse["sha256"]:
            raise ResearchFlowExecutionError("reuse_workspace fingerprint drift")
    elif purpose == "validation" and config.get("workspace_root"):
        workspace_root = workspace_root_path(config["workspace_root"])
        workspace = _inside(workspace_root, workspace_root / run_id / attempt_id / "workspace")
    warnings = [BOUNDARY]
    status = "prepared"
    repository = {}
    validation = {}
    harness = {}
    data_input = None
    command = config.get("command") or []
    dsh_files = None
    if static_validation and backend == "dsh-headless" and "dsh" in config:
        if command:
            raise ResearchFlowExecutionError("choose DSH settings or a manual command")
        command, dsh_files = _dsh_launch(config["dsh"])
    if command:
        command = _argv(command)
    if reuse is not None:
        repository = {"kind": "reused", "path": str(workspace), "snapshot": _tree(workspace)}
        harness_name = config.get("harness", "harness.json")
        if not isinstance(harness_name, str):
            raise ResearchFlowExecutionError("config.harness must name a real repository JSON file")
        hint = _path(workspace, harness_name)
        if hint.is_file():
            harness = _harness(_json(hint), legacy_validation=False)
        command = []
        executable = _resolve_executable(config.get("python", "python"))
        if not executable:
            raise ResearchFlowExecutionError("python executable is unavailable for static revalidation")
        preview = []
    elif purpose == "validation":
        local = config.get("repository_path")
        remote = config.get("repository_url")
        if local and remote:
            raise ResearchFlowExecutionError("provide repository_path OR repository_url, not both")
        if local:
            raw = Path(local)
            source = _inside(source_root, raw if raw.is_absolute() else source_root / raw)
            # Avoid recursively copying a project/run into itself.
            if source == project or source in run.parents or run == source or run in source.parents or source in workspace.parents:
                raise ResearchFlowExecutionError("repository must be separate from the run/output tree")
            snapshot = _tree(source)
            repository = {"kind": "local", "path": str(source), "snapshot": snapshot}
            harness_name = config.get("harness", "harness.json")
            if not isinstance(harness_name, str):
                raise ResearchFlowExecutionError("config.harness must name a real repository JSON file")
            hint = _path(source, harness_name)
            if hint.is_file():
                harness = _harness(_json(hint), legacy_validation=not static_validation)
            # Absolute source script arguments are rebased to the working copy.
            for index, arg in enumerate(command[1:], 1):
                if Path(arg).is_absolute() and dsh_files is None:
                    relative = _inside(source, Path(arg)).relative_to(source).as_posix()
                    command[index] = "{workspace}/" + relative
        elif remote:
            repository = {"kind": "github", "url": _url(remote)}
            if static_validation:
                refresh = config.get("refresh_baseline", False)
                if type(refresh) is not bool:
                    raise ResearchFlowExecutionError("refresh_baseline must be a boolean")
                current = None if refresh else _cached_baseline(_baseline_cache(workspace_root or project, remote))
                repository["baseline"] = dict(current, mode="cached") if current else {
                    "mode": "refresh" if refresh else "download"}
            if repository.get("baseline", {}).get("mode") != "cached" and not config.get("allow_network", False):
                status = "needs_input"
                warnings.append("cloning requires explicit allow_network=true")
        else:
            status = "needs_input"
            warnings.append("provide an authorized repository_path or an explicitly sourced public GitHub repository_url")
        if not command:
            if status == "prepared":
                status = "needs_environment"
            warnings.append("provide a confirmed headless command argv; no OpenCode/dsh command shape is guessed")
    else:
        for key in ("experiment_plan_sha256", "paper_sha256"):
            if not re.fullmatch(r"[0-9a-f]{64}", str(bindings.get(key, ""))):
                raise ResearchFlowExecutionError("confirmatory bindings requires " + key)
        if not isinstance(task.get("experiment_plan"), dict) or _experiment_digest(task["experiment_plan"]) != bindings["experiment_plan_sha256"]:
            raise ResearchFlowExecutionError("experiment_plan content does not match its binding")
        previous = ingest_prepared(project, run_id, "validation")
        if not previous["verified"]:
            status = "needs_input"
            warnings.append("a fresh verified validation receipt is required")
        else:
            harness = previous["harness"]
            validated_plan = _json(_path(project, previous["paths"]["plan"]))
            workspace = _plan_workspace(project, validated_plan)
            workspace_root = validated_plan.get("workspace_root")
            validated_python = validated_plan["python"]
            if "python" not in config:
                config["python"] = validated_python
            elif _resolve_executable(config["python"]) != _resolve_executable(validated_python):
                warnings.append("environment: confirmatory python %s differs from validation python %s; "
                                "both are recorded in the receipts" % (config["python"], validated_python))
            warnings.extend(note for note in previous["warnings"] if note.startswith("environment:"))
            command = harness["experiment_command"]
            data_input = replay_data_input(harness, task["experiment_plan"], workspace, config.get("data_directory"))
            validation = {"attempt_id": previous["attempt_id"], "plan_sha256": previous["plan_sha256"],
                          "execution_sha256": previous["execution_sha256"], "code_sha256": previous["code_sha256"]}
    variables = {"workspace": str(workspace), "output_dir": str(output), "task_file": str(attempt / "task.json"),
                 "experiment_plan": str(attempt / "experiment-plan.json"), "python": config.get("python", "python")}
    executable = ""
    preview = []
    if command:
        try:
            preview = _expand(command, variables)
            executable = preview[0]
        except ResearchFlowExecutionError as exc:
            if status == "prepared":
                status = "needs_environment"
            warnings.append(str(exc))
    if reuse is not None:
        executable = _resolve_executable(config.get("python", "python"))
        if not executable:
            raise ResearchFlowExecutionError("python executable is unavailable for static revalidation")
    if repository.get("kind") == "github":
        git = _resolve_executable("git")
        repository["git"] = git
        repository["git_sha256"] = _file_hash(Path(git), allow_hardlinks=True) if git else ""
        if not git:
            status = "needs_environment" if status == "prepared" else status
            warnings.append("git executable is unavailable; no clone was attempted")
    task_payload = dict(task)
    task_payload["_execution"] = {"purpose": purpose, "workspace": str(workspace), "output_dir": str(output),
        "allow_network": config.get("allow_network", False), "timeout_seconds": timeout,
        "requirements": ("Implement the selected solution in workspace. Do not install dependencies, run experiment "
            "or validation scripts, contact experiment APIs, or produce measurements. Write workspace/harness.json "
            "with experiment_command argv, result_file relative to output_dir, methods, datasets, metrics:[{id,unit}] "
            "and supported conditions (nonempty string list; use [\"default\"] when there are no variants). "
            "experiment_command is invoked once for the whole plan. Use only {python}, {workspace}, "
            "{experiment_plan}, {output_dir} as placeholders, e.g. "
            "[\"{python}\",\"experiment.py\",\"{experiment_plan}\",\"{output_dir}\"]. "
            "The future experiment plan is a JSON object with a cells array and an integer seeds array. "
            "Each cell already selects one rq_id, method, dataset, condition, split_id, metric and unit. "
            "For each cell and each seed, the script performs that measurement and emits one row with those "
            "seven fields, seed and numeric value. It writes a JSON object with a rows array to result_file "
            "under output_dir. The plan will be provided at experiment time."
            if static_validation else "Implement the selected problem/solution only in workspace; do not install dependencies. "
            "Write workspace/harness.json with validation_command/experiment_command argv, validation_outputs, "
            "result_file, methods, datasets, metrics:[{id,unit}]. All output paths are relative to output_dir; "
            "commands may use {output_dir}/{experiment_plan}/{workspace}/{python}. Validation must produce fresh "
            "files. Experiment metrics are {rows:[{rq_id,method,dataset,condition,split_id,metric,unit,seed,value}]}; "
            "split_id may be omitted and defaults to 'default'. "
            "Use data/config already in the authorized repository; no fabricated results."), "boundary": BOUNDARY}
    if len(json.dumps(task_payload, ensure_ascii=False).encode("utf-8")) > MAX_JSON_BYTES:
        raise ResearchFlowExecutionError("task exceeds JSON size limit")
    attempt.mkdir(parents=True, exist_ok=False)
    write_json_atomic(attempt / "task.json", task_payload)
    if purpose == "confirmatory":
        write_json_atomic(attempt / "experiment-plan.json", task["experiment_plan"])
    plan = {"schema_version": SCHEMA, "purpose": purpose, "run_id": run_id, "attempt_id": attempt_id,
        "created_at": now_iso(), "status": status, "source_root": str(source_root), "backend": backend,
        "timeout_seconds": timeout, "allow_network": config.get("allow_network", False),
        "headless_env_names": env_names, "python": config.get("python", "python"),
        "bindings": bindings, "repository": repository, "validation": validation,
        "command": command, "command_preview": preview, "executable": executable,
        "executable_sha256": _file_hash(Path(executable), allow_hardlinks=True) if executable else "",
        "task_sha256": _file_hash(attempt / "task.json"), "harness": harness,
        "paths": {"plan": (attempt / "plan.json").relative_to(project).as_posix(),
                  "task": (attempt / "task.json").relative_to(project).as_posix(),
                  "workspace": str(workspace) if workspace_root else workspace.relative_to(project).as_posix(),
                  "output_dir": output.relative_to(project).as_posix(),
                  "receipt": (attempt / "receipt.json").relative_to(project).as_posix()},
        "warnings": warnings}
    if data_input:
        plan["data_input"] = data_input
        if not data_input["missing_files"] and not data_input.get("error"):
            try:
                plan["data_files"] = _replay_files(data_input)
            except (OSError, ResearchFlowExecutionError) as exc:
                data_input["error"] = str(exc)
        if data_input["missing_files"] or data_input.get("error"):
            plan["status"] = status = "needs_input"
            warnings.append(data_input.get("error") or "缺少或为空：" + "、".join(data_input["missing_files"]))
        else:
            write_json_atomic(attempt / "datasets.json", _replay_manifest(data_input))
    if workspace_root:
        plan["workspace_root"] = str(workspace_root)
    if reuse is not None:
        plan["reuse_workspace"] = True
    if static_validation:
        plan["validation_mode"] = "static"
    if dsh_files is not None:
        plan["dsh_files"] = {path: _file_hash(Path(path), allow_hardlinks=True) for path in dsh_files.values()}
    plan["plan_sha256"] = _unsigned(plan, "plan_sha256")
    if len(json.dumps(plan).encode("utf-8")) > MAX_JSON_BYTES:
        raise ResearchFlowExecutionError("execution plan exceeds JSON size limit")
    write_json_atomic(attempt / "plan.json", plan)
    write_json_atomic(base / "active-plan.json", {"attempt_id": attempt_id, "plan_sha256": plan["plan_sha256"]})
    preview_result = {"schema_version": SCHEMA, "purpose": purpose, "attempt_id": attempt_id, "status": status,
            "plan_sha256": plan["plan_sha256"], "plan_path": plan["paths"]["plan"], "timeout_seconds": timeout,
            "executable_available": bool(executable), "command_preview": preview, "warnings": warnings,
            "harness": harness, "paths": plan["paths"], "validation_mode": plan.get("validation_mode", "")}
    if data_input:
        preview_result["data_input"] = data_input
    if "baseline" in repository:
        preview_result["baseline"] = repository["baseline"]
    return preview_result


def _load(project: Path, run_id: str, purpose: str, attempt_id: str = ""):
    project, run, base = _context(project, run_id, purpose)
    pointer = {} if attempt_id else _json(_inside(project, base / "active-plan.json"))
    attempt_id = attempt_id or pointer.get("attempt_id", "")
    if not re.fullmatch(r"ATT-[0-9a-f]{32}", attempt_id):
        raise ResearchFlowExecutionError("invalid active attempt pointer")
    attempt = _inside(project, base / attempt_id)
    plan = _json(_inside(project, attempt / "plan.json"))
    if (plan.get("schema_version") != SCHEMA or plan.get("purpose") != purpose or plan.get("run_id") != run_id or
            plan.get("attempt_id") != attempt_id or plan.get("plan_sha256") != _unsigned(plan, "plan_sha256") or
            (pointer and pointer.get("plan_sha256") != plan["plan_sha256"])):
        raise ResearchFlowExecutionError("execution plan hash/identity drift")
    for key, name in (("plan", "plan.json"), ("task", "task.json"), ("receipt", "receipt.json"), ("output_dir", "output")):
        if _path(project, plan["paths"][key]) != attempt / name:
            raise ResearchFlowExecutionError("execution plan path drift")
    workspace = _plan_workspace(project, plan)
    if purpose == "validation" and not plan.get("workspace_root") and workspace != attempt / "workspace":
        raise ResearchFlowExecutionError("validation workspace path drift")
    if purpose == "confirmatory":
        validation_id = plan.get("validation", {}).get("attempt_id", "")
        if validation_id and (not re.fullmatch(r"ATT-[0-9a-f]{32}", validation_id) or
                (not plan.get("workspace_root") and workspace != run / "execution" / "validation" / validation_id / "workspace")):
            raise ResearchFlowExecutionError("confirmatory workspace must belong to the bound validation attempt")
    if _file_hash(_inside(project, attempt / "task.json")) != plan["task_sha256"]:
        raise ResearchFlowExecutionError("task hash drift")
    _budget(plan)
    return project, attempt, plan


def _dependencies(project: Path, attempt: Path, plan: dict, *, ingest: bool = False) -> None:
    if plan["purpose"] == "validation" and ingest:
        if plan["repository"].get("kind") not in ("reused", "local", "github"):
            raise ResearchFlowExecutionError("repository input is missing")
    elif plan["purpose"] == "validation":
        source_root = Path(plan["source_root"])
        _broker_scope(project, source_root)
        repo = plan["repository"]
        if repo.get("kind") == "reused":
            source = _inside(Path(plan["workspace_root"]), Path(repo["path"]))
            if _tree(source) != repo["snapshot"]:
                raise ResearchFlowExecutionError("reused workspace drift after prepare")
        elif repo.get("kind") == "local":
            source = _inside(source_root, Path(repo["path"]))
            if _tree(source) != repo["snapshot"]:
                raise ResearchFlowExecutionError("source repository drift after prepare")
        elif repo.get("kind") == "github":
            _url(repo["url"])
            if repo.get("baseline", {}).get("mode") != "cached" and not plan["allow_network"]:
                raise ResearchFlowExecutionError("clone requires explicit network authorization")
            if not repo.get("git") or not Path(repo["git"]).is_file():
                raise ResearchFlowExecutionError("git executable is unavailable")
        else:
            raise ResearchFlowExecutionError("repository input is missing")
    else:
        bound = plan["validation"]
        validation = _ingest(project, plan["run_id"], "validation", bound.get("attempt_id", ""))
        if not validation["verified"] or validation["paths"]["workspace"] != plan["paths"]["workspace"] or any(validation[key] != bound[key] for key in
                ("plan_sha256", "execution_sha256", "code_sha256")):
            raise ResearchFlowExecutionError("verified validation/code dependency drift")
        experimental = _json(_inside(project, attempt / "experiment-plan.json"))
        if _experiment_digest(experimental) != plan["bindings"]["experiment_plan_sha256"]:
            raise ResearchFlowExecutionError("experiment plan drift")
        data_input = plan.get("data_input")
        if data_input:
            if _json(attempt / "datasets.json") != _replay_manifest(data_input):
                raise ResearchFlowExecutionError("实验数据清单已变化，请重新准备计划")
            if _replay_files(data_input) != plan["data_files"]:
                raise ResearchFlowExecutionError("实验数据已变化，请重新准备计划")
    if not ingest and (not plan["executable"] or not Path(plan["executable"]).is_file()):
        raise ResearchFlowExecutionError("executable is unavailable")


def _environment_record() -> dict:
    """Describe the broker host for reproduction notes; never used as a gate."""
    return {"platform": platform.platform(), "system": platform.system(), "machine": platform.machine(),
            "broker_python": platform.python_version()}


def _environment_notes(receipt: dict, harness: dict, variables: dict, keys) -> List[str]:
    notes = []
    for key in keys:
        recorded = receipt.get("harness_executables", {}).get(key, {})
        try:
            current = _expand(harness[key], variables)[0]
            digest = _file_hash(Path(current), allow_hardlinks=True)
        except (OSError, ValueError, KeyError) as exc:
            notes.append("environment: %s interpreter unavailable on this host (%s); recorded %s" %
                         (key, exc, recorded.get("path", "")))
            continue
        if current != recorded.get("path") or digest != recorded.get("sha256"):
            notes.append("environment: %s interpreter differs from the recorded run (recorded %s, current %s)" %
                         (key, recorded.get("path", ""), current))
    recorded_platform = receipt.get("environment", {}).get("platform")
    if recorded_platform and recorded_platform != platform.platform():
        notes.append("environment: host platform differs (recorded %s, current %s)" %
                     (recorded_platform, platform.platform()))
    return notes


def _environment(plan: dict, headless: bool):
    env = {name: os.environ[name] for name in BASE_ENV if name in os.environ}
    env.update({"PYTHONDONTWRITEBYTECODE": "1", "PYTHONNOUSERSITE": "1", "PYTHONIOENCODING": "utf-8",
                "RESEARCH_FLOW_ALLOW_NETWORK": "1" if plan["allow_network"] else "0"})
    secrets = []
    if headless:
        for name in plan["headless_env_names"]:
            if name in os.environ:
                env[name] = os.environ[name]
                secrets.append(os.environ[name])
    return env, secrets


def _kill(process):
    if os.name == "nt":
        taskkill = Path(os.environ.get("SYSTEMROOT", "C:/Windows")) / "System32" / "taskkill.exe"
        try:
            subprocess.run([str(taskkill), "/F", "/T", "/PID", str(process.pid)], stdout=subprocess.DEVNULL,
                           stderr=subprocess.DEVNULL, timeout=10, shell=False)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass


def _command(argv: list, cwd: Path, attempt: Path, label: str, deadline: float, env: dict, secrets: list,
             stdin_path: Optional[Path] = None) -> dict:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise ResearchFlowExecutionError("execution time budget exhausted")
    kwargs = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    started = time.monotonic()
    executable_sha256 = _file_hash(Path(argv[0]), allow_hardlinks=True)
    with open(stdin_path or os.devnull, "rb") as task_input:
        process = subprocess.Popen(_argv(argv), cwd=str(cwd), env=env, stdin=task_input,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False, **kwargs)
    buffers = [bytearray(), bytearray()]
    counts = [0, 0]
    def drain(stream, index):
        try:
            for chunk in iter(lambda: stream.read(8192), b""):
                counts[index] += len(chunk)
                buffers[index].extend(chunk[:max(0, MAX_LOG_BYTES - len(buffers[index]))])
        finally:
            stream.close()
    threads = [threading.Thread(target=drain, args=(stream, index), daemon=True)
               for index, stream in enumerate((process.stdout, process.stderr))]
    for thread in threads:
        thread.start()
    status = "completed"
    try:
        process.wait(timeout=remaining)
    except subprocess.TimeoutExpired:
        status = "timeout"
        _kill(process)
        process.wait(timeout=10)
    for thread in threads:
        thread.join(timeout=1)
    if any(thread.is_alive() for thread in threads):
        _kill(process)
        for thread in threads:
            thread.join(timeout=2)
        status = "failed"
    logs = {}
    for index, name in enumerate(("stdout", "stderr")):
        text = buffers[index].decode("utf-8", errors="replace")
        for secret in secrets:
            if secret:
                text = text.replace(secret, "[REDACTED]")
                if counts[index] > MAX_LOG_BYTES:
                    for size in range(min(len(secret) - 1, len(text)), 0, -1):
                        if text.endswith(secret[:size]):
                            text = text[:-size] + "[REDACTED]"
                            break
        path = _inside(attempt, attempt / (label + "." + name + ".log"))
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        logs[name] = {"path": path.name, "sha256": _file_hash(path), "truncated": counts[index] > MAX_LOG_BYTES}
    if status == "completed" and process.returncode != 0:
        status = "failed"
    return {"label": label, "argv": argv, "executable_sha256": executable_sha256,
            "status": status, "returncode": process.returncode,
            "duration_seconds": round(time.monotonic() - started, 3), "logs": logs}


def _copy(source: Path, target: Path, snapshot: dict) -> None:
    target.mkdir(exist_ok=False)
    for relative in snapshot["files"]:
        src, dst = _path(source, relative), _path(target, relative)
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(src), str(dst))
    if _tree(target) != snapshot or _tree(source) != snapshot:
        raise ResearchFlowExecutionError("source/copy changed during snapshot")


def _github_zip_candidates(repo_url):
    parsed = urlsplit(repo_url)
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2:
        raise ResearchFlowExecutionError("GitHub repository URL must contain owner and repo")
    owner, repo = parts
    if repo.endswith(".git"):
        repo = repo[:-4]
    for branch in ("main", "master"):
        yield branch, "https://codeload.github.com/%s/%s/zip/refs/heads/%s" % (owner, repo, branch)


def _extract_github_zip(repo_url, workspace, attempt):
    temporary = _inside(attempt, attempt / "github-zip")
    temporary.mkdir(exist_ok=False)
    last_error = None
    for branch, zip_url in _github_zip_candidates(repo_url):
        try:
            request = Request(zip_url, headers={"User-Agent": "research-agent-workflow"})
            with urlopen(request, timeout=60) as response:
                payload = response.read(MAX_FILE_BYTES + 1)
            if len(payload) > MAX_FILE_BYTES:
                raise ResearchFlowExecutionError("GitHub ZIP archive exceeds the workflow size limit")
            with zipfile.ZipFile(io.BytesIO(payload)) as archive:
                for info in archive.infolist():
                    relative = PurePosixPath(info.filename)
                    if relative.is_absolute() or ".." in relative.parts:
                        raise ResearchFlowExecutionError("GitHub ZIP contains an unsafe path")
                archive.extractall(temporary)
            roots = [path for path in temporary.iterdir() if path.is_dir()]
            if len(roots) != 1:
                raise ResearchFlowExecutionError("GitHub ZIP must contain one top-level repository directory")
            workspace.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(str(roots[0]), str(workspace), ignore=shutil.ignore_patterns(".git"))
            write_json_atomic(attempt / "github-download.json", {
                "mode": "codeload_zip", "repository_url": repo_url, "branch": branch,
                "zip_url": zip_url, "bytes": len(payload), "sha256": hashlib.sha256(payload).hexdigest(),
            })
            return branch
        except Exception as exc:
            last_error = exc
            for child in list(temporary.iterdir()):
                if child.is_dir():
                    shutil.rmtree(child)
                else:
                    child.unlink()
    raise ResearchFlowExecutionError("Git clone and codeload ZIP fallback failed: %s" % last_error)


def _checkout_github(project, attempt, plan, workspace, run_git):
    repo = plan["repository"]
    baseline = repo.get("baseline")
    if baseline is None:
        try:
            run_git(["-c", "protocol.https.allow=always", "clone", "--depth", "1", "--",
                     repo["url"], str(workspace)], "clone")
            return "", _tree(workspace)["sha256"], "git"
        except ResearchFlowExecutionError:
            if plan.get("allow_network") is not True:
                raise
            branch = _extract_github_zip(repo["url"], workspace, attempt)
            return "", _tree(workspace)["sha256"], "codeload_zip:" + branch
    root = Path(plan["workspace_root"]) if plan.get("workspace_root") else project
    cache = _baseline_cache(root, repo["url"])
    cached = baseline["mode"] == "cached"
    if cached:
        source = _inside(cache, cache / baseline["id"])
        commit = baseline["commit"]
        if not (source / "HEAD").is_file():
            raise ResearchFlowExecutionError("prepared baseline cache is missing; generate a new plan")
    else:
        cache.mkdir(parents=True, exist_ok=True)
        source = _inside(cache, cache / plan["attempt_id"])
        try:
            run_git(["-c", "protocol.https.allow=always", "clone", "--bare", "--depth", "1", "--",
                     repo["url"], str(source)], "clone")
            run_git(["--git-dir", str(source), "rev-parse", "--verify", "HEAD"], "baseline-revision")
            commit = (attempt / "baseline-revision.stdout.log").read_text(encoding="utf-8").strip()
            if not re.fullmatch(r"[0-9a-f]{40}", commit):
                raise ResearchFlowExecutionError("Git baseline has no valid HEAD commit")
        except ResearchFlowExecutionError:
            if plan.get("allow_network") is not True:
                raise
            branch = _extract_github_zip(repo["url"], workspace, attempt)
            return "", _tree(workspace)["sha256"], "codeload_zip:" + branch
    run_git(["-c", "protocol.file.allow=always", "clone", "--no-hardlinks", "--no-checkout", "--",
             str(source), str(workspace)], "baseline-copy")
    run_git(["-C", str(workspace), "checkout", "--detach", commit], "baseline-checkout")
    run_git(["-C", str(workspace), "remote", "set-url", "origin", repo["url"]], "baseline-origin")
    snapshot = _tree(workspace)["sha256"]
    if not cached:
        write_json_atomic(cache / "current.json", {"id": plan["attempt_id"], "commit": commit})
    return commit, snapshot, "git"


def execute_prepared(project: Path, run_id: str, purpose: str, plan_sha256: str,
                     *, allow_execute: bool = False) -> dict:
    if allow_execute is not True:
        raise ResearchFlowExecutionError("execution requires explicit --allow-execute")
    project, attempt, plan = _load(project, run_id, purpose)
    if plan["plan_sha256"] != plan_sha256:
        raise ResearchFlowExecutionError("execution authorization hash mismatch")
    if (purpose == "validation" and plan.get("validation_mode") != "static"
            and _inside(project, run_dir(project, run_id) / "research-session.json").is_file()):
        raise ResearchFlowExecutionError("prepare a new static validation plan for this research session")
    # Exclusive durable marker prevents retries from reusing outputs, including crashes.
    marker = _inside(project, attempt / "started.json")
    try:
        with marker.open("x", encoding="utf-8") as handle:
            json.dump({"plan_sha256": plan_sha256, "started_at": now_iso()}, handle)
    except FileExistsError:
        raise ResearchFlowExecutionError("attempt already started; prepare a new attempt, never reuse its outputs")
    receipt = {"schema_version": SCHEMA, "purpose": purpose, "attempt_id": plan["attempt_id"],
               "plan_sha256": plan_sha256, "bindings": plan["bindings"], "verified": False,
               "status": "failed", "started_at": now_iso(), "commands": [], "outputs": {},
               "code_sha256": "", "harness": {}, "warnings": list(plan["warnings"]), "boundary": BOUNDARY,
               "environment": _environment_record()}
    try:
        if plan["status"] != "prepared":
            raise ResearchFlowExecutionError(plan["status"] + ": " + "; ".join(plan["warnings"]))
        _dependencies(project, attempt, plan)
        workspace = _plan_workspace(project, plan)
        output = _path(project, plan["paths"]["output_dir"])
        if output.exists():
            raise ResearchFlowExecutionError("stale output directory already exists; prepare a new attempt")
        deadline = time.monotonic() + plan["timeout_seconds"]
        env, _ = _environment(plan, False)
        variables = {"workspace": str(workspace), "output_dir": str(output), "task_file": str(attempt / "task.json"),
                     "experiment_plan": str(attempt / "experiment-plan.json"), "python": plan["python"]}
        def run_command(argv, label, cwd, headless=False, override_env=None):
            command_env, secrets = _environment(plan, headless)
            if label == "confirmatory" and plan.get("data_input"):
                command_env["SHADOWFPR_DATASETS_MANIFEST"] = str(attempt / "datasets.json")
            command_env.update({"RESEARCH_FLOW_TASK_FILE": str(attempt / "task.json"),
                                "RESEARCH_FLOW_WORKSPACE": str(workspace),
                                "RESEARCH_FLOW_OUTPUT_DIR": str(attempt / "coding-output" if headless else output),
                                "RESEARCH_FLOW_EXPERIMENT_PLAN": str(attempt / "experiment-plan.json")})
            stdin_path = None
            if headless and "dsh_files" in plan:
                for path, digest in plan["dsh_files"].items():
                    if _file_hash(Path(path), allow_hardlinks=True) != digest:
                        raise ResearchFlowExecutionError("DSH entry or overlay changed; prepare again")
                stdin_path = attempt / "task.json"
            elif override_env is None:
                _command_paths(argv, workspace, attempt)
            if label in ("headless", "confirmatory") and argv[0] != plan["executable"]:
                raise ResearchFlowExecutionError("executable resolution drift after prepare")
            record = _command(argv, cwd, attempt, label, deadline, override_env or command_env, secrets, stdin_path)
            receipt["commands"].append(record)
            if record["status"] != "completed":
                receipt["status"] = record["status"]
                raise ResearchFlowExecutionError(label + " command " + record["status"])
        static_validation = purpose == "validation" and plan.get("validation_mode") == "static"
        if purpose == "validation" and plan.get("reuse_workspace"):
            receipt["source_snapshot_sha256"] = plan["repository"]["snapshot"]["sha256"]
            receipt["reused_workspace"] = True
        elif purpose == "validation":
            repo = plan["repository"]
            if plan.get("workspace_root"):
                workspace.parent.mkdir(parents=True, exist_ok=False)
            if repo["kind"] == "local":
                _copy(Path(repo["path"]), workspace, repo["snapshot"])
                receipt["source_snapshot_sha256"] = repo["snapshot"]["sha256"]
            else:
                # Disable interactive credentials, global config, helpers and hooks.
                clone_env = dict(env, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
                                 GIT_TERMINAL_PROMPT="0", GCM_INTERACTIVE="never")
                def run_git(args, label):
                    run_command([repo["git"], "-c", "credential.helper=", "-c", "core.hooksPath=" + os.devnull,
                                 "-c", "http.followRedirects=false", "-c", "protocol.allow=never", *args],
                                label, attempt, override_env=clone_env)
                commit, snapshot, download_mode = _checkout_github(project, attempt, plan, workspace, run_git)
                if commit:
                    receipt["baseline_commit"] = commit
                if download_mode != "git":
                    receipt["repository_download"] = {"mode": download_mode}
                receipt["source_snapshot_sha256"] = snapshot
            # Coding output is separate from actual verifier output, so a coding
            # agent cannot pre-populate the files later accepted as validation.
            coding_output = _inside(project, attempt / "coding-output")
            coding_output.mkdir(exist_ok=False)
            coding_vars = dict(variables, output_dir=str(coding_output))
            run_command(_expand(plan["command"], coding_vars), "headless", workspace, True)
        harness = _harness(_json(_path(workspace, "harness.json")),
                           legacy_validation=purpose == "validation" and not static_validation)
        receipt["harness"] = harness
        if plan.get("data_input"):
            data_input = plan["data_input"]
            receipt["data_readiness"] = {
                "files_present": True, "ready": False, "validation_status": "not_checked",
                "missing_dataset_ids": [], "experiment_executed": False,
                "impact": "已绑定本次实验的数据文件，内容由实验程序校验",
                "datasets": [dict(data_input, path=data_input["directory"], present=True, status="present_unvalidated")]}
        else:
            receipt["data_readiness"] = _data_readiness(workspace, harness)
        receipt["harness_executables"] = {}
        for command_key in _harness_command_keys(plan):
            resolved_command = _expand(harness[command_key], variables)
            _command_paths(resolved_command, workspace, attempt)
            receipt["harness_executables"][command_key] = {
                "path": resolved_command[0], "sha256": _file_hash(Path(resolved_command[0]), allow_hardlinks=True)}
        before = _tree(workspace)
        receipt["code_sha256"] = before["sha256"]
        if purpose == "confirmatory" and before["sha256"] != plan["validation"]["code_sha256"]:
            raise ResearchFlowExecutionError("code drift before confirmatory execution")
        if purpose == "confirmatory" and isinstance(harness.get("data_contracts"), dict):
            validation = _validate_data_contract(workspace, harness)
            receipt["data_validation"] = validation
            by_dataset = {row["dataset_id"]: row for row in validation["datasets"]}
            for dataset in receipt["data_readiness"]["datasets"]:
                checked = by_dataset.get(dataset["dataset_id"], {})
                dataset["validation_status"] = "passed" if checked.get("status") == "validated" else "failed"
                if dataset["validation_status"] == "passed":
                    dataset["status"] = "validated"
            receipt["data_readiness"]["ready"] = validation["ok"]
            receipt["data_readiness"]["validation_status"] = validation["status"]
            receipt["data_readiness"]["impact"] = "data contract validated before confirmatory execution" if validation["ok"] else "data contract validation failed"
            if not validation["ok"]:
                raise ResearchFlowExecutionError("data contract validation failed: " + "; ".join(validation["errors"]))
        # Output must still be absent after coding; any pre-generated result fails.
        if output.exists():
            raise ResearchFlowExecutionError("output existed before actual validation/experiment")
        output.mkdir(exist_ok=False)
        if static_validation:
            argv = _expand(harness["experiment_command"], variables)
            scripts = _check_python_entries(argv, workspace)
            write_json_atomic(output / "static-check.json", {"experiment_entry_checked": True,
                              "python_scripts_compiled": scripts, "experiment_executed": False,
                              "data_readiness": receipt["data_readiness"]})
        else:
            key = "validation_command" if purpose == "validation" else "experiment_command"
            run_command(_expand(harness[key], variables), purpose, workspace)
            if plan.get("data_input"):
                receipt["data_readiness"].update(ready=True, validation_status="passed", experiment_executed=True,
                                                 impact="实验程序已读取绑定的数据文件")
        if _tree(workspace) != before:
            raise ResearchFlowExecutionError("workspace code/data/harness drift during execution")
        expected = (["static-check.json"] if static_validation else
                    harness["validation_outputs"] if purpose == "validation" else [harness["result_file"]])
        for relative in expected:
            artifact = _path(output, relative)
            if not artifact.is_file():
                raise ResearchFlowExecutionError("missing fresh output: " + relative)
        # Fingerprint ALL emitted artifacts, never silently ignore an extra file.
        output_snapshot = _tree(output, exclude_caches=False)
        receipt["outputs"] = output_snapshot["files"]
        if purpose == "confirmatory":
            task = _json(attempt / "task.json")
            _metrics(_path(output, harness["result_file"]), task.get("experiment_plan"), harness)
        _load(project, run_id, purpose, plan["attempt_id"])
        _dependencies(project, attempt, plan)
        receipt["status"] = "verified"
        receipt["verified"] = True
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        receipt["warnings"].append(str(exc))
    receipt["finished_at"] = now_iso()
    receipt["execution_sha256"] = _unsigned(receipt, "execution_sha256")
    write_json_atomic(_inside(project, attempt / "receipt.json"), receipt)
    return _ingest(project, run_id, purpose, plan["attempt_id"])


def execution_failure(attempt, receipt):
    for command in reversed(receipt.get("commands", [])):
        if command.get("status") == "completed":
            continue
        for stream in ("stderr", "stdout"):
            log = command.get("logs", {}).get(stream, {})
            if not log.get("path"):
                continue
            path = _path(attempt, log["path"])
            if path.is_file() and path.name == command["label"] + "." + stream + ".log":
                lines = path.read_text(encoding="utf-8").strip().splitlines()
                if lines:
                    return "%s（退出码 %s）：%s" % (path.name, command["returncode"], lines[-1][:1200])
    return (receipt.get("warnings") or ["执行未通过验证，请检查当前计划"])[-1]


def _ingest(project: Path, run_id: str, purpose: str, attempt_id: str = "", *, verified_workspace=None) -> dict:
    result = {"verified": False, "purpose": purpose, "plan_sha256": "", "bindings": {}, "code_sha256": "",
              "execution_sha256": "", "metrics": {"rows": []}, "harness": {}, "status": "missing",
              "warnings": [], "paths": {}, "schema_version": SCHEMA, "attempt_id": attempt_id}
    try:
        project, attempt, plan = _load(project, run_id, purpose, attempt_id)
        result.update({"plan_sha256": plan["plan_sha256"], "bindings": plan["bindings"], "paths": plan["paths"],
                       "attempt_id": plan["attempt_id"], "status": plan["status"]})
        static_validation = purpose == "validation" and plan.get("validation_mode") == "static"
        if static_validation:
            result["validation_mode"] = "static"
        path = _path(project, plan["paths"]["receipt"])
        if not path.is_file():
            result["warnings"] = ["no execution receipt; this attempt has not completed"]
            return result
        receipt = _json(path)
        execution_sha256 = _unsigned(receipt, "execution_sha256")
        result["execution_sha256"] = execution_sha256
        if (receipt.get("execution_sha256") != execution_sha256 or receipt.get("plan_sha256") != plan["plan_sha256"] or
                receipt.get("bindings") != plan["bindings"] or receipt.get("attempt_id") != plan["attempt_id"] or
                receipt.get("purpose") != purpose or receipt.get("schema_version") != SCHEMA):
            raise ResearchFlowExecutionError("receipt hash/identity drift")
        result.update({"status": receipt["status"], "warnings": receipt["warnings"], "code_sha256": receipt["code_sha256"]})
        result["data_readiness"] = receipt.get("data_readiness", {})
        if "data_validation" in receipt:
            result["data_validation"] = receipt["data_validation"]
        if receipt.get("reused_workspace"):
            result["reused_workspace"] = True
        if "baseline_commit" in receipt:
            result["baseline_commit"] = receipt["baseline_commit"]
        if not receipt["verified"] or receipt["status"] != "verified":
            result["error"] = execution_failure(attempt, receipt)
            return result
        _dependencies(project, attempt, plan, ingest=True)
        workspace = _plan_workspace(project, plan)
        output = _path(project, plan["paths"]["output_dir"])
        workspace_snapshot = _tree(workspace)
        if workspace_snapshot["sha256"] != receipt["code_sha256"]:
            raise ResearchFlowExecutionError("workspace code/data fingerprint drift")
        harness = _harness(_json(_path(workspace, "harness.json")),
                           legacy_validation=purpose == "validation" and not static_validation)
        if harness != receipt["harness"] or _tree(output, exclude_caches=False)["files"] != receipt["outputs"]:
            raise ResearchFlowExecutionError("harness/output hash drift")
        variables = {"workspace": str(workspace), "output_dir": str(output), "task_file": str(attempt / "task.json"),
                     "experiment_plan": str(attempt / "experiment-plan.json"), "python": plan["python"]}
        keys = _harness_command_keys(plan)
        if any(key not in receipt.get("harness_executables", {}) for key in keys):
            raise ResearchFlowExecutionError("missing harness interpreter record")
        result["environment"] = {"recorded": receipt.get("environment", {}),
                                 "harness_executables": receipt["harness_executables"],
                                 "commands": [{"label": row["label"], "path": row["argv"][0],
                                               "sha256": row["executable_sha256"]} for row in receipt["commands"]]}
        environment_notes = _environment_notes(receipt, harness, variables, keys)
        labels = [row["label"] for row in receipt["commands"]]
        required = ([] if plan.get("reuse_workspace") else ["headless"] if static_validation else
                    ["headless", "validation"] if purpose == "validation" else ["confirmatory"])
        if labels[-len(required):] != required:
            raise ResearchFlowExecutionError("missing actual command receipts")
        for command in receipt["commands"]:
            if command["status"] != "completed" or command["returncode"] != 0:
                raise ResearchFlowExecutionError("command receipt was not successful")
            for log in command["logs"].values():
                if _file_hash(_path(attempt, log["path"])) != log["sha256"]:
                    raise ResearchFlowExecutionError("execution log hash drift")
        expected = (["static-check.json"] if static_validation else
                    harness["validation_outputs"] if purpose == "validation" else [harness["result_file"]])
        if any(relative not in receipt["outputs"] for relative in expected):
            raise ResearchFlowExecutionError("required outputs absent from receipt")
        result["harness"] = harness
        if static_validation:
            result["static_checks"] = _json(_path(output, "static-check.json"))
        if purpose == "confirmatory":
            task = _json(attempt / "task.json")
            result["metrics"] = _metrics(_path(output, harness["result_file"]), task.get("experiment_plan"), harness)
        if verified_workspace is not None:
            verified_workspace.update(root=workspace, snapshot=workspace_snapshot, repository=plan["repository"])
        result["warnings"] = list(result["warnings"]) + environment_notes
        result["verified"] = True
    except (OSError, ValueError, KeyError, TypeError) as exc:
        result["status"] = "invalid"
        result["warnings"] = list(result["warnings"]) + [str(exc)]
    return result


def ingest_prepared(project: Path, run_id: str, purpose: str, *, verified_workspace=None) -> dict:
    """Revalidate the attempt and optionally supply the in-process verified file inventory."""
    return _ingest(project, run_id, purpose, verified_workspace=verified_workspace)
