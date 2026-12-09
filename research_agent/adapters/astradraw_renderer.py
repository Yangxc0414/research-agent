"""Adapter around the vendored AstraDraw scene renderer.

We import the upstream `build_components.render_svg` without modifying it. The
adapter owns only post-processing needed by our framework (root title/desc,
role=img, provenance metadata).
"""

import importlib.util
import json
from pathlib import Path
from typing import Any, Dict

from .svg_audit import audit_svg

_RENDERER = None
_RENDERER_PATH = Path(__file__).resolve().parents[1] / "vendor" / "astradraw" / "scripts" / "build_components.py"


def renderer_available() -> bool:
    """Whether the vendored third-party renderer is present.

    The schematic is advisory output, so callers must be able to degrade instead of
    failing a whole run when a release copy ships without the vendored scripts.
    """
    return _RENDERER_PATH.is_file()


def _load_renderer():
    global _RENDERER
    if _RENDERER is None:
        if not _RENDERER_PATH.is_file():
            raise FileNotFoundError("AstraDraw renderer not found: " + str(_RENDERER_PATH))
        spec = importlib.util.spec_from_file_location("research_agent_astradraw_build", str(_RENDERER_PATH))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _RENDERER = module
    return _RENDERER


def _xml_escape(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def _decorate(svg: str, title: str, description: str, provenance: Dict[str, Any]) -> str:
    marker = "<svg "
    if marker not in svg:
        raise ValueError("renderer did not return an <svg> root")
    head = (
        '<svg role="img" aria-labelledby="fig-title fig-desc" '
    )
    svg = svg.replace(marker, head, 1)
    insert_at = svg.find(">") + 1
    meta = _xml_escape(json.dumps(provenance, ensure_ascii=False, sort_keys=True))
    block = (
        '\n<title id="fig-title">%s</title>'
        '\n<desc id="fig-desc">%s</desc>'
        '\n<metadata id="fig-provenance">%s</metadata>'
    ) % (_xml_escape(title), _xml_escape(description), meta)
    return svg[:insert_at] + block + svg[insert_at:]


# Last legibility pass summary, keyed by nothing: informational only, never
# used to relax the SVG structural audit. Renderers call it on a deep copy so
# a caller's scene is never mutated.
LEGIBILITY_LAST: Dict[str, Any] = {}


def _legibility_pass(scene: Dict[str, Any]) -> Dict[str, Any]:
    """Centre sole box labels and lift small glyphs before rendering.

    The vendored renderer already understands halign=center and
    dominant-baseline=central; it does not enforce a readable size or decide
    which label belongs to which box. That decision belongs here so every
    entry point (pipeline, figure_workflow, templates) gets the same layout
    contract without touching upstream scripts.
    """
    safe = json.loads(json.dumps(scene, ensure_ascii=False))
    objects = safe.get("objects") or []
    used_ids = {str(obj.get("id")) for obj in objects}
    for obj in objects:
        if obj.get("id") in ("fig-title", "fig-desc", "fig-provenance"):
            candidate = "scene-" + obj["id"]
            while candidate in used_ids:
                candidate += "-2"
            used_ids.add(candidate)
            obj["id"] = candidate
    canvas_width = float(safe.get("width") or 0)
    floor = 12.0 if canvas_width >= 1200 else 11.0
    boxes = [
        (float(obj["x"]), float(obj["y"]), float(obj["width"]), float(obj["height"]))
        for obj in objects
        if obj.get("type") == "rect" and obj.get("role") == "module"
    ]
    raised = 0
    labels = []
    for index, obj in enumerate(objects):
        if obj.get("type") != "text":
            continue
        size = float(obj.get("fontSize") or floor)
        if size < floor:
            obj["fontSize"] = floor
            raised += 1
        if boxes:
            labels.append((index, float(obj["x"]), float(obj["y"]),
                           float(obj.get("width") or 0), float(obj.get("height") or 0)))

    centred = set()
    for bx, by, bw, bh in boxes:
        contained = [
            (index, width)
            for index, left, top, width, height in labels
            if bx - 1 <= left and left + width <= bx + bw + 1
            and by - 1 <= top and top + height <= by + bh + 1
        ]
        if len(contained) != 1:
            continue
        index, width = contained[0]
        if width <= 0 or width < bw * 0.6 or index in centred:
            continue
        objects[index].update(x=bx, y=by, width=bw, height=bh, halign="center", valign="middle")
        centred.add(index)
    LEGIBILITY_LAST.clear()
    LEGIBILITY_LAST.update({"font_floor": floor, "raised": raised, "centred": len(centred)})
    return safe


def render_figure_svg(scene: Dict[str, Any], title: str, description: str, provenance: Dict[str, Any]) -> tuple:
    renderer = _load_renderer()
    raw = renderer.render_svg(_legibility_pass(scene))
    svg = _decorate(raw, title, description, provenance)
    audit = audit_svg(svg)
    audit["legibility"] = dict(LEGIBILITY_LAST)
    return svg, audit
