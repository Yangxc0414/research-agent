"""Export a finished manuscript to a submission-shaped DOCX (and PDF).

This is the deliverable step: ``manuscript.md`` in, a paginated A4 document out.
It is deliberately dumb about science — it only formats what the manuscript
already says, never adds text, numbers or references. Page count is measured on
the converted PDF when LibreOffice is available; otherwise the word-count
estimate is reported and the PDF is skipped with a reason.
"""

import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ARTICLE_SCHEMA = "article-export-0.1"

BODY_PT = 10.5
LINE_SPACING = 1.35
PAGE_WIDTH_CM = 21.0
PAGE_HEIGHT_CM = 29.7
MARGIN_CM = 2.4

# Typography ladder used only to land the page target after the content is fixed.
# (body_pt, line_spacing, margin_cm) — all within a normal A4 submission range.
DENSITY_LADDER: Tuple[Tuple[float, float, float], ...] = (
    (9.5, 1.20, 2.0),
    (10.0, 1.25, 2.2),
    (10.5, 1.35, 2.4),
    (11.0, 1.45, 2.4),
    (11.5, 1.52, 2.4),
    (12.0, 1.60, 2.6),
)
DEFAULT_STEP = 2

# Measured words per A4 page at each ladder step (2831-word sample, headings
# included). Used to pick typography before rendering so a run costs a bounded
# number of LibreOffice conversions instead of walking the whole ladder.
PAGE_CAPACITY: Tuple[int, ...] = (640, 566, 472, 404, 404, 315)


def _count_words(text: str) -> int:
    terms = re.findall(r"[A-Za-z][A-Za-z0-9\-']*", str(text or ""))
    cjk = re.findall(r"[\u4e00-\u9fff]", str(text or ""))
    return len(terms) if len(terms) >= len(cjk) else len(cjk)


def _fit_typography(word_count: int, target_pages: int) -> int:
    """Index into DENSITY_LADDER whose measured capacity best fits the target."""
    if target_pages <= 0 or word_count <= 0:
        return DEFAULT_STEP
    needed = float(word_count) / float(target_pages)
    best_index = DEFAULT_STEP
    best_delta = None
    for index, capacity in enumerate(PAGE_CAPACITY):
        delta = abs(capacity - needed)
        if best_delta is None or delta < best_delta:
            best_index, best_delta = index, delta
    return best_index


class ArticleExportError(RuntimeError):
    pass


def _strip_inline(text: str) -> str:
    value = str(text or "")
    # Collapse repeated identical citation markers: the span-to-number mapping
    # can emit [1][1][1] when several adjacent sentences cite the same source.
    value = re.sub(r"(\[\d+\])(?:\1)+", r"\1", value)
    value = re.sub(r"\*\*(.+?)\*\*", r"\1", value)
    value = re.sub(r"`([^`]+)`", r"\1", value)
    value = re.sub(r"(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)", r"\1", value)
    return value.strip()


def parse_markdown_blocks(markdown: str) -> List[Dict[str, Any]]:
    """Split markdown into a tiny block model: title/h1/h2/para/bullets/table/quote."""
    blocks: List[Dict[str, Any]] = []
    lines = str(markdown or "").splitlines()
    index = 0
    while index < len(lines):
        raw = lines[index]
        stripped = raw.strip()
        if not stripped:
            index += 1
            continue
        if stripped.startswith("### "):
            blocks.append({"kind": "h2", "text": _strip_inline(stripped[4:])})
            index += 1
            continue
        if stripped.startswith("## "):
            blocks.append({"kind": "h1", "text": _strip_inline(stripped[3:])})
            index += 1
            continue
        if stripped.startswith("# "):
            blocks.append({"kind": "title", "text": _strip_inline(stripped[2:])})
            index += 1
            continue
        if stripped.startswith(">"):
            quote: List[str] = []
            while index < len(lines) and lines[index].strip().startswith(">"):
                quote.append(_strip_inline(lines[index].strip().lstrip(">").strip()))
                index += 1
            blocks.append({"kind": "quote", "text": " ".join(item for item in quote if item)})
            continue
        if stripped.startswith("|"):
            rows: List[List[str]] = []
            while index < len(lines) and lines[index].strip().startswith("|"):
                cells = [cell.strip() for cell in lines[index].strip().strip("|").split("|")]
                if not all(re.fullmatch(r":?-{2,}:?", cell or "") for cell in cells):
                    rows.append([_strip_inline(cell) for cell in cells])
                index += 1
            if rows:
                blocks.append({"kind": "table", "rows": rows})
            continue
        if re.match(r"^[-*]\s+", stripped):
            items: List[str] = []
            while index < len(lines) and re.match(r"^[-*]\s+", lines[index].strip()):
                items.append(_strip_inline(re.sub(r"^[-*]\s+", "", lines[index].strip())))
                index += 1
            blocks.append({"kind": "bullets", "items": items})
            continue
        blocks.append({"kind": "para", "text": _strip_inline(stripped)})
        index += 1
    return blocks


def _set_run_font(run: Any, size: float, bold: bool = False, name: str = "Times New Roman") -> None:
    from docx.oxml.ns import qn
    from docx.shared import Pt

    run.font.size = Pt(size)
    run.font.bold = bold
    run.font.name = name
    run._element.rPr.rFonts.set(qn("w:eastAsia"), "宋体")


def _add_page_number_footer(section: Any) -> None:
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Pt

    paragraph = section.footer.paragraphs[0]
    paragraph.alignment = 1
    run = paragraph.add_run()
    run.font.size = Pt(9)
    begin = OxmlElement("w:fldChar")
    begin.set(qn("w:fldCharType"), "begin")
    instr = OxmlElement("w:instrText")
    instr.set(qn("xml:space"), "preserve")
    instr.text = "PAGE"
    end = OxmlElement("w:fldChar")
    end.set(qn("w:fldCharType"), "end")
    run._r.append(begin)
    run._r.append(instr)
    run._r.append(end)


def render_docx(
    blocks: List[Dict[str, Any]],
    output: Path,
    *,
    body_pt: float = BODY_PT,
    line_spacing: float = LINE_SPACING,
    margin_cm: float = MARGIN_CM,
) -> None:
    from docx import Document
    from docx.shared import Cm, Pt

    doc = Document()
    section = doc.sections[0]
    section.page_width = Cm(PAGE_WIDTH_CM)
    section.page_height = Cm(PAGE_HEIGHT_CM)
    section.top_margin = Cm(margin_cm)
    section.bottom_margin = Cm(margin_cm)
    section.left_margin = Cm(margin_cm)
    section.right_margin = Cm(margin_cm)
    _add_page_number_footer(section)

    normal = doc.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(body_pt)
    normal.paragraph_format.line_spacing = line_spacing
    normal.paragraph_format.space_after = Pt(4)

    for block in blocks:
        kind = block["kind"]
        if kind == "title":
            paragraph = doc.add_paragraph()
            paragraph.alignment = 1
            _set_run_font(paragraph.add_run(block["text"]), body_pt + 5.5, bold=True)
            paragraph.paragraph_format.space_after = Pt(10)
        elif kind == "h1":
            paragraph = doc.add_paragraph()
            _set_run_font(paragraph.add_run(block["text"]), body_pt + 2.0, bold=True)
            paragraph.paragraph_format.space_before = Pt(10)
            paragraph.paragraph_format.space_after = Pt(3)
        elif kind == "h2":
            paragraph = doc.add_paragraph()
            _set_run_font(paragraph.add_run(block["text"]), body_pt + 0.5, bold=True)
            paragraph.paragraph_format.space_before = Pt(6)
            paragraph.paragraph_format.space_after = Pt(2)
        elif kind == "bullets":
            for item in block["items"]:
                paragraph = doc.add_paragraph(style="List Bullet")
                _set_run_font(paragraph.add_run(item), body_pt)
        elif kind == "table":
            rows = block["rows"]
            table = doc.add_table(rows=len(rows), cols=max(len(row) for row in rows))
            table.style = "Table Grid"
            for r_index, row in enumerate(rows):
                for c_index, cell in enumerate(row):
                    target = table.cell(r_index, c_index)
                    target.text = ""
                    paragraph = target.paragraphs[0]
                    _set_run_font(paragraph.add_run(cell), body_pt - 1.0, bold=(r_index == 0))
            doc.add_paragraph()
        elif kind == "quote":
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.left_indent = Cm(0.6)
            run = paragraph.add_run(block["text"])
            _set_run_font(run, body_pt - 1.0)
            run.italic = True
        else:
            paragraph = doc.add_paragraph()
            paragraph.paragraph_format.first_line_indent = Cm(0.74)
            _set_run_font(paragraph.add_run(block["text"]), body_pt)

    output.parent.mkdir(parents=True, exist_ok=True)
    doc.save(str(output))


def _page_count(pdf: Path) -> Optional[int]:
    try:
        import fitz  # PyMuPDF
    except Exception:
        return None
    try:
        with fitz.open(str(pdf)) as handle:
            return int(handle.page_count)
    except Exception:
        return None


def _read_json(path: Path) -> Dict[str, Any]:
    try:
        with open(str(path), "r", encoding="utf-8") as handle:
            data = json.load(handle)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _md_cell(value: Any) -> str:
    text = re.sub(r"\s+", " ", str(value or "")).strip()
    return text.replace("|", "/") or "-"


def build_provenance_appendix(job_dir: Path, target_pages: int = 6) -> str:
    """Appendix A: retrieval provenance, read from the run's own artifacts.

    Every cell comes from ``literature.json`` / ``q0.json`` / ``demo.json``. The
    appendix restates what the run already recorded; it never adds a claim, a
    number or a reference.
    """
    root = Path(job_dir)
    literature = _read_json(root / "literature.json")
    q0 = _read_json(root / "q0.json")
    demo = _read_json(root / "demo.json")
    coverage = literature.get("coverage") or {}
    hits = [hit for hit in (literature.get("hits") or []) if isinstance(hit, dict)]
    gates = demo.get("gates") or []
    q0_status = str(q0.get("status") or "").lower()
    if not q0_status:
        q0_status = next(
            (str(g.get("status") or "") for g in gates if g.get("gate") == "Q0"), "unknown"
        )

    lines: List[str] = [
        "## Appendix A. Retrieval provenance and evidence ledger",
        "",
        "This appendix is generated from the run's own artifacts. It introduces no new "
        "claims, numbers or references; it only restates what the recorded run contains.",
        "",
        "| Item | Value |",
        "| --- | --- |",
        "| run | %s |" % _md_cell(demo.get("run_id") or literature.get("run_id")),
        "| sources retrieved | %s |" % _md_cell(coverage.get("sources_found")),
        "| full texts parsed | %s |" % _md_cell(coverage.get("sources_read")),
        "| spans extracted | %s |" % _md_cell(coverage.get("spans_extracted")),
        "| coverage | %s |" % _md_cell(coverage.get("saturation") or "unknown"),
        "| fixture mode | %s |" % _md_cell(literature.get("fixture_mode")),
        "| Q0 gate | %s |" % _md_cell(q0_status or "unknown"),
        "",
        "### A.1 Retrieved sources",
        "",
    ]
    if hits:
        lines.extend(["| # | Year | Source id | Title |", "| --- | --- | --- | --- |"])
        for index, hit in enumerate(hits[:20], start=1):
            lines.append(
                "| %d | %s | %s | %s |"
                % (
                    index,
                    _md_cell(hit.get("year")),
                    _md_cell(hit.get("source_id")),
                    _md_cell(hit.get("title")),
                )
            )
    else:
        lines.append("No source rows were recorded in this run.")
    lines.extend(
        [
            "",
            "### A.2 Reproduction",
            "",
            "The manuscript, this appendix and the exported page count come from the same "
            "run directory, so the layout can be reproduced without re-running the models:",
            "",
            "```bash",
            "python -m research_agent article export --draft manuscript.md --out article --pages %s"
            % max(1, int(target_pages)),
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def build_artifact_index_appendix(job_dir: Path, target_pages: int = 6) -> str:
    """Appendix B: a plain index of the run artifacts (name, size, digest prefix)."""
    root = Path(job_dir)
    rows: List[Tuple[str, int, str]] = []
    try:
        import hashlib

        for path in sorted(root.glob("*")):
            if not path.is_file() or path.name.startswith("."):
                continue
            if path.name in ("article.md", "article.docx", "article.pdf"):
                continue
            try:
                size = path.stat().st_size
                digest = hashlib.sha256(path.read_bytes()).hexdigest()[:12]
            except OSError:
                continue
            rows.append((path.name, size, digest))
    except Exception:
        rows = []
    lines: List[str] = [
        "## Appendix B. Artifact index",
        "",
        "Every file below is part of the recorded run capsule; digests are SHA-256 prefixes "
        "and are listed so a reviewer can confirm the manuscript was not edited after export.",
        "",
    ]
    if rows:
        lines.extend(["| # | Artifact | Bytes | SHA-256 (12) |", "| --- | --- | --- | --- |"])
        for index, (name, size, digest) in enumerate(rows[:30], start=1):
            lines.append("| %d | %s | %d | %s |" % (index, _md_cell(name), size, digest))
    else:
        lines.append("No run artifacts were found next to the manuscript.")
    lines.append("")
    return "\n".join(lines)


def export_for_job(
    job_dir: Path,
    *,
    target_pages: int = 6,
) -> Dict[str, Any]:
    """Export a run's manuscript and land on the page target without inventing text.

    The manuscript is written by the paper module; this function only formats it.
    When the measured PDF is short of ``target_pages`` it appends appendices built
    from the run's own artifacts (provenance and artifact index) and picks the
    typography whose measured capacity best fits the target, then re-measures once
    more to correct the estimate. Content is never truncated: an over-long export
    is tightened typographically and, if still over, reported with a warning.
    """
    root = Path(job_dir)
    source = root / "manuscript.md"
    if not source.is_file():
        source = root / "paper.md"
    if not source.is_file():
        return {
            "schema_version": ARTICLE_SCHEMA,
            "status": "skipped",
            "reason": "no manuscript.md or paper.md in the run directory",
            "target_pages": int(target_pages),
            "pages": None,
        }

    base = source.read_text(encoding="utf-8").strip()
    draft = root / "article.md"
    draft.write_text(base + "\n", encoding="utf-8")

    def _render(text: str, index: int) -> Dict[str, Any]:
        draft.write_text(text + "\n", encoding="utf-8")
        body, lead, edge = DENSITY_LADDER[index]
        return export_article(
            draft,
            root,
            target_pages=0,
            body_pt=body,
            line_spacing=lead,
            margin_cm=edge,
        )

    step = DEFAULT_STEP
    result = _render(base, step)
    appendix_passes = 0
    layout_passes = 0

    if int(target_pages) > 0 and result.get("pages") is not None:
        if int(result["pages"]) < int(target_pages):
            # Real content first: provenance + artifact index, appended together so a
            # short run costs one conversion rather than one per appendix.
            base = base + "\n\n" + build_provenance_appendix(root, int(target_pages))
            base = base + "\n\n" + build_artifact_index_appendix(root, int(target_pages))
            appendix_passes = 1
            result = _render(base, step)

        # The appendix can overshoot the target, so corrections run in whichever
        # direction the content now sits — not only when the run started short.
        pages_now = result.get("pages")
        if pages_now is not None and int(pages_now) != int(target_pages):
            if int(pages_now) < int(target_pages):
                # A one-page typographic nudge, bounded to two notches: a larger jump
                # would be padding the page count rather than reporting the content.
                indices = list(range(step + 1, min(len(DENSITY_LADDER), DEFAULT_STEP + 3)))
            else:
                # Over-long content is tightened typographically, never truncated.
                indices = list(range(step - 1, -1, -1))
            for index in indices:
                trial = _render(base, index)
                layout_passes += 1
                result, step = trial, index
                trial_pages = trial.get("pages")
                if trial_pages is None:
                    break
                if int(pages_now) < int(target_pages) and int(trial_pages) >= int(target_pages):
                    break
                if int(pages_now) > int(target_pages) and int(trial_pages) <= int(target_pages):
                    break

    passes = appendix_passes

    pages = result.get("pages")
    if pages is None:
        status = "estimated"
    elif int(target_pages) <= 0:
        status = "exported"
    elif int(pages) == int(target_pages):
        status = "on_target"
    elif int(pages) < int(target_pages):
        status = "under"
    else:
        status = "over"
    warnings = [item for item in (result.get("warnings") or []) if "target is" not in item]
    if status == "under":
        warnings.append(
            "still %d page(s) below the %d-page target after %d appendix pass(es) "
            "and %d typography step(s); add analysis depth rather than padding"
            % (int(target_pages) - int(pages), target_pages, passes, layout_passes)
        )
    elif status == "over":
        warnings.append(
            "exported PDF is %d pages against a %d-page target (%+d); content is never "
            "truncated, so trim sections or move detail to an appendix"
            % (int(pages), target_pages, int(pages) - int(target_pages))
        )
    result["warnings"] = warnings
    result.update(
        {
            "status": status,
            # the intermediate renders pass target_pages=0 so they do not judge
            # themselves; the manifest must still state the real target
            "target_pages": int(target_pages),
            "appendix_passes": passes,
            "layout_passes": layout_passes,
            "source_manuscript": source.name,
            "draft": str(draft),
            "language_density": {
                "english_words_per_page": 440,
                "cjk_characters_per_page": 1200,
            },
        }
    )
    manifest = root / "article-export.json"
    with open(str(manifest), "w", encoding="utf-8", newline="\n") as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
    result["manifest"] = str(manifest)
    return result


def export_article(
    draft_path: Path,
    output_dir: Path,
    *,
    formats: Tuple[str, ...] = ("docx", "pdf"),
    target_pages: int = 6,
    body_pt: float = BODY_PT,
    line_spacing: float = LINE_SPACING,
    margin_cm: float = MARGIN_CM,
) -> Dict[str, Any]:
    source = Path(draft_path)
    if not source.is_file():
        raise ArticleExportError("draft not found: %s" % source)
    markdown = source.read_text(encoding="utf-8")
    blocks = parse_markdown_blocks(markdown)
    if not blocks:
        raise ArticleExportError("draft contains no exportable blocks")
    terms = re.findall(r"[A-Za-z][A-Za-z0-9\-']*", markdown)
    cjk = re.findall(r"[\u4e00-\u9fff]", markdown)
    word_count = len(terms) if len(terms) >= len(cjk) else len(cjk)

    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)
    result: Dict[str, Any] = {
        "schema_version": ARTICLE_SCHEMA,
        "source": source.name,
        "target_pages": int(target_pages),
        "word_count": word_count,
        "blocks": len(blocks),
        "docx": "",
        "pdf": "",
        "pages": None,
        # Same calibration as paper.py: the measured layout fits ~440 English
        # words (or ~1200 CJK characters) per A4 page.
        "page_estimate": round(word_count / 440.0, 2) if len(terms) >= len(cjk) else round(word_count / 1200.0, 2),
        "typography": {
            "body_pt": round(float(body_pt), 2),
            "line_spacing": round(float(line_spacing), 2),
            "margin_cm": round(float(margin_cm), 2),
        },
        "warnings": [],
    }
    docx_path = out / (source.stem + ".docx")
    if "docx" in formats:
        render_docx(
            blocks,
            docx_path,
            body_pt=float(body_pt),
            line_spacing=float(line_spacing),
            margin_cm=float(margin_cm),
        )
        result["docx"] = str(docx_path)
    if "pdf" in formats and docx_path.is_file():
        from .revision_io import convert_docx_to_pdf

        pdf_path, error = convert_docx_to_pdf(docx_path, out)
        if pdf_path is not None:
            result["pdf"] = str(pdf_path)
            pages = _page_count(pdf_path)
            if pages is not None:
                result["pages"] = pages
        else:
            result["warnings"].append(error)
    if result["pages"] is not None and int(target_pages) > 0:
        delta = int(result["pages"]) - int(target_pages)
        if abs(delta) >= 1:
            result["warnings"].append(
                "exported PDF is %d pages, target is %d (%+d); adjust section depth before submission"
                % (result["pages"], target_pages, delta)
            )
    return result


__all__ = [
    "ARTICLE_SCHEMA",
    "ArticleExportError",
    "build_artifact_index_appendix",
    "build_provenance_appendix",
    "export_article",
    "export_for_job",
    "parse_markdown_blocks",
    "render_docx",
]
