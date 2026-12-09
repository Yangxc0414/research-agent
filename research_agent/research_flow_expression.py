"""M5 reference structures and drawing delegation."""

import base64
import json
import math
from pathlib import Path

from .paths import REPO_ROOT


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


def draw_method_figure(directory, patch, solution, method_facts, language):
    from .figure_dsh import compose
    from .figure_workflow import FigureWorkflowError

    directory.mkdir(parents=True, exist_ok=True)
    source = directory / "method-source.md"
    source.write_text(json.dumps({
        "intent": "Explain the confirmed method mechanism, not measured outcomes.",
        "caption_language": language,
        "solution": solution,
        "method_facts": {key: value for key, value in method_facts.items() if key != "files"},
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        result = compose(source, directory / "figure", patch, paper_width_mm=178, with_caption=True)
    except FigureWorkflowError as exc:
        raise ValueError("M5 方法图：%s" % exc) from exc
    return {
        "svg": Path(result["files"]["svg"]).read_text(encoding="utf-8"),
        "caption": result["caption"],
        "publication_asset": True,
        "asset_ids": result["asset_ids"],
        "drawing_status": result["status"],
        "drawing_issues": result["issues"],
    }


def review_rendered_paper(paper, pdf, model):
    import fitz

    from .adapters.research_models import _json_object

    with fitz.open(stream=pdf, filetype="pdf") as document:
        result = {"page_count": len(document), "status": "not_reviewed"}
        profile = model.gateway.store.profile(model.profile_id) if hasattr(model, "gateway") and hasattr(model, "profile_id") else None
        if not profile or not profile.vision_supported:
            result["reason"] = "paper_model_has_no_vision"
            return result
        targets = [{"artifact": figure["figure_id"], "caption": figure["caption"]}
                   for figure in paper["figures"] if figure["kind"] == "schematic"]
        targets.extend({"artifact": "TABLE-" + table["id"], "caption": table["caption"], "rq_id": table["rq_id"]}
                       for table in paper.get("display_tables", ()))
        pages = {}
        for page in document:
            matches = [target for target in targets if page.search_for(target["caption"][:45])]
            if matches or page.number == 0:
                pages[page.number + 1] = matches
        suggestions = []
        for page_number, matches in pages.items():
            image = document[page_number - 1].get_pixmap(dpi=150, alpha=False).tobytes("png")
            payload = {
                "page": page_number, "targets": matches,
                "rq_details": {item["rq_id"]: paper["rq_details"][item["rq_id"]]
                               for item in matches if item.get("rq_id")},
            }
            messages = [
                {"role": "system", "content": "Review the rendered paper page as a manuscript reviewer. "
                 "Check the registered figure/table captions, visual reading order, overlaps and column fit. "
                 "Return JSON with issues: a list of objects containing artifact, problem, fix and owner "
                 "(figure, table, writing, or layout). Only report issues supported by the rendered page. "
                 "Do not approve the experiment or rewrite the manuscript."},
                {"role": "user", "content": [
                    {"type": "text", "text": json.dumps(payload, ensure_ascii=False)},
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + base64.b64encode(image).decode("ascii")}},
                ]},
            ]
            reply = _json_object(model.complete(messages, json_mode=True))
            issues = reply.get("issues") if reply else None
            if not isinstance(issues, list) or any(not isinstance(issue, dict) for issue in issues):
                raise ValueError("M5 版面审阅未返回有效的问题清单")
            for issue in issues:
                suggestions.append(dict(issue, page=page_number))
        located = {item["artifact"] for matches in pages.values() for item in matches}
        result.update(status="reviewed_pages", pages=list(pages), issues=suggestions,
                      unlocated_artifacts=[item["artifact"] for item in targets if item["artifact"] not in located])
        return result
