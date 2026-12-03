"""Load the declarative paper organization templates used by the writer."""

import json
from pathlib import Path
from typing import Any, Dict

_TEMPLATE_PATH = Path(__file__).resolve().parents[1] / "modules" / "writing" / "paper-templates.json"


def paper_template(article_type: str) -> Dict[str, Any]:
    profile = "empirical" if article_type == "reproduction" else "review"
    payload = json.loads(_TEMPLATE_PATH.read_text(encoding="utf-8"))
    if payload.get("schema_version") != "paper-template-0.1":
        raise ValueError("unsupported paper template schema")
    templates = payload.get("profiles") or {}
    template = templates.get(profile)
    if not isinstance(template, dict) or not template.get("section_order"):
        raise ValueError("paper template profile is incomplete: %s" % profile)
    return json.loads(json.dumps(template, ensure_ascii=False))


def render_template_contract(template: Dict[str, Any]) -> str:
    lines = ["论文组织模板（必须遵循其论证顺序；模板只规定结构，不提供任何事实或数字）:"]
    lines.append("- 章节顺序: " + " → ".join(template.get("section_order") or []))
    lines.append("- 摘要写作链:")
    for index, move in enumerate(template.get("abstract_moves") or [], 1):
        lines.append("  %d. %s" % (index, move))
    lines.append("- 章节论证任务:")
    for section, moves in (template.get("section_moves") or {}).items():
        lines.append("  * %s: %s" % (section, "；".join(moves or [])))
    table = template.get("comparison_table") or {}
    if table.get("required"):
        lines.append(
            "- %s必须包含对比表，列: %s；表后由差距导出动机。"
            % (table.get("placement") or "相关工作", " / ".join(table.get("columns") or []))
        )
    order = template.get("experiment_design_order") or []
    if order:
        lines.append("- 实验设计展开顺序: " + " → ".join(order))
    return "\n".join(lines)
