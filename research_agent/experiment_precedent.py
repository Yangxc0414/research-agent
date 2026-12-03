"""Ground experiment design in what the retrieved papers actually did.

S4 used to hand the model a dozen spans sliced from the head of the corpus —
usually introduction prose — and ask it to draft a pre-registration. The draft
then read like generic template text: a described metric instead of an
identifier, a budget with no number. This module deterministically extracts the
*experimental precedents* the corpus contains (dataset sentences, metric
sentences, baseline/protocol sentences) so the designer can anchor its choices
in what neighbouring papers measured, on what data, against which baselines.

No network, no model: pure lexical selection over spans. The precedents are
advisory grounding for a human-gated design, never evidence and never claims.
"""

import re
from typing import Any, Dict, List

from .prescreen import query_terms as _query_terms

PRECEDENT_SCHEMA = "experiment-precedent-0.1"

METRIC_PATTERNS = (
    r"\bF1\b",
    r"\bprecision\b",
    r"\brecall\b",
    r"\baccuracy\b",
    r"\bAUC\b",
    r"\bfalse[- ]positive\b",
    r"\berror rate\b",
    r"\bdetection rate\b",
    r"\bmutation score\b",
    r"\bmacro[- ]average\b",
    r"\bconfusion matrix\b",
)

DATASET_PATTERNS = (
    r"\bdataset(s)?\b",
    r"\bbenchmark(s)?\b",
    r"\bcorpus\b",
    r"\btest (set|collection)\b",
    # recurring named benchmarks in the security/ML literature
    r"\bCSIC\b",
    r"\bNSL[- ]?KDD\b",
    r"\b(KDD|Cup)\b",
    r"\bCICIDS\b",
    r"\bUNSW[- ]?NB15\b",
    r"\bDARPA\b",
    r"\bHTTP[- ]?CSIC\b",
    r"\bMNIST\b",
    r"\bImageNet\b",
    r"\bSQuAD\b",
    r"\bGLUE\b",
)

PROTOCOL_PATTERNS = (
    r"\bbaseline(s)?\b",
    r"\bcross[- ]validation\b",
    r"\b(train|training) (set|split)\b",
    r"\btest split\b",
    r"\bstratified (split|sampling)\b",
    r"\bwe (compare|evaluate|benchmark)\b",
    r"\bexperimental (setup|protocol|design)\b",
    r"\bhold[- ]out\b",
    r"\b[A-Za-z]+[- ]fold\b",
)

KIND_PATTERNS = (
    ("metric", METRIC_PATTERNS),
    ("dataset", DATASET_PATTERNS),
    ("protocol", PROTOCOL_PATTERNS),
)

_COMPILED = tuple((kind, tuple(re.compile(p, re.IGNORECASE) for p in patterns)) for kind, patterns in KIND_PATTERNS)

LIMIT_PER_KIND_DEFAULT = 3
LIMIT_DEFAULT = 10
_SNIPPET_CHARS = 320


def _span_text(span: Any) -> str:
    return str(getattr(span, "text", None) or (span.get("text") if isinstance(span, dict) else "") or "")


def _span_id(span: Any) -> str:
    return str(getattr(span, "span_id", None) or (span.get("span_id") if isinstance(span, dict) else "") or "")


def _span_source(span: Any) -> str:
    return str(getattr(span, "source_id", None) or (span.get("source_id") if isinstance(span, dict) else "") or "")


def classify_span(text: str) -> List[str]:
    """Return every precedent kind a sentence evidences; empty when none."""
    lowered = str(text or "")
    kinds: List[str] = []
    for kind, patterns in _COMPILED:
        if any(pattern.search(lowered) for pattern in patterns):
            kinds.append(kind)
    return kinds


def extract_experiment_precedents(
    spans: List[Any],
    *,
    limit_per_kind: int = LIMIT_PER_KIND_DEFAULT,
    limit: int = LIMIT_DEFAULT,
    topic_terms: List[str] = None,
) -> List[Dict[str, Any]]:
    """Select the experiment-setting sentences from the corpus, newest-relevant first.

    Selection is deterministic: a span enters a kind the first time one of its
    patterns matches; ties keep corpus order. When ``topic_terms`` are given,
    spans sharing a term with the research question outrank generic matches so
    the precedents describe *this* line of work, not any paper's setup.
    """
    per_kind: Dict[str, List[Dict[str, Any]]] = {}
    terms = [term.lower() for term in (topic_terms or [])]
    scored: List[Dict[str, Any]] = []
    for span in spans:
        text = _span_text(span)
        if len(text) < 40:
            continue
        kinds = classify_span(text)
        if not kinds:
            continue
        lowered = text.lower()
        topic_hits = sum(1 for term in terms if term and term in lowered)
        scored.append(
            {
                "ref": _span_id(span),
                "source_id": _span_source(span),
                "text": re.sub(r"\s+", " ", text).strip()[:_SNIPPET_CHARS],
                "kinds": kinds,
                "topic_hits": topic_hits,
            }
        )
    scored.sort(key=lambda row: (-row["topic_hits"],))
    seen_refs = set()
    for row in scored:
        if row["ref"] in seen_refs:
            continue
        for kind in row["kinds"]:
            bucket = per_kind.setdefault(kind, [])
            if len(bucket) >= max(1, int(limit_per_kind)):
                continue
            bucket.append(
                {
                    "kind": kind,
                    "ref": row["ref"],
                    "source_id": row["source_id"],
                    "text": row["text"],
                }
            )
            seen_refs.add(row["ref"])
    precedents: List[Dict[str, Any]] = []
    for kind, _patterns in KIND_PATTERNS:
        precedents.extend(per_kind.get(kind, []))
    return precedents[: max(1, int(limit))]


def precedent_topic_terms(question: str) -> List[str]:
    """Lexical terms for ranking precedents (deterministic, prescreen-based)."""
    return [term for term in _query_terms(str(question or "")) if len(term) > 2][:8]


def payload_view(precedents: List[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Shape precedents for a designer payload: kind, quote and its span ref."""
    return [
        {"kind": row["kind"], "ref": row["ref"], "quote": row["text"]}
        for row in precedents
    ]


__all__ = [
    "PRECEDENT_SCHEMA",
    "classify_span",
    "extract_experiment_precedents",
    "payload_view",
    "precedent_topic_terms",
]
