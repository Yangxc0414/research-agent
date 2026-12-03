"""Render an unpublished research-flow draft to standalone XeLaTeX source."""

import re

_ESCAPES = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "#": r"\#",
    "$": r"\$", "%": r"\%", "&": r"\&", "_": r"\_",
    "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}
_CITATION = re.compile(r"\[(REF-\d+)\]")


def _text(value):
    return "".join(_ESCAPES.get(char, char) for char in str(value))


def _prose(value, reference_ids):
    parts = _CITATION.split(value)
    return "".join(r"\cite{%s}" % part if index % 2 and part in reference_ids
                   else _text("[%s]" % part if index % 2 else part)
                   for index, part in enumerate(parts))


def _row(cells):
    return " & ".join(cells) + r" \\"


def _table(caption, headers, rows, columns):
    head = [r"\toprule", _row([_text(cell) for cell in headers]), r"\midrule"]
    return ([r"\begin{longtable}{%s}" % columns, r"\caption{%s}\\" % _text(caption)]
            + head + [r"\endfirsthead"] + head + [r"\endhead"]
            + [_row(cells) for cells in rows] + [r"\bottomrule", r"\end{longtable}"])


def _method_figure(figure, zh):
    components = figure.get("components") or []
    if not components:
        return []
    lines = [r"\begin{figure}[htbp]", r"\centering", r"\begin{tikzpicture}"]
    for index, name in enumerate(components):
        lines.append(r"\node[draw,rounded corners,text width=.62\linewidth,align=center,inner sep=3pt] (m%d) at (0,%d) {%s};"
                     % (index, -index, _text(name)))
        if index:
            lines.append(r"\draw[->] (m%d.south) -- (m%d.north);" % (index - 1, index))
    return lines + [r"\end{tikzpicture}",
                    r"\caption{%s}" % ("方法组件与执行顺序" if zh else "Method components and execution order"),
                    r"\end{figure}"]


def _result_figure(rq_id, rows, zh):
    if not rows:
        return []
    scale = max(abs(row["mean"]) for row in rows) or 1
    lines = [r"\begin{figure}[htbp]", r"\centering", r"\begin{tikzpicture}",
             r"\draw[gray] (0,.3) -- (0,-%d);" % len(rows)]
    for index, row in enumerate(rows):
        width = 2.3 * (row["mean"] / scale)
        lines.extend([
            r"\fill[blue!45] (0,%.2f) rectangle (%.6f,%.2f);" % (-index - .2, width, -index + .2),
            r"\node[anchor=east,font=\small,align=right,text width=3cm] at (-2.45,%d) {%s};"
            % (-index, _text(row["method"])),
            r"\node[anchor=west,font=\small] at (2.45,%d) {%.6g};" % (-index, row["mean"]),
        ])
    caption = rq_id + (" 的同条件代表性观测" if zh else " representative observations under matched conditions")
    return lines + [r"\end{tikzpicture}", r"\caption{%s}" % _text(caption), r"\end{figure}"]


def render_working_latex(paper):
    zh = paper["layout"]["language"] == "zh"
    refs = {item["reference_id"] for item in paper["references"]}
    slots = {slot["cell_id"]: slot for slot in paper["slots"]}
    notes = paper.get("result_notes", {})
    title = paper.get("title", "Research working draft")
    lines = [r"\documentclass[UTF8,a4paper,11pt]{ctexart}" if zh else r"\documentclass[a4paper,11pt]{article}",
             r"\usepackage[margin=2.2cm]{geometry}", r"\usepackage{booktabs,longtable,tikz}",
             r"\title{%s}" % _text(title), r"\author{}", r"\date{}", r"\begin{document}", r"\maketitle",
             r"\noindent\textit{%s}\par" % ("未发表工作稿" if zh else "Unpublished working draft"), ""]
    if paper.get("fixture_mode"):
        lines.append(r"\noindent\textit{%s}\par" % ("测试资料" if zh else "Fixture material for testing"))
    for section in paper["sections"]:
        sid = section["id"]
        lines.append(r"\begin{abstract}" if sid == "abstract" else r"\section{%s}" % _text(section["title"]))
        if sid == "related_work" and paper.get("comparison_rows"):
            rows = [[r"\cite{%s}" % row["reference_id"] if row["reference_id"] else ("本文" if zh else "This work"),
                     _text(row["approach"]), _text(row["gap"])] for row in paper["comparison_rows"]]
            lines.extend(_table("相关工作与本文定位" if zh else "Comparison with related work",
                                ("工作", "方法", "动机") if zh else ("Work", "Approach", "Motivation"),
                                rows, r"p{.15\linewidth}p{.37\linewidth}p{.34\linewidth}"))
        lines.extend([_prose(section["text"], refs), ""])
        if sid in notes:
            lines.extend([_text(notes[sid]), ""])
        if sid == "abstract":
            lines.append(r"\end{abstract}")
        if sid == "introduction" and paper.get("contributions"):
            lines.append(r"\begin{enumerate}")
            lines.extend(r"\item " + _prose(item, refs) for item in paper["contributions"])
            lines.append(r"\end{enumerate}")
        if sid == "method":
            for figure in paper["figures"]:
                if figure["kind"] == "schematic":
                    lines.extend(_method_figure(figure, zh))
        if sid == "experiments":
            for table in paper["tables"]:
                rq = table["rq_id"]
                detail = paper.get("rq_details", {}).get(rq)
                if detail:
                    lines.extend([r"\subsection{%s}" % _text(rq + " " + detail["question"]), _text(detail["rationale"]), ""])
                rows = []
                for cell_id in table["cell_ids"]:
                    slot = slots[cell_id]
                    rows.append([_text(slot["dataset"] + " / " + slot["condition"] + " / " + slot["split_id"]),
                                 _text(slot["method"]), _text(slot["metric"] + " (" + slot["unit"] + ")"),
                                 _text(slot.get("display", "待测量" if zh else "Pending") + (
                                     " [" + slot["cell_id"] + "]" if "display" not in slot else ""))])
                lines.extend(_table(rq, ("数据 / 条件 / 切分", "方法", "指标", "均值与标准差") if zh
                                    else ("Dataset / condition / split", "Method", "Metric", "Mean and SD"),
                                    rows, r"p{.27\linewidth}p{.2\linewidth}p{.18\linewidth}p{.22\linewidth}"))
                if rq in notes:
                    lines.extend([_text(notes[rq]), ""])
                lines.extend(_result_figure(rq, paper.get("latex_plot_groups", {}).get(rq), zh))
                if any(figure.get("rq_id") == rq and figure["kind"] == "result_placeholder" for figure in paper["figures"]):
                    lines.append(r"\noindent\fbox{%s}\par" % _text(rq + (" 结果图占位" if zh else " result-figure placeholder")))
    if paper["references"]:
        lines.append(r"\begin{thebibliography}{99}")
        for item in paper["references"]:
            lines.append(r"\bibitem{%s} %s. %s." % (item["reference_id"], _text(item["title"]), _text(item["paper_id"])))
        lines.append(r"\end{thebibliography}")
    return "\n".join(lines + [r"\end{document}", ""])
