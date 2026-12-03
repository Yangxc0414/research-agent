"""Deterministic, data-driven query expansion for arXiv / OpenAlex retrieval.

This module widens *search strings* only. It never touches the research
question, never produces a Span/SourceHit/Claim, never goes online and never
calls a model. The synonym table is data (modules/literature/query_synonyms.json)
so it can change without touching code. Terms are generic seeds that must be
verified against retrieved full texts; an expansion is a recall hint, not a
claim that the concept exists in a corpus.
"""

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

EXPANSION_SCHEMA = "query-expansion-0.1"
DEFAULT_REGISTRY_PATH = (
    Path(__file__).resolve().parents[1] / "modules" / "literature" / "query_synonyms.json"
)
DEFAULT_MAX_VARIANTS = 4


class QueryExpansionError(RuntimeError):
    pass


@dataclass
class QueryExpansion:
    original: str
    variants: List[str] = field(default_factory=list)
    applied: List[Dict[str, Any]] = field(default_factory=list)
    boundary: str = (
        "search-string expansion only; no network/model/Claim; every added term "
        "is a recall hint that must be verified against retrieved full text"
    )

    def to_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": EXPANSION_SCHEMA,
            "original": self.original,
            "variants": list(self.variants),
            "applied": [dict(item) for item in self.applied],
            "boundary": self.boundary,
        }


def load_registry(path: Optional[Path] = None) -> Dict[str, Any]:
    """Load and lightly validate the synonym registry; fail closed on bad shape."""
    target = Path(path) if path else DEFAULT_REGISTRY_PATH
    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise QueryExpansionError("cannot load query synonym registry: %s" % exc)
    if not isinstance(data, dict) or not isinstance(data.get("groups"), list):
        raise QueryExpansionError("query synonym registry must contain a groups list")
    return data


def _normalise(text: str) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip().lower()


def _term_pattern(term: str) -> str:
    """Whole-token match: ASCII words need boundaries, CJK phrases do not."""
    escaped = re.escape(term)
    if re.search(r"[a-z0-9]", term.lower()):
        return r"(?<![a-z0-9-])" + escaped + r"(?![a-z0-9-])"
    return escaped


def _replace_terms(base: str, terms: List[str], replacement: str) -> str:
    """Replace matched whole terms in place (no appending, no nested leftovers).

    A single alternation pass means inserted text is never re-scanned; longest
    terms are tried first so a short term (``agent``) cannot win inside a longer
    one (``multi-agent``).
    """
    ordered = sorted((t for t in terms if t), key=len, reverse=True)
    if not ordered:
        return base
    pattern = re.compile("|".join("(" + _term_pattern(t) + ")" for t in ordered), re.IGNORECASE)
    result = pattern.sub(lambda match: replacement, base)
    return re.sub(r"\s+", " ", result).strip()


def expand_query(
    question: str,
    *,
    max_variants: int = DEFAULT_MAX_VARIANTS,
    registry: Optional[Dict[str, Any]] = None,
    registry_path: Optional[Path] = None,
) -> QueryExpansion:
    """Return the original question plus bounded, deterministic search variants.

    Variants *replace* matched terms with a synonym (rather than appending), so
    an arXiv ``all:`` AND-query is widened to alternative phrasings instead of
    narrowed. A full-replacement variant is emitted first; it maps every known
    term (including Chinese phrases) to its English seed, which is the only way
    arXiv can retrieve on a Chinese question. Unknown terms are left untouched;
    nothing is invented. The original is always variant zero.
    """
    base = re.sub(r"\s+", " ", str(question or "")).strip()
    if not base:
        raise QueryExpansionError("question is required")
    table = registry if registry is not None else load_registry(registry_path)
    cap = max(1, min(int(max_variants), 8))
    cap = min(cap, int(table.get("max_variants", cap)))

    result = QueryExpansion(original=base, variants=[base])
    seen = {base.lower()}
    haystack = _normalise(base)

    matched_groups: List[Dict[str, Any]] = []
    for group in table.get("groups") or []:
        if not isinstance(group, dict):
            continue
        terms = [str(t).strip() for t in (group.get("terms") or []) if str(t).strip()]
        hits = [t for t in terms if _normalise(t) in haystack]
        if not hits:
            continue
        expansions = [
            re.sub(r"\s+", " ", str(item)).strip()
            for item in (group.get("expand") or [])
            if str(item).strip()
        ]
        if not expansions:
            continue
        matched_groups.append({
            "id": str(group.get("id") or ""),
            "terms": terms,
            "hits": hits,
            "expansions": expansions,
        })

    def _add(candidate: str, applied: List[Dict[str, Any]]) -> None:
        candidate = candidate.strip()
        if not candidate or candidate.lower() in seen or len(result.variants) >= cap:
            return
        seen.add(candidate.lower())
        result.variants.append(candidate)
        result.applied.append({"variant": candidate, "replacements": applied})

    # 1) full replacement: every known term -> its English seed (best for CJK).
    #    Roles are assigned longest-term-first so a shared term (e.g. "agent")
    #    is replaced once by the most specific matching group ("multi_agent").
    if matched_groups:
        roles: Dict[str, Dict[str, Any]] = {}
        for group in matched_groups:
            seed = group["expansions"][0]
            for term in group["terms"]:
                if term not in roles:
                    roles[term] = {"group": group["id"], "seed": seed}
        ordered = sorted(roles, key=len, reverse=True)
        pattern = re.compile(
            "|".join("(" + _term_pattern(t) + ")" for t in ordered), re.IGNORECASE
        )
        seen_terms: Dict[str, str] = {}

        def _full_sub(match: Any) -> str:
            for index, term in enumerate(ordered):
                if match.group(index + 1) is not None:
                    role = roles[term]
                    seen_terms[term] = role["seed"]
                    return role["seed"]
            return match.group(0)

        full = re.sub(r"\s+", " ", pattern.sub(_full_sub, base)).strip()
        full_applied = [
            {"group": roles[term]["group"], "matched": term, "replaced_with": seed}
            for term, seed in seen_terms.items()
        ]
        _add(full, full_applied)

    # 2) one variant per matched group (alternative single-phrasing)
    for group in matched_groups:
        if len(result.variants) >= cap:
            break
        for seed in group["expansions"]:
            candidate = _replace_terms(base, group["terms"], seed)
            _add(candidate, [{
                "group": group["id"], "matched": group["hits"], "replaced_with": seed,
            }])
            if len(result.variants) >= cap:
                break
    return result


__all__ = [
    "EXPANSION_SCHEMA", "DEFAULT_REGISTRY_PATH", "QueryExpansionError",
    "QueryExpansion", "load_registry", "expand_query",
]
