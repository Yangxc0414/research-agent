"""Domain-agnostic review-and-iterate engine for four-space research frames.

The five review dimensions (challenge alignment, quantitative evidence,
composition novelty, related-work contrast, boundary honesty) are evaluated from
checkable facts in the frame, the rendered manuscript and an optional execution
evidence summary. Penalties come from the frontier-radar registry's default
review contract; a review only re-ranks the candidate composition — run data,
EA, claim drafts and gates are never touched. Domain arms (for example the
security research arm) bind their own evidence and reuse this engine as-is.
"""

import copy
import json
from pathlib import Path
from typing import Any, Dict, List

from .canonical import canonical_sha256

_REGISTRY_PATH = Path(__file__).resolve().parents[1] / "modules" / "frontier-radar" / "registry.json"

REVIEW_SCHEMA = "research-frame-review-0.1"
PLACEHOLDER = "待人工补全"
GLOBAL_DIMENSIONS = ("related_work_contrast", "boundary_honesty")


def _canonical_sha(value: Any) -> str:
    return canonical_sha256(value)


def load_review_contract() -> Dict[str, Any]:
    """Load the default review contract from the frontier-radar registry (fail-closed)."""
    registry = json.loads(_REGISTRY_PATH.read_text(encoding="utf-8"))
    contract = registry.get("review_contract") or {}
    if contract.get("schema") != "research-frame-review-contract-0.1":
        raise ValueError("unsupported research frame review contract schema")
    dimensions = contract.get("dimensions") or []
    if not dimensions:
        raise ValueError("review contract requires at least one dimension")
    seen = set()
    for item in dimensions:
        dim_id = str(item.get("id") or "")
        if not dim_id or dim_id in seen:
            raise ValueError("review contract dimensions need unique ids")
        seen.add(dim_id)
        if not isinstance(item.get("penalty"), (int, float)) or item["penalty"] < 0:
            raise ValueError("review contract penalties must be non-negative numbers")
    return contract


def _execution_plan(frame: Dict[str, Any]) -> Dict[str, Any]:
    """Read the frame's execution plan under the generic or domain-specific key."""
    plan = frame.get("execution_plan")
    if not isinstance(plan, dict):
        plan = frame.get("security_assessment_plan")
    return plan if isinstance(plan, dict) else {}


def _selected_idea(frame: Dict[str, Any]) -> Dict[str, Any]:
    ideas = frame.get("idea_candidates") or []
    wanted = str(frame.get("selected_idea_id") or "")
    for idea in ideas:
        if str(idea.get("idea_id")) == wanted:
            return idea
    return ideas[0] if ideas else {}


def _covered_concepts(frame: Dict[str, Any]) -> Dict[str, List[str]]:
    """Map candidate_id -> nearest-work ids that fully cover its combination."""
    covered: Dict[str, List[str]] = {}
    for candidate in frame.get("solution_space", {}).get("candidates") or []:
        technical = candidate.get("technical_combination") or {}
        covers = [
            str(work.get("solution_id") or work.get("id") or "")
            for work in technical.get("nearest_work") or []
            if str(work.get("relation")) == "covers"
        ]
        covered[str(candidate.get("candidate_id"))] = sorted(item for item in covers if item)
    return covered


def compile_frame_from_frontier_selection(selection: Dict[str, Any]) -> Dict[str, Any]:
    """Project a runtime-validated frontier selection into the common four-space frame."""
    if not isinstance(selection, dict) or not isinstance(selection.get("plan"), dict):
        raise ValueError("frontier selection with a compiled plan is required")
    plan = selection["plan"]
    summary = selection.get("selection") or {}
    blueprint = selection.get("blueprint") if isinstance(selection.get("blueprint"), dict) else None
    candidates = [item for item in plan.get("candidates") or [] if isinstance(item, dict)]
    selected_id = str(summary.get("candidate_id") or "")
    selected = next((item for item in candidates if str(item.get("candidate_id")) == selected_id), candidates[0] if candidates else None)
    if selected is None:
        raise ValueError("frontier selection has no candidate")
    review = plan.get("review") if isinstance(plan.get("review"), dict) else {}
    problems = [item for item in review.get("problems") or [] if isinstance(item, dict)]
    if not problems:
        problems = [{
            "id": str(selected.get("problem_id") or ""),
            "statement": str(selected.get("problem_statement") or ""),
            "domain": str(plan.get("domain") or ""),
            "keywords": list(plan.get("keywords") or []),
            "evidence_refs": list(selected.get("problem_evidence_refs") or []),
            "method_candidates": [str(selected.get("method_id") or "")],
        }]
    signals = [item for item in review.get("signals") or [] if isinstance(item, dict)]
    combinations = [item for item in review.get("technical_combinations") or [] if isinstance(item, dict)]
    ideas: List[Dict[str, Any]] = []
    for candidate in candidates:
        technical = candidate.get("technical_combination") or {}
        problem = next((item for item in problems if str(item.get("id")) == str(candidate.get("problem_id"))), {})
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
            "boundary": "advisory idea frame; not an S1-grounded IdeaCard, not a Claim, and not a G1 decision",
        })
    ideas.sort(key=lambda item: str(item.get("candidate_id")))
    selected_idea = next((item for item in ideas if item["candidate_id"] == selected_id), ideas[0] if ideas else {})
    frame = {
        "schema_version": "research-frame-0.1",
        "domain": str(plan.get("domain") or ""),
        "question": str(selected.get("problem_statement") or selected_idea.get("title") or ""),
        "status": "candidate_needs_evidence",
        "selection_mode": "explicit_runtime_selection",
        "requires_human_g1": True,
        "selected_candidate_id": str(selected.get("candidate_id")),
        "selected_idea_id": str(selected_idea.get("idea_id") or ""),
        "signal_space": {
            "year": plan.get("year"),
            "keywords": list(plan.get("keywords") or []),
            "signals": signals,
            "assessments": list(plan.get("assessments") or []),
            "fixture_mode": bool(plan.get("fixture_mode")),
        },
        "problem_space": {
            "problems": problems,
            "selected_problem_id": str(selected.get("problem_id") or ""),
            "nearest_work": [
                {"id": work.get("solution_id"), "concepts": [], "evidence_refs": [work.get("difference")]}
                for item in combinations for work in item.get("proposal", {}).get("nearest_work", [])
            ],
        },
        "solution_space": {
            "technical_combinations": [item.get("proposal") or {} for item in combinations],
            "candidates": candidates,
            "selected_candidate_id": str(selected.get("candidate_id")),
            "baseline_status": "baselines declared; execution and comparison remain subject to G1/G2 and the selected method",
        },
        "idea_candidates": ideas,
        "frontier_plan": plan,
        "blueprint": blueprint,
        "execution_plan": {
            "metrics": list(selected.get("required_evidence") or []),
            "baseline_requirements": list(selected_idea.get("baselines") or []),
        },
        "artifact_space": {
            "writing_contract": (blueprint or {}).get("writing_contract") or {},
            "selection_artifact": "frontier-selection.json",
        },
        "fixture_mode": bool(plan.get("fixture_mode")),
        "boundary": "advisory four-space research frame; heat is not novelty, candidates are not Claims, and G1/G2 remain human gates",
    }
    frame["frame_sha256"] = _canonical_sha(frame)
    return frame


def review_research_frame(
    frame: Dict[str, Any],
    manuscript_text: str = "",
    evidence_summary: Dict[str, Any] = None,
) -> Dict[str, Any]:
    """Five-dimension checkable review of a research frame (advisory only)."""
    contract = load_review_contract()
    dimensions = {str(item["id"]): dict(item) for item in contract.get("dimensions") or []}
    plan = _execution_plan(frame)
    nearest_work = frame.get("problem_space", {}).get("nearest_work") or []
    manuscript = manuscript_text or ""
    evidence = evidence_summary or {}
    idea = _selected_idea(frame)
    selected_candidate_id = str(frame.get("selected_candidate_id") or "")
    covered = _covered_concepts(frame)

    hypothesis = str(idea.get("hypothesis") or "")
    baselines = [str(item) for item in idea.get("baselines") or []]
    candidate_work = (next((
        cand.get("technical_combination") or {}
        for cand in frame.get("solution_space", {}).get("candidates") or []
        if str(cand.get("candidate_id")) == selected_candidate_id
    ), {})).get("nearest_work") or []

    if idea and PLACEHOLDER not in hypothesis and baselines:
        alignment_verdict = "pass"
        alignment_evidence = [str(idea.get("idea_id") or "none")]
        alignment_reasons: List[str] = []
    elif not idea:
        alignment_verdict = "needs_revision"
        alignment_evidence = ["none"]
        alignment_reasons = ["未选中任何 Idea 候选"]
    elif PLACEHOLDER in hypothesis:
        alignment_verdict = "needs_revision"
        alignment_evidence = [str(idea.get("idea_id") or "none")]
        alignment_reasons = ["选中 Idea 的机制含占位符 %s，挑战对应不成立" % PLACEHOLDER]
    else:
        alignment_verdict = "needs_revision"
        alignment_evidence = [str(idea.get("idea_id") or "none")]
        alignment_reasons = ["选中 Idea 缺少基线声明，无法对应挑战给出可判别预期"]

    if not plan.get("metrics") or not plan.get("baseline_requirements"):
        quantitative_verdict = "needs_revision"
        quantitative_evidence = ["metrics=%d" % len(plan.get("metrics") or [])]
        quantitative_reasons = ["执行计划缺少指标声明或 baseline 要求"]
    elif evidence and (
        not evidence.get("metric_definitions") or not isinstance(evidence.get("unavailable_metrics"), dict)
    ):
        quantitative_verdict = "needs_revision"
        quantitative_evidence = ["evidence.metric_definitions missing"]
        quantitative_reasons = ["执行证据缺少指标计算口径或不可用指标清单；不允许用 0 冒充已验证结果"]
    else:
        quantitative_verdict = "pass"
        quantitative_evidence = [
            "metrics=%d" % len(plan.get("metrics") or []),
            "baseline_requirements=%d" % len(plan.get("baseline_requirements") or []),
        ]
        quantitative_reasons = []

    def dimension(dim_id: str, verdict: str, evidence_refs: List[str], reasons: List[str]) -> Dict[str, Any]:
        spec = dimensions.get(dim_id) or {}
        return {
            "dimension": dim_id,
            "label": str(spec.get("label") or dim_id),
            "penalty": spec.get("penalty"),
            "verdict": verdict,
            "scope": "global" if dim_id in GLOBAL_DIMENSIONS else "candidate",
            "evidence": evidence_refs,
            "reasons": reasons,
        }

    checks = [
        dimension("challenge_alignment", alignment_verdict, alignment_evidence, alignment_reasons),
        dimension("quantitative_evidence", quantitative_verdict, quantitative_evidence, quantitative_reasons),
        dimension(
            "composition_novelty",
            "pass" if selected_candidate_id and candidate_work and not covered.get(selected_candidate_id) else "needs_revision",
            ["covers=%s" % (covered.get(selected_candidate_id) or [])],
            [] if selected_candidate_id and candidate_work and not covered.get(selected_candidate_id)
            else ["选中组合的近邻工作缺失或已被现有方案完全覆盖（relation=covers）"],
        ),
        dimension(
            "related_work_contrast",
            "pass" if nearest_work and (not manuscript or "相关工作" in manuscript) else "needs_revision",
            ["nearest_work=%d" % len(nearest_work)],
            [] if nearest_work and (not manuscript or "相关工作" in manuscript)
            else ["近邻方案台账为空，或稿件缺少相关工作对比章节"],
        ),
        dimension(
            "boundary_honesty",
            "pass" if (
                frame.get("boundary") and frame.get("requires_human_g1") is True
                and "fixture_mode" in frame and (not manuscript or PLACEHOLDER not in manuscript)
            ) else "needs_revision",
            ["requires_human_g1=%s" % frame.get("requires_human_g1")],
            [] if (frame.get("boundary") and frame.get("requires_human_g1") is True
                   and "fixture_mode" in frame and (not manuscript or PLACEHOLDER not in manuscript))
            else ["框架边界、人工门禁或 fixture 标注缺失，或稿件泄漏占位符"],
        ),
    ]

    penalties = {key: float((dimensions.get(key) or {}).get("penalty") or 0.0) for key in dimensions}
    verdict_by_id = {item["dimension"]: item["verdict"] for item in checks}
    adjustments: Dict[str, Dict[str, Any]] = {}
    for candidate in frame.get("solution_space", {}).get("candidates") or []:
        candidate_id = str(candidate.get("candidate_id"))
        dims: List[str] = []
        technical = candidate.get("technical_combination") or {}
        candidate_baselines = [str(item) for item in technical.get("baselines") or []]
        mechanism = str(technical.get("mechanism") or "")
        if verdict_by_id["challenge_alignment"] == "needs_revision" and (
            not candidate_baselines or PLACEHOLDER in mechanism
        ):
            dims.append("challenge_alignment")
        if verdict_by_id["quantitative_evidence"] == "needs_revision" and not candidate_baselines:
            dims.append("quantitative_evidence")
        if verdict_by_id["composition_novelty"] == "needs_revision" and covered.get(candidate_id):
            dims.append("composition_novelty")
        if dims:
            adjustments[candidate_id] = {
                "penalty": round(sum(penalties[name] for name in dims), 6),
                "dimensions": dims,
            }

    record = {
        "schema_version": REVIEW_SCHEMA,
        "reviewed_frame_sha256": str(frame.get("frame_sha256") or ""),
        "contract_sha256": _canonical_sha(contract),
        "dimensions": checks,
        "needs_revision": any(item["verdict"] == "needs_revision" for item in checks),
        "candidate_adjustments": adjustments,
        "global_flags": [
            item["dimension"] for item in checks
            if item["verdict"] == "needs_revision" and item["scope"] == "global"
        ],
        "boundary": "advisory review of the composition ranking; run data, EA, claim drafts and gates are untouched",
        "fixture_mode": bool(frame.get("fixture_mode")),
    }
    record["review_sha256"] = _canonical_sha(record)
    return record


def iterate_frame_after_review(frame: Dict[str, Any], review: Dict[str, Any]) -> Dict[str, Any]:
    """Re-rank candidates by review-adjusted scores; selection stays advisory."""
    if str(review.get("reviewed_frame_sha256") or "") != str(frame.get("frame_sha256") or ""):
        raise ValueError("review does not match the frame it claims to review")
    iteration = copy.deepcopy(frame)
    previous_sha = iteration.pop("frame_sha256", "")
    previous_iteration = int(iteration.get("iteration") or 1)
    adjustments = review.get("candidate_adjustments") or {}

    candidates = iteration.get("solution_space", {}).get("candidates") or []
    ranked: List[Dict[str, Any]] = []
    for candidate in candidates:
        candidate_id = str(candidate.get("candidate_id"))
        adjustment = adjustments.get(candidate_id) or {}
        penalty = float(adjustment.get("penalty") or 0.0)
        entry = dict(candidate)
        entry["review_adjustment"] = {
            "penalty": penalty,
            "dimensions": list(adjustment.get("dimensions") or []),
            "base_score": candidate.get("score"),
            "adjusted_score": round(max(0.0, float(candidate.get("score") or 0.0) - penalty), 6),
        }
        ranked.append(entry)
    ranked.sort(key=lambda item: (-item["review_adjustment"]["adjusted_score"], str(item.get("candidate_id"))))
    iteration.setdefault("solution_space", {})["candidates"] = ranked

    idea_order = {str(item.get("candidate_id")): index for index, item in enumerate(ranked)}
    ideas = sorted(
        iteration.get("idea_candidates") or [],
        key=lambda item: idea_order.get(str(item.get("candidate_id")), len(idea_order)),
    )
    iteration["idea_candidates"] = ideas

    top = ranked[0] if ranked else {}
    iteration["iteration"] = previous_iteration + 1
    iteration["previous_frame_sha256"] = previous_sha
    iteration["selected_candidate_id"] = str(top.get("candidate_id") or "")
    iteration["selected_idea_id"] = str(ideas[0].get("idea_id")) if ideas else ""
    iteration["selection_mode"] = "review_adjusted_advisory"
    history = list(iteration.get("selection_history") or [])
    history.append({
        "iteration": previous_iteration,
        "selected_candidate_id": str(frame.get("selected_candidate_id") or ""),
        "selected_idea_id": str(frame.get("selected_idea_id") or ""),
        "selection_mode": str(frame.get("selection_mode") or ""),
        "review_sha256": str(review.get("review_sha256") or ""),
        "review_needs_revision": bool(review.get("needs_revision")),
    })
    iteration["selection_history"] = history
    iteration["boundary"] = str(iteration.get("boundary") or "") + (
        "；评审反馈只调整组合排序，不修改实验数据、EA、Claim 草稿与任何门禁"
    )
    iteration["frame_sha256"] = _canonical_sha(iteration)
    return iteration
