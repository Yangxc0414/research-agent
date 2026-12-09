# coding: utf-8
"""Read-only source material for a paper tied to a verified method workspace."""

import json
import math
import os
import re
from pathlib import Path, PurePosixPath

from .paths import REPO_ROOT
from .research_flow_execution import MODEL_ENV
from .research_flow_reading import _public_name, _read_request, json_bytes
from .research_flow_writing import SECTIONS

_TEXT_SUFFIXES = {".py", ".go", ".rs", ".java", ".js", ".ts", ".r", ".jl", ".md", ".rst", ".c", ".cpp"}
_CREDENTIAL = re.compile(r"sk-[A-Za-z0-9_-]{12,}|gh[pousr]_[A-Za-z0-9]{16,}|github_pat_[A-Za-z0-9_]{20,}|-----BEGIN [A-Z ]*PRIVATE KEY-----")


REFERENCE_CATALOG = REPO_ROOT / "modules" / "research-flow" / "reference-papers.json"


def load_reference_cards(path=REFERENCE_CATALOG):
    path = Path(path)
    try:
        cards = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        raise ValueError("%s: 无法读取范文库：%s" % (path.name, exc)) from exc

    def require(condition, field):
        if not condition:
            raise ValueError("%s: %s 无效" % (path.name, field))

    def nonempty(value):
        return isinstance(value, str) and bool(value.strip())

    def positive_int(value):
        return type(value) is int and value > 0

    def pages(value):
        return (isinstance(value, list) and len(value) == 2 and
                all(positive_int(page) for page in value) and value[0] <= value[1])

    require(isinstance(cards, list), "根节点（应为数组）")
    seen = set()
    for index, card in enumerate(cards):
        key = "条目[%d]" % index
        require(isinstance(card, dict), key)
        for field in ("id", "title", "source", "version", "template"):
            require(nonempty(card.get(field)), key + "." + field)
        require(card["id"] not in seen, key + ".id（重复）")
        require("field" not in card or nonempty(card["field"]), key + ".field")
        seen.add(card["id"])
        require(pages(card.get("body_pages")), key + ".body_pages")
        require("appendix_pages" in card and (card["appendix_pages"] is None or pages(card["appendix_pages"])),
                key + ".appendix_pages")
        sections = card.get("sections")
        require(isinstance(sections, list) and bool(sections), key + ".sections")
        for number, section in enumerate(sections):
            field = "%s.sections[%d]" % (key, number)
            require(isinstance(section, dict), field)
            for name in ("name", "purpose"):
                require(nonempty(section.get(name)), field + "." + name)
            require(pages(section.get("pages")), field + ".pages")
            require("role" not in section or section["role"] in SECTIONS, field + ".role")
            length = section.get("length_pages")
            require(type(length) in (float, int) and 0 < length <= 10000 and math.isfinite(length),
                    field + ".length_pages")
        artifacts = card.get("artifacts")
        require(isinstance(artifacts, list), key + ".artifacts")
        for number, artifact in enumerate(artifacts):
            field = "%s.artifacts[%d]" % (key, number)
            require(isinstance(artifact, dict), field)
            require(artifact.get("kind") in ("figure", "table"), field + ".kind")
            require(artifact.get("width") in ("single", "double"), field + ".width")
            require(positive_int(artifact.get("page")), field + ".page")
            for name in ("label", "purpose"):
                require(nonempty(artifact.get(name)), field + "." + name)
    return cards


def method_writing_material(receipt, verified_workspace):
    root = verified_workspace["root"]
    snapshot = verified_workspace["snapshot"]
    if snapshot["sha256"] != receipt["code_sha256"]:
        raise ValueError("writing source workspace fingerprint changed")
    repository = verified_workspace["repository"]
    harness = receipt["harness"]
    checks = receipt.get("static_checks", {})
    entry_paths = set(checks.get("python_scripts_compiled", []))
    files = []
    for name in snapshot["files"]:
        relative = PurePosixPath(name)
        if relative.suffix.lower() in _TEXT_SUFFIXES and all(_public_name(part) for part in relative.parts):
            files.append(name)
    files.sort(key=lambda name: (name not in entry_paths, name.count("/"), name))
    catalogue = files[:1200]
    facts = {
        "baseline_kind": repository.get("kind", ""),
        "baseline_url": repository.get("url", ""),
        "baseline_commit": receipt.get("baseline_commit") or repository.get("baseline", {}).get("commit", ""),
        "code_sha256": receipt["code_sha256"], "execution_sha256": receipt["execution_sha256"],
        "validation_mode": receipt.get("validation_mode", ""), "static_checks": checks,
        "experiment_command": harness["experiment_command"],
        "result_file": harness["result_file"], "methods": harness["methods"],
        "datasets": harness["datasets"], "metrics": harness["metrics"],
        "conditions": harness.get("conditions", []), "data_notes": harness.get("notes", ""),
        "data_readiness": receipt.get("data_readiness", {"datasets": [], "ready": False, "missing_dataset_ids": []}),
        "files": catalogue, "catalogue_truncated": len(files) > len(catalogue),
        "entry_paths": sorted(entry_paths.intersection(catalogue)),
    }

    def read_code(requests):
        excerpts, warnings = [], []
        for request in requests[:4]:
            if not isinstance(request, dict) or request.get("path") not in catalogue:
                warnings.append("a requested code file was outside the writing catalogue")
                continue
            path = request["path"]
            try:
                data = _read_request(root, {}, dict(request, op="read"))
                if data["sha256"] != snapshot["files"][path]:
                    raise ValueError("file changed")
                if (_CREDENTIAL.search(data["text"]) or any(
                        value and len(value) >= 8 and value in data["text"]
                        for value in (os.environ.get(name) for name in MODEL_ENV))):
                    raise ValueError("possible credential")
                if json_bytes(excerpts + [data]) > 24000:
                    raise ValueError("excerpt budget exceeded")
            except (OSError, ValueError, UnicodeError):
                warnings.append("code excerpt unavailable: " + path)
                continue
            excerpts.append(data)
        return excerpts, warnings

    return facts, read_code


def selected_technology_material(index, solution):
    wanted = set(solution.get("technology_evidence_refs", []))
    literature = index.get("literature") or {}
    spans = [row for row in literature.get("spans", []) if "T:" + row["span_id"] in wanted]
    source_ids = {row["source_id"] for row in spans}
    hits = [row for row in literature.get("hits", []) if row["source_id"] in source_ids]
    return {"hits": hits, "spans": spans, "fixture_mode": literature.get("fixture_mode", False)}
