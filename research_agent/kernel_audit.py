"""Read-only evidence-kernel audit for one project run."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from .paths import build_fingerprint
from .signers import SIGNATURE_SCHEME, SignerStore, canonical_payload

KERNEL_AUDIT_SCHEMA = "research-kernel-audit-0.1"
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class KernelAuditError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise KernelAuditError("cannot read JSON %s: %s" % (path, exc))
    if not isinstance(payload, dict):
        raise KernelAuditError("JSON root must be an object: %s" % path)
    return payload


def _inside(root: Path, target: Path) -> Path:
    root = Path(root).resolve()
    target = Path(target).expanduser().resolve()
    try:
        target.relative_to(root)
    except ValueError:
        raise KernelAuditError("path must stay inside the project: %s" % target)
    return target


def _relative(root: Path, path: Optional[Path]) -> str:
    if path is None:
        return ""
    try:
        return Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    except ValueError:
        return ""


def _first_file(run_dir: Path, candidates: List[str], project: Path) -> Optional[Path]:
    for relative in candidates:
        path = run_dir / relative
        if path.is_file():
            return _inside(project, path)
    return None


def _resolve_metrics_path(project: Path, run_dir: Path, ea_path: Path, raw: str) -> Path:
    value = Path(str(raw or "")).expanduser()
    if value.is_absolute():
        candidates = [value]
    else:
        candidates = [ea_path.parent / value, run_dir / value, project / value]
    selected = next((item for item in candidates if item.is_file()), candidates[0])
    return _inside(project, selected)


def _check(
    checks: List[Dict[str, Any]],
    check_id: str,
    status: str,
    detail: str,
    path: Optional[Path] = None,
    project: Optional[Path] = None,
) -> None:
    item = {"id": check_id, "status": status, "detail": detail}
    if path is not None and project is not None:
        item["path"] = _relative(project, path)
    checks.append(item)


def _verify_signature(
    project: Path,
    run_dir: Path,
    signature_path: Path,
    signer_store: Optional[SignerStore],
    closure_path: Optional[Path] = None,
) -> str:
    signature = _read_json(signature_path)
    scheme = str(signature.get("signature_scheme") or "legacy-unsigned")
    if scheme == "legacy-unsigned":
        return "warn"
    if scheme != SIGNATURE_SCHEME:
        return "fail"
    if signer_store is None:
        return "unknown"

    raw_manifest = str(signature.get("export_manifest") or "")
    manifest_path: Optional[Path]
    if raw_manifest:
        candidate = Path(raw_manifest).expanduser()
        if not candidate.is_absolute():
            candidate = signature_path.parent / candidate
        try:
            manifest_path = _inside(project, candidate)
        except KernelAuditError:
            return "fail"
    else:
        manifest_path = _first_file(
            run_dir,
            [
                "run/closure-signature/export-manifest.json",
                "closure-signature/export-manifest.json",
                "export-manifest.json",
            ],
            project,
        )
    if manifest_path is None or not manifest_path.is_file():
        return "fail"
    try:
        export = _read_json(manifest_path)
    except KernelAuditError:
        return "fail"
    signature_report_id = str(signature.get("report_id") or "").strip()
    export_report_id = str(export.get("report_id") or "").strip()
    if not signature_report_id or not export_report_id:
        return "fail"
    if signature_report_id != export_report_id:
        return "fail"
    if export.get("submission") is not False:
        return "fail"
    if closure_path is None or not closure_path.is_file():
        return "fail"
    try:
        closure = _read_json(closure_path)
    except KernelAuditError:
        return "fail"
    if closure.get("status") not in ("ready", "ready_for_human_signature"):
        return "fail"
    if str(closure.get("report_id") or "") != signature_report_id:
        return "fail"
    if str(closure.get("closure_profile") or "canonical_run") != str(
        export.get("closure_profile") or "canonical_run"
    ):
        return "fail"
    checks = closure.get("checks")
    if not isinstance(checks, list):
        return "fail"
    checks_digest = hashlib.sha256(
        json.dumps(checks, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    if checks_digest != export.get("closure_checks_sha256"):
        return "fail"
    files = export.get("files")
    if not isinstance(files, dict) or not files:
        return "fail"
    roots = export.get("source_roots")
    if not isinstance(roots, list):
        roots = [export.get("source_root")]
    roots = [Path(str(value)).resolve() for value in roots if str(value or "").strip()]
    for source_text, expected in files.items():
        source = Path(str(source_text))
        candidates = [source] if source.is_absolute() else [root / source for root in roots]
        candidates.append(manifest_path.parent / source)
        resolved = next((candidate.resolve() for candidate in candidates if candidate.is_file()), None)
        if resolved is None or _sha256_file(resolved) != expected:
            return "fail"
        try:
            _inside(project, resolved)
        except KernelAuditError:
            return "fail"
    if signature.get("submission") is not False:
        return "fail"
    from .signers import closure_signature_payload

    signed_payload = closure_signature_payload(
        export, _sha256_file(manifest_path), str(signature.get("human_reason") or "")
    )
    expected_digest = hashlib.sha256(canonical_payload(signed_payload)).hexdigest()
    if str(signature.get("signed_payload_sha256") or "") != expected_digest:
        return "fail"
    try:
        verified = signer_store.verify(
            str(signature.get("signer_id") or ""),
            str(signature.get("signer_key_id") or ""),
            signed_payload,
            str(signature.get("signature_hmac") or ""),
        )
    except Exception:
        verified = False
    return "pass" if verified else "fail"


def audit_run(
    project: Path,
    run_id: str,
    signer_store: Optional[SignerStore] = None,
) -> Dict[str, Any]:
    """Audit one run without changing artifacts, gates or closure semantics."""

    project = Path(project).expanduser().resolve()
    if not project.is_dir():
        raise KernelAuditError("project is not a directory: %s" % project)
    run_id = str(run_id or "").strip()
    if not _RUN_ID_RE.match(run_id) or ".." in run_id:
        raise KernelAuditError("invalid run_id")
    run_dir = _inside(project, project / "runs" / run_id)
    if not run_dir.is_dir():
        raise KernelAuditError("run directory not found: %s" % run_id)

    checks: List[Dict[str, Any]] = []
    claim_path = _first_file(
        run_dir,
        [
            "run/claim/claim.json",
            "claim/claim.json",
            "claim.json",
            "run/claim-draft.json",
            "claim-draft.json",
        ],
        project,
    )
    ea_path = _first_file(run_dir, ["run/ea.json", "ea.json"], project)
    capsule_path = _first_file(
        run_dir,
        ["run/run/run-capsule.json", "run/run-capsule.json", "run-capsule.json"],
        project,
    )
    closure_path = _first_file(
        run_dir,
        [
            "run/closure/closure-report.json",
            "closure/closure-report.json",
            "closure-report.json",
        ],
        project,
    )
    signature_path = _first_file(
        run_dir,
        [
            "run/closure-signature/signature.json",
            "closure-signature/signature.json",
            "signature.json",
        ],
        project,
    )

    claim: Dict[str, Any] = {}
    evidence: Dict[str, Any] = {}
    capsule: Dict[str, Any] = {}
    closure: Dict[str, Any] = {}

    if claim_path is None:
        _check(checks, "claim_present", "fail", "no claim artifact found")
    else:
        _check(checks, "claim_present", "pass", "claim artifact found", claim_path, project)
        try:
            claim = _read_json(claim_path)
        except KernelAuditError as exc:
            _check(checks, "claim_readable", "fail", str(exc), claim_path, project)

    if ea_path is None:
        _check(checks, "ea_present", "fail", "no EA artifact found")
    else:
        _check(checks, "ea_present", "pass", "EA artifact found", ea_path, project)
        try:
            evidence = _read_json(ea_path)
        except KernelAuditError as exc:
            _check(checks, "ea_readable", "fail", str(exc), ea_path, project)

    if capsule_path is None:
        _check(checks, "capsule_present", "fail", "no RunCapsule found")
    else:
        _check(checks, "capsule_present", "pass", "RunCapsule found", capsule_path, project)
        try:
            capsule = _read_json(capsule_path)
        except KernelAuditError as exc:
            _check(checks, "capsule_readable", "fail", str(exc), capsule_path, project)

    if claim:
        supported = str(claim.get("status") or "") == "supported"
        _check(
            checks,
            "claim_supported",
            "pass" if supported else "fail",
            "claim status=%s" % (claim.get("status") or "missing"),
            claim_path,
            project,
        )
        refs = [str(item) for item in (claim.get("evidence_refs") or [])]
        _check(
            checks,
            "claim_has_evidence_refs",
            "pass" if refs else "fail",
            "evidence_refs=%s" % refs,
            claim_path,
            project,
        )
        claim_type = str(claim.get("claim_type") or "")
        assertions = claim.get("assertions")
        if claim_type == "numerical" or "assertions" in claim:
            assertion_ok = isinstance(assertions, list) and bool(assertions)
            _check(
                checks,
                "structured_assertions",
                "pass" if assertion_ok else "fail",
                "claim_type=%s assertions=%d"
                % (claim_type or "unspecified", len(assertions) if isinstance(assertions, list) else 0),
                claim_path,
                project,
            )
        else:
            _check(
                checks,
                "structured_assertions",
                "warn",
                "legacy unstructured claim; numeric support cannot be re-verified",
                claim_path,
                project,
            )

    if capsule:
        completed = str(capsule.get("status") or "") == "completed"
        _check(
            checks,
            "capsule_completed",
            "pass" if completed else "fail",
            "capsule status=%s" % (capsule.get("status") or "missing"),
            capsule_path,
            project,
        )

    if evidence:
        immutable = evidence.get("immutable") is True
        _check(
            checks,
            "ea_immutable",
            "pass" if immutable else "fail",
            "EA immutable=%s" % immutable,
            ea_path,
            project,
        )
        metrics_raw = str(evidence.get("path") or "")
        metrics_digest = str(evidence.get("sha256") or "")
        if not metrics_raw:
            _check(checks, "ea_metrics_hash", "fail", "EA has no metrics path", ea_path, project)
        elif not _SHA256_RE.match(metrics_digest):
            _check(checks, "ea_metrics_hash", "fail", "EA has no valid sha256", ea_path, project)
        else:
            try:
                metrics_path = _resolve_metrics_path(project, run_dir, ea_path, metrics_raw)
                if not metrics_path.is_file():
                    _check(
                        checks,
                        "ea_metrics_hash",
                        "fail",
                        "metrics artifact not found",
                        ea_path,
                        project,
                    )
                else:
                    actual = _sha256_file(metrics_path)
                    _check(
                        checks,
                        "ea_metrics_hash",
                        "pass" if actual == metrics_digest else "fail",
                        "metrics sha256=%s" % actual,
                        metrics_path,
                        project,
                    )
            except KernelAuditError as exc:
                _check(checks, "ea_metrics_hash", "fail", str(exc), ea_path, project)

    capsule_run_id = str(capsule.get("run_id") or "")
    ea_run_id = str(evidence.get("run_id") or "")
    if capsule and evidence:
        _check(
            checks,
            "ea_run_binding",
            "pass" if capsule_run_id and ea_run_id == capsule_run_id else "fail",
            "capsule.run_id=%s ea.run_id=%s" % (capsule_run_id, ea_run_id),
            ea_path,
            project,
        )

    if claim and evidence:
        verification = claim.get("verification") if isinstance(claim.get("verification"), dict) else {}
        claim_run_id = str(verification.get("run_id") or "")
        claim_ea_id = str(verification.get("ea_id") or "")
        ea_id = str(evidence.get("artifact_id") or "")
        refs = [str(item) for item in (claim.get("evidence_refs") or [])]
        if claim_run_id and capsule_run_id:
            _check(
                checks,
                "claim_run_binding",
                "pass" if claim_run_id == capsule_run_id else "fail",
                "claim.run_id=%s capsule.run_id=%s" % (claim_run_id, capsule_run_id),
                claim_path,
                project,
            )
        else:
            _check(
                checks,
                "claim_run_binding",
                "warn",
                "claim or capsule run identity is missing",
                claim_path,
                project,
            )
        if claim_ea_id and ea_id:
            _check(
                checks,
                "claim_ea_binding",
                "pass" if claim_ea_id == ea_id and ea_id in refs else "fail",
                "claim.ea_id=%s ea.artifact_id=%s refs=%s" % (claim_ea_id, ea_id, refs),
                claim_path,
                project,
            )
        else:
            _check(
                checks,
                "claim_ea_binding",
                "warn",
                "claim verification.ea_id or EA artifact_id is missing",
                claim_path,
                project,
            )
        claim_scope = str(claim.get("scope") or "").strip()
        ea_scope = str(evidence.get("scope") or "").strip()
        _check(
            checks,
            "claim_scope_binding",
            "pass" if claim_scope and claim_scope == ea_scope else "fail",
            "claim.scope=%s ea.scope=%s" % (claim_scope, ea_scope),
            claim_path,
            project,
        )

    if closure_path is None:
        _check(checks, "closure_present", "warn", "no closure report found")
    else:
        _check(checks, "closure_present", "pass", "closure report found", closure_path, project)
        try:
            closure = _read_json(closure_path)
        except KernelAuditError as exc:
            _check(checks, "closure_readable", "fail", str(exc), closure_path, project)
    closure_status = str(closure.get("status") or "")
    if closure and closure_status in ("ready", "ready_for_human_signature"):
        if signature_path is None:
            _check(
                checks,
                "closure_signature",
                "fail",
                "closure is %s but no signature exists" % closure_status,
                closure_path,
                project,
            )
        else:
            try:
                signature_status = _verify_signature(project, run_dir, signature_path, signer_store, closure_path)
            except KernelAuditError:
                signature_status = "fail"
            details = {
                "pass": "HMAC signature verified against the current export manifest",
                "warn": "legacy unsigned signature is present",
                "unknown": "signature is present but no signer store was supplied; validity is unknown",
                "fail": "signature is invalid or does not match the current export manifest",
            }
            _check(
                checks,
                "closure_signature",
                signature_status,
                details[signature_status],
                signature_path,
                project,
            )
    elif signature_path is not None:
        try:
            signature_status = _verify_signature(project, run_dir, signature_path, signer_store, closure_path)
        except KernelAuditError:
            signature_status = "fail"
        _check(
            checks,
            "closure_signature",
            signature_status,
            "signature audit status=%s" % signature_status,
            signature_path,
            project,
        )
    else:
        _check(checks, "closure_signature", "warn", "no closure signature found")

    counts = {status: sum(1 for item in checks if item["status"] == status) for status in ("pass", "warn", "fail", "unknown")}
    if counts["fail"]:
        overall = "blocked"
    elif counts["warn"] or counts["unknown"]:
        overall = "needs_review"
    else:
        overall = "clean"
    return {
        "schema_version": KERNEL_AUDIT_SCHEMA,
        "generated_at": _now(),
        "source_fingerprint": build_fingerprint(),
        "read_only": True,
        "base": {"run_id": run_id},
        "provenance": {
            "claim": _relative(project, claim_path),
            "ea": _relative(project, ea_path),
            "capsule": _relative(project, capsule_path),
            "closure": _relative(project, closure_path),
            "signature": _relative(project, signature_path),
        },
        "boundary": (
            "read-only structural and identity audit; clean does not prove scientific correctness, "
            "peer review, closure validity or export permission; no artifact or gate is modified"
        ),
        "status": overall,
        "summary": {"checks": len(checks), **counts},
        "checks": checks,
        "signature_verification": (
            "not_requested" if signer_store is None else "requested"
        ),
    }
