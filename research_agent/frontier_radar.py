"""Deterministic frontier-signal and research-composition compiler.

This module does not collect signals or prove novelty. It turns a source-bound
ledger into explainable opportunity assessments and method-bound candidates.
"""

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .canonical import canonical_json
from .efficacy_compiler import CLAIM_STRENGTHS, METHOD_CONTRACTS

SCHEMA_VERSION = "0.2"
REVIEW_SCHEMA_VERSION = "0.3"
REGISTRY_PATH = Path(__file__).resolve().parents[1] / "modules" / "frontier-radar" / "registry.json"
SHA256 = re.compile(r"^[0-9a-fA-F]{64}$")


class FrontierError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise FrontierError(message)


def _canonical(value: Any) -> str:
    return canonical_json(value)


@lru_cache(maxsize=1)
def _load_registry() -> Dict[str, Any]:
    registry = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    _require(registry.get("schema") == "ese-frontier-radar-" + SCHEMA_VERSION, "unknown frontier registry schema")
    _require(isinstance(registry.get("source_types"), list) and registry["source_types"], "source types are required")
    for key in ("min_independent_sources", "min_source_types", "max_candidates"):
        _require(isinstance(registry.get(key), int) and registry[key] >= 1, "%s must be a positive integer" % key)
    for key, dimensions in (
        ("heat_weights", {"independent_sources", "source_diversity", "year_match"}),
        ("composition_weights", {"problem_reference_coverage", "competition_headroom"}),
    ):
        weights = registry.get(key) or {}
        _require(isinstance(weights, dict) and weights.keys() == dimensions, "%s have unexpected dimensions" % key)
        _require(all(isinstance(value, (int, float)) and value >= 0 for value in weights.values()), "%s must be non-negative" % key)
        _require(abs(sum(weights.values()) - 1.0) < 1e-9, "%s must sum to 1" % key)
    _require(isinstance(registry.get("writing_contract"), dict), "writing contract is required")
    return registry


REGISTRY = _load_registry()
SOURCE_TYPES: Tuple[str, ...] = tuple(REGISTRY["source_types"])


def _text(value: Any, label: str) -> str:
    _require(isinstance(value, str) and bool(value.strip()), "%s must be a non-empty string" % label)
    return value.strip()


def _tags(value: Any, label: str) -> List[str]:
    _require(isinstance(value, list), "%s must be a list" % label)
    result = []
    for item in value:
        text = _text(item, label)
        normal = re.sub(r"[\s_-]+", " ", text.lower()).strip()
        if normal and normal not in result:
            result.append(normal)
    return result


def _strings(value: Any, label: str) -> List[str]:
    _require(isinstance(value, list), "%s must be a list" % label)
    result = []
    for item in value:
        text = _text(item, label)
        if text not in result:
            result.append(text)
    return result


def _sha(value: Any, label: str) -> str:
    text = _text(value, label)
    _require(bool(SHA256.match(text)), "%s must be a SHA-256 hex digest" % label)
    return text.lower()


def _normalise_signal(item: Any) -> Dict[str, Any]:
    _require(isinstance(item, dict), "signal must be an object")
    year = item.get("year")
    _require(isinstance(year, int) and not isinstance(year, bool) and 2000 <= year <= 2100, "signal.year must be a four-digit year")
    source_type = _text(item.get("source_type"), "signal.source_type")
    _require(source_type in SOURCE_TYPES, "unknown signal.source_type " + source_type)
    fixture = item.get("fixture")
    _require(isinstance(fixture, bool), "signal.fixture must be explicit boolean")
    return {
        "id": _text(item.get("id"), "signal.id"),
        "year": year,
        "title": _text(item.get("title"), "signal.title"),
        "source_id": _text(item.get("source_id"), "signal.source_id"),
        "source_type": source_type,
        "source_sha256": _sha(item.get("source_sha256"), "signal.source_sha256"),
        "evidence_ref": _text(item.get("evidence_ref"), "signal.evidence_ref"),
        "keywords": _tags(item.get("keywords"), "signal.keywords"),
        "concepts": _tags(item.get("concepts"), "signal.concepts"),
        "fixture": fixture,
    }


def _normalise_problem(item: Any) -> Dict[str, Any]:
    _require(isinstance(item, dict), "problem card must be an object")
    refs = _strings(item.get("evidence_refs"), "problem.evidence_refs")
    methods = _strings(item.get("method_candidates"), "problem.method_candidates")
    _require(bool(refs), "problem.evidence_refs must not be empty")
    _require(bool(methods), "problem.method_candidates must not be empty")
    return {
        "id": _text(item.get("id"), "problem.id"),
        "statement": _text(item.get("statement"), "problem.statement"),
        "domain": _text(item.get("domain"), "problem.domain").lower(),
        "keywords": _tags(item.get("keywords"), "problem.keywords"),
        "evidence_refs": refs,
        "method_candidates": methods,
    }


def _normalise_solution(item: Any) -> Dict[str, Any]:
    _require(isinstance(item, dict), "existing solution must be an object")
    return {
        "id": _text(item.get("id"), "solution.id"),
        "concepts": _tags(item.get("concepts"), "solution.concepts"),
        "evidence_refs": _strings(item.get("evidence_refs"), "solution.evidence_refs"),
    }


def _normalise_links(
    items: Any, signals: List[Dict[str, Any]], problems: Dict[str, Any]
) -> List[Dict[str, str]]:
    _require(isinstance(items, list), "composition_links must be a list")
    refs_by_concept: Dict[str, Set[str]] = {}
    for signal in signals:
        for concept in signal["concepts"]:
            refs_by_concept.setdefault(concept, set()).add(signal["evidence_ref"])
    links = []
    seen: Set[Tuple[str, str]] = set()
    for item in items:
        _require(isinstance(item, dict), "composition link must be an object")
        concepts = _tags([item.get("concept")], "link.concept")
        _require(bool(concepts), "link.concept must contain a concept")
        concept = concepts[0]
        problem_id = _text(item.get("problem_id"), "link.problem_id")
        signal_ref = _text(item.get("signal_ref"), "link.signal_ref")
        problem_ref = _text(item.get("problem_ref"), "link.problem_ref")
        problem = problems.get(problem_id)
        _require(problem is not None, "link refers to an unknown problem: " + problem_id)
        _require(signal_ref in refs_by_concept.get(concept, set()), "link.signal_ref is not listed for its concept")
        _require(problem_ref in problem["evidence_refs"], "link.problem_ref is not listed for its problem")
        pair = (concept, problem_id)
        _require(pair not in seen, "duplicate concept/problem composition link")
        seen.add(pair)
        links.append({
            "concept": concept,
            "problem_id": problem_id,
            "signal_ref": signal_ref,
            "problem_ref": problem_ref,
            "mechanism": _text(item.get("mechanism"), "link.mechanism"),
            "expected_observation": _text(item.get("expected_observation"), "link.expected_observation"),
        })
    return links


def _normalise_technical_combinations(
    items: Any, signals: List[dict], problems: Dict[str, dict], solutions: List[dict]
) -> List[dict]:
    _require(isinstance(items, list), "technical_combinations must be a list")
    refs_by_concept = {
        (concept, signal["evidence_ref"])
        for signal in signals for concept in signal["concepts"]
    }
    solutions_by_id = {solution["id"]: solution for solution in solutions}
    _require(not items or len(solutions_by_id) == len(solutions), "solution ids must be unique for technical combinations")
    proposals = []
    seen_ids = set()
    for item in items:
        _require(isinstance(item, dict), "technical combination must be an object")
        proposal_id = _text(item.get("proposal_id"), "proposal_id")
        _require(proposal_id not in seen_ids, "duplicate technical proposal_id: " + proposal_id)
        seen_ids.add(proposal_id)
        problem_id = _text(item.get("problem_id"), "technical combination problem_id")
        problem_ref = _text(item.get("problem_ref"), "technical combination problem_ref")
        _require(problem_id in problems, "technical combination refers to an unknown problem: " + problem_id)
        _require(problem_ref in problems[problem_id]["evidence_refs"], "technical combination problem_ref is not listed for its problem")
        components = _normalise_components(item.get("components"), refs_by_concept)
        baselines = _strings(item.get("baselines"), "technical combination baselines")
        _require(len(baselines) >= 2, "technical combination requires at least two different baselines")
        nearest = item.get("nearest_work")
        _require(isinstance(nearest, list), "nearest_work must be a list")
        comparisons = []
        seen_solutions = set()
        for comparison in nearest:
            _require(isinstance(comparison, dict), "nearest_work comparison must be an object")
            solution_id = _text(comparison.get("solution_id"), "nearest_work.solution_id")
            solution = solutions_by_id.get(solution_id)
            _require(solution is not None and bool(solution["evidence_refs"]), "nearest_work must reference a solution with evidence: " + solution_id)
            _require(solution_id not in seen_solutions, "duplicate nearest_work solution_id: " + solution_id)
            seen_solutions.add(solution_id)
            relation = _text(comparison.get("relation"), "nearest_work.relation")
            _require(relation in ("adjacent", "covers"), "nearest_work.relation must be adjacent or covers")
            comparisons.append({
                "solution_id": solution_id,
                "relation": relation,
                "difference": _text(comparison.get("difference"), "nearest_work.difference"),
                "evidence_refs": solution["evidence_refs"],
            })
        proposals.append({
            "proposal_id": proposal_id,
            "problem_id": problem_id,
            "problem_ref": problem_ref,
            "mechanism": _text(item.get("mechanism"), "technical combination mechanism"),
            "expected_observation": _text(item.get("expected_observation"), "technical combination expected_observation"),
            "components": components,
            "baselines": baselines,
            "nearest_work": comparisons,
        })
    return proposals


def _normalise_components(items: Any, refs_by_concept: Set[Tuple[str, str]]) -> List[dict]:
    _require(isinstance(items, list) and 2 <= len(items) <= 4, "components must contain 2 to 4 technical concepts")
    components = []
    seen = set()
    for item in items:
        _require(isinstance(item, dict), "component must be an object")
        concepts = _tags([item.get("concept")], "component.concept")
        _require(bool(concepts), "component.concept must contain a concept")
        concept = concepts[0]
        signal_ref = _text(item.get("signal_ref"), "component.signal_ref")
        _require((concept, signal_ref) in refs_by_concept, "component.signal_ref is not listed for its concept")
        _require(concept not in seen, "duplicate technical component concept: " + concept)
        component = {
            "concept": concept,
            "signal_ref": signal_ref,
            "input": _text(item.get("input"), "component.input"),
            "output": _text(item.get("output"), "component.output"),
        }
        if components:
            component["handoff"] = _text(item.get("handoff"), "component.handoff")
        seen.add(concept)
        components.append(component)
    return components


def _normalise_input(payload: Dict[str, Any]) -> Dict[str, Any]:
    _require(isinstance(payload, dict), "frontier input must be an object")
    year = payload.get("year")
    _require(isinstance(year, int) and not isinstance(year, bool) and 2000 <= year <= 2100, "year must be a four-digit integer")
    keywords = _tags(payload.get("keywords"), "keywords")
    _require(bool(keywords), "keywords must not be empty")
    domain = _text(payload.get("domain"), "domain").lower()
    signals = payload.get("signals")
    problems = payload.get("problems")
    solutions = payload.get("existing_solutions")
    _require(isinstance(signals, list), "signals must be a list")
    _require(isinstance(problems, list), "problems must be a list")
    _require(isinstance(solutions, list), "existing_solutions must be a list")
    complete = payload.get("saturation_evidence_complete")
    _require(isinstance(complete, bool), "saturation_evidence_complete must be explicit boolean")
    strength = str(payload.get("claim_strength") or "association")
    _require(strength in CLAIM_STRENGTHS, "unknown claim_strength " + strength)
    allowed = _strings(payload.get("allowed_methods", []), "allowed_methods")
    normalized_signals = [_normalise_signal(item) for item in signals]
    normalized_problems = [_normalise_problem(item) for item in problems]
    normalized_solutions = [_normalise_solution(item) for item in solutions]
    problems_by_id = {problem["id"]: problem for problem in normalized_problems}
    _require(len(problems_by_id) == len(normalized_problems), "problem ids must be unique")
    technical = None
    if "technical_combinations" in payload:
        technical = _normalise_technical_combinations(
            payload["technical_combinations"], normalized_signals, problems_by_id, normalized_solutions
        )
    return {
        "year": year,
        "keywords": keywords,
        "domain": domain,
        "signals": normalized_signals,
        "problems": problems_by_id,
        "composition_links": _normalise_links(payload.get("composition_links", []), normalized_signals, problems_by_id),
        "existing_solutions": normalized_solutions,
        "technical_combinations": technical,
        "saturation_evidence_complete": complete,
        "claim_strength": strength,
        "allowed_methods": allowed,
    }


def _matches_keywords(signal: Dict[str, Any], keywords: Sequence[str]) -> bool:
    haystack = " ".join(signal["keywords"] + signal["concepts"] + [signal["title"].lower()])
    return any(keyword in haystack for keyword in keywords)


def _scoped_signals(data: dict) -> List[dict]:
    return [signal for signal in data["signals"] if signal["year"] == data["year"]
            and _matches_keywords(signal, data["keywords"])]


def _assess(data: Dict[str, Any], scoped_signals: List[dict]) -> List[Dict[str, Any]]:
    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for signal in scoped_signals:
        for concept in signal["concepts"]:
            grouped.setdefault(concept, []).append(signal)
    assessments = []
    for concept in sorted(grouped):
        signals = grouped[concept]
        source_ids = sorted({item["source_id"] for item in signals})
        source_types = sorted({item["source_type"] for item in signals})
        evidence_refs = sorted({item["evidence_ref"] for item in signals})
        source_score = min(1.0, len(source_ids) / 5.0)
        diversity_score = min(1.0, len(source_types) / 3.0)
        weights = REGISTRY["heat_weights"]
        heat = (
            source_score * weights["independent_sources"]
            + diversity_score * weights["source_diversity"]
            + weights["year_match"]
        )
        solutions = [item for item in data["existing_solutions"] if concept in item["concepts"]]
        saturation = min(1.0, len(solutions) / float(REGISTRY["saturation_full_scale"]))
        reasons = []
        if not data["saturation_evidence_complete"]:
            status = "insufficient_evidence"
            reasons.append("existing-solution ledger is incomplete; low saturation cannot be asserted")
        elif len(source_ids) < REGISTRY["min_independent_sources"] or len(source_types) < REGISTRY["min_source_types"]:
            status = "insufficient_evidence"
            reasons.append("independent source count or source-type diversity is below the declared minimum")
        elif saturation >= REGISTRY["saturated_threshold"]:
            status = "saturated"
            reasons.append("existing solutions exceed the saturation threshold")
        else:
            status = "opportunity_candidate"
            reasons.append("source diversity and competition ledger pass the advisory threshold; novelty still requires validation")
        assessments.append({
            "concept": concept,
            "year": data["year"],
            "status": status,
            "independent_sources": len(source_ids),
            "source_types": source_types,
            "source_ids": source_ids,
            "evidence_refs": evidence_refs,
            "heat_score": round(heat, 6),
            "saturation_score": round(saturation, 6),
            "fixture_mode": any(item["fixture"] for item in signals),
            "reasons": reasons,
        })
    return assessments


def _method_requirement(method_id: str, strength: str) -> Optional[Dict[str, Any]]:
    contract = METHOD_CONTRACTS.get(method_id)
    if not contract or strength not in (contract.get("licenses") or []):
        return None
    rule_minimum = 1
    required = sorted(set(contract.get("required_provenance") or []))
    for key, values in (contract.get("conditional_provenance") or {}).items():
        if key == strength:
            required = sorted(set(required + list(values)))
    return {
        "method_id": method_id,
        "canonical_evidence_form": contract["canonical_evidence_form"],
        "independence_key": contract["independence_key"],
        "min_independent_sources": max(
            rule_minimum,
            int((contract.get("min_independent_sources_by_strength") or {}).get(strength, rule_minimum)),
        ),
        "required_provenance": required,
        "flip_test": dict(contract.get("flip_test") or {}),
        "terminal_mode": contract["terminal_mode"],
        "scope_reason": contract["scope_reason"],
        "contract_sha256": hashlib.sha256(_canonical(contract).encode("utf-8")).hexdigest(),
    }


def _matching_links(data: Dict[str, Any], assessments: List[Dict[str, Any]]) -> List[Tuple[dict, dict, dict]]:
    opportunities = {item["concept"]: item for item in assessments if item["status"] == "opportunity_candidate"}
    matches = []
    for link in data["composition_links"]:
        assessment = opportunities.get(link["concept"])
        problem = data["problems"][link["problem_id"]]
        if assessment and problem["domain"] == data["domain"] and link["signal_ref"] in assessment["evidence_refs"]:
            matches.append((link, assessment, problem))
    return matches


def _method_ids(data: Dict[str, Any], problem: Dict[str, Any]) -> List[str]:
    allowed = data["allowed_methods"]
    return [method_id for method_id in problem["method_candidates"] if not allowed or method_id in allowed]


def _review_technical(data: dict, scoped_signals: List[dict]) -> Tuple[List[dict], List[Tuple[dict, dict, dict]]]:
    by_ref: Dict[Tuple[str, str], List[dict]] = {}
    for signal in scoped_signals:
        for concept in signal["concepts"]:
            by_ref.setdefault((concept, signal["evidence_ref"]), []).append(signal)
    reviews = []
    matches = []
    for proposal in data["technical_combinations"] or []:
        problem = data["problems"][proposal["problem_id"]]
        evidence_groups = [by_ref.get((part["concept"], part["signal_ref"]), []) for part in proposal["components"]]
        if problem["domain"] != data["domain"]:
            status = "outside_domain"
        elif not all(evidence_groups):
            status = "missing_scoped_signal"
        elif any(work["relation"] == "covers" for work in proposal["nearest_work"]):
            status = "nearest_work_covers"
        elif not data["saturation_evidence_complete"] or not proposal["nearest_work"]:
            status = "needs_nearest_work"
        else:
            status = "ready_for_method_review"
            signals = [signal for group in evidence_groups for signal in group]
            concept = " + ".join(part["concept"] for part in proposal["components"])
            assessment = {
                "concept": concept,
                "saturation_score": 0.0,
                "source_ids": sorted({signal["source_id"] for signal in signals}),
                "evidence_refs": sorted({signal["evidence_ref"] for signal in signals}),
                "fixture_mode": any(signal["fixture"] for signal in signals),
            }
            link = {key: proposal[key] for key in ("mechanism", "expected_observation", "problem_id", "problem_ref")}
            link["concept"] = concept
            link["signal_ref"] = proposal["components"][0]["signal_ref"]
            link["technical_combination"] = proposal
            matches.append((link, assessment, problem))
        reviews.append({"status": status, "proposal": proposal})
    return reviews, matches


def _compose(data: Dict[str, Any], matches: List[Tuple[dict, dict, dict]]) -> List[Dict[str, Any]]:
    candidates = []
    weights = REGISTRY["composition_weights"]
    for link, assessment, problem in matches:
        technical = link.get("technical_combination")
        for method_id in _method_ids(data, problem):
            requirement = _method_requirement(method_id, data["claim_strength"])
            if requirement is None:
                continue
            breakdown = {
                "problem_reference_coverage": min(1.0, len(problem["evidence_refs"]) / 2.0),
                "competition_headroom": 1.0 - assessment["saturation_score"],
            }
            score = sum(breakdown[key] * weights[key] for key in weights)
            if score < REGISTRY["minimum_candidate_score"]:
                continue
            identity = {
                "year": data["year"],
                "domain": data["domain"],
                "concept": assessment["concept"],
                "problem": problem["id"],
                "method": method_id,
                "claim_strength": data["claim_strength"],
            }
            if technical:
                identity["proposal_id"] = technical["proposal_id"]
            candidate = {
                "candidate_id": "FRC-" + hashlib.sha256(_canonical(identity).encode("utf-8")).hexdigest()[:20],
                "concept": assessment["concept"],
                "problem_id": problem["id"],
                "problem_statement": problem["statement"],
                "method_id": method_id,
                "claim_strength": data["claim_strength"],
                "score": round(score, 6),
                "score_breakdown": {key: round(value, 6) for key, value in breakdown.items()},
                "source_ids": assessment["source_ids"],
                "frontier_signal_refs": assessment["evidence_refs"],
                "problem_evidence_refs": sorted(problem["evidence_refs"]),
                "composition_link": {key: value for key, value in link.items() if key != "technical_combination"},
                "required_evidence": requirement,
                "writing_contract": REGISTRY["writing_contract"],
                "fixture_mode": assessment["fixture_mode"],
                "rationale": "连接的引用归属与方法许可通过检查，作用机制和预期观察待验证",
            }
            if technical:
                candidate["technical_combination"] = technical
            candidates.append(candidate)
    candidates.sort(key=lambda item: (-item["score"], item["candidate_id"]))
    return candidates[:REGISTRY["max_candidates"]]


def compile_frontier_plan(payload: Dict[str, Any]) -> Dict[str, Any]:
    data = _normalise_input(payload)
    scoped_signals = _scoped_signals(data)
    assessments = _assess(data, scoped_signals)
    reviews, technical_matches = _review_technical(data, scoped_signals)
    matches = _matching_links(data, assessments)
    matches.extend(technical_matches)
    candidates = _compose(data, matches)
    if candidates:
        status = "composed"
        refusal = None
    elif not assessments:
        status = "refused"
        refusal = {"reason": "insufficient_evidence", "detail": "no signal matches the declared year and keywords"}
    elif reviews and not matches:
        status = "refused"
        refusal = {"reason": "technical_combinations_not_ready", "detail": "see the status of each submitted technical combination"}
    elif not matches and not any(item["status"] == "opportunity_candidate" for item in assessments):
        status = "refused"
        refusal = {"reason": "no_verified_frontier_opportunity", "detail": "all concepts are saturated or lack independent evidence"}
    elif not matches and not data["composition_links"]:
        status = "refused"
        refusal = {
            "reason": "missing_composition_links",
            "detail": "supply a mechanism, expected observation and ledger references for each proposed concept/problem pair",
        }
    else:
        methods = {method for _, _, problem in matches for method in _method_ids(data, problem)}
        licensed = {method for method in methods if _method_requirement(method, data["claim_strength"])}
        status = "refused"
        refusal = {
            "reason": "no_method_for_claim_strength" if matches and not licensed else "no_qualified_composition",
            "detail": "no linked candidate passed the score, method, domain and signal scope requirements",
        }
    result = {
        "schema_version": SCHEMA_VERSION,
        "status": status,
        "year": data["year"],
        "keywords": data["keywords"],
        "domain": data["domain"],
        "claim_strength": data["claim_strength"],
        "assessments": assessments,
        "candidates": candidates,
        "refusal": refusal,
        "fixture_mode": any(item["fixture"] for item in data["signals"]),
        "boundary": "advisory composition only: heat is not novelty, no Claim/EA/verdict, no gate decision, no signal collection",
    }
    if data["technical_combinations"] is not None:
        result["schema_version"] = REVIEW_SCHEMA_VERSION
        result["review"] = {
            "signals": scoped_signals,
            "problems": [problem for problem in data["problems"].values() if problem["domain"] == data["domain"]],
            "technical_combinations": reviews,
        }
    result["plan_sha256"] = hashlib.sha256(_canonical(result).encode("utf-8")).hexdigest()
    return result
