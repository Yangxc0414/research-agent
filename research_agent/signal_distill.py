"""Distill downloaded paper corpora into frontier-radar signal ledgers.

One module, one job: read each paper in a corpus, ask a bound model for a
capability card (concepts with page-anchored evidence), then run deterministic
acceptance before anything enters the ledger. Model output is a proposal; the
acceptance checks below are the only path into ``signal-ledger-0.1``. Without a
model binding (and without an answered host-model turn) the module refuses —
there is no deterministic template for capability cards, because a card that
nobody read is a fabrication.
"""

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from .adapters.local_document_retriever import _read_pdf, _read_text
from .adapters.research_models import default_model_for
from .host_model import ModelTurnPending
from .storage import write_json_atomic

LEDGER_SCHEMA = "signal-ledger-0.1"
SOURCE_TYPES = ("paper", "technical_report", "news", "repository", "dataset")
_MODULE = "signal-distill"
_PURPOSE = "S0-S1 corpus capability cards for frontier radar"
_MAX_PROMPT_CHARS = 12000
_MAX_PAGES = 12
_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,159}$")


class SignalDistillError(ValueError):
    pass


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise SignalDistillError(message)


def _normalize(text: Any) -> str:
    return re.sub(r"\s+", " ", str(text or "")).strip()


def _relative_display(path: Path, root: Path) -> str:
    try:
        return str(path.relative_to(root)).replace("\\", "/")
    except ValueError:
        return path.name


def default_signal_profile() -> Dict[str, Any]:
    """The unchanged conference-fetcher topic vocabulary, as data."""
    from .adapters.conference_fetcher import (
        STRONG_TERMS,
        TITLE_TERMS,
        TOPIC_QUERY,
        TOPIC_TERMS,
    )

    return {
        "topic_query": TOPIC_QUERY,
        "title_terms": list(TITLE_TERMS),
        "topic_terms": list(TOPIC_TERMS),
        "strong_terms": list(STRONG_TERMS),
    }


def _paper_text(source_path: Path) -> List[str]:
    suffix = source_path.suffix.lower()
    if suffix in (".txt", ".md"):
        pages, _meta = _read_text(source_path)
        return pages
    if suffix == ".pdf":
        pages, _meta = _read_pdf(source_path)
        return pages
    raise SignalDistillError("unsupported source file type: %s" % source_path.name)


def _find_source_file(meta_path: Path) -> Optional[Path]:
    stem = meta_path.name[: -len(".meta.json")]
    for suffix in (".pdf", ".txt", ".md"):
        candidate = meta_path.with_name(stem + suffix)
        if candidate.is_file():
            return candidate
    return None


def _meta_year(meta: Dict[str, Any]) -> int:
    try:
        return int(meta.get("year"))
    except (TypeError, ValueError):
        return 0


def _card_prompt(meta: Dict[str, Any], pages: List[str], source_sha256: str, keywords: List[str]) -> str:
    body = "\n\n".join(page for page in pages[:_MAX_PAGES] if _normalize(page))
    body = body[:_MAX_PROMPT_CHARS]
    return (
        "Read the following paper and extract reusable method components as one JSON object.\n"
        "Rules: every concept must carry a page number (1-based) and a short verbatim quote\n"
        "copied from that page; quote exactly, do not paraphrase; do not invent concepts that\n"
        "the text does not support; answer with JSON only.\n\n"
        "Paper metadata:\n"
        "- title: %s\n"
        "- arxiv_id (echo it back exactly in source_arxiv_id): %s\n"
        "- venue: %s\n"
        "- year: %s\n"
        "- source_sha256 (echo back in source_sha256): %s\n"
        "- research keywords for this run: %s\n\n"
        "Required JSON shape:\n"
        '{"source_arxiv_id": "...", "source_sha256": "...", '
        '"concepts": [{"name": "...", "page": 1, "quote": "..."}], '
        '"input": "...", "output": "...", "mechanism": "...", "keywords_hit": ["..."]}\n\n'
        "Paper text:\n%s\n" % (
            _normalize(meta.get("title")),
            str(meta.get("arxiv_id") or ""),
            _normalize(meta.get("venue")),
            str(_meta_year(meta)),
            source_sha256,
            ", ".join(keywords),
            body,
        )
    )


def _validate_card(
    card: Any,
    meta: Dict[str, Any],
    pages: List[str],
    source_sha256: str,
    year: int,
    keywords: List[str],
) -> Tuple[Optional[Dict[str, Any]], List[str], List[str]]:
    """Deterministic acceptance. Returns (signal_or_None, fatal_reasons, dropped_concepts).

    Concept-level evidence failures drop that concept only; identity (arxiv id,
    sha256), required fields and surviving-concept presence are fatal for the card.
    """
    fatal: List[str] = []
    dropped: List[str] = []
    if not isinstance(card, dict):
        return None, ["model output is not a JSON object"], dropped
    base_id = str(meta.get("arxiv_id") or "").split("v")[0]
    if _normalize(card.get("source_arxiv_id")).split("v")[0] != base_id:
        fatal.append("source_arxiv_id mismatch")
    if _normalize(card.get("source_sha256")) != source_sha256:
        fatal.append("source_sha256 mismatch")
    for field in ("input", "output", "mechanism"):
        if not _normalize(card.get(field)):
            fatal.append("field '%s' is empty" % field)
    concepts = card.get("concepts")
    if not isinstance(concepts, list) or not concepts:
        fatal.append("concepts must be a non-empty list")
        return None, fatal, dropped
    accepted: List[Dict[str, Any]] = []
    for item in concepts:
        if not isinstance(item, dict):
            fatal.append("concept entry is not an object")
            continue
        name = _normalize(item.get("name"))
        if not name:
            dropped.append("(unnamed concept)")
            continue
        try:
            page_no = int(item.get("page"))
        except (TypeError, ValueError):
            dropped.append(name + " (no integer page)")
            continue
        if page_no < 1 or page_no > len(pages):
            dropped.append("%s (page %d out of range)" % (name, page_no))
            continue
        quote = _normalize(item.get("quote"))
        probe = quote[:80] if quote else ""
        if not probe or probe not in _normalize(pages[page_no - 1]):
            dropped.append("%s (quote not found on page %d)" % (name, page_no))
            continue
        accepted.append({"name": name, "page": page_no, "quote": quote})
    if not accepted:
        fatal.append("no concept survived evidence anchoring")
    if fatal:
        return None, fatal, dropped
    keywords_hit = [_normalize(item) for item in (card.get("keywords_hit") or []) if _normalize(item)]
    entry = {
        "id": "sig-" + base_id,
        "year": year,
        "title": _normalize(meta.get("title")),
        "source_id": "arxiv-" + base_id,
        "source_type": str(meta.get("source_type") or "paper"),
        "source_sha256": source_sha256,
        "evidence_ref": "%s#page=%d" % (base_id, accepted[0]["page"]),
        "keywords": keywords_hit or list(keywords),
        "concepts": [item["name"] for item in accepted],
        "component": {
            "input": _normalize(card.get("input")),
            "output": _normalize(card.get("output")),
            "mechanism": _normalize(card.get("mechanism")),
            "evidence": [
                {
                    "concept": item["name"],
                    "evidence_ref": "%s#page=%d" % (base_id, item["page"]),
                    "quote": item["quote"],
                }
                for item in accepted
            ],
        },
        "fixture": bool(meta.get("fixture")),
    }
    return entry, fatal, dropped


def _resolve_model(model: Any, store_path: Any = None) -> Any:
    if model is not None:
        return model
    resolved, note = default_model_for(_MODULE, purpose=_PURPOSE, store_path=store_path)
    if resolved is None:
        raise SignalDistillError(
            "no model for %s: %s; bind one with `python -m research_agent host-model bind "
            "--modules %s` and answer pending turns with `host-model respond`" % (_MODULE, note, _MODULE)
        )
    return resolved


def distill_corpus(
    corpus_dir: Any,
    *,
    year: int,
    keywords: List[str],
    output: Any = None,
    model: Any = None,
    profile_id: str = "host-default",
    max_papers: int = 40,
) -> Dict[str, Any]:
    _require(isinstance(year, int) and 1990 <= year <= 2100, "year must be a four-digit integer")
    cleaned_keywords = [_normalize(item) for item in (keywords or []) if _normalize(item)]
    _require(1 <= len(cleaned_keywords) <= 8, "keywords must contain 1-8 entries")
    root = Path(corpus_dir)
    _require(root.is_dir(), "corpus directory does not exist: %s" % root)
    metas = sorted(root.rglob("*.meta.json"))
    _require(bool(metas), "no *.meta.json papers found under %s" % root)
    resolved_model = _resolve_model(model)

    signals: List[Dict[str, Any]] = []
    receipts: List[Dict[str, Any]] = []
    fixture_any = False
    for meta_path in metas[: max(1, int(max_papers))]:
        try:
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            receipts.append({"source_id": meta_path.stem, "status": "failed", "reason": "unreadable meta: %s" % exc})
            continue
        if not isinstance(meta, dict):
            meta = {}
        base_id = str(meta.get("arxiv_id") or "").split("v")[0]
        source_id = "arxiv-" + (base_id or meta_path.stem)
        if not base_id or not _ID_RE.match(base_id):
            receipts.append({"source_id": source_id, "status": "failed", "reason": "meta has no usable arxiv_id"})
            continue
        source_path = _find_source_file(meta_path)
        if source_path is None:
            receipts.append({"source_id": source_id, "status": "failed", "reason": "no paired source file (.pdf/.txt/.md)"})
            continue
        source_sha256 = hashlib.sha256(source_path.read_bytes()).hexdigest()
        if str(meta.get("source_sha256") or "") and str(meta["source_sha256"]) != source_sha256:
            receipts.append({"source_id": source_id, "status": "needs_review", "reason": "meta source_sha256 does not match file bytes"})
            continue
        fixture_any = fixture_any or bool(meta.get("fixture"))
        try:
            pages = _paper_text(source_path)
        except Exception as exc:
            receipts.append({"source_id": source_id, "status": "failed", "reason": "unreadable source: %s" % exc})
            continue
        prompt = _card_prompt(meta, pages, source_sha256, cleaned_keywords)
        try:
            raw = resolved_model.complete([{"role": "user", "content": prompt}], json_mode=True)
        except ModelTurnPending:
            raise
        except Exception as exc:
            raise SignalDistillError("model call failed for %s: %s" % (source_id, exc))
        try:
            card = json.loads(raw)
        except ValueError:
            receipts.append({"source_id": source_id, "status": "needs_review", "reason": "model output is not valid JSON"})
            continue
        entry, fatal, dropped = _validate_card(card, meta, pages, source_sha256, year, cleaned_keywords)
        if entry is None:
            receipts.append({"source_id": source_id, "status": "needs_review", "reason": "; ".join(fatal)})
            continue
        signals.append(entry)
        receipt = {"source_id": source_id, "status": "extracted", "concepts": entry["concepts"]}
        if dropped:
            receipt["dropped_concepts"] = dropped
        receipts.append(receipt)

    result = {
        "schema_version": LEDGER_SCHEMA,
        "year": year,
        "keywords": cleaned_keywords,
        "corpus_dir": _relative_display(root, Path.cwd()),
        "paper_count": len(receipts),
        "signal_count": len(signals),
        "fixture": fixture_any,
        "fixture_mode": fixture_any,
        "signals": signals,
        "receipts": receipts,
    }
    if fixture_any:
        result["boundary"] = "fixture corpus: cards are extraction demonstrations, not real literature signals"
    if output is not None:
        target = Path(output)
        write_json_atomic(target, result)
        result["output"] = str(target)
    return result


def load_ledger(path: Any) -> Dict[str, Any]:
    payload_path = Path(path)
    try:
        payload = json.loads(payload_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise SignalDistillError("cannot read ledger %s: %s" % (payload_path, exc))
    _require(
        isinstance(payload, dict) and payload.get("schema_version") == LEDGER_SCHEMA,
        "unsupported ledger schema: %s" % payload.get("schema_version"),
    )
    _require(isinstance(payload.get("signals"), list), "ledger signals must be a list")
    for signal in payload["signals"]:
        _require(isinstance(signal, dict), "signal entry must be an object")
        _require(signal.get("source_type") in SOURCE_TYPES, "unknown signal source_type: %s" % signal.get("source_type"))
        _require(signal.get("fixture") is True or signal.get("fixture") is False, "signal.fixture must be an explicit boolean")
    return payload
