"""Read-only evidence relation graph for one research run."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .flow import design_sha256
from .paths import build_fingerprint
from .storage import read_json

EVIDENCE_GRAPH_SCHEMA = "evidence-graph-0.1"
EVIDENCE_GRAPH_AUDIT_SCHEMA = "evidence-graph-audit-0.1"
_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


class EvidenceGraphError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _sha256_text(value: str) -> str:
    return hashlib.sha256(str(value or "").encode("utf-8")).hexdigest()


def _hash_json(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        payload = read_json(path)
    except Exception as exc:
        raise EvidenceGraphError("cannot read JSON %s: %s" % (path, exc))
    if not isinstance(payload, dict):
        raise EvidenceGraphError("JSON root must be an object: %s" % path)
    return payload


def _inside(project: Path, target: Path) -> Path:
    project = Path(project).resolve()
    target = Path(target).expanduser().resolve()
    try:
        target.relative_to(project)
    except ValueError:
        raise EvidenceGraphError("path must stay inside the project: %s" % target)
    return target


def _relative(project: Path, path: Optional[Path]) -> str:
    if path is None:
        return ""
    try:
        return Path(path).resolve().relative_to(Path(project).resolve()).as_posix()
    except ValueError:
        return ""


def _first_file(run_dir: Path, candidates: List[str], project: Path) -> Optional[Path]:
    for relative in candidates:
        path = run_dir / relative
        if path.is_file():
            return _inside(project, path)
    return None


def _text(value: Any, limit: int = 0) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit] if limit else text


def _list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _node_id(kind: str, business_id: str, digest: str) -> str:
    return "%s:%s:%s" % (kind.upper(), business_id or "ANON", digest[:16])


def _add_node(
    nodes: Dict[str, Dict[str, Any]],
    project: Path,
    run_id: str,
    kind: str,
    business_id: str,
    label: str,
    path: Optional[Path],
    payload: Optional[Dict[str, Any]] = None,
    content_sha256: str = "",
    metadata: Optional[Dict[str, Any]] = None,
) -> str:
    if path is not None:
        digest = _sha256_file(path)
    else:
        digest = _hash_json(payload or {})
    node_id = _node_id(kind, business_id, content_sha256 or digest)
    node = {
        "node_id": node_id,
        "kind": kind,
        "label": _text(label, 300),
        "business_id": _text(business_id, 160),
        "sha256": digest,
        "content_sha256": content_sha256,
        "path": _relative(project, path),
        "run_id": run_id,
        "metadata": metadata or {},
    }
    nodes[node_id] = node
    return node_id


def _add_edge(
    edges: List[Dict[str, Any]],
    source: str,
    target: str,
    relation: str,
    origin: str,
    rule: str,
    evidence_path: str = "",
    note: str = "",
) -> None:
    edges.append({
        "relation_id": "REL-%04d" % (len(edges) + 1),
        "source": source,
        "target": target,
        "relation": relation,
        "origin": origin,
        "rule": rule,
        "evidence_path": evidence_path,
        "note": note,
    })


def _source_content_sha(source: Dict[str, Any]) -> str:
    for key in ("content_sha256", "full_text_sha256", "document_sha256", "sha256"):
        value = str(source.get(key) or "")
        if _SHA256_RE.match(value):
            return value
    return ""


def _resolve_ref(
    ref: str,
    span_by_id: Dict[str, str],
    source_by_id: Dict[str, str],
    ref_to_sources: Dict[str, str],
    ref_to_spans: Dict[str, List[str]],
) -> Tuple[Optional[str], Optional[str]]:
    value = str(ref or "").strip()
    if value in span_by_id:
        return "span", span_by_id[value]
    if value in source_by_id:
        return "source", source_by_id[value]
    if value in ref_to_spans and ref_to_spans[value]:
        return "span", ref_to_spans[value][0]
    if value in ref_to_sources:
        return "source", ref_to_sources[value]
    return None, None


def build_evidence_graph(project: Path, run_id: str) -> Dict[str, Any]:
    project = Path(project).expanduser().resolve()
    if not project.is_dir():
        raise EvidenceGraphError("project is not a directory: %s" % project)
    run_id = str(run_id or "").strip()
    if not _RUN_ID_RE.match(run_id) or ".." in run_id:
        raise EvidenceGraphError("invalid run_id")
    run_dir = _inside(project, project / "runs" / run_id)
    if not run_dir.is_dir():
        direct_run_dir = _inside(project, project / run_id)
        if direct_run_dir.is_dir():
            run_dir = direct_run_dir
        else:
            raise EvidenceGraphError("run directory not found: %s" % run_id)

    paths = {
        "literature_ledger": _first_file(run_dir, ["literature-ledger.json"], project),
        "literature": _first_file(run_dir, ["literature.json"], project),
        "idea": _first_file(run_dir, ["idea.json"], project),
        "innovation_review": _first_file(run_dir, ["innovation-review.json"], project),
        "design": _first_file(run_dir, ["experiment.json"], project),
        "protocol": _first_file(
            run_dir,
            ["protocol-card.json", "protocol/protocol-card.json", "run/protocol-card.json"],
            project,
        ),
        "protocol_binding": _first_file(
            run_dir,
            ["protocol-binding.json", "run/protocol-binding.json"],
            project,
        ),
        "capsule": _first_file(
            run_dir,
            ["run/run-capsule.json", "run-capsule.json"],
            project,
        ),
        "ea": _first_file(run_dir, ["run/ea.json", "ea.json"], project),
        "claim": _first_file(
            run_dir,
            ["run/claim/claim.json", "claim/claim.json", "claim.json", "run/claim-draft.json"],
            project,
        ),
        "paper": _first_file(run_dir, ["paper.json", "manuscript.json"], project),
        "writing_pack": _first_file(run_dir, ["writing-pack.json"], project),
        "figure": _first_file(
            run_dir,
            ["run/result-figure.manifest.json", "result-figure.manifest.json", "figure/manifest.json"],
            project,
        ),
        "closure": _first_file(
            run_dir,
            ["run/closure/closure-report.json", "closure/closure-report.json", "closure-report.json"],
            project,
        ),
        "signature": _first_file(
            run_dir,
            ["run/closure-signature/signature.json", "closure-signature/signature.json", "signature.json"],
            project,
        ),
        "export": _first_file(
            run_dir,
            ["run/closure-signature/export-manifest.json", "closure-signature/export-manifest.json", "export-manifest.json"],
            project,
        ),
    }
    payloads: Dict[str, Dict[str, Any]] = {}
    for name, path in paths.items():
        if path is not None:
            payloads[name] = _read_json(path)

    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    unresolved: List[Dict[str, str]] = []
    issues: List[Dict[str, str]] = []

    writing_pack = payloads.get("writing_pack") or {}
    ref_to_sources: Dict[str, str] = {}
    ref_to_spans: Dict[str, List[str]] = {}
    for ref in _list((writing_pack.get("literature") or {}).get("references")):
        if not isinstance(ref, dict):
            continue
        ref_id = str(ref.get("ref_id") or "")
        source_id = str(ref.get("source_id") or "")
        if ref_id and source_id:
            ref_to_sources[ref_id] = source_id
    for ref_id, span_ids in (writing_pack.get("evidence_map") or {}).items():
        if isinstance(span_ids, list):
            ref_to_spans[str(ref_id)] = [str(item) for item in span_ids if str(item)]

    source_by_id: Dict[str, str] = {}
    ledger = payloads.get("literature_ledger") or {}
    for source in _list(ledger.get("sources")):
        if not isinstance(source, dict):
            continue
        source_id = str(source.get("source_id") or "")
        if not source_id:
            issues.append({"code": "missing_node", "detail": "literature source has no source_id"})
            continue
        content_sha = _source_content_sha(source)
        node_id = _add_node(
            nodes,
            project,
            run_id,
            "source_document",
            source_id,
            source.get("title") or source_id,
            paths["literature_ledger"],
            source,
            content_sha,
            {
                "source_type": source.get("source_type"),
                "full_text": bool(source.get("full_text")),
                "fixture": bool(source.get("fixture")),
                "license": source.get("license"),
                "url": source.get("url"),
            },
        )
        source_by_id[source_id] = node_id
        if not content_sha:
            issues.append({
                "code": "span_provenance_incomplete",
                "detail": "source %s has no content hash" % source_id,
            })

    span_by_id: Dict[str, str] = {}
    literature = payloads.get("literature") or {}
    for span in _list(literature.get("spans")):
        if not isinstance(span, dict):
            continue
        span_id = str(span.get("span_id") or "")
        source_id = str(span.get("source_id") or "")
        text = _text(span.get("text"))
        if not span_id or not source_id or not text:
            issues.append({"code": "missing_node", "detail": "span missing id/source/text"})
            continue
        text_sha = str(span.get("text_sha256") or "") or _sha256_text(text)
        doc_sha = str(span.get("doc_sha256") or "") or nodes.get(source_by_id.get(source_id, ""), {}).get("content_sha256", "")
        node_id = _add_node(
            nodes,
            project,
            run_id,
            "span",
            span_id,
            text[:160],
            paths["literature"],
            span,
            text_sha,
            {
                "source_id": source_id,
                "doc_sha256": doc_sha,
                "section": span.get("section"),
                "page": span.get("page"),
                "start": span.get("start", span.get("offset_start")),
                "end": span.get("end", span.get("offset_end")),
            },
        )
        span_by_id[span_id] = node_id
        source_node = source_by_id.get(source_id)
        if source_node:
            _add_edge(
                edges,
                source_node,
                node_id,
                "contains",
                "derived",
                "span.source_id resolves to source_document.source_id",
                _relative(project, paths["literature"]),
            )
        else:
            unresolved.append({
                "code": "unresolved_ref",
                "ref": source_id,
                "owner": span_id,
                "detail": "span source_id does not resolve",
            })
        if not doc_sha or span.get("start", span.get("offset_start")) is None or span.get("end", span.get("offset_end")) is None:
            issues.append({
                "code": "span_provenance_incomplete",
                "detail": "span %s lacks doc hash or offsets" % span_id,
            })

    idea_payload = payloads.get("idea") or {}
    for report in _list(idea_payload.get("prior_art_report")):
        if not isinstance(report, dict):
            continue
        for hit in _list(report.get("hits")):
            if not isinstance(hit, dict):
                continue
            source_id = str(hit.get("source_id") or "")
            span_id = str(hit.get("span_id") or "")
            text = _text(hit.get("text"))
            if not source_id or not span_id or not text:
                continue
            if source_id not in source_by_id:
                source_node = _add_node(
                    nodes,
                    project,
                    run_id,
                    "source_document",
                    source_id,
                    hit.get("title") or source_id,
                    paths["idea"],
                    hit,
                    metadata={
                        "origin": "prior_art_clue",
                        "title": hit.get("title"),
                        "year": hit.get("year"),
                        "venue": hit.get("venue"),
                        "url": hit.get("url"),
                        "full_text": bool(hit.get("full_text")),
                    },
                )
                source_by_id[source_id] = source_node
                issues.append({
                    "code": "span_provenance_incomplete",
                    "detail": "prior-art source %s has no content hash" % source_id,
                })
            if span_id not in span_by_id:
                text_sha = _sha256_text(text)
                span_node = _add_node(
                    nodes,
                    project,
                    run_id,
                    "span",
                    span_id,
                    text[:160],
                    paths["idea"],
                    hit,
                    text_sha,
                    {
                        "source_id": source_id,
                        "doc_sha256": "",
                        "origin": "prior_art_clue",
                        "start": None,
                        "end": None,
                    },
                )
                span_by_id[span_id] = span_node
                _add_edge(
                    edges,
                    source_by_id[source_id],
                    span_node,
                    "contains",
                    "derived",
                    "prior-art hit source_id resolves to prior-art source node",
                    _relative(project, paths["idea"]),
                )
                issues.append({
                    "code": "span_provenance_incomplete",
                    "detail": "prior-art span %s lacks doc hash or offsets" % span_id,
                })

    idea_by_id: Dict[str, str] = {}
    ideas = _list(idea_payload.get("candidates")) or _list(idea_payload.get("ideas"))
    if not ideas:
        ideas = _list((payloads.get("innovation_review") or {}).get("final_ideas"))
    for idea in ideas:
        if not isinstance(idea, dict):
            continue
        idea_id = str(idea.get("idea_id") or "")
        if not idea_id or idea_id in idea_by_id:
            continue
        node_id = _add_node(
            nodes,
            project,
            run_id,
            "idea",
            idea_id,
            idea.get("title") or idea.get("hypothesis") or idea_id,
            paths["idea"] or paths["innovation_review"],
            idea,
            metadata={
                "hypothesis": idea.get("hypothesis"),
                "mechanism": idea.get("mechanism"),
                "falsification": idea.get("falsification"),
                "evidence_refs": idea.get("evidence_refs") or [],
            },
        )
        idea_by_id[idea_id] = node_id
        for ref in _list(idea.get("evidence_refs")):
            kind, target = _resolve_ref(str(ref), span_by_id, source_by_id, ref_to_sources, ref_to_spans)
            if target:
                _add_edge(
                    edges,
                    target,
                    node_id,
                    "grounds" if kind == "span" else "cites",
                    "explicit",
                    "idea.evidence_refs resolves to a graph node",
                    _relative(project, paths["idea"] or paths["innovation_review"]),
                )
            else:
                unresolved.append({
                    "code": "unresolved_ref",
                    "ref": str(ref),
                    "owner": idea_id,
                    "detail": "idea evidence reference does not resolve",
                })
        for field, relation in (("prior_art_refs", "prior_art"), ("contrast_refs", "contrasts")):
            for ref in _list(idea.get(field)):
                kind, target = _resolve_ref(str(ref), span_by_id, source_by_id, ref_to_sources, ref_to_spans)
                if target:
                    _add_edge(
                        edges,
                        target,
                        node_id,
                        relation,
                        "explicit",
                        "idea.%s resolves to a graph node" % field,
                        _relative(project, paths["idea"] or paths["innovation_review"]),
                    )
                else:
                    unresolved.append({
                        "code": "unresolved_ref",
                        "ref": str(ref),
                        "owner": idea_id,
                        "detail": "idea %s reference does not resolve" % field,
                    })
        for ref in _list(idea.get("counterevidence")):
            kind, target = _resolve_ref(str(ref), span_by_id, source_by_id, ref_to_sources, ref_to_spans)
            if target:
                _add_edge(
                    edges,
                    target,
                    node_id,
                    "refutes",
                    "explicit",
                    "idea.counterevidence resolves to a graph node",
                    _relative(project, paths["idea"] or paths["innovation_review"]),
                )
            else:
                unresolved.append({
                    "code": "unresolved_ref",
                    "ref": str(ref),
                    "owner": idea_id,
                    "detail": "idea counterevidence does not resolve",
                })

    design_node = ""
    design = payloads.get("design") or {}
    if design:
        try:
            design_sha = str(design.get("design_sha256") or "") or design_sha256(design)
        except (TypeError, ValueError):
            design_sha = str(design.get("design_sha256") or "") or _hash_json(design)
        design_node = _add_node(
            nodes,
            project,
            run_id,
            "design",
            str(design.get("design_id") or design_sha),
            "Experiment design",
            paths["design"],
            design,
            design_sha,
            {
                "idea_id": design.get("idea_id"),
                "hypothesis": design.get("hypothesis"),
                "baseline": design.get("baseline"),
                "primary_metric": design.get("primary_metric", design.get("metric")),
                "controls": design.get("controls"),
                "seeds": design.get("seeds"),
                "budget": design.get("budget"),
                "stopping_rule": design.get("stopping_rule"),
            },
        )
        idea_id = str(design.get("idea_id") or "")
        if idea_id in idea_by_id:
            _add_edge(
                edges,
                idea_by_id[idea_id],
                design_node,
                "derives_from",
                "explicit",
                "design.idea_id resolves to idea.idea_id",
                _relative(project, paths["design"]),
            )
        elif idea_id:
            unresolved.append({
                "code": "unresolved_ref",
                "ref": idea_id,
                "owner": "design",
                "detail": "design.idea_id does not resolve",
            })
        for ref in _list(design.get("evidence_refs")):
            kind, target = _resolve_ref(str(ref), span_by_id, source_by_id, ref_to_sources, ref_to_spans)
            if target:
                _add_edge(
                    edges,
                    target,
                    design_node,
                    "grounds" if kind == "span" else "cites",
                    "explicit",
                    "design.evidence_refs resolves to a source or span",
                    _relative(project, paths["design"]),
                )
            else:
                unresolved.append({
                    "code": "unresolved_ref",
                    "ref": str(ref),
                    "owner": "design",
                    "detail": "design evidence reference does not resolve",
                })

    protocol_by_sha: Dict[str, str] = {}
    protocol_by_id: Dict[str, str] = {}
    protocol = payloads.get("protocol") or {}
    protocol_node = ""
    if protocol:
        protocol_id = str(protocol.get("protocol_id") or "")
        design_sha = str(protocol.get("design_sha256") or "")
        protocol_node = _add_node(
            nodes,
            project,
            run_id,
            "protocol",
            protocol_id or design_sha,
            "Frozen protocol",
            paths["protocol"],
            protocol,
            design_sha,
            {
                "protocol_id": protocol_id,
                "design_sha256": design_sha,
                "limitation": protocol.get("limitation"),
                "human_reason": protocol.get("human_reason"),
            },
        )
        if design_sha:
            protocol_by_sha[design_sha] = protocol_node
        if protocol_id:
            protocol_by_id[protocol_id] = protocol_node
        if design_node and design_sha and nodes[design_node]["content_sha256"] == design_sha:
            _add_edge(
                edges,
                protocol_node,
                design_node,
                "derives_from",
                "explicit",
                "protocol.design_sha256 matches design content hash",
                _relative(project, paths["protocol"]),
            )
        elif design_node and design_sha:
            _add_edge(
                edges,
                protocol_node,
                design_node,
                "derives_from",
                "derived",
                "single-run protocol and design are bound by protocol identity; content hash not independently reproducible",
                _relative(project, paths["protocol"]),
                "design binding inferred; verify design_sha256 canonicalization before treating as hash proof",
            )

    run_by_id: Dict[str, str] = {}
    capsule = payloads.get("capsule") or {}
    run_node = ""
    if capsule:
        capsule_run_id = str(capsule.get("run_id") or run_id)
        run_node = _add_node(
            nodes,
            project,
            run_id,
            "run",
            capsule_run_id,
            "RunCapsule %s" % capsule_run_id,
            paths["capsule"],
            capsule,
            metadata={
                "status": capsule.get("status"),
                "dataset_id": capsule.get("dataset_id"),
                "dataset_sha256": capsule.get("dataset_sha256"),
                "code_sha256": capsule.get("code_sha256"),
                "protocol_sha256": capsule.get("protocol_sha256"),
                "seeds": capsule.get("seeds"),
            },
        )
        run_by_id[capsule_run_id] = run_node
        protocol_sha = str(capsule.get("protocol_sha256") or "")
        binding = payloads.get("protocol_binding") or {}
        binding_target = ""
        if binding:
            binding_run_id = str(binding.get("run_id") or "")
            binding_capsule_sha = str(binding.get("capsule_sha256") or "")
            current_capsule_sha = _sha256_file(paths["capsule"]) if paths["capsule"] else ""
            if binding_run_id == capsule_run_id and binding_capsule_sha == current_capsule_sha:
                binding_target = (
                    protocol_by_id.get(str(binding.get("protocol_id") or ""))
                    or protocol_by_sha.get(str(binding.get("design_sha256") or ""))
                    or ""
                )
        if protocol_sha in protocol_by_sha:
            _add_edge(
                edges,
                run_node,
                protocol_by_sha[protocol_sha],
                "derives_from",
                "explicit",
                "capsule.protocol_sha256 resolves to protocol.design_sha256",
                _relative(project, paths["capsule"]),
            )
        elif binding_target:
            _add_edge(
                edges,
                run_node,
                binding_target,
                "derives_from",
                "explicit",
                "protocol-binding run_id and capsule_sha256 resolve the frozen protocol",
                _relative(project, paths["protocol_binding"]),
            )
        elif protocol_sha:
            unresolved.append({
                "code": "unresolved_ref",
                "ref": protocol_sha,
                "owner": capsule_run_id,
                "detail": "capsule protocol hash does not resolve",
            })

    ea_by_id: Dict[str, str] = {}
    evidence = payloads.get("ea") or {}
    ea_node = ""
    if evidence:
        ea_id = str(evidence.get("artifact_id") or "")
        ea_run_id = str(evidence.get("run_id") or "")
        ea_node = _add_node(
            nodes,
            project,
            run_id,
            "ea",
            ea_id,
            "EA %s" % ea_id,
            paths["ea"],
            evidence,
            metadata={
                "artifact_id": ea_id,
                "run_id": ea_run_id,
                "scope": evidence.get("scope"),
                "immutable": evidence.get("immutable"),
                "source": evidence.get("source"),
                "metrics_path": evidence.get("path"),
                "metrics_sha256": evidence.get("sha256"),
            },
        )
        if ea_id:
            ea_by_id[ea_id] = ea_node
        if ea_run_id in run_by_id:
            _add_edge(
                edges,
                ea_node,
                run_by_id[ea_run_id],
                "executes",
                "explicit",
                "EA.run_id resolves to RunCapsule.run_id",
                _relative(project, paths["ea"]),
            )
        else:
            unresolved.append({
                "code": "unresolved_ref",
                "ref": ea_run_id,
                "owner": ea_id,
                "detail": "EA.run_id does not resolve to a RunCapsule",
            })
        metrics_raw = str(evidence.get("path") or "")
        metrics_sha = str(evidence.get("sha256") or "")
        if metrics_raw and _SHA256_RE.match(metrics_sha):
            metrics_path = Path(metrics_raw).expanduser()
            if not metrics_path.is_absolute():
                metrics_path = paths["ea"].parent / metrics_path
            try:
                metrics_path = _inside(project, metrics_path)
                if not metrics_path.is_file() or _sha256_file(metrics_path) != metrics_sha:
                    issues.append({
                        "code": "hash_mismatch",
                        "detail": "EA metrics hash does not match current bytes",
                    })
            except EvidenceGraphError:
                issues.append({
                    "code": "path_escape",
                    "detail": "EA metrics path leaves the project",
                })
        elif metrics_raw:
            issues.append({
                "code": "hash_mismatch",
                "detail": "EA metrics hash is missing or invalid",
            })

    claim_nodes: List[str] = []
    claim = payloads.get("claim") or {}
    claim_node = ""
    if claim:
        claim_id = str(claim.get("claim_id") or "")
        claim_node = _add_node(
            nodes,
            project,
            run_id,
            "claim",
            claim_id,
            claim.get("statement") or claim_id,
            paths["claim"],
            claim,
            metadata={
                "statement": claim.get("statement"),
                "status": claim.get("status"),
                "claim_type": claim.get("claim_type"),
                "scope": claim.get("scope"),
                "assertions": claim.get("assertions") or [],
                "evidence_refs": claim.get("evidence_refs") or [],
                "verification": claim.get("verification") or {},
            },
        )
        claim_nodes.append(claim_node)
        for ref in _list(claim.get("evidence_refs")):
            ref_text = str(ref)
            if ref_text in ea_by_id:
                _add_edge(
                    edges,
                    claim_node,
                    ea_by_id[ref_text],
                    "cites",
                    "explicit",
                    "claim.evidence_refs resolves to EA.artifact_id",
                    _relative(project, paths["claim"]),
                )
            else:
                kind, target = _resolve_ref(ref_text, span_by_id, source_by_id, ref_to_sources, ref_to_spans)
                if target:
                    _add_edge(
                        edges,
                        claim_node,
                        target,
                        "cites",
                        "explicit",
                        "claim.evidence_refs resolves to a source or span",
                        _relative(project, paths["claim"]),
                    )
                else:
                    unresolved.append({
                        "code": "unresolved_ref",
                        "ref": ref_text,
                        "owner": claim_id,
                        "detail": "claim evidence reference does not resolve",
                    })
        verification = claim.get("verification") if isinstance(claim.get("verification"), dict) else {}
        verification_run = str(verification.get("run_id") or "")
        if verification_run in run_by_id:
            _add_edge(
                edges,
                claim_node,
                run_by_id[verification_run],
                "derives_from",
                "explicit",
                "claim.verification.run_id resolves to RunCapsule.run_id",
                _relative(project, paths["claim"]),
            )
        elif verification_run:
            unresolved.append({
                "code": "unresolved_ref",
                "ref": verification_run,
                "owner": claim_id,
                "detail": "claim verification.run_id does not resolve",
            })
        if evidence:
            claim_scope = str(claim.get("scope") or "").strip()
            ea_scope = str(evidence.get("scope") or "").strip()
            if claim_scope and claim_scope != ea_scope:
                issues.append({
                    "code": "hash_mismatch",
                    "detail": "claim scope does not match EA scope",
                })
        for ref in _list(claim.get("counterevidence")):
            kind, target = _resolve_ref(str(ref), span_by_id, source_by_id, ref_to_sources, ref_to_spans)
            if target:
                _add_edge(
                    edges,
                    target,
                    claim_node,
                    "refutes",
                    "explicit",
                    "claim.counterevidence resolves to a graph node",
                    _relative(project, paths["claim"]),
                )
            else:
                unresolved.append({
                    "code": "unresolved_ref",
                    "ref": str(ref),
                    "owner": claim_id,
                    "detail": "claim counterevidence does not resolve",
                })
        for ref in _list(claim.get("qualifications")):
            kind, target = _resolve_ref(str(ref), span_by_id, source_by_id, ref_to_sources, ref_to_spans)
            if target:
                _add_edge(
                    edges,
                    target,
                    claim_node,
                    "qualifies",
                    "explicit",
                    "claim.qualifications resolves to a graph node",
                    _relative(project, paths["claim"]),
                )

    claim_by_id: Dict[str, str] = {}
    if claim_node:
        claim_by_id[str(claim.get("claim_id") or "")] = claim_node
    paper = payloads.get("paper") or {}
    manuscript_node = ""
    if paper:
        manuscript_node = _add_node(
            nodes,
            project,
            run_id,
            "manuscript",
            str(paper.get("paper_id") or "paper"),
            paper.get("title") or "Manuscript",
            paths["paper"],
            paper,
            metadata={"claims": paper.get("claims") or [], "slots": len(_list(paper.get("slots")))},
        )
        paper_claim_ids = [str(item) for item in _list(paper.get("claims")) if str(item)]
        draft_refs = {
            str(ref)
            for section in _list(paper.get("draft"))
            if isinstance(section, dict)
            for ref in _list(section.get("evidence_refs"))
            if str(ref)
        }
        bound_protocol_id = next((ref for ref in sorted(draft_refs) if ref in protocol_by_id), "")
        for slot in _list(paper.get("slots")):
            if not isinstance(slot, dict):
                continue
            slot_id = str(slot.get("slot_id") or "")
            if not slot_id:
                continue
            slot_node = _add_node(
                nodes,
                project,
                run_id,
                "manuscript_slot",
                slot_id,
                slot_id,
                paths["paper"],
                slot,
                metadata={
                    "status": slot.get("status"),
                    "claim_id": slot.get("claim_id"),
                    "section": slot.get("section"),
                },
            )
            _add_edge(
                edges,
                manuscript_node,
                slot_node,
                "contains",
                "derived",
                "paper.slots contains slot_id",
                _relative(project, paths["paper"]),
            )
            slot_claim_id = str(slot.get("claim_id") or "")
            if slot_claim_id in claim_by_id:
                _add_edge(
                    edges,
                    slot_node,
                    claim_by_id[slot_claim_id],
                    "binds",
                    "explicit",
                    "paper slot.claim_id resolves to claim.claim_id",
                    _relative(project, paths["paper"]),
                )
            elif slot_id == "result.primary" and len(paper_claim_ids) == 1 and paper_claim_ids[0] in claim_by_id:
                _add_edge(
                    edges,
                    slot_node,
                    claim_by_id[paper_claim_ids[0]],
                    "binds",
                    "derived",
                    "single top-level paper claim binds result.primary",
                    _relative(project, paths["paper"]),
                )
            elif slot_id == "method.protocol" and bound_protocol_id:
                _add_edge(
                    edges,
                    slot_node,
                    protocol_by_id[bound_protocol_id],
                    "binds",
                    "explicit",
                    "method draft evidence_refs resolves to protocol.protocol_id",
                    _relative(project, paths["paper"]),
                )
            elif str(slot.get("status") or "").startswith("bound_"):
                if slot.get("status") == "bound_claim":
                    unresolved.append({
                        "code": "unresolved_ref",
                        "ref": slot_claim_id,
                        "owner": slot_id,
                        "detail": "bound manuscript slot has no resolvable claim",
                    })
                else:
                    issues.append({
                        "code": "slot_binding_incomplete",
                        "detail": "manuscript slot %s declares %s but retains no resolvable artifact ID"
                        % (slot_id, slot.get("status")),
                    })

    figure = payloads.get("figure") or {}
    if figure:
        figure_id = str(figure.get("figure_id") or figure.get("id") or "figure")
        figure_node = _add_node(
            nodes,
            project,
            run_id,
            "figure",
            figure_id,
            figure.get("caption") or figure_id,
            paths["figure"],
            figure,
            metadata={
                "kind": figure.get("kind"),
                "schematic": figure.get("schematic"),
                "claim_id": figure.get("claim_id"),
                "evidence_id": figure.get("evidence_id"),
            },
        )
        figure_claim = str(figure.get("claim_id") or "")
        if figure_claim in claim_by_id:
            _add_edge(
                edges,
                figure_node,
                claim_by_id[figure_claim],
                "binds",
                "explicit",
                "figure manifest claim_id resolves to claim.claim_id",
                _relative(project, paths["figure"]),
            )

    closure = payloads.get("closure") or {}
    closure_node = ""
    if closure:
        closure_node = _add_node(
            nodes,
            project,
            run_id,
            "closure",
            str(closure.get("report_id") or "closure"),
            "Closure report",
            paths["closure"],
            closure,
            metadata={"status": closure.get("status"), "checks": closure.get("checks") or []},
        )
    signature = payloads.get("signature") or {}
    if signature:
        signature_node = _add_node(
            nodes,
            project,
            run_id,
            "signature",
            str(signature.get("signature_id") or "signature"),
            "Closure signature",
            paths["signature"],
            signature,
            metadata={
                "report_id": signature.get("report_id"),
                "signature_scheme": signature.get("signature_scheme"),
                "submission": signature.get("submission"),
            },
        )
        if closure_node and str(signature.get("report_id") or "") == str(closure.get("report_id") or ""):
            _add_edge(
                edges,
                signature_node,
                closure_node,
                "binds",
                "explicit",
                "signature.report_id matches closure.report_id",
                _relative(project, paths["signature"]),
            )
    export = payloads.get("export") or {}
    if export:
        export_node = _add_node(
            nodes,
            project,
            run_id,
            "export",
            str(export.get("report_id") or "export"),
            "Export manifest",
            paths["export"],
            export,
            metadata={"submission": export.get("submission"), "files": export.get("files") or {}},
        )
        if closure_node and str(export.get("report_id") or "") == str(closure.get("report_id") or ""):
            _add_edge(
                edges,
                export_node,
                closure_node,
                "derives_from",
                "explicit",
                "export.report_id matches closure.report_id",
                _relative(project, paths["export"]),
            )

    graph_payload = {
        "schema_version": EVIDENCE_GRAPH_SCHEMA,
        "generated_at": _now(),
        "source_fingerprint": build_fingerprint(),
        "read_only": True,
        "base": {"project": project.name, "run_id": run_id},
        "provenance": {name: _relative(project, path) for name, path in paths.items()},
        "boundary": (
            "read-only structural evidence graph; explicit and derived edges are separated; "
            "no supports edge is inferred from lexical overlap; graph completeness is not scientific correctness"
        ),
        "nodes": [nodes[key] for key in sorted(nodes)],
        "edges": edges,
        "unresolved_refs": unresolved,
        "issues": issues,
    }
    graph_payload["graph_sha256"] = _hash_json({
        "nodes": graph_payload["nodes"],
        "edges": graph_payload["edges"],
        "unresolved_refs": graph_payload["unresolved_refs"],
        "issues": graph_payload["issues"],
    })
    return graph_payload


def audit_evidence_graph(project: Path, run_id: str, graph: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    graph = graph or build_evidence_graph(project, run_id)
    nodes = {str(node.get("node_id")): node for node in _list(graph.get("nodes"))}
    outgoing: Dict[str, List[Dict[str, Any]]] = {}
    for edge in _list(graph.get("edges")):
        source = str(edge.get("source") or "")
        target = str(edge.get("target") or "")
        if source in nodes and target in nodes:
            outgoing.setdefault(source, []).append(edge)
        else:
            graph.setdefault("issues", []).append({
                "code": "broken_edge",
                "detail": "edge %s has a missing endpoint" % edge.get("relation_id"),
            })

    unsupported: List[Dict[str, str]] = []
    for node in nodes.values():
        if node.get("kind") != "claim":
            continue
        claim_id = str(node.get("business_id") or node.get("node_id"))
        paths = outgoing.get(str(node.get("node_id")), [])
        has_ea = any(nodes.get(str(edge.get("target")), {}).get("kind") == "ea" for edge in paths)
        has_span_or_source = any(
            nodes.get(str(edge.get("target")), {}).get("kind") in ("span", "source_document")
            for edge in paths
        )
        if not has_ea and not has_span_or_source:
            unsupported.append({
                "claim_id": claim_id,
                "node_id": node.get("node_id"),
                "detail": "no resolvable EA or Span/source citation path",
            })

    counterevidence = [
        edge for edge in _list(graph.get("edges"))
        if edge.get("relation") in ("refutes", "qualifies")
        and nodes.get(str(edge.get("target") or ""), {}).get("kind") in ("claim", "idea")
    ]
    unresolved = list(graph.get("unresolved_refs") or [])
    issues = list(graph.get("issues") or [])
    blocking_codes = {"unresolved_ref", "hash_mismatch", "path_escape", "broken_edge"}
    blocked = bool(unsupported or unresolved or any(item.get("code") in blocking_codes for item in issues))
    review = bool(
        counterevidence
        or any(item.get("code") in ("span_provenance_incomplete", "slot_binding_incomplete") for item in issues)
    )
    status = "blocked" if blocked else ("needs_review" if review else "clean")
    return {
        "schema_version": EVIDENCE_GRAPH_AUDIT_SCHEMA,
        "generated_at": _now(),
        "source_fingerprint": build_fingerprint(),
        "read_only": True,
        "base": graph.get("base") or {},
        "provenance": graph.get("provenance") or {},
        "boundary": (
            "read-only graph audit; clean means structural identity and references resolve, not semantic "
            "entailment, scientific correctness, peer review or export permission"
        ),
        "status": status,
        "graph_sha256": graph.get("graph_sha256"),
        "summary": {
            "nodes": len(nodes),
            "edges": len(_list(graph.get("edges"))),
            "unsupported_claims": len(unsupported),
            "unresolved_refs": len(unresolved),
            "counterevidence": len(counterevidence),
            "issues": len(issues),
        },
        "unsupported_claims": unsupported,
        "unresolved_refs": unresolved,
        "counterevidence": counterevidence,
        "issues": issues,
    }
