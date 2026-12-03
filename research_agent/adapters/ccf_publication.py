"""Verify a DOI using publisher-deposited metadata and a local CCF directory slice."""

import json
import re
import unicodedata
from urllib.parse import quote
from urllib.request import HTTPRedirectHandler, Request, build_opener

from ..paths import REPO_ROOT

_DIRECTORY = REPO_ROOT / "modules" / "research-flow" / "ccf-a-venues.json"
_DOI = re.compile(r"10\.\d{4,9}/[^\s<>]+", re.I)
_FULL_TRACKS = {"full paper", "regular paper", "full research paper", "regular research paper"}
_OTHER_TRACK = re.compile(r"\b(?:workshops?|findings|demos?|posters?|short papers?|doctoral symposium|technical brief|summary)\b", re.I)


def _key(value):
    return " ".join(re.findall(r"\w+", unicodedata.normalize("NFKC", str(value or "")).casefold()))


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, request, fp, code, msg, headers, new_url):
        return None


def _crossref(doi):
    url = "https://api.crossref.org/works/" + quote(doi, safe="")
    request = Request(url, headers={"User-Agent": "ResearchAgent/0.11 (Crossref DOI lookup)", "Accept": "application/json"})
    with build_opener(_NoRedirect()).open(request, timeout=3) as response:
        return json.loads(response.read(128000))["message"]


def ccf_verifier(fetch=_crossref, directory=None):
    registry = directory if directory is not None else json.loads(_DIRECTORY.read_text(encoding="utf-8"))
    venues = {(venue["kind"], _key(name)): venue for venue in registry["venues"]
              for name in [venue["name"]] + venue.get("aliases", [])}
    cache = {}

    def verify(candidate):
        doi = str(candidate.get("doi") or "").strip().casefold()
        if not _DOI.fullmatch(doi) or len(doi) > 200:
            return {"status": "doi_unavailable"}
        try:
            if doi not in cache:
                cache[doi] = fetch(doi)
            record = cache[doi]
        except (OSError, ValueError, KeyError):
            return {"status": "lookup_unavailable", "doi": doi}
        if (not isinstance(record, dict) or str(record.get("DOI", "")).casefold() != doi or
                _key(candidate["title"]) not in {_key(title) for title in record.get("title", [])}):
            return {"status": "publication_unverified", "doi": doi}
        kind = record.get("type")
        event = record.get("event") or {}
        containers = list(record.get("container-title") or [])
        names = containers + [event.get("name"), event.get("acronym")]
        venue = next((venues[(kind, _key(name))] for name in names if (kind, _key(name)) in venues), None)
        if not venue:
            return {"status": "outside_configured_ccf_a", "doi": doi}
        status = "verified_ccf_a"
        if kind == "proceedings-article":
            assertions = [row.get("value") for row in (record.get("assertion") or []) if isinstance(row, dict)
                          and _key(row.get("name") or row.get("label")) in {"track", "paper type", "article type"}]
            if (any(_OTHER_TRACK.search(str(name or "")) for name in names) or
                    not any(_key(value) in _FULL_TRACKS for value in assertions)):
                status = "ccf_a_track_unverified"
        return {"status": status, "doi": doi, "venue": venue["name"],
                "directory_url": registry["sources"][venue["source"]],
                "publication_url": "https://doi.org/" + quote(doi, safe="/"),
                "metadata_source": "Crossref"}

    return verify
