"""Method-bound advisory efficacy compiler.

The compiler licenses a research *form*, not a conclusion: evidence shape,
independent unit, provenance and method scope must all agree. It never executes
a collection step, creates a Claim/EA/verdict, or changes a human gate.
"""

import hashlib
import json
from collections import Counter
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .canonical import canonical_json

SCHEMA_VERSION = "0.2"
REGISTRY_PATH = Path(__file__).resolve().parents[1] / "modules" / "efficacy-compiler" / "registry.json"


class CompileError(ValueError):
    """Raised for malformed inputs; never used to express insufficient evidence."""


def _canonical(value: Any) -> str:
    return canonical_json(value)


@lru_cache(maxsize=1)
def _load_registry() -> Dict[str, Any]:
    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    if registry.get("schema") != "ese-efficacy-registry-0.2":
        raise CompileError("unknown efficacy registry schema")
    strengths = registry.get("claim_strengths") or []
    forms = registry.get("evidence_forms") or {}
    rules = registry.get("inference_rules") or {}
    steps = registry.get("method_steps") or []
    methods = registry.get("methods") or {}
    if not strengths or len(strengths) != len(set(strengths)):
        raise CompileError("claim strengths must be non-empty and unique")
    if not forms or not rules or not steps or not methods:
        raise CompileError("efficacy registry is incomplete")
    step_ids = [str(item.get("id") or "") for item in steps]
    if len(step_ids) != len(set(step_ids)) or not all(step_ids):
        raise CompileError("method step ids must be non-empty and unique")
    for rule_id, rule in rules.items():
        if bool(rule.get("requires")) == bool(rule.get("requires_any")):
            raise CompileError("rule %s must declare exactly one evidence requirement" % rule_id)
        required = rule.get("requires") or rule.get("requires_any") or []
        if any(form not in forms for form in required):
            raise CompileError("rule %s references an unknown evidence form" % rule_id)
        if not set(rule.get("licenses") or []) <= set(strengths):
            raise CompileError("rule %s licenses an unknown claim strength" % rule_id)
    for method_id, contract in methods.items():
        rule = rules.get(contract.get("inference_rule"))
        if rule is None:
            raise CompileError("method %s references an unknown inference rule" % method_id)
        if contract.get("canonical_evidence_form") not in forms:
            raise CompileError("method %s references an unknown canonical evidence form" % method_id)
        licensed = set(contract.get("licenses") or [])
        if not licensed or not licensed <= set(strengths) or not licensed <= set(rule.get("licenses") or []):
            raise CompileError("method %s has an invalid inference scope" % method_id)
        allowed_steps = set(contract.get("collection_steps") or [])
        if not allowed_steps or not allowed_steps <= set(step_ids):
            raise CompileError("method %s has invalid collection steps" % method_id)
        flip = contract.get("flip_test") or {}
        if flip.get("step") not in step_ids or flip.get("rule") != contract.get("inference_rule"):
            raise CompileError("method %s has an invalid flip test" % method_id)
    return registry


REGISTRY = _load_registry()
EVIDENCE_FORMS: Dict[str, str] = dict(REGISTRY["evidence_forms"])
CLAIM_STRENGTHS: Tuple[str, ...] = tuple(REGISTRY["claim_strengths"])
INFERENCE_RULES: Dict[str, Dict[str, Any]] = dict(REGISTRY["inference_rules"])
METHOD_STEPS: Tuple[Dict[str, Any], ...] = tuple(dict(item) for item in REGISTRY["method_steps"])
FLIP_TESTS: Dict[str, Dict[str, str]] = dict(REGISTRY["generic_flip_tests"])
METHOD_CONTRACTS: Dict[str, Dict[str, Any]] = dict(REGISTRY["methods"])


def _step(step_id: str) -> Optional[Dict[str, Any]]:
    for item in METHOD_STEPS:
        if item["id"] == step_id:
            return item
    return None


def _normalise_counts(value: Any, label: str) -> Counter:
    if value is None:
        return Counter()
    if not isinstance(value, dict):
        raise CompileError("%s must be an object" % label)
    counts = Counter()
    for name, amount in value.items():
        if name not in EVIDENCE_FORMS:
            raise CompileError("unknown evidence form: %s" % name)
        if isinstance(amount, bool) or not isinstance(amount, int) or amount < 0:
            raise CompileError("%s count for %s must be a non-negative integer" % (label, name))
        if amount:
            counts[name] += amount
    return counts


def _normalise_ledger(
    ledger: Optional[Dict[str, Any]],
    strict_independence: bool = False,
) -> Tuple[Counter, Counter, Counter, Set[str]]:
    if ledger is None:
        return Counter(), Counter(), Counter(), set()
    if not isinstance(ledger, dict):
        raise CompileError("evidence ledger must be an object")
    forms = _normalise_counts(ledger.get("forms", ledger), "evidence")
    if strict_independence and "independent_units" not in ledger:
        units = Counter()
    else:
        units = _normalise_counts(ledger.get("independent_units", forms), "independent unit")
    if strict_independence and any(units.get(form, 0) > forms.get(form, 0) for form in units):
        raise CompileError("independent units cannot exceed held evidence instances")
    instances = _normalise_counts(ledger.get("instances", forms), "instance")
    provenance = ledger.get("provenance") or []
    if not isinstance(provenance, list) or any(not isinstance(item, str) or not item for item in provenance):
        raise CompileError("provenance must be a list of non-empty strings")
    return forms, units, instances, set(provenance)


def _required_forms(rule: Dict[str, Any]) -> List[str]:
    return list(rule.get("requires") or rule.get("requires_any") or [])


def _rule_satisfied(rule: Dict[str, Any], units: Counter, threshold: int) -> bool:
    if rule.get("requires"):
        return all(units.get(form, 0) >= threshold for form in rule["requires"])
    return any(units.get(form, 0) >= threshold for form in rule.get("requires_any") or [])


def _threshold(rule: Dict[str, Any], contract: Optional[Dict[str, Any]], strength: str) -> int:
    minimum = int(rule.get("min_independent_sources") or 1)
    if contract:
        minimum = max(minimum, int((contract.get("min_independent_sources_by_strength") or {}).get(strength, minimum)))
    return minimum


def _rule_for(
    strength: str,
    units: Counter,
    contract: Optional[Dict[str, Any]] = None,
) -> Optional[Tuple[str, Dict[str, Any], int]]:
    if contract:
        if strength not in (contract.get("licenses") or []):
            return None
        rule_id = str(contract["inference_rule"])
        rule = INFERENCE_RULES[rule_id]
        threshold = _threshold(rule, contract, strength)
        canonical = str(contract["canonical_evidence_form"])
        return (rule_id, rule, threshold) if units.get(canonical, 0) >= threshold else None
    candidates = []
    for rule_id, rule in INFERENCE_RULES.items():
        if strength not in (rule.get("licenses") or []):
            continue
        threshold = _threshold(rule, None, strength)
        if _rule_satisfied(rule, units, threshold):
            candidates.append((rule_id, rule, threshold))
    if not candidates:
        return None
    candidates.sort(key=lambda item: (len(item[1].get("threats") or []), item[0]))
    return candidates[0]


def _reachable(
    held_units: Counter,
    held_provenance: Set[str],
    allowed: Sequence[str],
) -> Tuple[Counter, Set[str], List[str]]:
    units = Counter(held_units)
    provenance = set(held_provenance)
    chosen: List[str] = []
    changed = True
    while changed:
        changed = False
        for step in METHOD_STEPS:
            if step["id"] in chosen or step["id"] not in allowed:
                continue
            if not all(units.get(port, 0) > 0 for port in step.get("consumes") or []):
                continue
            produced = False
            for form in step.get("produces") or []:
                units[form] += 1
                produced = True
            provenance.update(step.get("produces_provenance") or [])
            chosen.append(step["id"])
            changed = changed or produced
    return units, provenance, chosen


def _required_provenance(contract: Dict[str, Any], strength: str, brief: Dict[str, Any]) -> List[str]:
    required = set(contract.get("required_provenance") or [])
    for key, values in (contract.get("conditional_provenance") or {}).items():
        if key == strength or brief.get(key) is True:
            required.update(values)
    return sorted(required)


def _contract_summary(method_id: str, contract: Dict[str, Any]) -> Dict[str, Any]:
    payload = dict(contract)
    payload["method_id"] = method_id
    payload["contract_sha256"] = hashlib.sha256(_canonical(payload).encode("utf-8")).hexdigest()
    return payload


def _suggested_steps(contract: Dict[str, Any], missing_forms: Set[str], missing_provenance: Set[str]) -> List[Dict[str, Any]]:
    suggestions = []
    for step_id in contract.get("collection_steps") or []:
        step = _step(step_id)
        if not step:
            continue
        if missing_forms.intersection(step.get("produces") or []) or missing_provenance.intersection(step.get("produces_provenance") or []):
            suggestions.append({"step": step["id"], "cost": step["cost"], "gate": step["gate"]})
    return suggestions


def _missing(
    strength: str,
    units: Counter,
    contract: Optional[Dict[str, Any]],
    missing_provenance: Optional[Set[str]] = None,
) -> Dict[str, Any]:
    if contract:
        rule = INFERENCE_RULES[str(contract["inference_rule"])]
        threshold = _threshold(rule, contract, strength)
        missing_forms = {str(contract["canonical_evidence_form"])} if units.get(str(contract["canonical_evidence_form"]), 0) < threshold else set()
        licensed = [str(contract["inference_rule"])]
    else:
        licensed = [rule_id for rule_id, rule in INFERENCE_RULES.items() if strength in (rule.get("licenses") or [])]
        missing_forms = set()
        for rule_id in licensed:
            rule = INFERENCE_RULES[rule_id]
            threshold = _threshold(rule, None, strength)
            missing_forms.update(form for form in _required_forms(rule) if units.get(form, 0) < threshold)
        threshold = 0
    provenance_missing = sorted(missing_provenance or set())
    reason = "missing_provenance" if provenance_missing else "insufficient_independent_units" if missing_forms else "no_licensed_inference"
    suggestions = _suggested_steps(contract, missing_forms, set(provenance_missing)) if contract else [
        {"step": step["id"], "cost": step["cost"], "gate": step["gate"]}
        for step in METHOD_STEPS
        if missing_forms.intersection(step.get("produces") or [])
    ]
    return {
        "reason": reason,
        "claim_strength": strength,
        "rules_considered": licensed,
        "minimum_independent_units": threshold,
        "missing_evidence_forms": sorted(missing_forms),
        "missing_provenance": provenance_missing,
        "minimum_addition": "补齐来源要求并达到独立单位下限" if provenance_missing else "提供 %s 且独立单位数达到 %s" % (" / ".join(sorted(missing_forms)), threshold),
        "suggested_steps": suggestions,
    }


def compile_plan(
    brief: Dict[str, Any],
    ledger: Optional[Dict[str, Any]] = None,
    budget: int = 10,
    allowed_steps: Optional[Sequence[str]] = None,
    method_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Compile a method-bound wiring plan or a structured refusal."""
    if not isinstance(brief, dict):
        raise CompileError("brief must be an object")
    strength = str(brief.get("claim_strength") or "")
    if strength not in CLAIM_STRENGTHS:
        raise CompileError("claim_strength must be one of %s" % ", ".join(CLAIM_STRENGTHS))
    if isinstance(budget, bool) or not isinstance(budget, int) or budget < 0:
        raise CompileError("budget must be a non-negative integer")
    brief_method = str(brief.get("method_id") or brief.get("method") or "")
    if method_id and brief_method and method_id != brief_method:
        raise CompileError("method_id argument conflicts with brief.method_id")
    resolved_method = method_id or brief_method or None
    contract = None
    if resolved_method:
        if resolved_method not in METHOD_CONTRACTS:
            raise CompileError("unknown method " + resolved_method)
        contract = METHOD_CONTRACTS[resolved_method]
    held_forms, held_units, held_instances, held_provenance = _normalise_ledger(ledger, bool(contract))
    allowed = tuple(allowed_steps or ())
    for step_id in allowed:
        if _step(step_id) is None:
            raise CompileError("unknown allowed step: %s" % step_id)
        if contract and step_id not in (contract.get("collection_steps") or []):
            raise CompileError("step %s is not allowed by method %s" % (step_id, resolved_method))
    reachable_units, reachable_provenance, step_ids = _reachable(held_units, held_provenance, allowed)
    required_provenance = _required_provenance(contract, strength, brief) if contract else []
    missing_provenance = set(required_provenance) - reachable_provenance
    result: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "compiled" if _rule_for(strength, reachable_units, contract) else "refused",
        "question": str(brief.get("question") or ""),
        "claim_strength": strength,
        "component_claim": brief.get("component_claim") is True,
        "domain": str(brief.get("domain") or "generic"),
        "method": resolved_method,
        "binding": "method" if contract else "generic",
        "method_contract": _contract_summary(resolved_method, contract) if contract else None,
        "held_evidence": dict(held_forms),
        "held_instances": dict(held_instances),
        "held_independent_units": dict(held_units),
        "held_provenance": sorted(held_provenance),
        "reachable_evidence": dict(reachable_units),
        "reachable_provenance": sorted(reachable_provenance),
        "required_provenance": required_provenance,
        "allowed_steps": list(allowed),
        "steps": [],
        "inference": None,
        "falsification": None,
        "budget": {"limit": budget, "plan_cost": 0, "flip_cost": 0},
        "refusal": None,
        "notes": ["advisory wiring only: no Claim/EA/verdict, no gate decision, no experiment executed"],
    }
    if contract and strength not in (contract.get("licenses") or []):
        result["status"] = "refused"
        result["refusal"] = {
            "reason": "method_scope_violation",
            "claim_strength": strength,
            "method": resolved_method,
            "allowed_strengths": list(contract.get("licenses") or []),
            "scope_reason": str(contract.get("scope_reason") or ""),
            "minimum_addition": "改用该方法能支持的推论范围，或重新选择研究设计；不能靠增加同类证据绕过",
        }
        return result
    rule_result = _rule_for(strength, reachable_units, contract)
    if rule_result is None or missing_provenance:
        result["status"] = "refused"
        result["refusal"] = _missing(strength, reachable_units, contract, missing_provenance)
        return result

    rule_id, rule_body, threshold = rule_result
    steps = []
    total = 0
    for index, step_id in enumerate(step_ids, start=1):
        step = _step(step_id)
        if step is None:
            continue
        total += int(step["cost"])
        steps.append({
            "order": index,
            "id": step["id"],
            "name": step["name"],
            "consumes": list(step.get("consumes") or []),
            "produces": list(step.get("produces") or []),
            "produces_provenance": list(step.get("produces_provenance") or []),
            "cost": step["cost"],
            "gate": step["gate"],
        })
    flip = dict((contract or {}).get("flip_test") or FLIP_TESTS[strength])
    flip_step = _step(str(flip.get("step") or ""))
    flip_cost = int(flip_step["cost"]) if flip_step else 0
    affordable = flip_step is not None and total + flip_cost <= budget
    canonical_form = str((contract or {}).get("canonical_evidence_form") or (_required_forms(rule_body)[0]))
    result.update({
        "steps": steps,
        "inference": {
            "rule": rule_id,
            "requires": list(rule_body.get("requires") or []),
            "requires_any": list(rule_body.get("requires_any") or []),
            "min_independent_sources": threshold,
            "licenses": list(rule_body.get("licenses") or []),
            "open_threats": list(rule_body.get("threats") or []),
        },
        "independence": {
            "unit": str((contract or {}).get("independence_key") or "declared-independent-source"),
            "canonical_evidence_form": canonical_form,
            "required": threshold,
            "held": int(held_units.get(canonical_form, 0)),
            "reachable": int(reachable_units.get(canonical_form, 0)),
        },
        "falsification": {
            "step": flip.get("step"),
            "evidence_form": flip.get("evidence_form"),
            "rule": flip.get("rule"),
            "flip_condition": flip.get("condition"),
            "cost": flip_cost,
            "affordable_within_budget": bool(affordable),
        },
        "decision_ready": bool(affordable),
        "terminal_mode": str((contract or {}).get("terminal_mode") or "advisory_only"),
        "budget": {"limit": budget, "plan_cost": total, "flip_cost": flip_cost},
    })
    if not affordable:
        result["notes"].append("falsification test is not affordable within budget; plan is not decision-ready")
    return result


def validate_plan(plan: Dict[str, Any]) -> Dict[str, Any]:
    """Re-check a plan against the closed registry; never trust its producer."""
    errors: List[str] = []
    if not isinstance(plan, dict) or plan.get("schema_version") != SCHEMA_VERSION:
        return {"ok": False, "errors": ["missing or unknown schema_version"]}
    for forbidden in ("claim", "claim_id", "signature", "verdict", "ea"):
        if forbidden in plan:
            errors.append("advisory plan must not contain %s" % forbidden)
    if plan.get("status") not in ("compiled", "refused"):
        errors.append("status must be compiled or refused")
    strength = plan.get("claim_strength")
    method_id = plan.get("method")
    contract = METHOD_CONTRACTS.get(method_id) if method_id else None
    if method_id and contract is None:
        errors.append("unknown method")
    if plan.get("status") == "refused":
        refusal = plan.get("refusal")
        if not isinstance(refusal, dict):
            errors.append("refusal must carry a structured reason")
        elif refusal.get("reason") not in (
            "method_scope_violation", "missing_provenance",
            "insufficient_independent_units", "no_licensed_inference",
        ):
            errors.append("refusal has an unknown reason")
        if plan.get("steps") != []:
            errors.append("refused plan must not contain executable steps")
        if plan.get("inference") is not None or plan.get("falsification") is not None:
            errors.append("refused plan must not claim an inference or falsification license")
        if plan.get("decision_ready"):
            errors.append("refused plan cannot be decision-ready")
        budget = plan.get("budget") or {}
        limit = budget.get("limit")
        if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
            errors.append("budget limit must be a non-negative integer")
        if budget.get("plan_cost") != 0 or budget.get("flip_cost") != 0:
            errors.append("refused plan must have zero planned cost")
        if contract:
            if refusal and refusal.get("reason") == "method_scope_violation" and strength in (contract.get("licenses") or []):
                errors.append("method scope refusal contradicts the method contract")
            if refusal and refusal.get("reason") != "method_scope_violation" and strength not in (contract.get("licenses") or []):
                errors.append("refusal must report method_scope_violation for an unlicensed claim strength")
        return {"ok": not errors, "errors": errors}
    if strength not in CLAIM_STRENGTHS:
        errors.append("unknown claim_strength")
    if contract:
        summary = plan.get("method_contract") or {}
        expected = _contract_summary(method_id, contract)
        if summary.get("contract_sha256") != expected.get("contract_sha256") or any(
            summary.get(key) != value for key, value in expected.items() if key != "contract_sha256"
        ):
            errors.append("method contract hash does not match the registry")
        if strength not in (contract.get("licenses") or []):
            errors.append("claim strength is outside the method inference scope")
    inference = plan.get("inference") or {}
    rule = INFERENCE_RULES.get(inference.get("rule"))
    if not rule or strength not in (rule.get("licenses") or []):
        errors.append("inference rule does not license the claim strength")
    if contract and inference.get("rule") != contract.get("inference_rule"):
        errors.append("inference rule does not match the method contract")
    held_forms = Counter(plan.get("held_evidence") or {})
    if contract:
        declared_units = plan.get("held_independent_units")
        if not isinstance(declared_units, dict):
            errors.append("method-bound plan must declare held_independent_units")
            available = Counter()
        else:
            available = Counter(declared_units)
        if any(available.get(form, 0) > held_forms.get(form, 0) for form in available):
            errors.append("held independent units exceed held evidence instances")
    else:
        available = Counter(plan.get("held_independent_units") or plan.get("held_evidence") or {})
    provenance = set(plan.get("held_provenance") or [])
    allowed = set(plan.get("allowed_steps") or [])
    if contract and not allowed <= set(contract.get("collection_steps") or []):
        errors.append("plan authorises a step outside the method contract")
    total_cost = 0
    for position, step in enumerate(plan.get("steps") or [], start=1):
        definition = _step(step.get("id")) if isinstance(step, dict) else None
        if not definition or step.get("order") != position:
            errors.append("step %d is not a registered step in wiring order" % position)
            continue
        if step["id"] not in allowed:
            errors.append("step %d was not authorised for this run" % position)
        if step.get("cost") != definition.get("cost"):
            errors.append("step %d cost does not match the registry" % position)
        if any(available.get(port, 0) == 0 for port in definition.get("consumes") or []):
            errors.append("step %d consumes evidence not available at that point" % position)
        for produced in definition.get("produces") or []:
            available[produced] += 1
        provenance.update(definition.get("produces_provenance") or [])
        total_cost += int(definition["cost"])
    threshold = _threshold(rule, contract, strength) if rule else 0
    if rule and inference.get("min_independent_sources") != threshold:
        errors.append("inference minimum does not match the method contract")
    if rule and contract:
        if available.get(str(contract["canonical_evidence_form"]), 0) < threshold:
            errors.append("final canonical evidence does not satisfy the method contract")
        independence = plan.get("independence") or {}
        if independence.get("unit") != contract.get("independence_key") or independence.get("canonical_evidence_form") != contract.get("canonical_evidence_form"):
            errors.append("independence metadata does not match the method contract")
        required = _required_provenance(contract, strength, plan)
        if not set(required) <= provenance:
            errors.append("final provenance does not satisfy the method contract")
        if plan.get("terminal_mode") != contract.get("terminal_mode"):
            errors.append("terminal mode does not match the method contract")
    elif rule and not _rule_satisfied(rule, available, threshold):
        errors.append("final evidence does not satisfy the inference rule")
    flip = plan.get("falsification") or {}
    expected = dict((contract or {}).get("flip_test") or FLIP_TESTS.get(strength) or {})
    if not flip or any(flip.get(key) != expected.get(key) for key in ("step", "evidence_form", "rule")):
        errors.append("compiled plan must carry the registered falsification test")
    if flip.get("flip_condition") != expected.get("condition"):
        errors.append("falsification condition does not match the registry")
    flip_step = _step(str(expected.get("step") or ""))
    flip_cost = int(flip_step["cost"]) if flip_step else 0
    budget = plan.get("budget") or {}
    limit = budget.get("limit")
    if isinstance(limit, bool) or not isinstance(limit, int) or limit < 0:
        errors.append("budget limit must be a non-negative integer")
        affordable = False
    else:
        affordable = total_cost + flip_cost <= limit
    if budget.get("plan_cost") != total_cost or budget.get("flip_cost") != flip_cost:
        errors.append("budget costs do not match the registered steps")
    if bool(flip.get("affordable_within_budget")) != affordable:
        errors.append("falsification affordability does not match the budget")
    declared_flip_cost = flip.get("cost")
    if isinstance(declared_flip_cost, bool) or not isinstance(declared_flip_cost, int) or declared_flip_cost != flip_cost:
        errors.append("falsification cost does not match the registry")
    if bool(plan.get("decision_ready")) != affordable:
        errors.append("decision_ready must match the recomputed budget")
    return {"ok": not errors, "errors": errors}
