"""Compile a method-bound research blueprint from existing advisory planners."""

import hashlib
import json
import re
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional

from .canonical import canonical_json
from .efficacy_compiler import METHOD_STEPS, CompileError, compile_plan
from .frontier_radar import FrontierError, compile_frontier_plan
from .paths import build_fingerprint
from .process_orchestration import orchestration_plan_with_why
from .workflow_orchestration import EvidenceState, WorkflowError, compile_workflow

BLUEPRINT_SCHEMA = "research-blueprint-0.1"
BLUEPRINT_AUDIT_SCHEMA = "research-blueprint-audit-0.1"
GENERATION_REGISTRY_PATH = Path(__file__).resolve().parents[1] / "modules" / "research-blueprint" / "registry.json"
_CANDIDATE_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$")


class BlueprintError(ValueError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _canonical(value: Any) -> str:
    return canonical_json(value)


def _digest(value: Any) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _list(value: Any) -> List[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any, limit: int = 0) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text[:limit] if limit else text


def _candidate(frontier: Dict[str, Any], candidate_id: str) -> Optional[Dict[str, Any]]:
    for item in _list(frontier.get("candidates")):
        if isinstance(item, dict) and str(item.get("candidate_id") or "") == candidate_id:
            return item
    for review in _list((frontier.get("review") or {}).get("technical_combinations")):
        if not isinstance(review, dict):
            continue
        proposal = review.get("proposal") if isinstance(review.get("proposal"), dict) else {}
        if str(proposal.get("candidate_id") or proposal.get("proposal_id") or "") == candidate_id:
            merged = dict(proposal)
            merged.setdefault("candidate_id", candidate_id)
            merged.setdefault("method_id", review.get("method_id") or proposal.get("method_id"))
            merged.setdefault("claim_strength", review.get("claim_strength") or proposal.get("claim_strength"))
            return merged
    return None


def _default_writing_contract() -> Dict[str, List[str]]:
    return {
        "abstract": [
            "pain_point", "prior_work_gap", "core_challenge",
            "method_response", "quantified_evidence", "application_effect",
        ],
        "introduction": ["challenge_decomposition", "concrete_case"],
        "related_work": ["comparison_table", "novelty_and_necessity"],
        "method": ["module_maps_to_challenge", "io_handoff", "design_protocol"],
        "experiments": ["research_question", "dataset", "evaluation_criteria", "result_maps_to_question"],
        "results": ["verified_claim", "uncertainty", "scope"],
        "discussion": ["why_it_works", "limitations", "threats", "human_ai_cocreation_value"],
        "conclusion": ["only_licensed_claims"],
    }


@lru_cache(maxsize=1)
def _generation_registry() -> Dict[str, Any]:
    try:
        payload = json.loads(GENERATION_REGISTRY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BlueprintError("cannot load evidence generation registry: %s" % exc)
    if not isinstance(payload, dict) or not isinstance(payload.get("steps"), dict):
        raise BlueprintError("invalid evidence generation registry")
    return payload


def _evidence_generation_plan(
    method_id: str,
    method_contract: Dict[str, Any],
    allowed_steps: List[str],
) -> Dict[str, Any]:
    registry = _generation_registry()
    step_costs = {str(item.get("id")): int(item.get("cost") or 0) for item in METHOD_STEPS}
    required = [
        str(item) for item in _list(method_contract.get("collection_steps")) if str(item)
    ]
    flip_step = str((method_contract.get("flip_test") or {}).get("step") or "")
    if flip_step and flip_step not in required:
        required.append(flip_step)
    plans = []
    unplanned = []
    for step_id in required:
        spec = (registry.get("steps") or {}).get(step_id)
        if not isinstance(spec, dict):
            unplanned.append(step_id)
            continue
        plans.append({
            "step_id": step_id,
            "authorized": step_id in allowed_steps,
            "estimated_cost": step_costs.get(step_id, 0),
            "acquisition_mode": spec.get("acquisition_mode"),
            "collector": spec.get("collector"),
            "raw_outputs": list(spec.get("raw_outputs") or []),
            "api_assistance": list(spec.get("api_assistance") or []),
            "required_provenance": list(spec.get("required_provenance") or []),
            "evidence_eligible": False,
            "promotion_rule": registry.get("promotion_rule"),
        })
    return {
        "schema_version": "evidence-generation-plan-0.1",
        "status": "planned" if not unplanned else "incomplete",
        "method_id": method_id,
        "steps": plans,
        "unplanned_steps": unplanned,
        "authorized_steps": [step for step in required if step in allowed_steps],
        "estimated_cost": sum(step_costs.get(step, 0) for step in required),
        "api_policy": dict(registry.get("api_policy") or {}),
        "boundary": registry.get("boundary"),
    }


def compile_blueprint(payload: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(payload, dict):
        raise BlueprintError("blueprint payload must be an object")
    frontier_ledger = payload.get("frontier_ledger")
    if not isinstance(frontier_ledger, dict):
        raise BlueprintError("frontier_ledger is required")
    candidate_id = _text(payload.get("candidate_id"), 160)
    if not _CANDIDATE_RE.match(candidate_id):
        raise BlueprintError("candidate_id is required")
    brief = payload.get("brief") if isinstance(payload.get("brief"), dict) else {}
    evidence = payload.get("evidence_ledger") if isinstance(payload.get("evidence_ledger"), dict) else {}
    evidence_state = payload.get("evidence_state") if isinstance(payload.get("evidence_state"), dict) else {}
    budget = payload.get("budget", 10)
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise BlueprintError("budget must be a non-negative integer")
    allowed_steps = [_text(item, 80) for item in _list(payload.get("allowed_steps")) if _text(item, 80)]
    max_cycles = payload.get("max_cycles", 3)
    if isinstance(max_cycles, bool) or not isinstance(max_cycles, int) or max_cycles < 1:
        raise BlueprintError("max_cycles must be >= 1")

    try:
        frontier = compile_frontier_plan(frontier_ledger)
    except (FrontierError, ValueError, TypeError) as exc:
        raise BlueprintError("frontier compilation failed: %s" % exc)
    if frontier.get("status") != "composed":
        return {
            "schema_version": BLUEPRINT_SCHEMA,
            "generated_at": _now(),
            "source_fingerprint": build_fingerprint(),
            "read_only": True,
            "base": {"candidate_id": candidate_id},
            "provenance": {"frontier_plan_sha256": frontier.get("plan_sha256")},
            "boundary": "advisory blueprint only; no Claim/EA/gate/signature or experiment is created",
            "status": "refused",
            "refusal": frontier.get("refusal") or {"reason": "frontier_not_composed"},
            "gaps": [],
            "composition_search_space": {
                "candidate_ids": [],
                "hard_filters": ["frontier_composed", "explicit_candidate", "method_license", "port_compatibility"],
                "note": "no search over an empty or refused frontier plan",
            },
        }

    candidate = _candidate(frontier, candidate_id)
    if candidate is None:
        available = [str(item.get("candidate_id")) for item in _list(frontier.get("candidates")) if isinstance(item, dict)]
        return {
            "schema_version": BLUEPRINT_SCHEMA,
            "generated_at": _now(),
            "source_fingerprint": build_fingerprint(),
            "read_only": True,
            "base": {"candidate_id": candidate_id},
            "provenance": {"frontier_plan_sha256": frontier.get("plan_sha256")},
            "boundary": "advisory blueprint only; candidate selection stays explicit",
            "status": "refused",
            "refusal": {
                "reason": "candidate_not_found",
                "detail": "candidate_id does not resolve in the compiled frontier plan",
                "available_candidate_ids": available,
            },
            "gaps": [],
            "composition_search_space": {
                "candidate_ids": available,
                "hard_filters": ["frontier_composed", "explicit_candidate", "method_license", "port_compatibility"],
                "note": "choose a candidate explicitly; the compiler never performs G1",
            },
        }

    method_id = _text(candidate.get("method_id"), 80)
    claim_strength = _text(candidate.get("claim_strength") or brief.get("claim_strength"), 80)
    domain = _text(frontier.get("domain") or brief.get("domain") or "generic", 160)
    question = _text(candidate.get("problem_statement") or brief.get("question"), 1000)
    if not method_id:
        raise BlueprintError("candidate has no method_id")
    if not claim_strength:
        raise BlueprintError("candidate or brief must declare claim_strength")
    if brief.get("claim_strength") and str(brief.get("claim_strength")) != claim_strength:
        raise BlueprintError("candidate claim_strength conflicts with brief claim_strength")
    if not question:
        raise BlueprintError("candidate problem statement or brief question is required")

    security_plan = None
    if payload.get("security_assessment") is not None:
        from .security_assessment import compile_plan as compile_security_plan

        security_plan = compile_security_plan(payload.get("security_assessment"))
        if security_plan.get("status") == "refused":
            return {
                "schema_version": BLUEPRINT_SCHEMA,
                "generated_at": _now(),
                "source_fingerprint": build_fingerprint(),
                "read_only": True,
                "base": {"candidate_id": candidate_id},
                "provenance": {"frontier_plan_sha256": frontier.get("plan_sha256")},
                "boundary": "advisory blueprint only; security assessment authorization refused",
                "status": "refused",
                "refusal": {"reason": "security_assessment_refused", "detail": security_plan.get("reasons") or []},
                "gaps": [],
                "security_assessment_plan": security_plan,
            }

    try:
        efficacy = compile_plan(
            {
                "question": question,
                "claim_strength": claim_strength,
                "domain": domain,
                "method_id": method_id,
                "component_claim": bool(candidate.get("technical_combination")),
            },
            evidence,
            budget,
            allowed_steps,
            method_id,
        )
    except (CompileError, ValueError, TypeError) as exc:
        raise BlueprintError("efficacy compilation failed: %s" % exc)

    try:
        orchestration = orchestration_plan_with_why(method_id)
    except (ValueError, TypeError, KeyError) as exc:
        raise BlueprintError("method orchestration failed: %s" % exc)

    state = EvidenceState(
        ports=evidence_state.get("ports") if isinstance(evidence_state.get("ports"), dict) else {},
        facts=evidence_state.get("facts") if isinstance(evidence_state.get("facts"), dict) else {},
    )
    try:
        workflow = compile_workflow(method_id, state, max_cycles=max_cycles).to_dict()
    except (WorkflowError, ValueError, TypeError, KeyError) as exc:
        raise BlueprintError("workflow compilation failed: %s" % exc)

    method_contract = efficacy.get("method_contract") or {}
    evidence_generation_plan = _evidence_generation_plan(method_id, method_contract, allowed_steps)
    evidence_requirements = {
        "canonical_evidence_form": method_contract.get("canonical_evidence_form") or candidate.get("required_evidence", {}).get("canonical_evidence_form"),
        "independence_key": method_contract.get("independence_key") or candidate.get("required_evidence", {}).get("independence_key"),
        "min_independent_sources": method_contract.get("min_independent_sources") or candidate.get("required_evidence", {}).get("min_independent_sources"),
        "required_provenance": method_contract.get("required_provenance") or candidate.get("required_evidence", {}).get("required_provenance") or [],
        "held_evidence": efficacy.get("held_evidence") or {},
        "reachable_evidence": efficacy.get("reachable_evidence") or {},
        "allowed_steps": allowed_steps,
        "note": "allowed_steps are authorizations, not executed evidence",
    }
    technical = candidate.get("technical_combination") if isinstance(candidate.get("technical_combination"), dict) else {}
    modules = [
        {
            "concept": component.get("concept"),
            "input": component.get("input"),
            "output": component.get("output"),
            "handoff": component.get("handoff"),
            "signal_ref": component.get("signal_ref"),
        }
        for component in _list(technical.get("components"))
        if isinstance(component, dict)
    ]
    if not modules:
        modules = [{
            "concept": candidate.get("concept"),
            "input": "research problem + declared evidence",
            "output": candidate.get("composition_link", {}).get("expected_observation"),
            "handoff": "",
            "signal_ref": (candidate.get("frontier_signal_refs") or [None])[0],
        }]
    writing_contract = {
        "challenge_id": candidate.get("problem_id"),
        "method_modules": modules,
        "research_question_id": "RQ-" + candidate_id,
        "research_question": question,
        "evidence_requirement": evidence_requirements,
        "security_assessment_plan_sha256": (security_plan or {}).get("plan_sha256", ""),
        "sections": candidate.get("writing_contract") or _default_writing_contract(),
        "rules": [
            "每个方法模块必须映射到一个 challenge",
            "每个 RQ 必须映射到 evidence requirement 与 manuscript section",
            "没有 verified evidence 的结果槽位保持 pending",
            "摘要与引言不得出现未在结果节验证的量化主张",
        ],
    }
    review_scope = {
        "pre_g1": {
            "mode": "composition_only",
            "mutable_fields": [
                "concept", "problem", "mechanism", "expected_observation",
                "baseline", "falsification", "method_id", "candidate_ranking",
            ],
            "forbidden": ["invent_sources", "auto_pass_g1", "write_claim_or_ea"],
        },
        "post_g2": {
            "mode": "frozen",
            "frozen_fields": [
                "data_snapshot", "split", "seeds", "baseline", "primary_metric",
                "stopping_rule", "analysis_plan",
            ],
            "feedback_action": "create a new protocol version and re-run; never mutate the frozen design",
        },
    }
    gaps: List[Dict[str, str]] = []
    if efficacy.get("status") != "compiled":
        gaps.append({
            "code": "efficacy_" + str((efficacy.get("refusal") or {}).get("reason") or "refused"),
            "detail": str((efficacy.get("refusal") or {}).get("detail") or "efficacy plan is not compiled"),
        })
    for item in _list(workflow.get("unsupported")):
        if isinstance(item, dict):
            gaps.append({
                "code": "workflow_unsupported",
                "detail": str(item.get("reason") or item.get("port") or item),
            })
    for step_id in _list(evidence_generation_plan.get("unplanned_steps")):
        gaps.append({
            "code": "evidence_step_unplanned",
            "detail": "no acquisition/API-assistance plan for step %s" % step_id,
        })
    if not workflow.get("nodes"):
        gaps.append({"code": "workflow_empty", "detail": "workflow has no activities"})

    if efficacy.get("status") != "compiled":
        status = "refused" if (efficacy.get("refusal") or {}).get("reason") == "method_scope_violation" else "needs_evidence"
    elif gaps:
        status = "needs_evidence"
    else:
        status = "ready_for_g1"

    frontier_hash = str(frontier.get("plan_sha256") or _digest(frontier))
    efficacy_hash = _digest(efficacy)
    orchestration_hash = _digest(orchestration)
    workflow_hash = str(workflow.get("plan_sha256") or _digest(workflow))
    writing_hash = _digest(writing_contract)
    generation_hash = _digest(evidence_generation_plan)
    security_hash = str((security_plan or {}).get("plan_sha256") or "") if security_plan else ""
    core = {
        "schema_version": BLUEPRINT_SCHEMA,
        "status": status,
        "candidate_id": candidate_id,
        "method_id": method_id,
        "claim_strength": claim_strength,
        "domain": domain,
        "question": question,
        "frontier_plan_sha256": frontier_hash,
        "efficacy_plan_sha256": efficacy_hash,
        "orchestration_plan_sha256": orchestration_hash,
        "workflow_plan_sha256": workflow_hash,
        "evidence_generation_plan_sha256": generation_hash,
        "security_assessment_plan_sha256": security_hash,
        "writing_contract_sha256": writing_hash,
        "candidate": candidate,
        "frontier_plan": frontier,
        "method_contract": method_contract,
        "efficacy_plan": efficacy,
        "orchestration_plan": orchestration,
        "workflow_plan": workflow,
        "evidence_generation_plan": evidence_generation_plan,
        "security_assessment_plan": security_plan,
        "evidence_requirements": evidence_requirements,
        "writing_contract": writing_contract,
        "review_scope": review_scope,
        "gaps": gaps,
    }
    blueprint_hash = _digest(core)
    available_candidates = [str(item.get("candidate_id")) for item in _list(frontier.get("candidates")) if isinstance(item, dict)]
    return {
        **core,
        "blueprint_id": "BP-" + blueprint_hash[:16],
        "blueprint_sha256": blueprint_hash,
        "generated_at": _now(),
        "source_fingerprint": build_fingerprint(),
        "read_only": True,
        "base": {
            "candidate_id": candidate_id,
            "method_id": method_id,
            "claim_strength": claim_strength,
            "domain": domain,
        },
        "provenance": {
            "frontier_plan_sha256": frontier_hash,
            "efficacy_plan_sha256": efficacy_hash,
            "orchestration_plan_sha256": orchestration_hash,
            "workflow_plan_sha256": workflow_hash,
            "evidence_generation_plan_sha256": generation_hash,
            "writing_contract_sha256": writing_hash,
        },
        "composition_search_space": {
            "candidate_ids": available_candidates,
            "method_ids": sorted({str(item.get("method_id")) for item in _list(frontier.get("candidates")) if isinstance(item, dict) and item.get("method_id")}),
            "evidence_step_ids": [step["step_id"] for step in _list(evidence_generation_plan.get("steps")) if isinstance(step, dict)],
            "hard_filters": [
                "frontier_composed", "explicit_candidate", "method_license",
                "port_compatibility", "evidence_requirement", "workflow_supported",
            ],
            "soft_dimensions": [
                "problem_fit", "nearest_work_headroom", "evidence_availability",
                "flip_test_affordability", "expected_cost",
            ],
            "budget": budget,
            "note": "scoring, RL or MCTS may only propose or rank blueprints inside this space",
        },
        "stop_conditions": [
            "frontier refusal", "candidate not found", "method scope violation",
            "missing evidence or provenance", "workflow unsupported", "human gate not approved",
        ],
        "boundary": (
            "advisory research blueprint; ready_for_g1 means ready for human selection, not G1/G2 approval; "
            "no Claim/EA/gate/signature/closure/export is created and no experiment is executed"
        ),
    }


def validate_blueprint(blueprint: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(blueprint, dict) or blueprint.get("schema_version") != BLUEPRINT_SCHEMA:
        return {"schema_version": BLUEPRINT_AUDIT_SCHEMA, "ok": False, "errors": ["missing or unknown blueprint schema"]}
    errors: List[str] = []
    expected = blueprint.get("blueprint_sha256")
    core = {key: value for key, value in blueprint.items() if key not in {
        "blueprint_id", "blueprint_sha256", "generated_at", "source_fingerprint",
        "read_only", "base", "provenance", "composition_search_space", "stop_conditions", "boundary",
    }}
    if not isinstance(expected, str) or expected != _digest(core):
        errors.append("blueprint_sha256 does not match the blueprint core")
    checks = {
        "frontier_plan_sha256": blueprint.get("frontier_plan_sha256"),
        "efficacy_plan_sha256": blueprint.get("efficacy_plan_sha256"),
        "orchestration_plan_sha256": blueprint.get("orchestration_plan_sha256"),
        "workflow_plan_sha256": blueprint.get("workflow_plan_sha256"),
        "evidence_generation_plan_sha256": blueprint.get("evidence_generation_plan_sha256"),
        "writing_contract_sha256": blueprint.get("writing_contract_sha256"),
    }
    for key, value in checks.items():
        if not isinstance(value, str) or not value:
            errors.append("missing " + key)
    if blueprint.get("security_assessment_plan") is not None:
        security_hash = blueprint.get("security_assessment_plan_sha256")
        if not isinstance(security_hash, str) or security_hash != str((blueprint.get("security_assessment_plan") or {}).get("plan_sha256") or ""):
            errors.append("security assessment plan hash mismatch")
    frontier_plan = blueprint.get("frontier_plan") if isinstance(blueprint.get("frontier_plan"), dict) else {}
    frontier_core = {key: value for key, value in frontier_plan.items() if key != "plan_sha256"}
    if checks["frontier_plan_sha256"] != _digest(frontier_core):
        errors.append("frontier plan hash mismatch")
    if checks["efficacy_plan_sha256"] != _digest(blueprint.get("efficacy_plan")):
        errors.append("efficacy plan hash mismatch")
    if checks["orchestration_plan_sha256"] != _digest(blueprint.get("orchestration_plan")):
        errors.append("orchestration plan hash mismatch")
    if checks["workflow_plan_sha256"] != str((blueprint.get("workflow_plan") or {}).get("plan_sha256") or ""):
        errors.append("workflow plan hash mismatch")
    if checks["evidence_generation_plan_sha256"] != _digest(blueprint.get("evidence_generation_plan")):
        errors.append("evidence generation plan hash mismatch")
    if checks["writing_contract_sha256"] != _digest(blueprint.get("writing_contract")):
        errors.append("writing contract hash mismatch")
    if blueprint.get("status") == "ready_for_g1" and blueprint.get("gaps"):
        errors.append("ready_for_g1 cannot carry gaps")
    return {
        "schema_version": BLUEPRINT_AUDIT_SCHEMA,
        "generated_at": _now(),
        "source_fingerprint": build_fingerprint(),
        "read_only": True,
        "base": blueprint.get("base") or {},
        "provenance": blueprint.get("provenance") or {},
        "boundary": "read-only blueprint integrity check; ok does not approve G1/G2 or prove scientific correctness",
        "ok": not errors,
        "errors": errors,
        "blueprint_sha256": expected,
    }
