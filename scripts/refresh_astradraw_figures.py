"""Re-render the checked-in AstraDraw figures with the shared legibility pass.

The SVG previews in `figures/` used to be raw `render_svg` output. Re-running
them through `research_agent.adapters.astradraw_renderer` applies the same
centring / font-floor rules as the runtime and adds title/desc/provenance.
PPTX/PDF/PNG stay as they are: those are exported from the editable slides.

    python scripts/refresh_astradraw_figures.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from research_agent.adapters.astradraw_renderer import render_figure_svg  # noqa: E402

FIGURES = (
    ("fig1-survey-framework", "科学智能体研究框架（演示版）",
     "任务能力 × 系统组织 × 基础设施 × 演化主线 × 优先方向；代表系统为示例，非穷举或性能排序"),
    ("fig1-survey-framework-print", "科学智能体研究框架（期刊印刷版）",
     "按 17 cm 通栏设计的期刊版研究框架；代表系统为示例，非穷举或性能排序"),
    ("fig2-calm-method", "CALM 方法框架",
     "失败归因流程示意：双源候选 → 证据阶梯 → 后验 → 回答/弃权；不是实验结果"),
)


def main():
    base = ROOT / "figures"
    for name, title, description in FIGURES:
        scene_path = base / (name + ".scene.json")
        scene = json.loads(scene_path.read_text(encoding="utf-8"))
        provenance = {
            "generator": "scripts.refresh_astradraw_figures",
            "astradraw_source": "research_agent/vendor/astradraw",
            "schematic": True,
            "scene_sha256_source": name + ".scene.json",
        }
        svg, audit = render_figure_svg(scene, title, description, provenance)
        if not audit.get("ok"):
            raise SystemExit("%s audit failed: %s" % (name, audit.get("errors")))
        target = base / (name + ".svg")
        target.write_text(svg + "\n", encoding="utf-8")
        print("wrote", target.relative_to(ROOT), audit.get("legibility"))


if __name__ == "__main__":
    main()
