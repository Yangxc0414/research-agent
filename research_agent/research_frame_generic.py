"""Advisory problem extraction and separately grounded technology proposals."""

import re
from collections import Counter, deque
from copy import deepcopy
from typing import Any, Dict, List, Optional

from .canonical import canonical_sha256
from .models import ModelRequiredError, ModelTurnPending

FRAME_SCHEMA = "generic-research-frame-0.1"
SOLUTION_SCHEMA = "research-solution-space-0.1"
MAX_PROBLEMS = 5
MAX_MODEL_COMBINATIONS = 5
MAX_EVIDENCE_SPANS = 48
MAX_EXCERPT_CHARS = 1600
MAX_COMPONENTS = 4

LIMITATION_MARKERS = (
    "limitation", "limited to", "lacks", "lack of", "remains", "future work",
    "not yet", "challenge", "difficult to", "fails to", "cannot", "unclear",
    "尚缺", "不足", "难以", "缺乏", "有待", "局限",
)
METHOD_FAMILIES = (
    ("machine learning", ("machine learning", "supervised learning", "classifier")),
    ("deep learning", ("deep learning", "neural network", "cnn", "lstm")),
    ("transformer", ("transformer", "attention mechanism", "bert", "deberta")),
    ("graph neural network", ("graph neural network", "gnn", "graph convolution")),
    ("large language model", ("large language model", "llm", "gpt", "prompt")),
    ("reinforcement learning", ("reinforcement learning", "rl agent", "reward model")),
    ("static analysis", ("static analysis", "abstract interpretation", "data-flow analysis")),
    ("dynamic analysis", ("dynamic analysis", "runtime monitoring", "instrumentation")),
    ("fuzzing", ("fuzzing", "fuzzer", "mutation testing")),
    ("rule-based detection", ("rule-based", "signature-based", "rule set", "waf rule")),
    ("anomaly detection", ("anomaly detection", "outlier detection", "novelty detection")),
    ("ensemble", ("ensemble", "stacking", "model fusion")),
    ("retrieval augmentation", ("retrieval-augmented", "rag", "vector retrieval")),
    ("fine-tuning", ("fine-tuning", "finetuning", "instruction tuning")),
    ("knowledge graph", ("knowledge graph", "ontology", "entity linking")),
    ("benchmark evaluation", ("benchmark", "evaluation suite", "test suite")),
)
_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]{2,}")
_SENTENCE_RE = re.compile(r"(?<=[.!?。！？])\s+")
_URL_RE = re.compile(r"(?:https?://|(?:www\.)?(?:github|gitlab)\.com/)[^\s<>\"'\])，。；]+")
_STOP = frozenset("the and for with from this that using based study paper method results".split())
BOUNDARY = (
    "advisory only; citation membership is not semantic support or novelty; "
    "source roles describe retrieval tasks, not cross-domain independence; "
    "no Claim/EA/gate/signature; G1/G2/S5b remain human gates"
)


class CombinationError(ValueError):
    pass


def _text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _clip(value: Any, limit: int = 160) -> str:
    text = re.sub(r"\s+", " ", _text(value))
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _rows(value: Any) -> List[Dict[str, Any]]:
    return [row for row in value if isinstance(row, dict)] if isinstance(value, list) else []


def _fixture_mode(literature: Dict[str, Any]) -> bool:
    flags = []
    if "fixture_mode" in literature:
        flags.append(literature["fixture_mode"])
    for row in _rows(literature.get("hits")) + _rows(literature.get("spans")):
        if "fixture" in row:
            flags.append(row["fixture"])
    if any(not isinstance(flag, bool) for flag in flags) or len(set(flags)) > 1:
        raise CombinationError("fixture and real literature cannot be mixed")
    return flags[0] if flags else False


def _source_pool(literature: Dict[str, Any], role: str, fallback_query: str = ""):
    fixture = _fixture_mode(literature)
    hits: Dict[str, Dict[str, Any]] = {}
    blocked = set()
    for hit in _rows(literature.get("hits")):
        source_id = _text(hit.get("source_id"))
        if not source_id:
            continue
        hits.setdefault(source_id, hit)
        if "full_text" in hit and hit["full_text"] is not True:
            blocked.add(source_id)
    spans: Dict[str, Dict[str, Any]] = {}
    warnings = []
    excluded = 0
    for span in _rows(literature.get("spans")):
        source_id = _text(span.get("source_id"))
        span_id = _text(span.get("span_id"))
        if source_id in blocked:
            excluded += 1
            continue
        if not source_id or not span_id or not _text(span.get("text")):
            continue
        record = {
            "span_id": span_id, "source_id": source_id,
            "section": _text(span.get("section")), "page": span.get("page"),
            "text": span["text"],
        }
        if span_id in spans and spans[span_id] != record:
            raise CombinationError("ambiguous span id in %s literature" % role)
        spans.setdefault(span_id, record)
        hits.setdefault(source_id, {"source_id": source_id, "title": ""})
    if excluded:
        warnings.append("%s: excluded %d spans from sources without confirmed full text" % (role, excluded))
    sources = []
    sections: Dict[str, List[str]] = {}
    for span in spans.values():
        names = sections.setdefault(span["source_id"], [])
        if span["section"] and span["section"] not in names:
            names.append(span["section"])
    for source_id, hit in hits.items():
        row = {"source_id": source_id, "title": _text(hit.get("title"))}
        if hit.get("year") is not None:
            row["year"] = hit["year"]
        if sections.get(source_id):
            row["sections"] = sections[source_id]
        sources.append(row)
    plan = literature.get("query_plan") or {}
    query = (_text(literature.get("query")) or _text(literature.get("question"))
             or (_text(plan.get("question")) if isinstance(plan, dict) else "") or fallback_query)
    pool = {
        "role": role, "query": query, "source_count": len(sources),
        "span_count": len(spans), "sources": sources,
    }
    return pool, list(spans.values()), list(hits.values()), fixture, warnings


def _priority(span: Dict[str, Any]) -> int:
    section = span["section"].lower()
    if re.search(r"limitation|局限|限制", section):
        return 0
    if any(marker in span["text"].lower() for marker in LIMITATION_MARKERS):
        return 0
    if re.search(r"discussion|讨论", section):
        return 1
    if re.search(r"experiment|evaluation|results?|实验|评估|结果", section):
        return 2
    return 3


def _spread(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if len(rows) < 3:
        return rows
    result = [rows[0], rows[-1]]
    intervals = deque([(1, len(rows) - 2)])
    while intervals:
        start, end = intervals.popleft()
        middle = (start + end) // 2
        result.append(rows[middle])
        if start < middle:
            intervals.append((start, middle - 1))
        if middle < end:
            intervals.append((middle + 1, end))
    return result


def _evidence_payload(spans: List[Dict[str, Any]], prefix: str):
    by_source: Dict[str, List[Dict[str, Any]]] = {}
    for span in spans:
        by_source.setdefault(span["source_id"], []).append(span)
    queues = []
    for rows in by_source.values():
        buckets: Dict[int, List[Dict[str, Any]]] = {}
        for row in rows:
            buckets.setdefault(_priority(row), []).append(row)
        queues.append(deque(row for rank in sorted(buckets) for row in _spread(buckets[rank])))
    selected = []
    while any(queues) and len(selected) < MAX_EVIDENCE_SPANS:
        for queue in queues:
            if queue and len(selected) < MAX_EVIDENCE_SPANS:
                selected.append(queue.popleft())
    evidence = []
    for span in selected:
        text = span["text"]
        start = 0
        if len(text) > MAX_EXCERPT_CHARS:
            positions = [text.lower().find(marker) for marker in LIMITATION_MARKERS]
            positions = [position for position in positions if position >= 0]
            if positions:
                start = max(0, min(positions) - MAX_EXCERPT_CHARS // 4)
        end = min(len(text), start + MAX_EXCERPT_CHARS)
        evidence.append({
            "ref": prefix + span["span_id"], "source_id": span["source_id"],
            "section": span["section"], "page": span["page"], "text": text[start:end],
            "truncated": start > 0 or end < len(text),
            "text_start": start, "text_end": end, "original_text_length": len(text),
        })
    selection = {
        "available_span_count": len(spans), "selected_span_count": len(evidence),
        "omitted_span_count": len(spans) - len(evidence),
        "omitted_source_ids": sorted(set(by_source) - {row["source_id"] for row in evidence}),
        "truncated_refs": [row["ref"] for row in evidence if row["truncated"]],
        "max_spans": MAX_EVIDENCE_SPANS, "max_excerpt_chars": MAX_EXCERPT_CHARS,
        "strategy": "source_round_robin; explicit sections/limitation terms first, otherwise spread excerpts",
    }
    return evidence, selection


def _truncation_warnings(role: str, selection: Dict[str, Any]) -> List[str]:
    if selection["omitted_span_count"] or selection["truncated_refs"]:
        return ["%s evidence truncated: %d spans omitted, %d excerpts shortened, %d sources omitted" % (
            role, selection["omitted_span_count"], len(selection["truncated_refs"]),
            len(selection["omitted_source_ids"]),
        )]
    return []


def _signals(hits: List[Dict[str, Any]], spans: List[Dict[str, Any]]) -> Dict[str, Any]:
    anchors = {}
    for span in spans:
        anchors.setdefault(span["source_id"], span["span_id"])
    def year(hit):
        value = str(hit.get("year") or "")
        return int(value) if value.isdigit() else 0
    counter = Counter()
    for hit in hits:
        counter.update({word.lower() for word in _WORD_RE.findall(_text(hit.get("title")))
                        if word.lower() not in _STOP})
    return {
        "year": max([year(hit) for hit in hits] or [0]) or None,
        "keywords": [term for term, _ in counter.most_common(8)],
        "signals": [{
            "id": hit["source_id"], "title": _clip(hit.get("title")), "year": hit.get("year"),
            "venue": hit.get("venue") or "", "evidence_ref": anchors.get(hit["source_id"], ""),
        } for hit in sorted(hits, key=year, reverse=True)[:6]],
        "assessments": [{"concept": term, "status": "counting_only", "independent_sources": count}
                        for term, count in counter.most_common(6)],
    }


def _nearest_work(evidence: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    mentions = []
    for family, aliases in METHOD_FAMILIES:
        refs = [row["ref"] for row in evidence if any(
            re.search(r"(?<![a-z0-9])" + re.escape(alias) + r"(?![a-z0-9])", row["text"].lower())
            for alias in aliases)]
        if refs:
            mentions.append({
                "solution_id": family, "relation": "unreviewed_method_mention",
                "difference": "", "evidence_refs": refs,
            })
    return mentions[:4]


def _string_list(value: Any) -> Optional[List[str]]:
    if not isinstance(value, list) or not value or any(not _text(item) for item in value):
        return None
    return list(dict.fromkeys(item.strip() for item in value))


def _references(value: Any, allowed: set) -> Optional[List[str]]:
    if not isinstance(value, list) or not value:
        return None
    if any(not isinstance(ref, str) or ref not in allowed for ref in value):
        return None
    return list(dict.fromkeys(value))


def _problems(evidence: List[Dict[str, Any]], selection, topic: str, language: str, proposer, warnings):
    problems = []
    if not evidence:
        return "needs_evidence", problems
    if proposer is None:
        seen = set()
        for row in evidence:
            for sentence in _SENTENCE_RE.split(row["text"]):
                sentence = sentence.strip()
                if not any(marker in sentence.lower() for marker in LIMITATION_MARKERS) or sentence in seen:
                    continue
                seen.add(sentence)
                problems.append({
                    "id": "GP-%02d" % (len(problems) + 1), "statement": sentence,
                    "problem_stage": "", "source": "unreviewed_limitation_excerpt",
                    "evidence_refs": [row["ref"]],
                })
                break
            if len(problems) >= MAX_PROBLEMS:
                break
        return "excerpts_only" if problems else "needs_evidence", problems
    try:
        raw = proposer(deepcopy({
            "topic": topic, "language": language, "evidence": evidence, "evidence_selection": selection,
        }))
    except (ModelTurnPending, ModelRequiredError):
        raise
    except Exception as exc:
        warnings.append("problem model failed (%s)" % type(exc).__name__)
        return "model_error", []
    if not isinstance(raw, list):
        warnings.append("problem model returned no problems list")
        return "model_error", []
    allowed = {row["ref"] for row in evidence}
    for item in raw:
        if not isinstance(item, dict):
            warnings.append("problem candidate rejected: invalid object")
            continue
        refs = _references(item.get("evidence_refs"), allowed)
        statement, stage = _text(item.get("statement")), _text(item.get("problem_stage"))
        if not statement or not stage or not refs:
            warnings.append("problem candidate rejected: missing fields or unknown evidence refs")
            continue
        problems.append({
            "id": "GP-%02d" % (len(problems) + 1), "statement": statement,
            "problem_stage": stage, "source": "model", "evidence_refs": refs,
        })
        if len(problems) >= MAX_PROBLEMS:
            break
    return "model" if problems else "needs_evidence", problems


def compile_generic_research_frame(
    topic: str, literature: Dict[str, Any], run_id: str, *,
    problem_proposer: Optional[Any] = None, solution_proposer: Optional[Any] = None,
    language: str = "en", max_model_combinations: int = MAX_MODEL_COMBINATIONS,
) -> Dict[str, Any]:
    """Extract problems only; the legacy solution port is deliberately not called."""
    pool, spans, hits, fixture, warnings = _source_pool(literature, "problem", str(topic or ""))
    evidence, selection = _evidence_payload(spans, "P:")
    warnings.extend(_truncation_warnings("problem", selection))
    if solution_proposer is not None:
        warnings.append("solution_proposer is ignored here; use build_solution_space with technology literature")
    source, problems = _problems(evidence, selection, str(topic or ""), language or "en", problem_proposer, warnings)
    if fixture:
        warnings.append("fixture_mode: synthetic literature, not real evidence")
    brief = literature.get("brief") or {}
    gaps = deepcopy(brief.get("gaps") or []) if isinstance(brief, dict) else []
    frame = {
        "schema_version": FRAME_SCHEMA, "run_id": run_id, "domain": "general",
        "question": str(topic or ""), "status": "needs_problem_selection" if problems else "needs_evidence",
        "selection_mode": "none", "requires_human_g1": True,
        "selected_candidate_id": "", "selected_idea_id": "",
        "signal_space": _signals(hits, spans),
        "problem_space": {
            "source": source, "problems": problems, "coverage_gaps": gaps,
            "selected_problem_id": "", "nearest_work": _nearest_work(evidence),
        },
        "source_pools": {"problem": pool}, "problem_evidence": evidence,
        "problem_evidence_selection": selection, "component_pool": [],
        "solution_combination_limit": max(1, min(MAX_MODEL_COMBINATIONS, int(max_model_combinations))),
        "solution_space": {
            "status": "needs_technology_sources", "source": "needs_technology_sources",
            "technical_combinations": [], "candidates": [], "selected_candidate_id": "",
            "baseline_status": "domain method mentions are unreviewed; no baseline differences inferred",
        },
        "idea_candidates": [], "warnings": warnings, "fixture_mode": fixture,
        "source_mode": "literature_spans", "boundary": BOUNDARY,
    }
    frame["frame_sha256"] = canonical_sha256(frame)
    return frame


def _selected_problem(frame: Dict[str, Any], problem_id: str):
    digest = canonical_sha256({key: value for key, value in frame.items() if key != "frame_sha256"})
    if frame.get("schema_version") != FRAME_SCHEMA or frame.get("frame_sha256") != digest:
        raise CombinationError("problem frame hash or schema is invalid")
    problems = _rows((frame.get("problem_space") or {}).get("problems"))
    selected = [row for row in problems if row.get("id") == problem_id]
    pool = (frame.get("source_pools") or {}).get("problem") or {}
    sources = {_text(row.get("source_id")) for row in _rows(pool.get("sources"))}
    evidence = _rows(frame.get("problem_evidence"))
    if pool.get("role") != "problem" or not evidence or len(selected) != 1:
        raise CombinationError("select a problem backed by this frame's problem source pool")
    allowed = set()
    for row in evidence:
        ref = _text(row.get("ref"))
        if (not ref.startswith("P:") or len(ref) <= 2 or ref in allowed
                or row.get("source_id") not in sources or not _text(row.get("text"))):
            raise CombinationError("invalid problem evidence snapshot")
        allowed.add(ref)
    problem = selected[0]
    refs = _references(problem.get("evidence_refs"), allowed)
    if not refs or not _text(problem.get("statement")):
        raise CombinationError("selected problem has no valid problem evidence")
    return deepcopy(problem), deepcopy(pool), deepcopy([row for row in evidence if row["ref"] in refs]), digest


def _normalise_model_combination(row, problem_refs, technology_evidence, index):
    if not isinstance(row, dict):
        return None
    components = _string_list(row.get("components"))
    if not components or not 1 <= len(row["components"]) <= MAX_COMPONENTS or len(components) != len(row["components"]):
        return None
    p_refs = _references(row.get("problem_evidence_refs"), problem_refs)
    t_refs = _references(row.get("technology_evidence_refs"), set(technology_evidence))
    baselines = _string_list(row.get("baselines"))
    steps = _string_list(row.get("implementation_steps"))
    fields = {key: _text(row.get(key)) for key in ("mechanism", "expected_observation", "adaptation")}
    if not p_refs or not t_refs or not baselines or not steps or not all(fields.values()):
        return None
    known_urls = set(_URL_RE.findall("\n".join(technology_evidence[ref]["text"] for ref in t_refs)))
    output_text = "\n".join(components + baselines + steps + list(fields.values()))
    if set(_URL_RE.findall(output_text)) - known_urls:
        return None
    optional = {}
    for key in ("simple_alternative", "complexity_cost"):
        if not isinstance(row.get(key), str) or not row[key].strip():
            return None
        optional[key] = row[key].strip()
    for key in ("transfer_assumptions", "failure_conditions"):
        if not isinstance(row.get(key), list) or not row[key]:
            return None
        optional[key] = _string_list(row[key])
    if not isinstance(row.get("blocking_gaps"), list):
        return None
    optional["blocking_gaps"] = _string_list(row["blocking_gaps"])
    target_refs = _references(row.get("target_domain_evidence_refs", []), problem_refs)
    optional["target_domain_evidence_refs"] = target_refs
    if isinstance(row.get("abandoned_requirements"), list):
        optional["abandoned_requirements"] = _string_list(row["abandoned_requirements"])
    return dict(fields, proposal_id="GM-%02d" % index, components=components,
                baselines=baselines, implementation_steps=steps,
                problem_evidence_refs=p_refs, technology_evidence_refs=t_refs, **optional)


def build_solution_space(
    frame: Dict[str, Any], technology_literature: Dict[str, Any], *,
    problem_id: str, problem_stage: str, solution_proposer: Optional[Any] = None,
    language: str = "en",
) -> Dict[str, Any]:
    """Propose solutions from a selected problem and a separate technology corpus."""
    if not _text(problem_stage):
        raise CombinationError("problem_stage must be explicitly selected")
    problem, problem_pool, problem_evidence, digest = _selected_problem(frame, problem_id)
    technology_pool, spans, _hits, fixture, warnings = _source_pool(technology_literature, "technology")
    if fixture != frame.get("fixture_mode"):
        raise CombinationError("fixture and real problem/technology pools cannot be mixed")
    if not spans:
        raise CombinationError("technology literature requires full-text spans")
    technology_evidence, selection = _evidence_payload(spans, "T:")
    warnings.extend(_truncation_warnings("technology", selection))
    problem_selection = frame.get("problem_evidence_selection")
    if problem_selection:
        warnings.extend(_truncation_warnings("problem", problem_selection))
    if fixture:
        warnings.append("fixture_mode: synthetic literature, not real evidence")
    overlap = sorted({row["source_id"] for row in problem_pool["sources"]}
                     & {row["source_id"] for row in technology_pool["sources"]})
    if overlap:
        warnings.append("problem and technology pools overlap; source identity does not establish domain independence")
    result = {
        "schema_version": SOLUTION_SCHEMA, "status": "needs_model", "problem_id": problem_id,
        "problem_stage": problem_stage.strip(), "problem_frame_sha256": digest,
        "source_pools": {"problem": problem_pool, "technology": technology_pool, "overlap_source_ids": overlap},
        "technical_combinations": [], "warnings": warnings, "fixture_mode": fixture,
        "requires_human_g1": True, "boundary": BOUNDARY,
    }
    if solution_proposer is None:
        return result
    problem["problem_stage"] = problem_stage.strip()
    payload = {
        "topic": frame.get("question") or "", "language": language or "en", "problem": problem,
        "problem_id": problem_id, "problem_stage": problem_stage.strip(),
        "problem_evidence": problem_evidence, "technology_evidence": technology_evidence,
        "source_pools": result["source_pools"], "technology_evidence_selection": selection,
        "max_combinations": frame.get("solution_combination_limit", MAX_MODEL_COMBINATIONS),
    }
    try:
        raw = solution_proposer(deepcopy(payload))
    except (ModelTurnPending, ModelRequiredError):
        raise
    except Exception as exc:
        warnings.append("solution model failed (%s)" % type(exc).__name__)
        result["status"] = "model_error"
        return result
    if not isinstance(raw, list):
        warnings.append("solution model returned no combinations list")
        result["status"] = "model_error"
        return result
    p_refs = {row["ref"] for row in problem_evidence}
    t_evidence = {row["ref"]: row for row in technology_evidence}
    for item in raw:
        row = _normalise_model_combination(item, p_refs, t_evidence, len(result["technical_combinations"]) + 1)
        if row is None:
            warnings.append("solution candidate rejected: required fields, dual-pool refs or source-backed URLs invalid")
            continue
        if fixture or row["blocking_gaps"]:
            row["validation_status"] = "deferred" if row["blocking_gaps"] and not fixture else "proxy"
        else:
            row["validation_status"] = "direct" if row["target_domain_evidence_refs"] else "proxy"
        result["technical_combinations"].append(row)
        if len(result["technical_combinations"]) >= payload["max_combinations"]:
            break
    result["status"] = "candidate_needs_human" if result["technical_combinations"] else "needs_evidence"
    return result


def build_user_combination(
    frame: Dict[str, Any], component_a: str, component_b: str, rationale: str = "",
) -> Dict[str, Any]:
    """Keep the legacy entry point without fabricating a dual-source proposal."""
    if not (frame.get("problem_space") or {}).get("problems"):
        raise CombinationError("select an evidence-backed problem before proposing a solution")
    if not ((frame.get("source_pools") or {}).get("technology") or {}).get("span_count"):
        raise CombinationError("independent technology full text is required; use build_solution_space")
    raise CombinationError("two component ids do not specify a grounded solution; use build_solution_space")


__all__ = [
    "FRAME_SCHEMA", "SOLUTION_SCHEMA", "LIMITATION_MARKERS", "METHOD_FAMILIES",
    "CombinationError", "build_user_combination", "build_solution_space", "compile_generic_research_frame",
]
