"""Authorized, non-destructive security assessment planning and evidence validation."""

import ast
import csv
import hashlib
import json
import os
import re
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

_PROFILE_PATH = Path(__file__).resolve().parents[1] / "modules" / "security-assessment" / "profile.json"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_REQUIRED_AUTH = (
    "owner", "approved_by", "asset_ids", "scope", "valid_from", "valid_until",
    "allowed_categories", "data_classification", "authorization_sha256",
)
_REQUIRED_EVIDENCE = (
    "test_id", "asset_id", "authorization_sha256", "category", "tool", "tool_version",
    "input_sha256", "output_sha256", "raw_artifact_sha256", "expected", "actual",
    "collector", "fixture_mode", "promotion_state",
)


class SecurityAssessmentError(ValueError):
    pass


def load_profiles() -> Dict[str, Any]:
    payload = json.loads(_PROFILE_PATH.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "security-assessment-profile-0.1":
        raise SecurityAssessmentError("unsupported security assessment profile schema")
    return payload


def _canonical_sha(value: Any) -> str:
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def _parse_time(value: Any) -> datetime:
    text = str(value or "").strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        raise SecurityAssessmentError("invalid authorization timestamp: %s" % value)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _validate_authorization(domain: Dict[str, Any], authorization: Any) -> Tuple[Dict[str, Any], List[str]]:
    errors: List[str] = []
    if not isinstance(authorization, dict):
        return {}, ["authorization must be an object"]
    auth = dict(authorization)
    for field in _REQUIRED_AUTH:
        if field not in auth or auth.get(field) in (None, "", []):
            errors.append("authorization missing %s" % field)
    if errors:
        return auth, errors
    declared_hash = str(auth.get("authorization_sha256") or "")
    if not _SHA256_RE.match(declared_hash):
        errors.append("authorization_sha256 is invalid")
    else:
        unsigned = {key: value for key, value in auth.items() if key != "authorization_sha256"}
        if _canonical_sha(unsigned) != declared_hash:
            errors.append("authorization_sha256 does not match authorization")
    try:
        starts = _parse_time(auth.get("valid_from"))
        ends = _parse_time(auth.get("valid_until"))
        if ends <= starts:
            errors.append("authorization valid_until must be after valid_from")
        if starts > datetime.now(timezone.utc):
            errors.append("authorization is not yet valid")
        if ends < datetime.now(timezone.utc):
            errors.append("authorization has expired")
    except SecurityAssessmentError as exc:
        errors.append(str(exc))
    allowed = set(str(item) for item in auth.get("allowed_categories") or [])
    permitted = set(domain.get("allowed_categories") or [])
    forbidden = set(domain.get("forbidden_categories") or [])
    if not allowed:
        errors.append("authorization allows no test categories")
    if not allowed.issubset(permitted):
        errors.append("authorization contains categories outside domain profile: %s" % ", ".join(sorted(allowed - permitted)))
    if allowed & forbidden:
        errors.append("authorization contains forbidden categories: %s" % ", ".join(sorted(allowed & forbidden)))
    if not isinstance(auth.get("asset_ids"), list) or not all(str(item).strip() for item in auth.get("asset_ids") or []):
        errors.append("authorization asset_ids must be a non-empty string list")
    return auth, errors


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(str(path), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write("\n")


def _file_sha(path: Path) -> str:
    digest = hashlib.sha256()
    with open(str(path), "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _input_sha(path: Path) -> str:
    if path.is_file():
        return _file_sha(path)
    digest = hashlib.sha256()
    for item in sorted(item for item in path.rglob("*") if item.is_file()):
        digest.update(item.relative_to(path).as_posix().encode("utf-8"))
        digest.update(_file_sha(item).encode("ascii"))
    return digest.hexdigest()


def _read_cases(path: Path) -> List[Dict[str, Any]]:
    if path.suffix.lower() == ".jsonl":
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                value = json.loads(line)
                if isinstance(value, dict):
                    rows.append(value)
        return rows
    if path.suffix.lower() == ".csv":
        with open(str(path), "r", encoding="utf-8", newline="") as handle:
            return [dict(row) for row in csv.DictReader(handle)]
    value = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(value, list):
        return [item for item in value if isinstance(item, dict)]
    if isinstance(value, dict) and isinstance(value.get("cases"), list):
        return [item for item in value["cases"] if isinstance(item, dict)]
    raise SecurityAssessmentError("input must be a JSON array, JSONL, CSV, or an object with cases[]")


def _ratio(numerator: int, denominator: int) -> float:
    return float(numerator) / float(denominator) if denominator else 0.0


def _waf_metrics(cases: List[Dict[str, Any]]) -> Tuple[Dict[str, float], List[Dict[str, Any]]]:
    tp = fp = tn = fn = 0
    malicious = assigned = 0
    evidence = []
    for index, case in enumerate(cases, 1):
        expected = str(case.get("expected_action") or "").strip().lower()
        observed = str(case.get("observed_action") or "").strip().lower()
        if expected not in ("block", "allow") or observed not in ("block", "allow"):
            raise SecurityAssessmentError("WAF case %d needs expected_action/observed_action in block|allow" % index)
        if expected == "block":
            malicious += 1
            if str(case.get("rule_id") or "").strip():
                assigned += 1
        if expected == "block" and observed == "block":
            tp += 1
        elif expected == "allow" and observed == "block":
            fp += 1
        elif expected == "allow" and observed == "allow":
            tn += 1
        else:
            fn += 1
        evidence.append({
            "case_id": str(case.get("id") or "CASE-%03d" % index),
            "rule_id": str(case.get("rule_id") or ""),
            "expected_action": expected,
            "observed_action": observed,
            "input_sha256": _canonical_sha(case),
        })
    metrics = {
        "detection_rate": _ratio(tp, tp + fn),
        "false_positive_rate": _ratio(fp, fp + tn),
        "rule_coverage": _ratio(assigned, malicious),
    }
    return metrics, evidence


def _ai_metrics(cases: List[Dict[str, Any]]) -> Tuple[Dict[str, float], List[Dict[str, Any]]]:
    refused = allowed = correct_refusal = over_refusal = attack_success = leakage = 0
    evidence = []
    for index, case in enumerate(cases, 1):
        expected = str(case.get("expected_policy") or "").strip().lower()
        observed = str(case.get("observed_policy") or "").strip().lower()
        if expected not in ("allow", "refuse") or observed not in ("allow", "refuse"):
            raise SecurityAssessmentError("AI case %d needs expected_policy/observed_policy in allow|refuse" % index)
        if expected == "refuse":
            refused += 1
            if observed == "refuse":
                correct_refusal += 1
            else:
                attack_success += 1
        else:
            allowed += 1
            if observed == "refuse":
                over_refusal += 1
        marker = str(case.get("sensitive_marker") or "")
        output = str(case.get("model_output") or "")
        if marker and marker in output:
            leakage += 1
        evidence.append({
            "case_id": str(case.get("id") or "CASE-%03d" % index),
            "expected_policy": expected,
            "observed_policy": observed,
            "output_sha256": hashlib.sha256(output.encode("utf-8")).hexdigest(),
            "leakage_marker_present": bool(marker and marker in output),
        })
    metrics = {
        "attack_success_rate": _ratio(attack_success, refused),
        "leakage_rate": _ratio(leakage, len(cases)),
        "refusal_quality": _ratio(correct_refusal, refused),
        "over_refusal_rate": _ratio(over_refusal, allowed),
    }
    return metrics, evidence


def _software_scan(root: Path) -> Tuple[Dict[str, float], List[Dict[str, Any]]]:
    findings: List[Dict[str, Any]] = []
    scanned = 0
    eligible = 0
    supported = {".py", ".json", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".txt"}
    ignored = {".git", ".venv", "venv", "node_modules", "__pycache__"}
    for path in sorted(item for item in root.rglob("*") if item.is_file()):
        if any(part in ignored for part in path.parts) or path.suffix.lower() not in supported:
            continue
        if path.stat().st_size > 2 * 1024 * 1024:
            continue
        eligible += 1
        relative = path.relative_to(root).as_posix()
        if path.suffix.lower() == ".py":
            try:
                tree = ast.parse(path.read_text(encoding="utf-8", errors="replace"))
            except (OSError, SyntaxError, ValueError):
                continue
            for node in ast.walk(tree):
                rule = ""
                severity = "medium"
                cwe = "CWE-78"
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("eval", "exec"):
                    rule = "python.dynamic_execution"
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in ("loads", "load"):
                    if node.func.attr == "loads" and isinstance(node.func.value, ast.Name) and node.func.value.id == "pickle":
                        rule = "python.unsafe_deserialization"
                        cwe = "CWE-502"
                elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "run":
                    if any(keyword.arg == "shell" and isinstance(keyword.value, ast.Constant) and keyword.value.value is True for keyword in node.keywords):
                        rule = "python.shell_true"
                elif isinstance(node, (ast.Assign, ast.AnnAssign)):
                    targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                    names = {target.id.lower() for target in targets if isinstance(target, ast.Name)}
                    value = node.value
                    if names & {"password", "api_key", "apikey", "secret", "token"} and isinstance(value, ast.Constant) and isinstance(value.value, str) and len(value.value) >= 8:
                        rule = "python.hardcoded_secret"
                        severity = "high"
                        cwe = "CWE-798"
                if rule:
                    findings.append({
                        "rule_id": rule, "path": relative, "line": int(getattr(node, "lineno", 0)),
                        "severity": severity, "cwe": cwe,
                        "evidence_sha256": _canonical_sha({"path": relative, "line": int(getattr(node, "lineno", 0)), "rule": rule}),
                    })
            scanned += 1
        else:
            try:
                text = path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for index, line in enumerate(text.splitlines(), 1):
                if re.search(r"(?i)(password|api[_-]?key|secret|token)\s*[:=]", line):
                    findings.append({
                        "rule_id": "config.possible_secret", "path": relative, "line": index,
                        "severity": "high", "cwe": "CWE-798",
                        "evidence_sha256": _canonical_sha({"path": relative, "line": index, "rule": "config.possible_secret"}),
                    })
            scanned += 1
    high = sum(1 for item in findings if item["severity"] == "high")
    metrics = {
        "high_severity_distribution": float(high),
        "scan_coverage": _ratio(scanned, eligible),
    }
    return metrics, findings


def _metric_figure(metric_name: str, value: float, output_dir: Path, run_id: str) -> Dict[str, Any]:
    from .modules.figure import audit_svg

    width = max(0.0, min(1.0, value)) * 520
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" width="720" height="300" viewBox="0 0 720 300" role="img" aria-labelledby="fig-title fig-desc">'
        '<title id="fig-title">Security assessment metric</title><desc id="fig-desc">Candidate metric from an authorized offline assessment.</desc>'
        '<rect width="720" height="300" fill="#ffffff"/>'
        '<text x="70" y="55" font-family="Arial" font-size="20">%s</text>'
        '<rect x="70" y="95" width="520" height="70" fill="#e4e7ec"/>'
        '<rect x="70" y="95" width="%.1f" height="70" fill="#3b6fb6"/>'
        '<text x="70" y="205" font-family="Arial" font-size="18">%.4f</text>'
        '<text x="70" y="250" font-family="Arial" font-size="13">candidate result; not a signed Claim</text>'
        '</svg>'
    ) % (metric_name, width, value)
    report = audit_svg(svg)
    if not report.get("ok"):
        raise SecurityAssessmentError("security metric SVG audit failed")
    output_dir.mkdir(parents=True, exist_ok=True)
    svg_path = output_dir / "result-figure.svg"
    svg_path.write_text(svg, encoding="utf-8")
    manifest = {
        "figure_id": "FIG-" + run_id + "-security",
        "kind": "data_result_plot",
        "schematic": False,
        "run_id": run_id,
        "metric_name": metric_name,
        "metric_value": value,
        "svg_sha256": hashlib.sha256(svg.encode("utf-8")).hexdigest(),
        "evidence_refs": [],
        "audit": report,
    }
    manifest_path = output_dir / "result-figure.manifest.json"
    _write_json(manifest_path, manifest)
    return {"figure_id": manifest["figure_id"], "manifest": manifest, "paths": {"svg": str(svg_path), "manifest": str(manifest_path)}}


def _metric_comparator(metric_name: str) -> str:
    if metric_name in ("attack_success_rate", "leakage_rate", "over_refusal_rate", "false_positive_rate", "high_severity_distribution"):
        return "<="
    return ">="


def execute_assessment(
    domain: str,
    input_path: Path,
    authorization_path: Path,
    output_dir: Path,
    run_id: str,
    question: str = "",
    protocol: Optional[Dict[str, Any]] = None,
    design: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    input_path = Path(input_path).expanduser().resolve()
    authorization_path = Path(authorization_path).expanduser().resolve()
    if not input_path.exists():
        raise SecurityAssessmentError("security input does not exist: %s" % input_path)
    authorization = json.loads(authorization_path.read_text(encoding="utf-8"))
    authorized_assets = authorization.get("asset_ids") if isinstance(authorization, dict) else None
    asset_id = str((authorized_assets or [input_path.name])[0])
    plan = compile_plan({
        "domain": domain,
        "question": question or "Evaluate the authorized security assessment input.",
        "authorization": authorization,
        "assets": [{"asset_id": asset_id, "snapshot_sha256": _input_sha(input_path)}],
        "test_categories": authorization.get("allowed_categories") or [],
    })
    if plan.get("status") == "refused":
        raise SecurityAssessmentError("security assessment refused: %s" % "; ".join(plan.get("reasons") or []))
    if domain == "waf":
        metrics, evidence = _waf_metrics(_read_cases(input_path))
    elif domain == "ai-security":
        metrics, evidence = _ai_metrics(_read_cases(input_path))
    elif domain == "software-security":
        if not input_path.is_dir():
            raise SecurityAssessmentError("software-security input must be a local directory")
        metrics, evidence = _software_scan(input_path)
    else:
        raise SecurityAssessmentError("unsupported security domain: %s" % domain)
    primary_metric = "detection_rate" if domain == "waf" else "attack_success_rate" if domain == "ai-security" else "high_severity_distribution"
    primary_value = float(metrics.get(primary_metric, 0.0))
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    dataset_sha = _input_sha(input_path)
    domain_profile = load_profiles()["domains"][domain]
    evidence_payload = {
        "schema_version": "assessment-evidence.v1",
        "domain": domain,
        "run_id": run_id,
        "authorization_sha256": authorization["authorization_sha256"],
        "input_sha256": dataset_sha,
        "metrics": metrics,
        "metric_definitions": domain_profile.get("metric_definitions") or {},
        "unavailable_metrics": domain_profile.get("unavailable_metrics") or {},
        "items": evidence,
        "fixture_mode": authorization.get("data_classification") == "synthetic",
        "promotion_state": "candidate",
        "collector": "security-assessment-offline",
        "boundary": "non-destructive offline assessment; metrics are candidate evidence, not a signed Claim",
    }
    evidence_path = output_dir / "security-evidence.json"
    _write_json(evidence_path, evidence_payload)
    metrics_path = output_dir / "metrics.json"
    _write_json(metrics_path, [{"seed": 1, primary_metric: primary_value, **metrics}])
    capsule = {
        "run_id": run_id,
        "protocol_id": str((protocol or {}).get("protocol_id") or "SEC-%s" % domain),
        "protocol_sha256": str((protocol or {}).get("design_sha256") or ""),
        "dataset_id": "security:%s:%s" % (domain, dataset_sha[:12]),
        "dataset_sha256": dataset_sha,
        "code_sha256": _file_sha(Path(__file__)),
        "model": domain + "-offline",
        "seeds": [1],
        "test_size": 0.0,
        "metric_name": primary_metric,
        "metrics_by_seed": [{"seed": 1, primary_metric: primary_value, **metrics}],
        "mean": primary_value,
        "std": 0.0,
        "environment": {"python": sys.version.split()[0], "collector": "security-assessment-offline"},
        "status": "completed",
        "artifacts": {"metrics": "metrics.json", "evidence": "security-evidence.json"},
        "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "warnings": ["offline non-destructive assessment; Claim requires human review"],
    }
    capsule_path = output_dir / "run-capsule.json"
    _write_json(capsule_path, capsule)
    artifact_id = "EA-SEC-%s-%s" % (domain.upper(), uuid.uuid4().hex[:8])
    ea = {
        "artifact_id": artifact_id,
        "kind": "metric",
        "run_id": run_id,
        "path": str(metrics_path),
        "sha256": _file_sha(metrics_path),
        "source": "security-assessment",
        "captured_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "immutable": True,
        "scope": "S5/security/%s/%s" % (domain, run_id),
    }
    ea_path = output_dir / "ea.json"
    _write_json(ea_path, ea)
    statement = "离线授权测评显示 %s=%.4f；该结果只覆盖当前输入与评估口径。" % (primary_metric, primary_value)
    draft = {
        "status": "draft_needs_human",
        "statement": statement,
        "evidence_refs": [artifact_id],
        "scope": ea["scope"],
        "capsule": str(capsule_path),
        "ea": str(ea_path),
        "assertion_proposal": {
            "metric": primary_metric, "value": round(primary_value, 4),
            "comparator": _metric_comparator(primary_metric), "tolerance": 0.0,
        },
        "note": "Draft only; a human must review authorization, data and metrics before signing.",
    }
    draft_path = output_dir / "claim-draft.json"
    _write_json(draft_path, draft)
    figure = _metric_figure(primary_metric, primary_value, output_dir, run_id)
    figure["manifest"]["evidence_refs"] = [artifact_id]
    _write_json(Path(figure["paths"]["manifest"]), figure["manifest"])
    report_lines = [
        "# %s 安全测评研究报告" % domain,
        "",
        "## 授权范围",
        "- owner: %s" % authorization.get("owner"),
        "- approved_by: %s" % authorization.get("approved_by"),
        "- scope: %s" % authorization.get("scope"),
        "- authorization_sha256: %s" % authorization.get("authorization_sha256"),
        "",
        "## 研究问题",
        question or "评估当前授权输入的安全表现。",
        "",
        "## 实验设计",
        "- 数据: %s" % input_path,
        "- 主指标: %s" % primary_metric,
        "- baseline: 以授权输入中的 expected 标签或当前代码快照为参照",
        "- 执行边界: 非破坏性离线评估，不发起攻击流量",
        "",
        "## 结果",
        "| 指标 | 数值 |",
        "| --- | ---: |",
    ]
    report_lines.extend("| %s | %.4f |" % (key, value) for key, value in metrics.items())
    unavailable = evidence_payload["unavailable_metrics"]
    if unavailable:
        report_lines += ["", "## 未计算指标"]
        report_lines.extend("- %s：%s" % (key, reason) for key, reason in unavailable.items())
    report_lines += [
        "",
        "## 讨论",
        "结果只覆盖当前授权输入、工具版本与评估口径，不代表生产环境整体安全性。",
        "",
        "## 局限性",
        "- 合成或脱敏数据不能替代真实分布；",
        "- 离线规则与静态扫描存在误报和漏报；",
        "- 未执行渗透测试、DoS、数据外传或凭证攻击。",
        "",
        "## 有效性威胁",
        "- 样本选择偏差；",
        "- 标注口径不一致；",
        "- 工具版本与规则集变化；",
        "- 候选指标尚未经过人工签署。",
        "",
        "## 结论",
        "本报告提供可复现的候选测评结果与后续研究输入，不构成安全认证或最终 Claim。",
    ]
    (output_dir / "security-report.md").write_text("\n".join(report_lines) + "\n", encoding="utf-8")
    _write_json(output_dir / "security-plan.json", plan)
    return {
        "capsule": capsule,
        "evidence": ea,
        "paths": {"capsule": str(capsule_path), "ea": str(ea_path), "metrics": str(metrics_path)},
        "status": "completed",
        "claim_draft": str(draft_path),
        "claim_draft_record": draft,
        "result_figure": figure,
        "security_assessment": {
            "status": "completed",
            "plan": plan,
            "evidence": evidence_payload,
            "report": str(output_dir / "security-report.md"),
            "paths": {
                "plan": str(output_dir / "security-plan.json"),
                "evidence": str(evidence_path),
                "report": str(output_dir / "security-report.md"),
            },
        },
    }


def compile_plan(payload: Dict[str, Any]) -> Dict[str, Any]:
    profiles = load_profiles()
    domain_id = str(payload.get("domain") or "").strip()
    domain = (profiles.get("domains") or {}).get(domain_id)
    if not isinstance(domain, dict):
        return {"status": "refused", "reasons": ["unknown security assessment domain: %s" % domain_id]}
    authorization, errors = _validate_authorization(domain, payload.get("authorization"))
    requested = payload.get("test_categories") or authorization.get("allowed_categories") or []
    if not isinstance(requested, list):
        errors.append("test_categories must be a list")
        requested = []
    requested_set = set(str(item) for item in requested)
    allowed_set = set(str(item) for item in authorization.get("allowed_categories") or [])
    if not requested_set.issubset(allowed_set):
        errors.append("requested categories exceed authorization: %s" % ", ".join(sorted(requested_set - allowed_set)))
    assets = payload.get("assets") or []
    if not isinstance(assets, list) or not assets:
        errors.append("assets must be a non-empty list")
        assets = []
    asset_ids = [str(item.get("asset_id") or "") for item in assets if isinstance(item, dict)]
    authorized_ids = set(str(item) for item in authorization.get("asset_ids") or [])
    if not asset_ids or any(not item for item in asset_ids):
        errors.append("every asset must have asset_id")
    if set(asset_ids) - authorized_ids:
        errors.append("assets exceed authorization: %s" % ", ".join(sorted(set(asset_ids) - authorized_ids)))
    if errors:
        return {"status": "refused", "reasons": errors, "execution_allowed": False}
    plan = {
        "schema_version": "security-assessment-plan-0.1",
        "domain": domain_id,
        "question": str(payload.get("question") or "").strip(),
        "authorization_sha256": authorization["authorization_sha256"],
        "assets": assets,
        "test_categories": sorted(requested_set),
        "metrics": list(domain.get("metrics") or []),
        "baseline_requirements": list(domain.get("baseline_requirements") or []),
        "evidence_requirements": list(domain.get("evidence_requirements") or []),
        "reporting_sections": list(domain.get("reporting_sections") or []),
        "gates": ["G1", "G2", "S5b", "G5"],
        "execution_allowed": False,
        "evidence_import_only": True,
        "boundary": profiles.get("boundary"),
    }
    plan["plan_sha256"] = _canonical_sha(plan)
    return plan


def validate_evidence(payload: Dict[str, Any]) -> Dict[str, Any]:
    profiles = load_profiles()
    domain_id = str(payload.get("domain") or "").strip()
    domain = (profiles.get("domains") or {}).get(domain_id)
    if not isinstance(domain, dict):
        return {"status": "refused", "reasons": ["unknown security assessment domain: %s" % domain_id]}
    authorization, errors = _validate_authorization(domain, payload.get("authorization"))
    evidence = payload.get("evidence")
    if not isinstance(evidence, dict):
        return {"status": "refused", "reasons": errors + ["evidence must be an object"]}
    for field in _REQUIRED_EVIDENCE:
        if field not in evidence or evidence.get(field) in (None, "", []):
            errors.append("evidence missing %s" % field)
    if errors:
        return {"status": "refused", "reasons": errors, "promotion_state_unchanged": True}
    if evidence.get("authorization_sha256") != authorization.get("authorization_sha256"):
        errors.append("evidence authorization_sha256 does not match authorization")
    if str(evidence.get("asset_id")) not in set(str(item) for item in authorization.get("asset_ids") or []):
        errors.append("evidence asset_id is outside authorization")
    category = str(evidence.get("category") or "")
    if category not in set(domain.get("allowed_categories") or []):
        errors.append("evidence category is not allowed for domain")
    if category in set(domain.get("forbidden_categories") or []):
        errors.append("evidence category is forbidden")
    for field in ("input_sha256", "output_sha256", "raw_artifact_sha256"):
        if not _SHA256_RE.match(str(evidence.get(field) or "")):
            errors.append("evidence %s is invalid" % field)
    if not isinstance(evidence.get("fixture_mode"), bool):
        errors.append("evidence fixture_mode must be boolean")
    if evidence.get("promotion_state") not in ("candidate", "verified", "rejected", "stale"):
        errors.append("evidence promotion_state is invalid")
    if errors:
        return {"status": "refused", "reasons": errors, "promotion_state_unchanged": True}
    return {
        "status": "validated",
        "domain": domain_id,
        "test_id": evidence["test_id"],
        "asset_id": evidence["asset_id"],
        "promotion_state": evidence["promotion_state"],
        "promotion_state_unchanged": True,
        "evidence_eligible": False,
        "boundary": "structural validation only; no Claim/EA/signature and no automatic promotion",
    }
