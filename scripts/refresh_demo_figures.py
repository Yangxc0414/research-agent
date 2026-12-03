"""Regenerate the demo module-graph SVGs from the current figure module.

The demo pages embed `figure.svg`; it used to be a checked-in artifact with no
reproducible source. This script rebuilds both variants from the same scene
builder the S6 module uses, so legibility fixes made in `modules/figure.py`
reach the demo instead of being overwritten by a later regeneration.

Run from anywhere:
    python scripts/refresh_demo_figures.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research_agent.adapters.astradraw_renderer import render_figure_svg  # noqa: E402
from research_agent.adapters.svg_audit import audit_svg  # noqa: E402
from research_agent.contracts import FigureEdge, FigureNode  # noqa: E402
from research_agent.modules.figure import FigureAgent, FigureRequest  # noqa: E402
from research_agent.specs import SpecStore  # noqa: E402

TITLE = "研究运行时：从证据到稿件"
DESCRIPTION = "模块关系示意图；不是实验结果"


def build_svg(span_count, run_id):
    agent = FigureAgent(SpecStore(ROOT / "modules").load("figure"))
    nodes = [
        FigureNode("lit", "文献调研\n%s spans" % span_count, "literature", 0),
        FigureNode("idea", "假设收敛\n3 candidates", "idea", 1),
        FigureNode("design", "实验设计\nneeds_human", "experiment", 2),
        FigureNode("figure", "科研绘图\nSVG + manifest", "figure", 3),
        FigureNode("paper", "论文契约\nslots pending", "paper", 4),
    ]
    edges = [
        FigureEdge("lit", "idea", "spans"),
        FigureEdge("idea", "design", "G1"),
        FigureEdge("design", "figure", "schematic"),
        FigureEdge("figure", "paper", "figure_ref"),
    ]
    request = FigureRequest(
        title=TITLE, description=DESCRIPTION, nodes=nodes, edges=edges,
        run_id=run_id, evidence_refs=[],
    )
    scene = agent.build_scene(request)
    provenance = {
        "generator": "research_agent.figure",
        "spec_version": agent.spec.version,
        "astradraw_source": "research_agent/vendor/astradraw",
        "style": request.style,
        "evidence_refs": [],
        "schematic": True,
    }
    svg, audit = render_figure_svg(scene, TITLE, DESCRIPTION, provenance)
    if not audit.get("ok"):
        raise SystemExit("figure audit failed: %s" % audit.get("errors"))
    return svg + "\n"


def main():
    variants = (
        ("demo/run", "6198", "FIG-DEMO-RUN"),
        ("demo/run-frontier", "15045", "FIG-DEMO-FRONTIER"),
    )
    for relative, spans, run_id in variants:
        content = build_svg(spans, run_id)
        for base in (ROOT / relative, ROOT / "site" / relative):
            if not base.is_dir():
                continue
            target = base / "figure.svg"
            target.write_text(content, encoding="utf-8")
            print("wrote", target.relative_to(ROOT))


if __name__ == "__main__":
    main()
