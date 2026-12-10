# coding: utf-8
"""Novelty retrieval ports for ScientistTwo idea screening."""
import re
from typing import Any, Dict, List, Optional


def _tokens(text: str) -> set:
    return {token for token in re.findall(r"[a-z0-9_]+|[\u4e00-\u9fff]{2,}", str(text or "").lower())
            if len(token) > 1}


class LocalNoveltySearch:
    """Rank a supplied reference pool without network access."""

    def __init__(self, papers: Optional[List[Dict[str, str]]] = None):
        self.papers = list(papers or [])

    def search(self, query: str, limit: int = 2) -> List[Dict[str, str]]:
        terms = _tokens(query)
        ranked = []
        for paper in self.papers:
            text = " ".join(str(paper.get(key, "")) for key in ("title", "abstract", "hypothesis", "summary"))
            score = len(terms & _tokens(text))
            if score:
                ranked.append((score, paper))
        ranked.sort(key=lambda row: row[0], reverse=True)
        return [dict(paper) for _score, paper in ranked[:max(0, int(limit))]]


class ArxivNoveltySearch:
    """Explicit opt-in arXiv novelty search; titles/abstracts remain clues."""

    def __init__(self, fetcher=None, allow_network: bool = False):
        self.allow_network = bool(allow_network)
        self.fetcher = fetcher
        if self.allow_network and self.fetcher is None:
            from .adapters.arxiv_fetcher import ArxivFetcher
            self.fetcher = ArxivFetcher()

    def search(self, query: str, limit: int = 2) -> List[Dict[str, Any]]:
        if not self.allow_network:
            return []
        rows = self.fetcher.search(query, max_results=max(1, int(limit)))
        return [{"title": str(row.get("title", "")), "abstract": str(row.get("abstract", "")),
                 "arxiv_id": str(row.get("arxiv_id", "")), "url": str(row.get("url", ""))}
                for row in rows[:max(0, int(limit))]]
