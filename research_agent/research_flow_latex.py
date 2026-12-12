"""Render an unpublished research-flow draft to standalone XeLaTeX source."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from .paths import REPO_ROOT

_TEMPLATES = REPO_ROOT / "modules" / "research-flow" / "templates"
_CJK = r"""\usepackage{xeCJK}
\setCJKmainfont[BoldFont=FandolSong-Bold.otf]{FandolSong-Regular.otf}"""
_FLOAT_LAYOUT_MARKER = "% research-flow float-layout v1"
_FLOAT_LAYOUT = _FLOAT_LAYOUT_MARKER + r"""
\renewcommand{\topfraction}{0.8}
\renewcommand{\dbltopfraction}{0.85}
\renewcommand{\textfraction}{0.1}
\renewcommand{\floatpagefraction}{0.75}
\renewcommand{\dblfloatpagefraction}{0.75}
\setcounter{topnumber}{1}\setcounter{dbltopnumber}{2}"""
_ANSWERABILITY_CELL_FIELDS = {"rq_id", "method", "dataset", "condition", "metric", "unit", "split_id", "seed"}

_ESCAPES = {
    "\\": r"\textbackslash{}", "{": r"\{", "}": r"\}", "#": r"\#",
    "$": r"\$", "%": r"\%", "&": r"\&", "_": r"\_",
    "~": r"\textasciitilde{}", "^": r"\textasciicircum{}",
}
_CITATION = re.compile(r"\[(REF-\d+|FIG-METHOD|TABLE-[a-z0-9-]+)\]")
_TEX_ENV = {"PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "USERPROFILE", "HOME",
            "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "TEMP", "TMP", "TECTONIC_CACHE_DIR"}


class LatexCompileError(RuntimeError):
    pass


def _compile_pdf(source, executable, tectonic, assets=()):
    environment = {key: value for key, value in os.environ.items() if key.upper() in _TEX_ENV}
    engine = "Tectonic" if tectonic else "XeLaTeX"
    try:
        if tectonic:
            flags, passes = ["--only-cached", "--untrusted", "--reruns", "1"], 1
        else:
            version = subprocess.run([executable, "--version"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     env=environment, timeout=5, check=True).stdout
            flags = ["--disable-installer", "--disable-write18"] if b"MiKTeX" in version else ["-no-shell-escape"]
            flags.extend(["-halt-on-error", "-interaction=nonstopmode"])
            passes = 2
        with tempfile.TemporaryDirectory(prefix="research-flow-latex-") as scratch:
            directory = Path(scratch)
            with (directory / "paper.tex").open("w", encoding="utf-8", newline="\n") as handle:
                handle.write(source)
            for name, content in assets:
                (directory / name).write_bytes(content)
            command = [executable] + flags + ["paper.tex"]
            for _ in range(passes):
                with (directory / "compiler-output.txt").open("wb") as log:
                    result = subprocess.run(command, cwd=scratch, env=environment, stdin=subprocess.DEVNULL,
                                            stdout=log, stderr=subprocess.STDOUT, timeout=20)
                if result.returncode:
                    with (directory / "compiler-output.txt").open("rb") as log:
                        transcript = log.read(128000).decode("utf-8", errors="replace")
                    error = next((line.strip() for line in transcript.splitlines()
                                  if line.startswith(("! ", "error:"))), "")
                    raise LatexCompileError(error[:300] or "编译失败，请检查 acmart 与字体依赖")
            pdf = directory / "paper.pdf"
            if not pdf.is_file() or pdf.stat().st_size > 32 * 1024 * 1024:
                raise LatexCompileError("未生成可用的 PDF")
            content = pdf.read_bytes()
            if not content.startswith(b"%PDF-"):
                raise LatexCompileError("输出文件不是 PDF")
            return content
    except subprocess.TimeoutExpired as exc:
        raise LatexCompileError("%s 编译超时" % engine) from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        raise LatexCompileError("无法启动本机 %s" % engine) from exc


def paper_latex_assets(paper):
    for figure in paper.get("figures", ()):
        if figure.get("publication_asset"):
            try:
                import fitz

                with fitz.open(stream=figure["svg"].encode("utf-8"), filetype="svg") as document:
                    content = document.convert_to_pdf()
            except (ImportError, RuntimeError, ValueError) as exc:
                raise LatexCompileError("无法将方法图转换为矢量 PDF") from exc

            yield figure["figure_id"] + ".pdf", content


def compile_working_latex(source, assets=()):
    engines = (("xelatex", False), ("tectonic", True))
    if os.environ.get("TECTONIC_CACHE_DIR"):
        engines = tuple(reversed(engines))
    errors = []
    for name, tectonic in engines:
        executable = shutil.which(name)
        if executable:
            try:
                return _compile_pdf(source, executable, tectonic, assets)
            except LatexCompileError as error:
                errors.append("%s: %s" % (name, error))
    raise LatexCompileError("；".join(errors) or "本机 PATH 中找不到 XeLaTeX 或 Tectonic")


def _text(value):
    return "".join(_ESCAPES.get(char, char) for char in str(value))


def _prose(value, reference_ids, artifacts=None):
    parts = _CITATION.split(value)
    artifacts = artifacts or {}
    return "".join(
        r"\cite{%s}" % part if index % 2 and part in reference_ids
        else r"\ref{%s}" % artifacts[part] if index % 2 and part in artifacts
        else _text("[%s]" % part if index % 2 else part)
        for index, part in enumerate(parts))


def _row(cells):
    return " & ".join(cells) + r" \\"


def load_working_latex_template(template_id):
    if not isinstance(template_id, str) or not re.fullmatch(r"[a-z][a-z0-9-]{1,63}", template_id):
        raise ValueError("invalid LaTeX template ID")
    template = (_TEMPLATES / (template_id + ".tex")).read_text(encoding="utf-8")
    if template.count("@@TITLE@@") != 1 or template.count("@@CJK@@") != 1:
        raise ValueError("LaTeX template must contain a single TITLE and CJK marker")
    return template


def _table(caption, headers, rows, columns, acm=False, single_column=False):
    head = [r"\toprule", _row([_text(cell) for cell in headers]), r"\midrule"]
    if acm:
        tables = []
        environment = "table" if single_column else "table*"
        for offset in range(0, max(len(rows), 1), 12):
            chunk_caption = caption if not offset else caption + " (continued)"
            tables.extend([r"\begin{%s}[t]" % environment, r"\centering", r"\small",
                           r"\caption{%s}" % _text(chunk_caption)])
            if single_column:
                colspec = "@{}" + r">{\raggedright\arraybackslash}X" * len(headers) + "@{}"
                tables.append(r"\begin{tabularx}{\columnwidth}{%s}" % colspec)
            else:
                tables.append(r"\begin{tabular}{%s}" % columns)
            tables.extend(head + [_row(cells) for cells in rows[offset:offset + 12]])
            tables.extend([r"\bottomrule", r"\end{tabularx}" if single_column else r"\end{tabular}",
                           r"\end{%s}" % environment])
        return tables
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


def _result_figure(rq_id, rows, zh, acm=False):
    if not rows:
        return []
    scale = max(abs(row["mean"]) for row in rows) or 1
    line_width, label_width = (1.4, 2) if acm else (2.3, 3)
    lines = [r"\begin{figure}[htbp]", r"\centering", r"\begin{tikzpicture}",
             r"\draw[gray] (0,.3) -- (0,-%d);" % len(rows)]
    for index, row in enumerate(rows):
        width = line_width * (row["mean"] / scale)
        lines.extend([
            r"\fill[blue!45] (0,%.2f) rectangle (%.6f,%.2f);" % (-index - .2, width, -index + .2),
            r"\node[anchor=east,font=\small,align=right,text width=%gcm] at (-%.2f,%d) {%s};"
            % (label_width, line_width + .15, -index, _text(row["method"])),
            r"\node[anchor=west,font=\small] at (%.2f,%d) {%.6g};" % (line_width + .15, -index, row["mean"]),
        ])
    caption = rq_id + (" 的同条件代表性观测" if zh else " representative observations under matched conditions")
    return lines + [r"\end{tikzpicture}", r"\caption{%s}" % _text(caption), r"\end{figure}"]


def _answerability_needs_separate_table(table):
    """Grouped answerability rows carry evidence that a cell-only optimized table cannot express."""
    return any(key not in _ANSWERABILITY_CELL_FIELDS for key in (table.get("row_key") or []))


def _answerability_table(table, acm, single_column_layout=False):
    headers = tuple(_text(column["label"]) for column in table["columns"])
    rows = [[_text(row[column["key"]]) for column in table["columns"]] for row in table["rows"]]
    width = 0.92 / max(1, len(table["columns"]))
    columns = "".join("p{%.3f\\linewidth}" % width for _ in table["columns"])
    single_column = False
    if single_column_layout:
        from .paper_tables import _single_column_width
        single_column = _single_column_width(
            [column["label"] for column in table["columns"]],
            [{"values": [row[column["key"]] for column in table["columns"]]} for row in table["rows"]],
            sum(column["role"] == "dimension" for column in table["columns"]))
    return _table(table["caption"], headers, rows, columns, acm=acm, single_column=single_column)


def _with_float_layout(template):
    if _FLOAT_LAYOUT_MARKER in template:
        return template
    return template.replace(r"\begin{document}", _FLOAT_LAYOUT + "\n" + r"\begin{document}", 1)


def render_working_latex(paper):
    zh = paper["layout"]["language"] == "zh"
    refs = {item["reference_id"] for item in paper["references"]}
    slots = {slot["cell_id"]: slot for slot in paper["slots"]}
    notes = paper.get("result_notes", {})
    title = paper.get("title", "Research working draft")
    template_id = paper.get("latex_template")
    acm = bool(template_id)
    float_layout = (paper.get("asset_rendering") or {}).get("float_layout") == "v1"
    twocol_float_layout = float_layout and template_id == "twocol-review"
    display_tables = paper.get("display_tables", [])
    answerability_by_rq = {}
    for answerability in paper.get("answerability_tables", []):
        answerability_by_rq.setdefault(answerability["rq_id"], []).append(answerability)
    if display_tables:
        from .paper_tables import render_table_latex
    artifact_labels = {"TABLE-" + table["id"]: "tab:" + table["id"] for table in display_tables}
    artifact_labels["FIG-METHOD"] = "fig:FIG-METHOD"
    notice = [r"\noindent\textit{%s}\par" % ("未发表工作稿" if zh else "Unpublished working draft"), ""]
    if paper.get("fixture_mode"):
        notice.append(r"\noindent\textit{%s}\par" % ("测试资料" if zh else "Fixture material for testing"))
    if acm:
        template = paper.get("latex_template_source") or load_working_latex_template(template_id)
        if twocol_float_layout:
            template = _with_float_layout(template)
        lines = template.replace("@@TITLE@@", r"\title{%s}" % _text(title)).splitlines()
    else:
        lines = [r"\documentclass[UTF8,a4paper,11pt]{ctexart}" if zh else r"\documentclass[a4paper,11pt]{article}",
                 r"\usepackage[margin=2.2cm]{geometry}", r"\usepackage{booktabs,longtable,tikz}",
                 r"\title{%s}" % _text(title), r"\author{}", r"\date{}", r"\begin{document}", r"\maketitle"] + notice
    if (display_tables or any(figure.get("publication_asset") for figure in paper["figures"])
            or (twocol_float_layout and paper.get("answerability_tables"))):
        lines.insert(lines.index(r"\begin{document}"), r"\usepackage{graphicx,tabularx,array}")
    for section in paper["sections"]:
        sid = section["id"]
        if acm and sid in ("experiments", "discussion") and not twocol_float_layout:
            lines.append(r"\FloatBarrier")
        lines.append(r"\begin{abstract}" if sid == "abstract" else r"\section{%s}" % _text(section["title"]))
        if sid == "related_work" and paper.get("comparison_rows"):
            rows = [[r"\cite{%s}" % row["reference_id"] if row["reference_id"] else ("本文" if zh else "This work"),
                     _text(row["approach"]), _text(row["gap"])] for row in paper["comparison_rows"]]
            lines.extend(_table("相关工作与本文定位" if zh else "Comparison with related work",
                                ("工作", "方法", "动机") if zh else ("Work", "Approach", "Motivation"),
                                rows, r"p{.15\linewidth}p{.37\linewidth}p{.34\linewidth}", acm=acm))
        lines.extend([_prose(section["text"], refs, artifact_labels), ""])
        if sid in notes:
            lines.extend([_text(notes[sid]), ""])
        if sid == "abstract":
            lines.append(r"\end{abstract}")
            if acm:
                lines.extend([r"\maketitle"] + notice)
        if sid == "introduction" and paper.get("contributions"):
            lines.append(r"\begin{enumerate}")
            lines.extend(r"\item " + _prose(item, refs) for item in paper["contributions"])
            lines.append(r"\end{enumerate}")
        if sid == "method":
            for figure in paper["figures"]:
                if figure["kind"] == "schematic":
                    if figure.get("publication_asset"):
                        single = any(row.get("artifact") == figure["figure_id"] and row.get("width") == "single"
                                     for row in paper.get("artifact_plan", []))
                        environment, width = ("figure", r"\linewidth") if single else ("figure*", r"\textwidth")
                        lines.extend([r"\begin{%s}[t]" % environment, r"\centering",
                                      r"\includegraphics[width=%s]{%s.pdf}" % (width, figure["figure_id"]),
                                      r"\caption{%s}" % _text(figure["caption"]),
                                      r"\label{fig:%s}" % figure["figure_id"], r"\end{%s}" % environment])
                    else:
                        method = _method_figure(figure, zh)
                        if method:
                            method.insert(-1, r"\label{fig:FIG-METHOD}")
                        lines.extend(method)
        if sid == "experiments":
            settings = paper.get("experiment_settings")
            if settings:
                title = "实验设定" if zh else "Experiment settings"
                seeds = ", ".join(map(str, settings["seeds"]))
                timing = ("随机种子 %s；运行预算 %d 秒。" if zh else "Seeds %s. Runtime budget %d s.")
                lines.extend([_text(timing % (seeds, settings["budget_seconds"])), ""])
                rows = []
                for design in settings["rq_designs"]:
                    cells = [design["rq_id"], ", ".join(design["methods"]), ", ".join(design["datasets"]),
                             ", ".join(design["conditions"]) + " / " + ", ".join(design["splits"]),
                             ", ".join(metric["id"] + " (" + metric["unit"] + ")" for metric in design["metrics"])]
                    rows.append(list(map(_text, cells)))
                lines.extend(_table(title, ("RQ", "方法", "数据集", "条件 / 切分", "指标") if zh
                                    else ("RQ", "Methods", "Datasets", "Conditions / splits", "Metrics"),
                                    rows, r"p{.14\linewidth}p{.24\linewidth}p{.16\linewidth}p{.15\linewidth}p{.19\linewidth}", acm=acm))
            for table in paper["tables"]:
                rq = table["rq_id"]
                detail = paper.get("rq_details", {}).get(rq)
                if detail:
                    lines.extend([r"\subsection{%s}" % _text(rq + " " + detail["question"]), _text(detail["rationale"]), ""])
                rows = []
                for cell_id in table["cell_ids"]:
                    slot = slots[cell_id]
                    placeholder = "xxx"
                    if acm and "display" not in slot:
                        lines.append("% Result slot: " + slot["cell_id"])
                    rows.append([_text(slot["dataset"] + " / " + slot["condition"] + " / " + slot["split_id"]),
                                 _text(slot["method"]), _text(slot["metric"] + " (" + slot["unit"] + ")"),
                                 _text(slot.get("display", placeholder))])
                styled = [item for item in display_tables if item["rq_id"] == rq]
                answerability = answerability_by_rq.get(rq, []) if float_layout else []
                if styled:
                    lines.extend(render_table_latex(item, float_layout=float_layout) for item in styled)
                    for item in answerability:
                        if _answerability_needs_separate_table(item):
                            lines.extend(_answerability_table(item, acm, twocol_float_layout))
                elif answerability:
                    for item in answerability:
                        lines.extend(_answerability_table(item, acm, twocol_float_layout))
                else:
                    lines.extend(_table(table.get("caption") or rq, ("数据 / 条件 / 切分", "方法", "指标", "均值与标准差") if zh
                                        else ("Dataset / condition / split", "Method", "Metric", "Mean and SD"),
                                        rows, r"p{.27\linewidth}p{.2\linewidth}p{.18\linewidth}p{.22\linewidth}", acm=acm))
                if rq in notes:
                    lines.extend([_text(notes[rq]), ""])
                lines.extend(_result_figure(rq, paper.get("latex_plot_groups", {}).get(rq), zh, acm=acm))
                if any(figure.get("rq_id") == rq and figure["kind"] == "result_placeholder" for figure in paper["figures"]):
                    lines.append(r"\noindent\fbox{%s}\par" % _text(rq + (" 结果图占位" if zh else " result-figure placeholder")))
            if not float_layout:
                for table in paper.get("answerability_tables", []):
                    lines.extend(_answerability_table(table, acm))
    if paper["references"]:
        if twocol_float_layout:
            lines.append(r"\FloatBarrier")
        lines.append(r"\begin{thebibliography}{99}")
        for item in paper["references"]:
            lines.append(r"\bibitem{%s} %s. %s." % (item["reference_id"], _text(item["title"]), _text(item["paper_id"])))
        lines.append(r"\end{thebibliography}")
    source = "\n".join(lines + [r"\end{document}", ""])
    if acm:
        source = source.replace("@@CJK@@\n", _CJK + "\n" if re.search(r"[\u3400-\u9fff]", source) else "", 1)
    return source
