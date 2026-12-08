"""One-click arXiv evidence chain: expand -> search -> download -> parse -> spans.

This is an *orchestration* layer only. It composes existing adapters
(``ArxivFetcher``, ``LocalDocumentRetriever``, ``SimpleParser``,
``LiteratureAgent``); it does not reimplement their logic. Network access is
off until the caller passes ``allow_network=True`` explicitly, and a blocked
call makes zero requests and returns ``status=blocked`` rather than an empty
"nothing found" list.

Evidence boundary (unchanged): arXiv titles/abstracts are clue-only candidates.
Only PDFs that are downloaded and then parsed as local documents can become
Span objects. This module never creates a Claim/EA/gate, never bypasses Q0, and
never claims "N downloaded" equals "N evidence sources".
"""

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .adapters.arxiv_fetcher import ArxivFetchError, ArxivFetcher, build_all_query
from .adapters.paper_discovery import canonical_arxiv_id
from .adapters.local_document_retriever import LocalDocumentRetriever
from .adapters.simple_parser import SimpleParser
from .arxiv_query_profiles import build_topic_queries, strict_relevant
from .contracts import LiteratureResult
from .modules.literature import LiteratureAgent, LiteratureRequest
from .prescreen import query_terms as _query_terms
from .query_expansion import expand_query
from .specs import SpecStore

HARVEST_SCHEMA = "literature-harvest-0.1"


class HarvestError(RuntimeError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class HarvestReceipt:
    status: str = "blocked"
    question: str = ""
    allow_network: bool = False
    sort_by: str = "submittedDate"
    expansion: Dict[str, Any] = field(default_factory=dict)
    query_plan: List[Dict[str, Any]] = field(default_factory=list)
    recall_rejected: int = 0
    candidates: List[Dict[str, Any]] = field(default_factory=list)
    downloaded: List[Dict[str, Any]] = field(default_factory=list)
    skipped: List[Dict[str, str]] = field(default_factory=list)
    literature: Optional[Dict[str, Any]] = None
    errors: List[str] = field(default_factory=list)
    next_commands: List[str] = field(default_factory=list)
    previous_candidate_count: int = 0
    previous_downloaded_count: int = 0
    new_downloaded_count: int = 0
    reused_existing_count: int = 0
    created_at: str = field(default_factory=_now)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": HARVEST_SCHEMA,
            "status": self.status,
            "question": self.question,
            "allow_network": self.allow_network,
            "sort_by": self.sort_by,
            "network_used": bool(self.allow_network and self.status != "blocked"),
            "expansion": dict(self.expansion),
            "query_plan": [dict(row) for row in self.query_plan],
            "recall_rejected": int(self.recall_rejected),
            "candidates": [dict(row) for row in self.candidates],
            "candidate_count": len(self.candidates),
            "downloaded": [dict(row) for row in self.downloaded],
            "downloaded_count": len(self.downloaded),
            "previous_candidate_count": int(self.previous_candidate_count),
            "previous_downloaded_count": int(self.previous_downloaded_count),
            "new_downloaded_count": int(self.new_downloaded_count),
            "reused_existing_count": int(self.reused_existing_count),
            "skipped": [dict(row) for row in self.skipped],
            "literature": self.literature,
            "errors": list(self.errors),
            "next_commands": list(self.next_commands),
            "created_at": self.created_at,
            "fixture_mode": False,
            "boundary": (
                "expand->arxiv search->open PDF download->local PDF parse->S1 spans. "
                "Titles/abstracts are clue-only; only parsed full text yields spans. "
                "No Claim/EA/gate; Q0 unchanged; no paywall bypass; added search terms "
                "are recall hints that must be verified against retrieved full text."
            ),
        }


def _identity(hit):
    return canonical_arxiv_id(str(hit.get("arxiv_id") or "")) or (
        "title:" + str(hit.get("title") or "").strip().lower()
    )


def _dedupe(hits: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    seen = set()
    order: List[Dict[str, Any]] = []
    for hit in hits:
        key = _identity(hit)
        if not key or key in seen:
            continue
        seen.add(key)
        order.append(hit)
    return order


def _search_terms(question: str) -> List[str]:
    """Relevance terms from the ORIGINAL question only, minus generic words.

    Expanded queries are recall hints for arXiv search, NOT relevance signals:
    expanding ``LLM -> large language model`` injects generic tokens
    (``large``/``model``/``system``/``language``) that match off-topic papers.
    Using only the original question's terms keeps ranking faithful to what the
    user actually asked. Reuses prescreen's deterministic splitter (no network
    or model). Terms are recall filters only, never evidence.
    """
    seen = set()
    terms: List[str] = []
    for term in _query_terms(question):
        low = term.lower()
        if low and low not in seen:
            seen.add(low)
            terms.append(low)
    return sorted(terms, key=len, reverse=True)


def _relevance_hits(hit: Dict[str, Any], terms: List[str]) -> List[str]:
    """Terms in title or in-memory abstract; never returned in the receipt.

    The abstract is a filter input only (same boundary as prescreen.stage1):
    it is held in a private ``_abstract`` key during ranking, then stripped
    before the candidate is written to the receipt. It never becomes a span,
    SourceHit or Claim and is never persisted.
    """
    haystack = (str(hit.get("title") or "") + " " + str(hit.get("_abstract") or "")).lower()
    return [term for term in terms if term and term in haystack]


def _hotspot_key(hit: Dict[str, Any], terms: List[str]) -> tuple:
    """Hotspot-first ranking: relevant papers first, then newest within group.

    Returns ``(is_relevant, year)`` so a 2025 off-topic paper never outranks a
    2024 on-topic one for the limited download budget. Ranking only reorders
    candidates and download choice; it adds no evidence and changes no boundary.
    """
    relevant = 1 if _relevance_hits(hit, terms) else 0
    year = hit.get("year")
    try:
        year_i = int(year)
    except (TypeError, ValueError):
        year_i = 0
    return (relevant, year_i)


def harvest(
    question: str,
    target_dir: Path,
    *,
    allow_network: bool = False,
    max_sources: int = 6,
    max_results_per_query: int = 6,
    expand: bool = True,
    planned_routes: Optional[List[Dict[str, str]]] = None,
    max_variants: int = 4,
    timeout: int = 30,
    sort_by: str = "submittedDate",
    fetcher: Optional[ArxivFetcher] = None,
    run_literature: Optional[Callable[[Path, str, int], LiteratureResult]] = None,
    publication_lookup: Optional[Callable[[Dict[str, Any]], Dict[str, Any]]] = None,
    previous_receipt: Optional[Dict[str, Any]] = None,
    on_progress: Optional[Callable[..., None]] = None,
) -> HarvestReceipt:
    """Run the one-click chain; injectable fetcher/runner keep tests offline.

    ``sort_by`` defaults to ``submittedDate`` so hotspot (newest) papers rank
    first. Callers may pass ``relevance`` explicitly when precision matters more
    than freshness. Ranking changes candidate order and which papers consume the
    download budget; it never changes the evidence boundary.
    """
    base = str(question or "").strip()
    receipt = HarvestReceipt(
        question=base, allow_network=bool(allow_network), sort_by=str(sort_by)
    )
    if not base:
        receipt.errors.append("question is required")
        return receipt
    if not allow_network:
        receipt.status = "blocked"
        receipt.errors.append(
            "network access is disabled; pass allow_network=true (or --allow-network) explicitly"
        )
        return receipt

    previous_candidates = []
    previous_downloaded = []
    if isinstance(previous_receipt, dict):
        raw_candidates = previous_receipt.get("candidates")
        raw_downloaded = previous_receipt.get("downloaded")
        if isinstance(raw_candidates, list):
            previous_candidates = _dedupe([dict(row) for row in raw_candidates if isinstance(row, dict)])
        if isinstance(raw_downloaded, list):
            previous_downloaded = _dedupe([dict(row) for row in raw_downloaded if isinstance(row, dict)])[:max(1, min(int(max_sources), 50))]
    receipt.previous_candidate_count = len(previous_candidates)
    receipt.previous_downloaded_count = len(previous_downloaded)
    receipt.reused_existing_count = len(previous_downloaded)
    receipt.downloaded = [dict(row, reused_existing=True) for row in previous_downloaded]
    existing_downloaded = {_identity(row) for row in previous_downloaded}

    try:
        expansion = expand_query(base, max_variants=max_variants) if expand else expand_query(
            base, max_variants=1
        )
    except Exception as exc:  # expansion must never crash the chain
        receipt.errors.append("query expansion failed: %s: %s" % (type(exc).__name__, exc))
        expansion = expand_query(base, max_variants=1)
    receipt.expansion = expansion.to_dict()
    queries = list(expansion.variants) or [base]

    # Prefer data-driven field-scoped queries (ti/abs groups + category
    # restriction + supplemental recall with a strict gate) when the question
    # matches a topic profile. This mirrors the curated-query approach used by
    # agent-memory-push and is what turns "web application firewall" from a
    # loose keyword soup into precise WAF papers. Unknown topics fall back to
    # per-term AND queries over the expanded variants.
    topic_queries = [] if planned_routes else build_topic_queries(base)
    if planned_routes:
        plan = [("route-%d" % index, build_all_query(row["query"]), False, [])
                for index, row in enumerate(planned_routes, 1)]
    elif topic_queries:
        plan = [
            (
                str(row.get("query_id") or ""),
                str(row.get("search_query") or ""),
                bool(row.get("strict")),
                list(row.get("strict_terms") or []),
            )
            for row in topic_queries
        ]
    else:
        plan = [
            ("variant-%d" % (index + 1), build_all_query(query), False, [])
            for index, query in enumerate(queries)
        ]
    receipt.query_plan = [
        {"query_id": query_id, "search_query": search_query, "strict": strict}
        for query_id, search_query, strict, _terms in plan
    ]

    if planned_routes:
        for row, route in zip(receipt.query_plan, planned_routes):
            row.update(query=route["query"], purpose=route["purpose"])
    query_receipts = {row["query_id"]: row for row in receipt.query_plan}
    client = fetcher or ArxivFetcher(timeout=timeout)
    found: List[Dict[str, Any]] = []
    for query_id, search_query, strict, strict_terms in plan:
        if on_progress:
            on_progress("查询 arXiv", detail=search_query)
        try:
            # search_query() supports submittedDate/sortOrder=descending; the
            # legacy search() helper is hard-wired to relevance (old papers
            # rank first), which is why hotspot discovery looked broken.
            hits = client.search_query(
                search_query,
                max_results=max_results_per_query,
                sort_by=sort_by,
            )
        except Exception as exc:  # a source failure must not erase the other queries
            if on_progress:
                on_progress("arXiv 查询失败", detail=str(exc))
            if planned_routes:
                query_receipts[query_id].update(status="failed", hits=0)
            receipt.errors.append(
                "search failed for '%s': %s: %s"
                % (query_id or search_query[:60], type(exc).__name__, exc)
            )
            continue
        if on_progress:
            on_progress("arXiv 返回 %d 条记录" % len(hits), detail=search_query)
        if planned_routes:
            query_receipts[query_id].update(status="ok", hits=len(hits))
        for rank, hit in enumerate(hits):
            if strict and not strict_relevant(hit, strict_terms):
                receipt.recall_rejected += 1
                continue
            found.append({
                "arxiv_id": str(hit.get("arxiv_id") or ""),
                "title": str(hit.get("title") or ""),
                "url": str(hit.get("url") or ""),
                "pdf_url": str(hit.get("pdf_url") or ""),
                "published": str(hit.get("published") or ""),
                "year": hit.get("year"),
                **({"doi": hit.get("doi")} if publication_lookup else {}),
                # Kept so the downloaded .meta.json (and the reference list built
                # from it) carries authors instead of an empty placeholder.
                "authors": [
                    str(name) for name in (hit.get("authors") or []) if str(name).strip()
                ],
                "query_id": query_id,
                **({"_route_rank": rank} if planned_routes else {}),
                "_abstract": str(hit.get("abstract") or ""),  # in-memory filter only
                "clue_only": True,
                "span_eligible": False,
            })
    # Hotspot-first: dedupe across expanded queries, then rank relevant papers
    # first and newest within each group. Abstract is an in-memory filter input
    # only; strip it before candidates reach the receipt (clue-only boundary).
    terms = _search_terms(base)
    if topic_queries:
        # A Chinese question matched to an English profile would otherwise have
        # zero lexical hits; the profile's own terms are the relevance vocabulary.
        extra = [
            str(term)
            for row in topic_queries
            for term in (row.get("strict_terms") or [])
            if str(term).strip()
        ]
        seen = {term.lower() for term in terms}
        for term in extra:
            if term.lower() not in seen:
                seen.add(term.lower())
                terms.append(term)
        terms = sorted(terms, key=len, reverse=True)
    if planned_routes:
        found.sort(key=lambda row: row.pop("_route_rank"))
    deduped = _dedupe(previous_candidates + found)
    for hit in deduped:
        hit["matched_terms"] = _relevance_hits(hit, terms)
        hit.pop("_abstract", None)  # never echo or persist the abstract
    receipt.candidates = deduped if planned_routes else sorted(
        deduped, key=lambda h: _hotspot_key(h, terms), reverse=True
    )
    if publication_lookup:
        shortlist = sorted(receipt.candidates, key=lambda h: bool(h["matched_terms"]), reverse=True)
        with_doi = [hit for hit in shortlist if hit.get("doi") and hit["matched_terms"]]
        for hit in shortlist:
            hit["publication"] = {"status": "not_checked" if hit.get("doi") else "doi_unavailable"}
        for hit in with_doi[:12]:
            hit["publication"] = publication_lookup(hit)
        receipt.candidates = sorted(shortlist, key=lambda h: (
            bool(h["matched_terms"]), h.get("publication", {}).get("status") == "verified_ccf_a"), reverse=True)

    target = Path(target_dir)
    corpus_dir = target / "corpus"
    try:
        corpus_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        receipt.errors.append("cannot create corpus dir: %s" % exc)
        receipt.status = "error"
        return receipt

    budget = max(1, min(int(max_sources), 50))
    attempt_budget = budget * (3 if planned_routes else 2 if publication_lookup else 1)
    download_candidates = receipt.candidates[:attempt_budget]
    if on_progress:
        on_progress("检索到 %d 篇候选论文" % len(receipt.candidates))
    for hit in download_candidates:
        if len(receipt.downloaded) >= budget:
            break
        if _identity(hit) in existing_downloaded:
            continue
        if on_progress:
            on_progress("下载论文", detail=hit["title"])
        try:
            saved = client.download(hit, corpus_dir)
            receipt.downloaded.append({
                "arxiv_id": hit.get("arxiv_id"),
                "title": hit.get("title"),
                "sha256": saved.get("sha256"),
                "pdf": saved.get("pdf"),
                "meta": saved.get("meta"),
                **({"query_id": hit["query_id"]} if planned_routes else {}),
                **({"publication": hit["publication"]} if "publication" in hit else {}),
            })
        except Exception as exc:  # one bad PDF must not drop the whole batch
            receipt.skipped.append({
                "arxiv_id": str(hit.get("arxiv_id") or ""),
                "reason": "%s: %s" % (type(exc).__name__, exc),
            })
            if on_progress:
                on_progress("论文下载失败", detail=hit["title"], inputs=str(exc))
        else:
            existing_downloaded.add(_identity(hit))
            receipt.new_downloaded_count += 1
            if on_progress:
                on_progress("已下载 %d 篇" % len(receipt.downloaded), detail=hit["title"])

    if not receipt.downloaded:
        receipt.status = "empty"
        receipt.errors.append("no arXiv PDF was downloaded; nothing to parse into spans")
        return receipt

    if on_progress:
        on_progress("解析论文正文", inputs=[row["title"] for row in receipt.downloaded])
    try:
        if run_literature is not None:
            result = run_literature(corpus_dir, base, budget)
        else:
            spec = SpecStore().load("literature")
            retriever = LocalDocumentRetriever(corpus_dir)
            agent = LiteratureAgent(spec, retriever, SimpleParser())
            result = agent.run(
                LiteratureRequest(
                    question=base,
                    max_sources=budget,
                    source_scope=["local"],
                    coverage_plan=True,
                )
            )
        receipt.literature = result.to_dict()
        if on_progress:
            on_progress("正文解析完成", inputs=[row["title"] for row in receipt.literature.get("hits", [])
                                           if row.get("full_text")])
    except Exception as exc:  # parsing failures are reported, never fabricated
        if on_progress:
            on_progress("正文解析失败", detail=str(exc))
        receipt.errors.append("local parsing failed: %s: %s" % (type(exc).__name__, exc))
        receipt.status = "error"
        return receipt

    receipt.status = "ok"
    receipt.next_commands.append(
        'python -m research_agent literature run --question "%s" '
        '--source local --corpus-dir "%s" --max-sources %d'
        % (base, str(corpus_dir), budget)
    )
    return receipt


def write_receipt(receipt: HarvestReceipt, target_dir: Path) -> Path:
    """Persist the non-secret receipt next to the downloaded corpus."""
    target = Path(target_dir)
    target.mkdir(parents=True, exist_ok=True)
    path = target / "harvest-receipt.json"
    path.write_text(
        json.dumps(receipt.to_dict(), ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return path


__all__ = ["HARVEST_SCHEMA", "HarvestError", "HarvestReceipt", "harvest", "write_receipt"]
