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

    def visit(value):
        if isinstance(value, dict):
            span_id = value.get("span_id")
            if isinstance(span_id, str) and span_id not in seen:
                seen.add(span_id)
                span = span_by_id.get(span_id)
                if span is not None:
                    referenced.append(deepcopy(span))
            for child in value.values():
                visit(child)
        elif isinstance(value, list):
            for child in value:
                visit(child)

    visit(candidate)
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
            if isinstance(repaired, dict) and isinstance(repaired.get("candidate"), dict):
                repaired = repaired["candidate"]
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


def _as_string_list(value):
    if isinstance(value, list):
        return [str(item).strip() for item in value if isinstance(item, str) and str(item).strip()]
    if isinstance(value, str):
        return [item.strip() for item in re.split(r"[,，;；\n]", value) if item.strip()]
    return []


def _resolve_evidence_items(items, span_by_id, included_refs, path, selected, stats):
    resolved = []
    for index, item in enumerate(items if isinstance(items, list) else []):
        if not isinstance(item, dict):
            stats["unresolved_evidence"] += 1
            continue
        span_id = item.get("span_id")
        span = span_by_id.get(span_id) if isinstance(span_id, str) else None
        if span is None or (span["context_ref"] not in included_refs and span["source_id"] != "OBS-USER"):
            stats["unresolved_evidence"] += 1
            continue
        row = deepcopy(item)
        row["span_id"] = span_id
        resolved.append(row)
        selected[span_id] = deepcopy(span)
    return resolved


def _rows_with_ids(rows, stats):
    result = []
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        identifier = row.get("id")
        if not isinstance(identifier, str) or not identifier:
            stats["incomplete_objects"] += 1
            continue
        result.append(row)
    return result


def resolve_problem_map(candidate, span_by_id, included_refs):
    raw = candidate.get("problem_map") if isinstance(candidate, dict) else None
    stats = {"unresolved_evidence": 0, "incomplete_objects": 0, "duplicate_ids": 0,
             "relationship_errors": 0, "incomplete_stages": 0, "basis_corrections": 0}
    if not isinstance(raw, dict):
        return None, [], stats
    problem_map = deepcopy(raw)
    selected = {}
    collections = {}
    for key in ("directions", "problems", "pipeline_stages", "intervention_stages", "interventions"):
        rows = problem_map.get(key)
        collections[key] = _rows_with_ids(rows, stats)

    directions = []
    seen_direction_ids = set()
    for row in collections["directions"]:
        if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip()
                                                for key in ("id", "title", "summary")):
            stats["incomplete_objects"] += 1
            continue
        temp_selected = {}
        evidence = _resolve_evidence_items(row.get("evidence"), span_by_id, included_refs,
                                           "directions." + row["id"], temp_selected, stats)
        if not evidence:
            continue
        item = deepcopy(row)
        item["evidence"] = evidence
        item["deduplicated_source_count"] = len({span_by_id[entry["span_id"]]["source_id"] for entry in evidence
                                                   if span_by_id[entry["span_id"]]["source_id"] != "OBS-USER"})
        if item["id"] in seen_direction_ids:
            stats["duplicate_ids"] += 1
            continue
        seen_direction_ids.add(item["id"])
        selected.update(temp_selected)
        directions.append(item)
    direction_ids = {row["id"] for row in directions}

    problems = []
    seen_problem_ids = set()
    for row in collections["problems"]:
        if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip()
                                                for key in ("id", "direction_id", "statement")):
            stats["incomplete_objects"] += 1
            continue
        if row["direction_id"] not in direction_ids:
            stats["relationship_errors"] += 1
            continue
        temp_selected = {}
        evidence = _resolve_evidence_items(row.get("evidence"), span_by_id, included_refs,
                                           "problems." + row["id"], temp_selected, stats)
        if not evidence:
            continue
        item = deepcopy(row)
        item["evidence"] = evidence
        item["counter_evidence"] = _resolve_evidence_items(row.get("counter_evidence"), span_by_id,
                                                           included_refs, "problems." + row["id"], temp_selected, stats)
        if item["id"] in seen_problem_ids:
            stats["duplicate_ids"] += 1
            continue
        seen_problem_ids.add(item["id"])
        selected.update(temp_selected)
        problems.append(item)
    problem_ids = {row["id"] for row in problems}
    for direction in directions:
        direction["problem_ids"] = [row["id"] for row in problems if row["direction_id"] == direction["id"]]
    directions = [row for row in directions if row["problem_ids"]]
    direction_ids = {row["id"] for row in directions}
    problems = [row for row in problems if row["direction_id"] in direction_ids]
    problem_ids = {row["id"] for row in problems}

    pipeline_stages = []
    seen_pipeline_ids = set()
    for row in collections["pipeline_stages"]:
        if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip()
                                                for key in ("id", "label", "description", "status")):
            stats["incomplete_objects"] += 1
            continue
        temp_selected = {}
        evidence = _resolve_evidence_items(row.get("evidence"), span_by_id, included_refs,
                                           "pipeline_stages." + row["id"], temp_selected, stats)
        if not evidence:
            continue
        item = deepcopy(row)
        item["evidence"] = evidence
        item["inputs"] = _as_string_list(row.get("inputs"))
        item["outputs"] = _as_string_list(row.get("outputs"))
        if item["id"] in seen_pipeline_ids:
            stats["duplicate_ids"] += 1
            continue
        seen_pipeline_ids.add(item["id"])
        selected.update(temp_selected)
        pipeline_stages.append(item)
    pipeline_ids = {row["id"] for row in pipeline_stages}

    intervention_stages = []
    seen_stage_ids = set()
    for row in collections["intervention_stages"]:
        required = ("id", "label", "domain_description", "cross_domain_function", "status")
        if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip() for key in required):
            stats["incomplete_stages"] += 1
            continue
        inputs = _as_string_list(row.get("inputs"))
        outputs = _as_string_list(row.get("outputs"))
        constraints = _as_string_list(row.get("constraints"))
        try:
            solution_stage_card(row["label"], {"purpose": row["cross_domain_function"],
                                               "inputs": inputs, "outputs": outputs,
                                               "constraints": constraints}, "", [])
        except ValueError:
            stats["incomplete_stages"] += 1
            continue
        stage_refs = row.get("pipeline_stage_ids") if isinstance(row.get("pipeline_stage_ids"), list) else []
        if not stage_refs or any(not isinstance(ref, str) or ref not in pipeline_ids for ref in stage_refs):
            stats["relationship_errors"] += 1
            continue
        temp_selected = {}
        evidence = _resolve_evidence_items(row.get("evidence"), span_by_id, included_refs,
                                           "intervention_stages." + row["id"], temp_selected, stats)
        if not evidence:
            continue
        item = deepcopy(row)
        item["evidence"] = evidence
        item["inputs"] = inputs
        item["outputs"] = outputs
        item["constraints"] = constraints
        if item["id"] in seen_stage_ids:
            stats["duplicate_ids"] += 1
            continue
        seen_stage_ids.add(item["id"])
        selected.update(temp_selected)
        intervention_stages.append(item)
    stage_ids = {row["id"] for row in intervention_stages}

    interventions = []
    relation_pairs = set()
    seen_relation_ids = set()
    stage_status = {row["id"]: row.get("status") for row in intervention_stages}
    for row in collections["interventions"]:
        required = ("id", "problem_id", "stage_id", "intervention_reason", "expected_observation")
        if not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip() for key in required):
            stats["incomplete_objects"] += 1
            continue
        if row["problem_id"] not in problem_ids or row["stage_id"] not in stage_ids:
            stats["relationship_errors"] += 1
            continue
        temp_selected = {}
        evidence = _resolve_evidence_items(row.get("selection_evidence"), span_by_id, included_refs,
                                           "interventions." + row["id"], temp_selected, stats)
        if not evidence:
            continue
        pair = (row["problem_id"], row["stage_id"])
        if row["id"] in seen_relation_ids or pair in relation_pairs:
            stats["duplicate_ids"] += 1
            continue
        seen_relation_ids.add(row["id"])
        relation_pairs.add(pair)
        item = deepcopy(row)
        item["selection_evidence"] = evidence
        expected_basis = "model_inferred" if stage_status.get(row["stage_id"]) == "inferred_intervention" else "paper_reported"
        if item.get("basis") != expected_basis:
            stats["basis_corrections"] += 1
        item["basis"] = expected_basis
        selected.update(temp_selected)
        interventions.append(item)

    problem_map["directions"] = directions
    problem_map["problems"] = problems
    problem_map["pipeline_stages"] = pipeline_stages
    problem_map["intervention_stages"] = intervention_stages
    problem_map["interventions"] = interventions
    problem_map["sha256"] = canonical_sha256(problem_map)
    return problem_map, list(selected.values()), stats


def flatten_problem_map(problem_map):
    problems = []
    stages = {row["id"]: row for row in problem_map.get("intervention_stages", [])}
    by_problem = {}
    for relation in problem_map.get("interventions", []):
        by_problem.setdefault(relation["problem_id"], []).append(relation)
    for row in problem_map.get("problems", []):
        relations = by_problem.get(row["id"], [])
        stage = stages.get(relations[0]["stage_id"]) if relations else None
        refs = ["P:" + item["span_id"] for item in row.get("evidence", [])]
        if not refs:
            continue
        problem = {"statement": row["statement"], "problem_stage": stage["label"] if stage else "待选择",
                   "evidence_refs": refs, "direction_id": row["direction_id"], "problem_map_id": row["id"],
                   "evidence": row.get("evidence", []), "counter_evidence": row.get("counter_evidence", [])}
        for key in ("research_need", "minimum_validation", "confidence"):
            if key in row:
                problem[key] = row[key]
        if stage:
            problem["stage_card"] = {"purpose": stage["cross_domain_function"], "inputs": stage["inputs"],
                                     "outputs": stage["outputs"], "constraints": stage["constraints"]}
        problems.append(problem)
    return problems
