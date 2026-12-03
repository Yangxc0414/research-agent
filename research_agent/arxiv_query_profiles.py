"""Field-scoped arXiv query planning from data-driven topic profiles.

Adapted from the curated-query pattern used by ``agent-memory-push``:

* group core concepts into ``ti:`` (title) clauses,
* group context into ``abs:`` (abstract) clauses,
* intersect the groups with explicit AND,
* restrict to relevant arXiv categories,
* run an extra, broader *recall* query whose hits must pass a stricter
  relevance gate before they are kept.

Everything here is deterministic and offline: it only builds search strings and
checks already-fetched metadata. No network, no model, no span, no Claim. The
strict gate reads title/abstract text in memory only and never echoes it.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

PROFILES_SCHEMA = "arxiv-query-profiles-0.1"
PROFILES_PATH = (
    Path(__file__).resolve().parent.parent
    / "modules"
    / "literature"
    / "arxiv_query_profiles.json"
)

_WS_RE = re.compile(r"\s+")


class QueryProfileError(RuntimeError):
    pass


def _norm(text: Any) -> str:
    return _WS_RE.sub(" ", str(text or "")).strip().lower()


def load_profiles(path: Optional[Path] = None) -> Dict[str, Any]:
    target = Path(path) if path is not None else PROFILES_PATH
    try:
        payload = json.loads(target.read_text(encoding="utf-8"))
    except OSError as exc:
        raise QueryProfileError("cannot read query profiles: %s" % exc)
    except ValueError as exc:
        raise QueryProfileError("query profiles are not valid JSON: %s" % exc)
    if not isinstance(payload, dict) or not isinstance(payload.get("profiles"), list):
        raise QueryProfileError("query profiles must be an object with a profiles list")
    return payload


def select_profile(
    question: Any, profiles: Optional[Dict[str, Any]] = None
) -> Optional[Dict[str, Any]]:
    """Return the first profile whose match terms appear in the question."""
    table = profiles if profiles is not None else load_profiles()
    haystack = _norm(question)
    if not haystack:
        return None
    for profile in table.get("profiles") or []:
        if not isinstance(profile, dict):
            continue
        for term in profile.get("match_terms") or []:
            needle = _norm(term)
            if needle and needle in haystack:
                return profile
    return None


def _categories(table: Dict[str, Any], profile: Dict[str, Any]) -> List[str]:
    cats = [str(item).strip() for item in (profile.get("categories") or []) if str(item).strip()]
    if not cats:
        cats = [str(item).strip() for item in (table.get("default_categories") or []) if str(item).strip()]
    return cats


def _category_clause(categories: Sequence[str]) -> str:
    if not categories:
        return ""
    return "(" + " OR ".join("cat:" + cat for cat in categories) + ")"


def build_topic_queries(
    question: Any,
    *,
    profiles: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    """Build primary + recall queries for the question, or ``[]`` if no profile.

    Each returned row carries ``query_id``, ``search_query`` and ``strict`` so the
    harvest receipt can show exactly which search string produced which hit.
    """
    table = profiles if profiles is not None else load_profiles()
    profile = select_profile(question, table)
    if not profile:
        return []
    category_clause = _category_clause(_categories(table, profile))
    rows: List[Dict[str, Any]] = []
    for query_id, strict in (("primary", False), ("recall", True)):
        clause = _norm_clause(profile.get(query_id))
        if not clause:
            continue
        search_query = "(%s) AND %s" % (clause, category_clause) if category_clause else "(%s)" % clause
        rows.append({
            "profile_id": str(profile.get("id") or ""),
            "query_id": query_id,
            "search_query": search_query[:600],
            "strict": strict,
            "strict_terms": [
                str(term) for term in (profile.get("strict_terms") or []) if str(term).strip()
            ],
        })
    return rows


def _norm_clause(value: Any) -> str:
    """Keep the authored boolean clause but collapse whitespace."""
    return _WS_RE.sub(" ", str(value or "")).strip().strip("()")


def strict_relevant(hit: Dict[str, Any], strict_terms: Sequence[str]) -> bool:
    """Recall gate: a title hit, or at least two distinct term hits in title+abstract.

    Mirrors the reference project's ``isAgentMemoryStrict`` idea: a broad recall
    query is only useful if off-topic neighbours are filtered afterwards. Reads
    metadata in memory only; the abstract is never returned or persisted.
    """
    title = _norm(hit.get("title"))
    text = title + " " + _norm(hit.get("abstract"))
    terms = [_norm(term) for term in strict_terms if _norm(term)]
    if not terms:
        return True
    if any(term in title for term in terms):
        return True
    return len({term for term in terms if term in text}) >= 2


__all__ = [
    "PROFILES_SCHEMA",
    "PROFILES_PATH",
    "QueryProfileError",
    "build_topic_queries",
    "load_profiles",
    "select_profile",
    "strict_relevant",
]
