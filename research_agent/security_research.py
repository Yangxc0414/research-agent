"""Compile domain-specific security research frames from fixture-marked ledgers."""

import copy
import json
from pathlib import Path
from typing import Any, Dict, List

from .canonical import canonical_sha256

from .frontier_radar import compile_frontier_plan
from .research_frame_review import iterate_frame_after_review, review_research_frame
from .research_blueprint import compile_blueprint
from .security_assessment import _input_sha, compile_plan

_PROFILE_PATH = Path(__file__).resolve().parents[1] / "modules" / "security-assessment" / "research-profile.json"

def _canonical_sha(value: Any) -> str:
    return canonical_sha256(value)


def load_research_profile() -> Dict[str, Any]:
    payload = json.loads(_PROFILE_PATH.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "security-research-profile-0.1":
        raise ValueError("unsupported security research profile schema")
    return payload


def build_frontier_ledger(domain: str, question: str = "") -> Dict[str, Any]:
    profile = (load_research_profile().get("domains") or {}).get(domain)
    if not isinstance(profile, dict):
        raise ValueError("unsupported security research domain: %s" % domain)
    ledger = copy.deepcopy(profile)
    ledger["question"] = question
    ledger["saturation_evidence_complete"] = True
    ledger["allowed_methods"] = ["benchmark-evaluation"]
    for signal in ledger.get("signals") or []:
        signal["year"] = int(ledger["year"])
        if not signal.get("source_sha256"):
            unsigned = {key: value for key, value in signal.items() if key != "source_sha256"}
            signal["source_sha256"] = _canonical_sha(unsigned)
    return ledger


def _idea_candidates(frontier: Dict[str, Any], ledger: Dict[str, Any]) -> List[Dict[str, Any]]:
    problems = {str(item.get("id")): item for item in ledger.get("problems") or [] if isinstance(item, dict)}
    ideas: List[Dict[str, Any]] = []
    for candidate in frontier.get("candidates") or []:
        if not isinstance(candidate, dict):
            continue
        technical = candidate.get("technical_combination") or {}
        problem = problems.get(str(candidate.get("problem_id"))) or {}
        title = str(technical.get("proposal_id") or problem.get("statement") or candidate.get("candidate_id"))
        mechanism = str(technical.get("mechanism") or candidate.get("composition_link", {}).get("mechanism") or "待人工补全作用机制")
        expected = str(technical.get("expected_observation") or candidate.get("composition_link", {}).get("expected_observation") or "待人工补全预期观察")
        baselines = [str(item) for item in technical.get("baselines") or []]
        refs = sorted(set(
            [str(item) for item in candidate.get("frontier_signal_refs") or []]
            + [str(item) for item in candidate.get("problem_evidence_refs") or []]
        ))
        ideas.append({
            "idea_id": str(candidate.get("candidate_id")),
            "candidate_id": str(candidate.get("candidate_id")),
            "problem_id": str(candidate.get("problem_id")),
            "title": title,
            "hypothesis": mechanism,
            "falsification": "若在固定预算下相对基线（%s）未观察到预期变化（%s），则否决该候选。" % ("、".join(baselines) or "待补基线", expected),
            "expected_observation": expected,
            "baselines": baselines,
            "evidence_refs": refs,
            "novelty_status": "unverified",
            "prediction_status": "not_testable_here",
            "status": "candidate_needs_evidence",
            "source": "frontier_composition",
            "boundary": "advisory idea frame; not an IdeaCard with S1 span grounding, not a Claim, and not a G1 decision",
        })
    return ideas


def compile_security_research(
    domain: str,
    question: str,
    input_path: Path,
    authorization_path: Path,
    run_id: str = "",
) -> Dict[str, Any]:
    authorization = json.loads(Path(authorization_path).read_text(encoding="utf-8"))
    asset_id = str((authorization.get("asset_ids") or [Path(input_path).name])[0]) if isinstance(authorization, dict) else Path(input_path).name
    security_payload = {
        "domain": domain,
        "question": question,
        "authorization": authorization,
        "assets": [{"asset_id": asset_id, "snapshot_sha256": _input_sha(Path(input_path))}],
        "test_categories": authorization.get("allowed_categories") or [] if isinstance(authorization, dict) else [],
    }
    security_plan = compile_plan(security_payload)
    if security_plan.get("status") == "refused":
        raise ValueError("security research refused: %s" % "; ".join(security_plan.get("reasons") or []))

    ledger = build_frontier_ledger(domain, question)
    frontier = compile_frontier_plan(ledger)
    candidates = frontier.get("candidates") or []
    selected = candidates[0] if candidates else None
    blueprint = None
    if selected:
        blueprint = compile_blueprint({
            "frontier_ledger": ledger,
            "candidate_id": selected["candidate_id"],
            "brief": {
                "question": question,
                "claim_strength": ledger["claim_strength"],
                "domain": ledger["domain"],
            },
            "budget": 10,
            "allowed_steps": ["benchmark_iterative_run"],
            "security_assessment": security_payload,
        })

    ideas = _idea_candidates(frontier, ledger)
    selected_idea = ideas[0] if ideas else None
    frame = {
        "schema_version": "security-research-frame-0.1",
        "run_id": run_id,
        "domain": domain,
        "question": question,
        "status": "candidate_needs_evidence" if selected else "needs_evidence",
        "selection_mode": "advisory_review_default" if selected else "none",
        "requires_human_g1": True,
        "selected_candidate_id": selected.get("candidate_id") if selected else "",
        "selected_idea_id": selected_idea.get("idea_id") if selected_idea else "",
        "signal_space": {
            "year": ledger["year"],
            "keywords": ledger["keywords"],
            "signals": ledger["signals"],
            "assessments": frontier.get("assessments") or [],
            "fixture_mode": frontier.get("fixture_mode", True),
        },
        "problem_space": {
            "problems": ledger.get("problems") or [],
            "selected_problem_id": selected.get("problem_id") if selected else "",
            "nearest_work": ledger.get("existing_solutions") or [],
        },
        "solution_space": {
            "technical_combinations": ledger.get("technical_combinations") or [],
            "candidates": candidates,
            "selected_candidate_id": selected.get("candidate_id") if selected else "",
            "baseline_status": "baselines declared; current single-input security adapter does not execute a multi-arm comparison",
        },
        "idea_candidates": ideas,
        "frontier_plan": frontier,
        "blueprint": blueprint,
        "security_assessment_plan": security_plan,
        "artifact_space": {
            "writing_contract": (blueprint or {}).get("writing_contract") or {},
            "security_report_role": "execution evidence attachment; not the complete research report",
        },
        "fixture_mode": frontier.get("fixture_mode", True),
        "boundary": "advisory four-space research frame; heat is not novelty, candidates are not Claims, and G1/G2 remain human gates",
    }
    frame["frame_sha256"] = _canonical_sha(frame)
    return frame




def review_security_research(
    frame: Dict[str, Any],
    manuscript_text: str = "",
    assessment_result: Dict[str, Any] = None,
) -> Dict[str, Any]:
    """Security-arm wrapper: bind the completed assessment evidence and reuse the
    domain-agnostic review engine (research_frame_review)."""
    return review_research_frame(
        frame,
        manuscript_text,
        evidence_summary=(assessment_result or {}).get("evidence") or {},
    )


def iterate_after_review(frame: Dict[str, Any], review: Dict[str, Any]) -> Dict[str, Any]:
    """Security-arm wrapper over the domain-agnostic review iteration."""
    return iterate_frame_after_review(frame, review)
