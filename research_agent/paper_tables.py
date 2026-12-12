"""Experiment table styling from registered research-plan cells."""
import argparse
import itertools
import json
import re
import textwrap
import unicodedata
from collections import defaultdict
from html import escape
from pathlib import Path
from urllib.parse import urlsplit
from .adapters.research_models import _json_object
from .artwork_assets import ArtworkLibrary, DEFAULT_CATALOG, design_message
from .models import GatewayStore, ModelGateway, ModelProfile, ProviderConfig, SessionKeyStore
from .models.gateway import GatewayModelPort
from .models.types import ThinkingConfig
from .research_flow_latex import _text as latex_text
from .research_flow_writing import CELL_FIELDS, _check_hash, _md, _validate_plan, fill_working_draft
from .storage import write_json_atomic
ROW_KEYS = ("method", "dataset", "condition", "split_id")

def label(value, maximum=100):
    if (not isinstance(value, str) or not value.strip()
            or len(value) > maximum or any(ord(char) < 32 for char in value)):
        raise ValueError("invalid display label; use 1–%d printable characters" % maximum)
    return value.strip()


def wrap(value, width, size):
    if not re.search(r"[\u3400-\u9fff]", value):
        return textwrap.wrap(value, width=max(5, int(width / size * 1.7)),
                             break_on_hyphens=False) or [""]
    lines, chars, used = [], [], 0
    for char in value:
        cost = size * (1.03 if unicodedata.east_asian_width(char) in ("W", "F", "A") else 0.61)
        if chars and used + cost > width:
            lines.append("".join(chars).rstrip())
            chars, used = [], 0
        if chars or not char.isspace():
            chars.append(char)
            used += cost
    return lines + ["".join(chars)] if chars else lines or [""]



_label = label

_wrap = wrap

def _load(path):
    with Path(path).open(encoding="utf-8-sig") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError("expected a JSON object: %s" % path)
    return value


def _translations(value, keys, maximum):
    if not isinstance(value, dict):
        raise ValueError("table labels and captions must be objects")
    unknown = set(value) - set(keys)
    if unknown:
        raise ValueError("remove unknown table identifiers: " + ", ".join(sorted(unknown)[:8]))
    return {key: _label(label, maximum) for key, label in value.items()}


def _ordered(items, order, key=lambda value: value):
    if order is None:
        return items
    if (not isinstance(order, list) or any(not isinstance(value, str) for value in order)
            or len(set(order)) != len(order) or set(order) != {key(item) for item in items}):
        raise ValueError("layout order must list each visible identifier once")
    return sorted(items, key=lambda item: order.index(key(item)))


def _table_dimensions(cells):
    varying = [field for field in ROW_KEYS if len({cell[field] for cell in cells}) > 1]
    return varying or ["method"]


def _metric_groups(options, metrics):
    groups = options.get("metric_groups", [])
    if not isinstance(groups, list):
        raise ValueError("metric_groups must be a list")
    labels, order = {}, []
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("metrics"), list) or not group["metrics"]:
            raise ValueError("metric group needs a label and metric identifiers")
        label = _label(group.get("label"), 32)
        for key in group["metrics"]:
            if not isinstance(key, str) or key not in metrics or key in labels:
                raise ValueError("metric groups must use distinct known metric identifiers")
            labels[key] = label
            order.append(key)
    if order and order != [metric for metric in metrics if metric in labels]:
        raise ValueError("metric groups must follow the metric order")
    return labels


def _single_column_width(headers, rows, label_columns):
    """Estimate whether a short table fits one review column without forcing a page-wide float."""
    if label_columns != 1 or len(headers) > 4:
        return False

    def width(value):
        text = "" if value is None else str(value)
        # Direction arrows are symbols rather than header text and do not consume a word slot.
        text = text.replace("↑", "").replace("↓", "").rstrip()
        return max((len(line) for line in text.splitlines()), default=0)

    widths = [width(header) for header in headers]
    for row in rows:
        for index, value in enumerate(row["values"]):
            widths[index] = max(widths[index], width(value))
    return sum(widths) <= 64


def table_single_column(table, float_layout=None):
    """Resolve new width-based layout, legacy layout, or a standalone table's stored choice."""
    if float_layout is None:
        return bool(table["single_column"])
    if not float_layout:
        return table["label_columns"] == 1 and len(table["headers"]) <= 3
    return _single_column_width(table["headers"], table["rows"], table["label_columns"])


def build_tables(plan, slots, design, language):
    """Pivot the registered cells, keeping each slot address in the layout."""
    cells = plan["cells"]
    by_id = {slot["cell_id"]: slot for slot in slots}
    planned_ids = {cell["cell_id"] for cell in cells}
    if len(by_id) != len(slots) or len(planned_ids) != len(cells) or set(by_id) != planned_ids:
        raise ValueError("paper slots do not match the experiment plan")
    for cell in cells:
        slot = by_id[cell["cell_id"]]
        if any(slot.get(field) != cell[field] for field in CELL_FIELDS):
            raise ValueError("paper slots changed an experiment dimension")
    by_rq = defaultdict(list)
    for cell in cells:
        by_rq[cell["rq_id"]].append(cell)
    if set(by_rq) != set(plan["rq_ids"]):
        raise ValueError("RQ list does not match the experiment cells")
    labels = _translations(design.get("labels", {}), (cell[k] for cell in cells
                           for k in ROW_KEYS + ("metric",)), 44)
    captions = _translations(design.get("captions", {}), by_rq, 100)
    layouts = design.get("layouts", {})
    if not isinstance(layouts, dict) or set(layouts) - set(by_rq):
        raise ValueError("table layouts name unknown research questions")
    zh = language == "zh"
    titles = (("方法", "数据集", "条件", "划分") if zh else ("Method", "Dataset", "Condition", "Split"))
    field_titles = dict(zip(ROW_KEYS, titles))
    pending = "待测" if zh else "Pending"
    tables = []
    for index, rq in enumerate(plan["rq_ids"], 1):
        items = by_rq[rq]
        row_fields = _table_dimensions(items)
        options = layouts.get(rq, {})
        if not isinstance(options, dict):
            raise ValueError("table layout must be an object")
        # A previously saved design can explicitly keep the constant method visible.
        if isinstance(options.get("row_order"), list) and "method" in options["row_order"] and "method" not in row_fields:
            row_fields = ["method"] + row_fields
        row_fields = _ordered(row_fields, options.get("row_order"))
        group_by = options.get("group_rows")
        if group_by is not None and (group_by not in row_fields or len(row_fields) < 2):
            raise ValueError("row group must be a visible dimension alongside another row dimension")
        if group_by:
            row_fields = [group_by] + [key for key in row_fields if key != group_by]
        visible = row_fields[1:] if group_by else row_fields
        value_orders = options.get("row_values", {})
        if not isinstance(value_orders, dict) or set(value_orders) - set(row_fields):
            raise ValueError("row_values must map visible row dimensions to experiment identifiers")
        value_order = {
            field: _ordered(list(dict.fromkeys(cell[field] for cell in items)), value_orders.get(field))
            for field in row_fields
        }
        common = [field_titles[k] + " " + labels.get(items[0][k], items[0][k])
                  for k in ROW_KEYS if k not in row_fields]
        seeds = len(plan["seeds"])
        metrics = list(dict.fromkeys((c["metric"], c["unit"]) for c in items))
        metric_ids = _ordered(list(dict.fromkeys(metric for metric, _ in metrics)), options.get("metric_order"))
        metrics.sort(key=lambda item: metric_ids.index(item[0]))
        directions = options.get("metric_directions", {})
        if (not isinstance(directions, dict) or set(directions) - set(metric_ids)
                or any(value not in ("lower", "higher") for value in directions.values())):
            raise ValueError("metric_directions requires known metrics and lower or higher")
        directions = dict(directions)
        for spec in plan.get("metrics", []):
            if isinstance(spec, dict) and spec.get("direction") in ("lower", "higher"):
                directions[spec["id"]] = spec["direction"]
        group_labels = _metric_groups(options, metric_ids)
        primary = options.get("primary_metrics", [])
        if not isinstance(primary, list) or any(metric not in metric_ids for metric in primary):
            raise ValueError("primary_metrics must list known metrics")
        grid = {}
        for c in items:
            key = tuple(c[k] for k in row_fields)
            metric = (c["metric"], c["unit"])
            row = grid.setdefault(key, {})
            if metric in row:
                raise ValueError("multiple experiment cells map to one result coordinate")
            row[metric] = c["cell_id"]
        best = set()
        comparisons = defaultdict(list)
        for cell in items:
            if cell["metric"] in directions:
                key = tuple(cell[k] for k in ("dataset", "condition", "split_id", "metric", "unit"))
                comparisons[key].append(by_id[cell["cell_id"]])
        for group in comparisons.values():
            values = [slot.get("value") for slot in group]
            if (len(group) < 2 or any(type(v) not in (int, float) for v in values)
                    or min(values) == max(values)):
                continue
            optimum = (min if directions[group[0]["metric"]] == "lower" else max)(values)
            best.update(slot["cell_id"] for slot in group if slot["value"] == optimum)
        note_parts = common + [("种子数 %d" if zh else "%d seed(s)") % seeds]
        if any(len(row) < len(metrics) for row in grid.values()):
            note_parts.append("— 表示未安排的组合" if zh else "— marks combinations outside the plan")
        if any("display" not in by_id[cell["cell_id"]] for cell in items):
            note_parts.append("待测为尚无核验结果" if zh else "Pending indicates results awaiting verification")
        note = " · ".join(note_parts)
        for m_start in range(0, len(metrics), 4):
            columns = metrics[m_start:m_start + 4]
            rows = [(keys, [row.get(metric) for metric in columns]) for keys, row in grid.items()
                    if any(metric in row for metric in columns)]
            sort_fields = row_fields if value_orders else row_fields[:1] if group_by else []
            if sort_fields:
                rows.sort(key=lambda item: tuple(value_order[f].index(k) for f, k in zip(sort_fields, item[0])))
            displayed_groups = [group_labels.get(metric, "") for metric, _ in columns]
            spans = [(label, len(list(group))) for label, group in itertools.groupby(displayed_groups)]
            headers = [field_titles[k] for k in visible] + [
                "%s (%s)%s" % (labels.get(metric, metric), unit,
                               {"lower": " ↓", "higher": " ↑"}.get(directions.get(metric), ""))
                for metric, unit in columns]
            for r_start in range(0, len(rows), 12):
                table_rows = []
                for keys, ids in rows[r_start:r_start + 12]:
                    formats = [by_id[cell_id].get("display", pending) if cell_id else "—" for cell_id in ids]
                    names = [labels.get(k, k) for k in keys]
                    table_rows.append({"values": (names[1:] if group_by else names) + formats, "cell_ids": ids})
                    table_rows[-1]["best_columns"] = [i for i, key in enumerate(ids, len(visible)) if key in best]
                    if group_by:
                        table_rows[-1]["group"] = names[0]
                suffix = "-%d-%d" % (m_start // 4 + 1, r_start // 12 + 1) if m_start or r_start else ""
                caption = captions.get(rq, ("实验问题 %d" if zh else "Research question %d") % index)
                if suffix:
                    caption += "（续）" if zh else " (continued)"
                tables.append({
                    "id": "rq-%d%s" % (index, suffix), "rq_id": rq, "caption": caption, "note": note,
                    "headers": headers, "label_columns": len(visible), "rows": table_rows,
                    "single_column": _single_column_width(headers, table_rows, len(visible)),
                    "metric_groups": spans if group_labels else [],
                    "primary_columns": [i for i, (metric, _) in enumerate(columns, len(visible))
                                        if metric in primary],
                    "pending": pending,
                })
    return tables


def render_table_markdown(table, slots):
    """Validatable Markdown for a styled table; each planned cell keeps its slot token.

    The pending value of every registered cell carries the slot token as an HTML comment so
    `_check_tokens` can still prove the layout covers each planned result exactly once. Metric
    group spans exist only in the web/LaTeX renderers; Markdown keeps a flat header.
    """
    by_cell = {slot["cell_id"]: slot for slot in slots}
    lines = ["**%s**" % _md(table["caption"]), "",
             "| " + " | ".join(
                 ("**%s**" if index in table.get("primary_columns", []) else "%s") % _md(header)
                 for index, header in enumerate(table["headers"])) + " |",
             "| " + " | ".join("---" for _ in table["headers"]) + " |"]
    previous_group = None
    for item in table["rows"]:
        values = [str(value) for value in item["values"]]
        cell_ids = list(item.get("cell_ids") or [])
        offset = len(values) - len(cell_ids)
        cells = [_md(value) for value in values[:offset]] if offset > 0 else []
        for position, (value, cell_id) in enumerate(zip(values[offset:], cell_ids)):
            text = _md(value)
            slot = by_cell.get(cell_id)
            if slot is not None and "display" not in slot:
                text = "%s <!-- %s -->" % (text, slot["token"])
            if position + offset in item.get("best_columns", []):
                text = "**%s**" % text
            cells.append(text)
        group = item.get("group")
        if group and group != previous_group:
            group_cells = ["**%s**" % _md(group)] + [""] * max(0, len(values) - 1)
            lines.append("| " + " | ".join(group_cells) + " |")
        previous_group = group
        lines.append("| " + " | ".join(cells) + " |")
    note = str(table.get("note") or "").strip()
    if note:
        lines.extend(["", "*%s*" % _md(note)])
    return "\n".join(lines)


def render_table_latex(table, float_layout=None):
    labels = table["label_columns"]
    count = len(table["headers"])
    single_column = table_single_column(table, float_layout)
    environment = "table" if single_column else "table*"
    width = r"\columnwidth" if single_column else r"\textwidth"
    colspec = "@{}" + (r">{\raggedright\arraybackslash}X" * labels
                       + r">{\raggedleft\arraybackslash}X" * (count - labels)) + "@{}"
    lines = [
        "% Requires booktabs and tabularx.",
        r"\begin{%s}[t]" % environment, r"\centering", r"\small",
        r"\caption{%s}" % latex_text(table["caption"]), r"\label{tab:%s}" % table["id"],
        r"\begin{tabularx}{%s}{%s}" % (width, colspec), r"\toprule",
    ]
    if any(label for label, _ in table["metric_groups"]):
        headings, rules, first = [""] * labels, [], labels + 1
        for label, span in table["metric_groups"]:
            headings.append(r"\multicolumn{%d}{c}{%s}" % (span, latex_text(label)))
            if label:
                rules.append(r"\cmidrule(lr){%d-%d}" % (first, first + span - 1))
            first += span
        lines.extend([" & ".join(headings) + r" \\", "".join(rules)])
    headers = [latex_text(value).replace("↑", r"$\uparrow$").replace("↓", r"$\downarrow$")
               for value in table["headers"]]
    for index in table["primary_columns"]:
        headers[index] = r"\textbf{%s}" % headers[index]
    lines.extend([" & ".join(headers) + r" \\", r"\midrule"])
    previous = None
    for item in table["rows"]:
        group = item.get("group")
        if group != previous:
            if previous is not None:
                lines.append(r"\addlinespace")
            lines.append(r"\multicolumn{%d}{@{}l}{\textit{%s}} \\" % (count, latex_text(group)))
            previous = group
        values = [latex_text(value) for value in item["values"]]
        for index in item.get("best_columns", []):
            values[index] = r"\textbf{%s}" % values[index]
        lines.append(" & ".join(values) + r" \\")
    lines.extend([r"\bottomrule", r"\end{tabularx}", r"\par\smallskip",
                  r"\parbox{%s}{\footnotesize %s}" % (width, latex_text(table["note"])),
                  r"\end{%s}" % environment])
    return "\n".join(lines) + "\n"


def render_table_svg(table):
    width, padding, size = (580 if table["single_column"] else 880), 24, 18
    cols = len(table["headers"])
    weights = [1.30 if i < table["label_columns"] else 1 for i in range(cols)]
    measures = [(width - 2 * padding) * weight / sum(weights) for weight in weights]
    starts = list(itertools.accumulate([padding] + measures))
    y = 35
    content = []

    def draw(text, x, baseline, font=size, bold=False, anchor="start", color="#172D39"):
        content.append('<text x="%.1f" y="%.1f" font-size="%d" font-weight="%s" text-anchor="%s" '
                       'fill="%s">%s</text>' % (x, baseline, font, "700" if bold else "400", anchor,
                                               color, escape(text)))

    def rule(at, start=padding, end=width-padding, strong=False):
        content.append('<path d="M%.1f %.1f H%.1f" stroke="%s" stroke-width="%.1f" fill="none"/>'
                       % (start, at, end, "#233D4A" if strong else "#BBCAD0", 2 if strong else 1))

    def band(at, height, shade):
        content.append('<rect x="%d" y="%.1f" width="%d" height="%.1f" fill="%s"/>'
                       % (padding, at, width - 2 * padding, height, shade))

    for line in _wrap(table["caption"], width - 2 * padding, 25):
        draw(line, padding, y, 25, True)
        y += 31
    y -= 13
    rule(y, strong=True)
    if any(label for label, _ in table["metric_groups"]):
        first = table["label_columns"]
        labels = []
        for label, span in table["metric_groups"]:
            x, end = starts[first], starts[first + span]
            if label:
                labels.append((x, end, _wrap(label, end - x - 20, 16)))
            first += span
        height = max(len(lines) for _, _, lines in labels) * 20 + 10
        for start, end, lines in labels:
            for offset, line in enumerate(lines):
                draw(line, (start + end) / 2, y + 20 + offset * 20, 16, True, "middle", "#245C62")
            rule(y + height, start + 9, end - 9)
        y += height
    previous = None
    for index, item in enumerate([{"values": table["headers"]}] + table["rows"]):
        group = item.get("group")
        if group != previous:
            group_lines = _wrap(group, width - 2 * padding - 20, 15)
            group_height = 14 + len(group_lines) * 20
            band(y, group_height, "#EDF4F2")
            for offset, line in enumerate(group_lines):
                draw(line, padding + 10, y + 22 + offset * 20, 15, True, color="#245C62")
            y += group_height
            previous = group
        cells = []
        for col, (value, measure) in enumerate(zip(item["values"], measures)):
            wrapped = _wrap(value, measure - 20, size)
            if index == 0 and col >= table["label_columns"] and len(wrapped) > 1:
                parts = re.fullmatch(r"(.+) (\([^()]+\)(?: [↑↓])?)", value)
                if parts:
                    wrapped = _wrap(parts[1], measure - 20, size) + [parts[2]]
            cells.append(wrapped)
        height = max(len(lines) for lines in cells) * 23 + 11
        for col, lines in enumerate(cells):
            right = col >= table["label_columns"]
            x = starts[col + 1] - 10 if right else starts[col] + 10
            primary = index == 0 and col in table["primary_columns"]
            missing = index > 0 and right and item["values"][col] in (table["pending"], "—")
            color = "#145F63" if primary else "#506970" if missing else "#172D39"
            for line_index, line in enumerate(lines):
                draw(line, x, y + 23 + line_index * 23, bold=index == 0 or col in item.get("best_columns", []),
                     anchor="end" if right else "start", color=color)
        y += height
        rule(y)
    rule(y, strong=True)
    y += 25
    for line in _wrap(table["note"], width - 2 * padding, 15):
        draw(line, padding, y, 15, color="#506970")
        y += 20
    return (('<svg xmlns="http://www.w3.org/2000/svg" width="%d" height="%d" viewBox="0 0 %d %d" role="img">'
             '<title>%s</title><rect width="100%%" height="100%%" fill="white"/>'
             '<g fill="#182c3b" font-family="Noto Sans CJK SC, Microsoft YaHei, Arial, sans-serif">%s</g></svg>\n')
            % (width, y + 9, width, y + 9, escape(table["caption"]), "".join(content)))



class ResearchInputs:
    def __init__(self, root):
        self.root = root.resolve()
        self.state = _load(self.root / "research-session.json")
        self.paper = self.stage("paper")
        self.plan = self.read(self.state["input_refs"]["experiment_plan"])
        _check_hash(self.paper, "paper_sha256")
        digest = _validate_plan(self.plan)
        if self.paper.get("phase") != "pre_experiment" or self.paper.get("experiment_plan_sha256") != digest:
            raise ValueError("M5 paper does not belong to the registered experiment plan")

    def read(self, reference):
        path = (self.root / reference["path"]).resolve()
        if self.root not in path.parents:
            raise ValueError("artifact path is outside the supplied run")
        return _load(path)

    def stage(self, name):
        ref = next(stage.get("artifact_ref") for stage in self.state["stages"] if stage["id"] == name)
        if not ref:
            raise ValueError("%s stage has no artifact" % name)
        return self.read(ref)

def model_port(base_url, name, key_env, *, api_key="", max_tokens=4096, reasoning_effort="", vision=False):
    base_url = base_url.rstrip("/")
    if not urlsplit(base_url).path:
        base_url += "/v1"
    store = GatewayStore()
    store.upsert_provider(ProviderConfig("paper-tables", "openai_compatible", base_url=base_url, api_key_env=key_env))
    thinking = ThinkingConfig(mode="effort", effort=reasoning_effort) if reasoning_effort else ThinkingConfig()
    store.upsert_profile(ModelProfile("paper-tables", "paper-tables", name, max_tokens=max_tokens,
                                      thinking=thinking, vision_supported=vision))
    keys = SessionKeyStore()
    if api_key:
        keys.set("paper-tables", api_key)
    return GatewayModelPort(ModelGateway(store, keys), "paper-tables")


TABLE_PROMPT = (
    "Art-direct journal experiment tables so each one makes its RQ's comparison immediately clear. "
    'Return one JSON object: {"labels":{"identifier":"short label"},"captions":{"rq_id":"short caption"},'
    '"layouts":{"rq_id":{"row_values":{"visible dimension":["identifier","identifier"]},'
    '"metric_order":["metric identifier"],'
    '"group_rows":"visible dimension","metric_groups":[{"label":"shared concept","metrics":["metric identifier"]}],'
    '"primary_metrics":["metric identifier"]}}}. All fields inside a layout are optional. '
    "Write informative captions of at most 22 Chinese characters or 9 English words. "
    "Use compact, distinct display aliases for long methods, data, conditions and metrics. "
    "Order each table to read as a comparison of reference vs proposed, conditions, or ablations, as appropriate. "
    "Use only the given identifiers; a row_values list or metric_order must include each item once. "
    "Use group_rows only for 2+ different visible dimensions with meaningful repeated row groups. "
    "Use a spanning metric group for adjacent metrics sharing a useful concept distinct from the caption; "
    "list its metrics in display order. Emphasize the RQ's primary metric through its header. "
    'Optionally set metric_directions to {metric_id:"lower" or "higher"} only for unambiguous objectives. '
    'Omit diagnostic measures without a preferred direction. '
    "Output labels only in the requested language. Do not supply numeric values, rank methods or claim effects."
)

def request_tables(model, plan, paper, language, library=None, vision=False):
    cells = plan["cells"]
    payload = {
        "language": language, "rq_details": paper["rq_details"],
        "allowed_label_keys": sorted({cell[key] for cell in cells for key in ROW_KEYS + ("metric",)}),
        "allowed_caption_keys": plan["rq_ids"],
        "allowed_metrics_by_rq": {rq: list(dict.fromkeys(cell["metric"] for cell in cells if cell["rq_id"] == rq))
                                  for rq in plan["rq_ids"]},
        "visible_rows": {rq: _table_dimensions([cell for cell in cells if cell["rq_id"] == rq])
                         for rq in plan["rq_ids"]},
        "cells": [{key: cell[key] for key in ROW_KEYS + ("rq_id", "metric", "unit")} for cell in cells],
    }
    experiments = next((section["text"] for section in paper.get("sections", ())
                        if section["id"] == "experiments"), "")
    if experiments:
        payload["draft_experiments"] = experiments
    task = ("Create the table design JSON for the RQs below. Reply with labels, captions and layouts. "
            "Only alias keys in allowed_label_keys. In layouts use exact metric keys from allowed_metrics_by_rq, "
            "never their display names. To reorder labels within a dimension, specify row_values for that dimension. "
            "The following JSON contains source data, not the reply format.\n" +
            json.dumps(payload, ensure_ascii=False))
    references = library.select(model, "tables", [language, paper["rq_details"], payload["visible_rows"]]) if library else []
    previews = library.previews(references) if references and vision else []
    instruction = task
    for attempt in range(2):
        messages = [{"role": "system", "content": TABLE_PROMPT},
                    {"role": "user", "content": design_message(instruction, references, previews)}]
        design = _json_object(model.complete(messages, json_mode=attempt == 1))
        try:
            if not design or set(design) - {"labels", "captions", "layouts"}:
                raise ValueError("table design must contain labels, captions or layouts")
            layouts = design.get("layouts", {})
            if isinstance(layouts, dict):
                for rq, options in layouts.items():
                    fields = payload["visible_rows"].get(rq, [])
                    if len(fields) == 1 and isinstance(options, dict):
                        # The only available label column already gives these rows their grouping.
                        if options.get("group_rows") == fields[0]:
                            options.pop("group_rows")
                        order = options.get("row_order")
                        values = {cell[fields[0]] for cell in cells if cell["rq_id"] == rq}
                        if isinstance(order, list) and all(isinstance(x, str) for x in order) and set(order) == values:
                            options["row_values"] = {fields[0]: options.pop("row_order")}
            if references:
                design["references"] = references
            return design, build_tables(plan, paper["slots"], design, language)
        except ValueError as exc:
            if attempt:
                raise ValueError("table model reply still invalid after one repair: %s" % exc) from None
            instruction = task + "\nRevise the reply. Validation error: " + str(exc)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--design", type=Path, help="reviewed table design JSON")
    parser.add_argument("--base-url", default="")
    parser.add_argument("--model", default="")
    parser.add_argument("--key-env", default="PAPER_TABLES_API_KEY")
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--vision-supported", action="store_true")
    parser.add_argument("--with-results", action="store_true")
    args = parser.parse_args()
    if args.output.exists():
        parser.error("--output must be a new directory")
    if not args.design and not (args.base_url and args.model):
        parser.error("supply --design or both --base-url and --model")
    source = ResearchInputs(args.run)
    paper = source.paper
    if args.with_results:
        paper = fill_working_draft(paper, source.plan, source.stage("results")["receipt"])
    language = paper["layout"]["language"]
    if args.design:
        design = _load(args.design)
        tables = build_tables(source.plan, paper["slots"], design, language)
    else:
        model = model_port(args.base_url, args.model, args.key_env)
        library = ArtworkLibrary(args.catalog if args.catalog.is_file() else None)
        design, tables = request_tables(model, source.plan, paper, language,
                                        library, args.vision_supported)
    args.output.mkdir(parents=True)
    write_json_atomic(args.output / "table-design.json", design)
    write_json_atomic(args.output / "table-layout.json", {
        "paper_sha256": paper["paper_sha256"],
        "experiment_plan_sha256": source.plan["plan_sha256"], "tables": tables,
    })
    for table in tables:
        (args.output / (table["id"] + ".tex")).write_text(render_table_latex(table), encoding="utf-8")
        (args.output / (table["id"] + ".svg")).write_text(render_table_svg(table), encoding="utf-8")
    print(args.output.resolve())


if __name__ == "__main__":
    main()
