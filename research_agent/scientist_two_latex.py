# coding: utf-8
"""Minimal ICLR-2025-style LaTeX export for ScientistTwo manuscripts."""
import re
from pathlib import Path
from typing import Dict, List


def _escape(text: str) -> str:
    replacements = {"\\": r"\textbackslash{}", "&": r"\&", "%": r"\%", "$": r"\$",
                    "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
                    "^": r"\textasciicircum{}"}
    return "".join(replacements.get(char, char) for char in str(text or ""))


def _sections(markdown: str) -> List[Dict[str, str]]:
    rows = []
    current = {"title": "Abstract", "text": ""}
    for line in markdown.splitlines():
        if line.startswith("# "):
            if current["text"].strip():
                rows.append(current)
            current = {"title": line[2:].strip(), "text": ""}
        else:
            current["text"] += line + "\n"
    if current["text"].strip():
        rows.append(current)
    return rows


def render_iclr_latex(manuscript: Dict, state: Dict, template: str = "iclr-like") -> str:
    sections = _sections(manuscript.get("markdown", ""))
    if template == "scientisttwo":
        parts = [r"\documentclass[11pt,a4paper,goog]{google}",
                 r"\usepackage[utf8]{inputenc}", r"\usepackage{booktabs}", r"\usepackage{graphicx}",
                 r"\usepackage{hyperref}",
                 r"\title{" + _escape(manuscript.get("title", "Untitled")) + "}",
                 r"\author{Anonymous Submission}", r"\date{}"]
        abstract = next((row["text"].strip() for row in sections if row["title"].lower() == "abstract"), "")
        if abstract:
            parts.append(r"\begin{abstract}" + _escape(abstract) + r"\end{abstract}")
        parts.extend([r"\begin{document}", r"\maketitle"])
    else:
        parts = [r"\documentclass[10pt]{article}",
                 r"\usepackage[utf8]{inputenc}", r"\usepackage[margin=1in]{geometry}",
                 r"\usepackage{booktabs}", r"\usepackage{graphicx}", r"\title{" + _escape(manuscript.get("title", "Untitled")) + "}",
                 r"\author{Anonymous Submission}", r"\date{}", r"\begin{document}", r"\maketitle"]
    for section in sections:
        name = section["title"].lower()
        if name in ("abstract",):
            if template != "scientisttwo":
                parts.append(r"\begin{abstract}" + _escape(section["text"].strip()) + r"\end{abstract}")
        else:
            parts.append(r"\section{" + _escape(section["title"]) + "}")
            parts.append(_escape(section["text"].strip()))
    claims = manuscript.get("claims") or []
    if claims:
        parts.append(r"\section*{Claims}")
        parts.append(r"\begin{itemize}")
        parts.extend(r"\item " + _escape(claim) for claim in claims)
        parts.append(r"\end{itemize}")
    traces = [row for row in state.get("traces", []) if row.get("stage") == "full"]
    if traces:
        parts.append(r"\section*{Experiment Summary}")
        parts.append(r"\begin{tabular}{llrr}")
        parts.append(r"\toprule")
        parts.append(r"Idea & Verdict & Metric & Value \\")
        parts.append(r"\midrule")
        for row in traces:
            for metric, value in row.get("metrics", {}).items():
                parts.append("%s & %s & %s & %s \\\\" % (_escape(row.get("idea_id", "")),
                    _escape(row.get("verdict", "")), _escape(metric), _escape(value)))
        parts.append(r"\bottomrule}")
        parts.append(r"\end{tabular}")
    parts.append(r"\end{document}")
    return "\n".join(parts) + "\n"


def write_iclr_latex(run_dir: Path, manuscript: Dict, state: Dict, template: str = "iclr-like") -> Path:
    run_dir = Path(run_dir)
    path = run_dir / "manuscript.tex"
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        handle.write(render_iclr_latex(manuscript, state, template=template))
    if template == "scientisttwo":
        source = Path(__file__).resolve().parents[1] / "modules/scientist-two/fixtures/latex/google.cls"
        (run_dir / "google.cls").write_bytes(source.read_bytes())
    return path
