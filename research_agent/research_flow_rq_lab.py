# coding: utf-8
"""Experimental RQ candidate formation and screening, isolated from M4."""
import copy
import json
from pathlib import Path

from .adapters.research_models import _complete_json
from .canonical import canonical_sha256
from .paths import REPO_ROOT

PROMPT_DIR = REPO_ROOT / "modules" / "research-flow" / "prompts"
CANDIDATE_TYPES = ("gap", "tension", "mechanism", "evaluation", "transfer")
STATUSES = ("accept", "revise", "reject", "uncertain")
SCORE_WEIGHTS = {
    "evidence_strength": 0.20,
    "h1_relevance": 0.20,
    "novelty": 0.15,
    "testability": 0.15,
    "feasibility": 0.10,
    "consequence": 0.10,
    "specificity": 0.10,
}


def _text(value, name, limit=2000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError("%s must be nonempty text" % name)
    return value.strip()


def _validate_evidence(rows, papers, name):
    if not isinstance(rows, list):
        raise ValueError("%s must be a list" % name)
    by_id = {paper["paper_id"]: paper for paper in papers}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("%s entries must be objects" % name)
        paper_id = row.get("paper_id")
        ref = row.get("evidence_ref")
        if paper_id not in by_id or ref not in by_id[paper_id].get("evidence_refs", []):
            raise ValueError("%s has an unresolved paper/evidence reference" % name)


def _normalize_candidates(reply, papers, problem, allow_empty=False):
    candidates = reply.get("candidates") if isinstance(reply, dict) else None
    if not isinstance(candidates, list) or not (0 if allow_empty else 1) <= len(candidates) <= 12:
        raise ValueError("RQ candidate pool must contain %d..12 candidates" % (0 if allow_empty else 1))
    by_id = {paper["paper_id"]: paper for paper in papers}
    seen = set()
    normalized = []
    for row in candidates:
        if not isinstance(row, dict):
            raise ValueError("each RQ candidate must be an object")
        candidate_id = _text(row.get("candidate_id"), "candidate_id", 80)
        if candidate_id in seen:
            raise ValueError("duplicate candidate_id")
        seen.add(candidate_id)
        question = _text(row.get("question"), "candidate.question", 1500)
        candidate_type = row.get("candidate_type")
        if candidate_type not in CANDIDATE_TYPES:
            raise ValueError("unknown candidate_type")
        h1_link = row.get("h1_link")
        if not isinstance(h1_link, dict):
            raise ValueError("candidate h1_link must be an object")
        if h1_link.get("problem_id") != problem.get("problem_id") or h1_link.get("stage_id") != problem.get("stage_id"):
            raise ValueError("candidate is not linked to the confirmed H1")
        if h1_link.get("coverage") not in ("direct", "partial", "indirect"):
            raise ValueError("candidate H1 coverage must be direct, partial or indirect")
        evidence_for = row.get("evidence_for")
        evidence_against = row.get("evidence_against")
        _validate_evidence(evidence_for, papers, "evidence_for")
        _validate_evidence(evidence_against, papers, "evidence_against")
        if not evidence_for:
            raise ValueError("each RQ candidate needs at least one supporting evidence item")
        source_ids = {item["paper_id"] for item in evidence_for + evidence_against}
        diversity = row.get("source_diversity")
        if not isinstance(diversity, dict):
            raise ValueError("source_diversity must be an object")
        independent = len(source_ids)
        if independent < 1 or independent > len(by_id):
            raise ValueError("invalid independent_source_count")
        if row.get("novelty_status") not in ("unverified", "prior_art_checked", "likely_known"):
            raise ValueError("invalid novelty_status")
        feasibility = row.get("feasibility")
        if not isinstance(feasibility, dict):
            raise ValueError("feasibility must be an object")
        if feasibility.get("data") not in ("unknown", "available", "missing") or feasibility.get("method") not in ("unknown", "available", "missing"):
            raise ValueError("invalid feasibility state")
        if feasibility.get("compute") not in ("unknown", "low", "medium", "high"):
            raise ValueError("invalid compute state")
        normalized.append({
            "candidate_id": candidate_id,
            "question": question,
            "candidate_type": candidate_type,
            "research_gap": _text(row.get("research_gap"), "research_gap"),
            "h1_link": {"problem_id": h1_link["problem_id"], "stage_id": h1_link["stage_id"],
                        "relation_id": str(h1_link.get("relation_id") or ""), "coverage": h1_link["coverage"]},
            "evidence_for": copy.deepcopy(evidence_for),
            "evidence_against": copy.deepcopy(evidence_against),
            "source_diversity": {"independent_source_count": independent, "single_source_risk": independent == 1},
            "novelty_status": row["novelty_status"],
            "expected_contribution": _text(row.get("expected_contribution"), "expected_contribution"),
            "falsifier": _text(row.get("falsifier"), "falsifier"),
            "feasibility": copy.deepcopy(feasibility),
        })
    return normalized


def _normalize_screenings(reply, candidates):
    rows = reply.get("screenings") if isinstance(reply, dict) else None
    if not isinstance(rows, list):
        raise ValueError("judge screenings must be a list")
    by_id = {row["candidate_id"]: row for row in candidates}
    screenings = {}
    for row in rows:
        if not isinstance(row, dict) or row.get("candidate_id") not in by_id:
            raise ValueError("judge returned an unknown candidate")
        candidate_id = row["candidate_id"]
        if candidate_id in screenings:
            raise ValueError("duplicate judge screening")
        status = row.get("status")
        if status not in STATUSES:
            raise ValueError("invalid screening status")
        scores = row.get("scores")
        if not isinstance(scores, dict):
            raise ValueError("scores must be an object")
        normalized_scores = {}
        for key in SCORE_WEIGHTS:
            value = scores.get(key)
            if type(value) is not int or not 0 <= value <= 5:
                raise ValueError("score %s must be an integer 0..5" % key)
            normalized_scores[key] = value
        reasons = row.get("reasons")
        if not isinstance(reasons, list) or not reasons or any(not isinstance(item, str) or not item.strip() for item in reasons):
            raise ValueError("screening reasons must be nonempty strings")
        changes = row.get("required_changes", [])
        if not isinstance(changes, list) or any(not isinstance(item, str) for item in changes):
            raise ValueError("required_changes must be a string list")
        if status == "accept" and changes:
            status = "revise"
        screenings[candidate_id] = {"candidate_id": candidate_id, "status": status,
                                    "scores": normalized_scores, "reasons": reasons, "required_changes": changes}
    if set(screenings) != set(by_id):
        raise ValueError("judge must screen every candidate")
    return screenings


def _weighted_score(scores):
    return sum(scores[key] * weight for key, weight in SCORE_WEIGHTS.items())


def select_rq_brief(candidates, screenings, max_count=3):
    accepted = [row for row in candidates if screenings[row["candidate_id"]]["status"] == "accept"]
    if not accepted:
        return []
    ranked = sorted(accepted, key=lambda row: _weighted_score(screenings[row["candidate_id"]]["scores"]), reverse=True)
    selected = []
    seen_types = set()
    for row in ranked:
        if row["candidate_type"] not in seen_types:
            selected.append(row)
            seen_types.add(row["candidate_type"])
        if len(selected) >= max_count:
            break
    for row in ranked:
        if len(selected) >= max_count:
            break
        if row in selected:
            continue
        selected.append(row)
        if len(selected) >= max_count:
            break
    direct = [row for row in selected if row["h1_link"]["coverage"] == "direct"]
    if not direct:
        direct_candidates = [row for row in ranked if row["h1_link"]["coverage"] == "direct"]
        if not direct_candidates:
            return []
        selected[-1] = direct_candidates[0]
    return selected[:max_count]


def _apply_revisions(reply, candidates, screenings):
    rows = reply.get("candidates") if isinstance(reply, dict) else None
    if not isinstance(rows, list):
        raise ValueError("revised candidates must be a list")
    by_id = {row["candidate_id"]: row for row in candidates}
    revise_ids = {row["candidate_id"] for row in candidates if screenings[row["candidate_id"]]["status"] == "revise"}
    seen = set()
    for row in rows:
        if not isinstance(row, dict) or row.get("candidate_id") not in revise_ids:
            raise ValueError("revision returned an unknown or non-revise candidate")
        candidate_id = row["candidate_id"]
        if candidate_id in seen:
            raise ValueError("duplicate revised candidate")
        seen.add(candidate_id)
        target = by_id[candidate_id]
        for key in ("question", "research_gap", "expected_contribution", "falsifier"):
            target[key] = _text(row.get(key), "revised candidate." + key, 1500 if key == "question" else 2000)
    if seen != revise_ids:
        raise ValueError("revision must return every revise candidate")


def _judge_candidates(model, judge_prompt, candidates, contexts, problem, solution):
    judge_reply = _complete_json(model, judge_prompt, {
        "task": "rq_candidate_judge", "candidates": candidates, "contexts": contexts,
        "problem": problem, "solution": solution,
    }, strict=True, max_attempts=1)
    try:
        return _normalize_screenings(judge_reply, candidates), 1
    except ValueError as exc:
        judge_reply = _complete_json(model, judge_prompt + "\n\nThe previous response failed validation: %s Return complete screenings for every candidate with nonempty reasons and all required scores." % exc, {
            "task": "rq_candidate_judge_repair", "candidates": candidates, "contexts": contexts,
            "problem": problem, "solution": solution, "invalid_response": judge_reply,
        }, strict=True, max_attempts=1)
        return _normalize_screenings(judge_reply, candidates), 2


def review_rq_set(model, selected, problem, solution, design_sha256=""):
    prompt = (PROMPT_DIR / "m4-rq-set-review.md").read_text(encoding="utf-8")
    reply = _complete_json(model, prompt, {"task": "rq_set_review", "selected_rqs": selected,
                          "problem": problem, "solution": solution}, strict=True, max_attempts=1)
    merge_ids = reply.get("merge_candidate_ids")
    if not isinstance(merge_ids, list) or any(not isinstance(item, str) for item in merge_ids):
        raise ValueError("merge_candidate_ids must be a string list")
    allowed_scope = reply.get("allowed_scope")
    if allowed_scope not in ("main_claim", "narrowed", "none"):
        raise ValueError("invalid allowed_scope")
    coherent = reply.get("coherent") is True
    affects_main_claim = reply.get("affects_main_claim") is True
    if affects_main_claim:
        coherent, allowed_scope = False, "none"
    elif coherent:
        allowed_scope = "main_claim"
    else:
        allowed_scope = "narrowed"
    replace_id = reply.get("replace_candidate_id", "")
    if not isinstance(replace_id, str):
        raise ValueError("replace_candidate_id must be a string")
    return {"coherent": coherent, "affects_main_claim": affects_main_claim,
            "allowed_scope": allowed_scope, "needs_topup": reply.get("needs_topup") is True,
            "missing_comparison": str(reply.get("missing_comparison") or ""),
            "replace_candidate_id": replace_id,
            "merge_candidate_ids": merge_ids, "summary": _text(reply.get("summary"), "set review summary"),
            "reviewed_rq_ids": [row["candidate_id"] for row in selected],
            "reviewed_questions_sha256": canonical_sha256([{"candidate_id": row["candidate_id"], "question": row["question"]} for row in selected]),
            "reviewed_design_sha256": design_sha256}


def claim_scope_from_review(set_review):
    scope = {key: copy.deepcopy(set_review.get(key)) for key in
             ("coherent", "affects_main_claim", "allowed_scope", "missing_comparison", "replace_candidate_id", "summary",
              "reviewed_rq_ids", "reviewed_questions_sha256", "reviewed_design_sha256")}
    scope["sha256"] = canonical_sha256(scope)
    return scope


def run_rq_lab(model, papers, contexts, problem, solution, *, reviewer=None):
    from .research_flow_writing import _review_supply
    judge = reviewer or model
    candidate_prompt = (PROMPT_DIR / "m4-rq-candidates.md").read_text(encoding="utf-8")
    judge_prompt = (PROMPT_DIR / "m4-rq-judge.md").read_text(encoding="utf-8")
    revise_prompt = (PROMPT_DIR / "m4-rq-revise.md").read_text(encoding="utf-8")
    candidate_reply = _complete_json(model, candidate_prompt, {
        "task": "rq_candidate_pool", "papers": papers, "contexts": contexts,
        "problem": problem, "solution": solution,
    }, strict=True, max_attempts=1)
    candidates = _normalize_candidates(candidate_reply, papers, problem)
    model_calls = 1
    screenings, calls = _judge_candidates(judge, judge_prompt, candidates, contexts, problem, solution)
    model_calls += calls

    revise_rows = [row for row in candidates if screenings[row["candidate_id"]]["status"] == "revise"]
    if revise_rows:
        revised_reply = _complete_json(model, revise_prompt, {
            "task": "rq_candidate_revise", "candidates": revise_rows,
            "screenings": [screenings[row["candidate_id"]] for row in revise_rows],
            "contexts": contexts, "problem": problem, "solution": solution,
        }, strict=True, max_attempts=1)
        model_calls += 1
        try:
            _apply_revisions(revised_reply, candidates, screenings)
        except ValueError as exc:
            revised_reply = _complete_json(model, revise_prompt + "\n\nThe previous revision failed validation: %s Return every revise candidate with all required nonempty fields." % exc, {
                "task": "rq_candidate_revise_repair", "candidates": revise_rows,
                "screenings": [screenings[row["candidate_id"]] for row in revise_rows],
                "contexts": contexts, "problem": problem, "solution": solution,
                "invalid_response": revised_reply,
            }, strict=True, max_attempts=1)
            model_calls += 1
            _apply_revisions(revised_reply, candidates, screenings)
        revised_screenings, calls = _judge_candidates(judge, judge_prompt, revise_rows, contexts, problem, solution)
        model_calls += calls
        screenings.update(revised_screenings)

    accepted_count = sum(row["status"] == "accept" for row in screenings.values())
    selected = select_rq_brief(candidates, screenings, max_count=3)
    set_review = {"coherent": False, "affects_main_claim": True, "allowed_scope": "none",
                  "needs_topup": False, "missing_comparison": "", "replace_candidate_id": "",
                  "merge_candidate_ids": [], "summary": "No accepted RQ candidates."}
    review_history = []
    if selected:
        set_review = review_rq_set(judge, selected, problem, solution)
        review_history.append({"stage": "initial", "review": copy.deepcopy(set_review)})
        model_calls += 1
    if selected and len(selected) < 3 and set_review["needs_topup"]:
        topup_prompt = candidate_prompt + "\n\nThe existing set is missing this decisive comparison: " + set_review["missing_comparison"] + " Generate additional candidates that address this gap, are substantively different from existing questions, and remain directly or partially linked to H1. Do not repeat existing candidate questions."
        topup_reply = _complete_json(model, topup_prompt, {
            "task": "rq_candidate_topup", "papers": papers, "contexts": contexts,
            "problem": problem, "solution": solution,
            "existing_candidates": [{"candidate_id": row["candidate_id"], "question": row["question"],
                                     "candidate_type": row["candidate_type"], "status": screenings[row["candidate_id"]]["status"],
                                     "reasons": screenings[row["candidate_id"]]["reasons"]} for row in candidates],
            "missing_comparison": set_review["missing_comparison"],
        }, strict=True, max_attempts=1)
        model_calls += 1
        topup = _normalize_candidates(topup_reply, papers, problem, allow_empty=True)
        existing_ids = {row["candidate_id"] for row in candidates}
        for index, row in enumerate(topup, 1):
            if row["candidate_id"] in existing_ids:
                row["candidate_id"] = "RQC-T%02d" % index
            existing_ids.add(row["candidate_id"])
        if topup:
            topup_screenings, calls = _judge_candidates(judge, judge_prompt, topup, contexts, problem, solution)
            model_calls += calls
            candidates.extend(topup)
            screenings.update(topup_screenings)
            selected = select_rq_brief(candidates, screenings, max_count=3)
            if selected and set_review.get("reviewed_rq_ids") != [row["candidate_id"] for row in selected]:
                set_review = review_rq_set(judge, selected, problem, solution)
                review_history.append({"stage": "after_topup", "review": copy.deepcopy(set_review)})
                model_calls += 1

    replace_id = set_review.get("replace_candidate_id", "")
    if (selected and len(selected) >= 3 and not set_review["coherent"] and set_review["affects_main_claim"]
            and replace_id in {row["candidate_id"] for row in selected}):
        review_history.append({"stage": "replacement_requested", "replace_candidate_id": replace_id,
                               "missing_comparison": set_review["missing_comparison"]})
        replacement_prompt = candidate_prompt + "\n\nThe current set has a main-claim gap: " + set_review["missing_comparison"] + " Generate replacement candidates that address this gap and can replace " + replace_id + ". Do not repeat existing questions."
        replacement_reply = _complete_json(model, replacement_prompt, {
            "task": "rq_candidate_replace", "papers": papers, "contexts": contexts,
            "problem": problem, "solution": solution,
            "existing_candidates": [{"candidate_id": row["candidate_id"], "question": row["question"],
                                     "candidate_type": row["candidate_type"]} for row in candidates],
            "replace_candidate_id": replace_id, "missing_comparison": set_review["missing_comparison"],
        }, strict=True, max_attempts=1)
        model_calls += 1
        replacements = _normalize_candidates(replacement_reply, papers, problem, allow_empty=True)
        existing_ids = {row["candidate_id"] for row in candidates}
        for index, row in enumerate(replacements, 1):
            if row["candidate_id"] in existing_ids:
                row["candidate_id"] = "RQC-R%02d" % index
            existing_ids.add(row["candidate_id"])
        if replacements:
            replacement_screenings, calls = _judge_candidates(judge, judge_prompt, replacements, contexts, problem, solution)
            model_calls += calls
            candidates.extend(replacements)
            screenings.update(replacement_screenings)
            if any(row["status"] == "accept" for row in replacement_screenings.values()):
                screenings[replace_id]["status"] = "reject"
                screenings[replace_id]["reasons"].append("Replaced by the set-level main-claim gap review.")
                selected = select_rq_brief(candidates, screenings, max_count=3)
                set_review = review_rq_set(judge, selected, problem, solution)
                review_history.append({"stage": "after_replacement", "review": copy.deepcopy(set_review)})
                model_calls += 1

    accepted_count = sum(row["status"] == "accept" for row in screenings.values())
    shortfall_reason = "" if len(selected) >= 3 else "Only %d accepted RQ candidates remained after revision and top-up; no unsupported RQ was fabricated." % len(selected)
    screening_report = []
    for row in candidates:
        screening = screenings[row["candidate_id"]]
        screening_report.append(dict(screening, weighted_score=round(_weighted_score(screening["scores"]), 3)))
    result = {
        "schema_version": "rq-lab-0.1",
        "target_count": 3,
        "review_supply": _review_supply(model, judge, reviewer is not None),
        "candidate_pool": candidates,
        "screening_report": screening_report,
        "rq_brief": [{"candidate_id": row["candidate_id"], "question": row["question"],
                      "candidate_type": row["candidate_type"], "h1_link": row["h1_link"],
                      "evidence_for": row["evidence_for"], "evidence_against": row["evidence_against"],
                      "novelty_status": row["novelty_status"], "falsifier": row["falsifier"],
                      "weighted_score": round(_weighted_score(screenings[row["candidate_id"]]["scores"]), 3)}
                     for row in selected],
        "h1_coverage": {"direct": sum(row["h1_link"]["coverage"] == "direct" for row in selected),
                        "partial": sum(row["h1_link"]["coverage"] == "partial" for row in selected),
                        "indirect": sum(row["h1_link"]["coverage"] == "indirect" for row in selected)},
        "accepted_count": accepted_count,
        "set_review": set_review,
        "set_review_history": review_history,
        "shortfall_reason": shortfall_reason,
        "model_calls": model_calls,
        "boundary": "M4a candidate formation and screening; not proof of novelty or automatic H4 approval",
    }
    result["sha256"] = canonical_sha256(result)
    return result
