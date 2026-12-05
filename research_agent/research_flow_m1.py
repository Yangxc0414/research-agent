"""M1 evidence spans and LLM audit/repair helpers."""

import json
import re
from copy import deepcopy
from pathlib import Path

from .adapters.research_models import _complete_json
from .canonical import canonical_sha256
from .models import ModelRequiredError, ModelTurnPending
from .research_flow_radar import solution_stage_card

_SCHEMA_PATH = Path(__file__).resolve().parents[1] / "modules" / "research-flow" / "schemas" / "m1-output.schema.json"


def load_m1_schema():
    return json.loads(_SCHEMA_PATH.read_text(encoding="utf-8"))


def evidence_spans(context):
    spans = []
    for row in context:
        text = str(row.get("text") or "")
        sections = row.get("sections") or [{"section": row.get("section", ""), "page": row.get("page"), "offset": 0}]
        for index, section in enumerate(sections):
            start = int(section.get("offset") or 0)
            end = int(sections[index + 1].get("offset") or len(text)) if index + 1 < len(sections) else len(text)
            span_text = text[start:end].strip()
            if not span_text:
                continue
            span_id = "M1-" + canonical_sha256({"ref": row["ref"], "start": start, "end": end})[:16]
            spans.append({
                "span_id": span_id,
                "source_id": row["source_id"],
                "context_ref": row["ref"],
                "section": section.get("section", row.get("section", "")),
                "page": section.get("page", row.get("page")),
                "text": span_text,
                "text_start": start,
                "origin_kind": row.get("kind", "literature"),
            })
    return spans


def compact_spans(spans):
    return [{
        "span_id": row["span_id"],
        "ref": row["context_ref"],
        "source_id": row["source_id"],
        "page": row.get("page"),
        "section": row.get("section", ""),
        "preview": re.sub(r"\s+", " ", row["text"])[:280],
    } for row in spans]


def _referenced_spans(candidate, span_by_id):
    referenced = []
    seen = set()
    problems = candidate.get("problems")
    for problem in problems if isinstance(problems, list) else []:
        if not isinstance(problem, dict):
            continue
        evidence_rows = problem.get("evidence")
        for evidence in evidence_rows if isinstance(evidence_rows, list) else []:
            if not isinstance(evidence, dict):
                continue
            span_id = evidence.get("span_id")
            if not isinstance(span_id, str) or span_id in seen:
                continue
            seen.add(span_id)
            span = span_by_id.get(span_id)
            if span is not None:
                referenced.append(deepcopy(span))
    return referenced


def _model_info(model):
    return {
        "profile_id": str(getattr(model, "profile_id", "") or ""),
        "model": str(getattr(model, "model_name", "") or ""),
    }


def audit_and_repair(model, candidate, span_by_id, schema, prompt_dir):
    validator_prompt = (prompt_dir / "m1-validate-candidate.md").read_text(encoding="utf-8")
    repair_prompt = (prompt_dir / "m1-repair-candidate.md").read_text(encoding="utf-8")

    def audit(value):
        payload = {
            "task": "m1_validate",
            "candidate": value,
            "schema": schema,
            "available_refs": sorted({row["context_ref"] for row in span_by_id.values()}),
            "referenced_spans": _referenced_spans(value, span_by_id),
        }
        return _complete_json(model, validator_prompt, payload, strict=True)

    trace = {"generator_response": deepcopy(candidate), "validator_response": None,
             "repair_response": None, "final_validator_response": None}
    report = {"ok": False, "issues": [], "warnings": []}
    try:
        report = audit(candidate)
        trace["validator_response"] = deepcopy(report)
        if report.get("ok") is not True:
            repair_payload = {
                "task": "m1_repair",
                "candidate": candidate,
                "issues": report.get("issues") or [],
                "warnings": report.get("warnings") or [],
                "available_spans": compact_spans(list(span_by_id.values())),
                "schema": schema,
            }
            repaired = _complete_json(model, repair_prompt, repair_payload, strict=True)
            trace["repair_response"] = deepcopy(repaired)
            report = audit(repaired)
            candidate = repaired
    except ModelTurnPending:
        raise
    except ModelRequiredError:
        report = dict(report, ok=False, status="review_incomplete",
                      summary="DeepSeek 附加审阅未完成，已保留审阅前的问题候选。")
    trace["final_validator_response"] = deepcopy(report)
    report["model"] = _model_info(model)
    report["independent"] = False
    return candidate, report, trace


def resolve_candidate_evidence(candidate, span_by_id, included_refs):
    """Resolve source excerpts without applying formatting rules to the whole answer."""
    problems, selected = [], {}
    unresolved_evidence = incomplete_stages = 0
    rows = candidate.get("problems")
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        statement, label = row.get("statement"), row.get("problem_stage")
        if not all(isinstance(value, str) and value.strip() for value in (statement, label)):
            incomplete_stages += 1
            continue
        statement, label = statement.strip(), label.strip()
        matches, evidence_items = {}, []
        evidence_rows = row.get("evidence")
        for item in evidence_rows if isinstance(evidence_rows, list) else []:
            span_id = item.get("span_id") if isinstance(item, dict) else None
            span = span_by_id.get(span_id) if isinstance(span_id, str) else None
            if span is None or (span["context_ref"] not in included_refs and span["source_id"] != "OBS-USER"):
                unresolved_evidence += 1
                continue
            if span_id not in matches:
                matches[span_id] = span
                evidence_items.append(deepcopy(item))
        if not matches:
            continue
        refs = ["P:" + span_id for span_id in matches]
        descriptor = row.get("stage_card")
        try:
            solution_stage_card(label, descriptor, "", refs)
        except ValueError:
            descriptor = None
        if descriptor is None:
            incomplete_stages += 1
        problem = {"statement": statement, "problem_stage": label, "evidence_refs": refs,
                   "stage_card": deepcopy(descriptor), "evidence": evidence_items}
        for key in ("confidence", "research_need", "minimum_validation"):
            if isinstance(row.get(key), str):
                problem[key] = row[key]
        selected.update(matches)
        problems.append(problem)
    return problems, list(selected.values()), unresolved_evidence, incomplete_stages
