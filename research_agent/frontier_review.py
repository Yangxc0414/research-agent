"""Look up comparison leads for the frontier candidate explicitly selected for a run."""

import re
from typing import Any, Dict, List, Optional, Set
from urllib.parse import urlsplit

from .adapters.paper_discovery import canonical_arxiv_id
from .modules.literature import LiteratureRequest


REVIEW_ARTIFACT = "frontier-review.json"
_GENERIC_TERMS = {"test", "tests", "study", "method", "methods", "fixture", "from", "with", "that", "which"}


def frontier_review_context(selection: Dict[str, Any]) -> Dict[str, Any]:
    summary = selection["selection"]
    candidate = next(row for row in selection["plan"]["candidates"] if row["candidate_id"] == summary["candidate_id"])
    combination = candidate.get("technical_combination") or {}
    return {
        "candidate_id": summary["candidate_id"],
        "plan_sha256": summary["plan_sha256"],
        "fixture_mode": summary["fixture_mode"],
        "title": summary["title"],
        "problem": candidate["problem_statement"],
        "method": candidate["method_id"],
        "concepts": [part["concept"] for part in combination.get("components", [])] or [candidate["concept"]],
        "keywords": selection["plan"]["keywords"],
        "mechanism": candidate["composition_link"]["mechanism"],
        "expected_observation": candidate["composition_link"]["expected_observation"],
        "baselines": combination.get("baselines", []),
        "known_neighbours": combination.get("nearest_work", []),
        "known_refs": candidate["frontier_signal_refs"] + candidate["problem_evidence_refs"],
        "plan": selection["plan"],
        "blueprint": selection.get("blueprint"),
    }


def _reference_key(value: Optional[str]) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    try:
        parts = urlsplit(text)
    except ValueError:
        return text
    host = (parts.hostname or "").lower()
    if host in ("arxiv.org", "www.arxiv.org", "export.arxiv.org") or text.lower().startswith("arxiv:"):
        paper_id = parts.path if parts.scheme == "arxiv" else parts.path.split("/", 2)[-1]
        return "arxiv:" + canonical_arxiv_id("arxiv:" + paper_id)
    if host in ("doi.org", "dx.doi.org"):
        return parts.path.strip("/").lower()
    if parts.scheme == "doi":
        return parts.path.strip("/").lower()
    if host:
        return host + parts.path.rstrip("/")
    return text.lower()


def _topic_terms(value: str) -> Set[str]:
    text = value.casefold()
    words = set(re.findall(r"\b[a-z][a-z0-9]{3,}\b", text)) - _GENERIC_TERMS
    for phrase in re.findall(r"[一-鿿]{3,}", text):
        words.update(phrase[index:index + 3] for index in range(len(phrase) - 2))
    return words


def build_frontier_review(
    context: Dict[str, Any], prior_sources: List[Dict[str, Any]], agent: Any, sources: List[str], language: str
) -> Dict[str, Any]:
    scope = sources[:1] or ["fixture"]
    query = " ".join(list(context["concepts"]) + [context["problem"], context["mechanism"]])
    query = " ".join(query.split())[:360]
    report = {
        "schema": "frontier-review-0.1",
        "status": "no_additional",
        "context": context,
        "query": query,
        "source_scope": scope,
        "requested_sources": 6,
        "retrieved_sources": 0,
        "excluded_sources": 0,
        "off_topic_sources": 0,
        "hits": [],
        "novelty_status": "unverified",
    }
    try:
        result = agent.run(LiteratureRequest(
            question=query, max_sources=6, source_scope=scope, language=language,
            coverage_plan=False, followup_plan=False,
        ))
    except (OSError, RuntimeError, ValueError) as exc:
        report.update(status="search_failed", error_type=type(exc).__name__)
        return report
    declared = set(context["known_refs"])
    for work in context["known_neighbours"]:
        declared.update(work["evidence_refs"])
    used_ids = {hit.get("source_id") for hit in prior_sources}
    for hit in prior_sources:
        declared.update(ref for ref in (hit.get("url"), hit.get("doi")) if ref)
    used_refs = {_reference_key(ref) for ref in declared if ref}
    concepts = [value.casefold() for value in context["concepts"] if len(value.strip()) >= 3]
    terms = _topic_terms(" ".join(context["concepts"] + context["keywords"] + [context["problem"]]))

    first_spans = {}
    for span in result.spans:
        first_spans.setdefault(span.source_id, span)
    report["retrieved_sources"] = len(result.hits)
    for hit in result.hits:
        refs = {_reference_key(ref) for ref in (hit.url, hit.doi) if ref}
        if hit.source_id in used_ids or refs & used_refs:
            report["excluded_sources"] += 1
            continue
        used_ids.add(hit.source_id)
        used_refs.update(refs)
        span = first_spans.get(hit.source_id)
        searchable = " ".join((hit.title, hit.abstract or "", span.text if span else "")).casefold()
        if not any(concept in searchable for concept in concepts) and len(terms & _topic_terms(searchable)) < 2:
            report["off_topic_sources"] += 1
            continue
        if len(report["hits"]) >= 3:
            continue
        report["hits"].append({
            "source_id": hit.source_id, "title": hit.title, "url": hit.url or hit.doi or "",
            "year": hit.year, "full_text": bool(span), "fixture": hit.fixture,
            "excerpt": (span.text if span else hit.abstract or "")[:400],
        })
    if report["hits"]:
        report["status"] = "found"
    return report
