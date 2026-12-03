#!/usr/bin/env python3
"""Export an AstraDraw scene-v1 JSON to a natively editable PPTX (python-pptx).

Standard-library-plus-python-pptx replacement for export_components.mjs, which
requires the Codex-internal @oai/artifact-tool. Keeps the same guarantees:
every scene object becomes a named native shape (never a pasted screenshot),
and an adjacent <stem>.object-map.json binds scene object ids to PPTX shape
names/ids. Extension fields honored beyond scene-v1: text.halign/valign.

Usage: python scripts/scene_to_pptx.py --scene scene.json --output out.pptx
"""
import argparse
import hashlib
import json
import sys
from pathlib import Path

from pptx import Presentation
from pptx.util import Emu, Pt
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE, MSO_CONNECTOR
from pptx.enum.text import PP_ALIGN, MSO_ANCHOR
from pptx.oxml.ns import qn

EMU_PER_PX = 9525  # matches the repo's layout check (px * 9525 EMU)
PT_PER_PX = 0.6  # legacy stroke/arrow scale
FONT_PT_PER_PX = 0.75  # slide is 1200pt wide at 1600px, so 1px = 0.75pt

def hexrgb(s, default="FF000000"):
    s = (s or "none").strip()
    if s.lower() == "none":
        return None
    if s.startswith("#") and len(s) == 7:
        return RGBColor.from_string(s[1:].upper())
    return RGBColor.from_string(default[2:].upper())

def set_no_fill(shape):
    shape.fill.background()

def set_gradient_fill(shape, spec):
    """Write a native two-stop linear gradient (angle in degrees, 90 = top->bottom)."""
    stops = spec.get("stops") or []
    if len(stops) < 2:
        return False
    spPr = shape._element.spPr
    for tag in ("a:noFill", "a:solidFill", "a:gradFill", "a:blipFill",
                "a:pattFill", "a:grpFill"):
        for el in spPr.findall(qn(tag)):
            spPr.remove(el)
    grad = spPr.makeelement(qn("a:gradFill"), {"rotWithShape": "1"})
    gs_lst = grad.makeelement(qn("a:gsLst"), {})
    for pos, color in stops[:2]:
        gs = gs_lst.makeelement(qn("a:gs"), {"pos": str(int(float(pos) * 1000))})
        clr = gs.makeelement(qn("a:srgbClr"), {"val": color.lstrip("#").upper()})
        gs.append(clr)
        gs_lst.append(gs)
    grad.append(gs_lst)
    lin = grad.makeelement(qn("a:lin"), {
        "ang": str(int(float(spec.get("angle", 90)) * 60000)),
        "scaled": "0",
    })
    grad.append(lin)
    ln = spPr.find(qn("a:ln"))
    if ln is not None:
        ln.addprevious(grad)
    else:
        spPr.append(grad)
    return True

def set_no_line(shape):
    shape.line.fill.background()

def add_tail_arrow(shape):
    ln = shape.line._get_or_add_ln()
    for tag in ("a:tailEnd", "a:headEnd"):
        for el in ln.findall(qn(tag)):
            ln.remove(el)
    el = ln.makeelement(qn("a:tailEnd"), {"type": "triangle", "w": "med", "len": "med"})
    ln.append(el)

def add_head_arrow(shape):
    ln = shape.line._get_or_add_ln()
    el = ln.makeelement(qn("a:headEnd"), {"type": "triangle", "w": "med", "len": "med"})
    ln.append(el)

def set_dashed(shape):
    shape.line.dash_style = 2  # MSO_LINE_DASH_STYLE.DASH

def set_flat(shape):
    """Drop the theme's inherited shadow so exported figures stay flat.

    An empty <a:effectLst/> is not enough for LibreOffice: it still applies the
    theme effectRef from <p:style>. Remove that style block; all exported
    fill/line/font properties are written explicitly.
    """
    try:
        shape.shadow.inherit = False
    except Exception:
        pass
    for style in list(shape._element.findall(qn("p:style"))):
        shape._element.remove(style)

def style_shape(shape, obj):
    spec = obj.get("fillGradient")
    fill = None if spec else hexrgb(obj.get("fill"))
    stroke = hexrgb(obj.get("stroke"))
    sw = float(obj.get("strokeWidth", 0) or 0)
    if spec:
        if not set_gradient_fill(shape, spec):
            set_no_fill(shape)
    elif fill is None:
        set_no_fill(shape)
    else:
        shape.fill.solid()
        shape.fill.fore_color.rgb = fill
    if stroke is None or sw <= 0:
        set_no_line(shape)
    else:
        shape.line.color.rgb = stroke
        shape.line.width = Pt(max(0.5, sw * PT_PER_PX))  # px->pt via canvas scale
        if obj.get("dashed"):
            set_dashed(shape)
    set_flat(shape)

def add_text(slide, obj, mapping):
    left = Emu(int(obj["x"] * EMU_PER_PX))
    top = Emu(int(obj["y"] * EMU_PER_PX))
    w = Emu(int(obj["width"] * EMU_PER_PX))
    h = Emu(int(obj["height"] * EMU_PER_PX))
    box = slide.shapes.add_textbox(left, top, w, h)
    box.name = obj["id"]
    tf = box.text_frame
    tf.word_wrap = True
    # zero internal margins so text sits where the scene places it
    tf.margin_left = tf.margin_right = tf.margin_top = tf.margin_bottom = 0
    p = tf.paragraphs[0]
    p.text = obj["text"]
    # A newline becomes <a:br> plus a second run; style every run so wrapped /
    # multi-line labels do not fall back to the 18pt black default.
    font_name = obj.get("fontFamily", "Arial")
    for run in p.runs:
        f = run.font
        f.name = font_name
        f.size = Pt(max(5, round(float(obj.get("fontSize", 14)) * FONT_PT_PER_PX)))
        f.bold = bool(obj.get("bold"))
        f.italic = bool(obj.get("italic"))
        f.color.rgb = hexrgb(obj.get("fill", "#172C40"))
        # font.name only writes <a:latin>; CJK glyphs need <a:ea> or PowerPoint
        # and LibreOffice fall back to the theme's East Asian font.
        rPr = f._element
        ea = rPr.find(qn("a:ea"))
        if ea is None:
            ea = rPr.makeelement(qn("a:ea"), {})
            latin = rPr.find(qn("a:latin"))
            if latin is not None:
                latin.addnext(ea)
            else:
                rPr.append(ea)
        ea.set("typeface", font_name)
    halign = obj.get("halign", "left")
    p.alignment = {"left": PP_ALIGN.LEFT, "center": PP_ALIGN.CENTER, "right": PP_ALIGN.RIGHT}[halign]
    valign = obj.get("valign", "top")
    tf.vertical_anchor = {"top": MSO_ANCHOR.TOP, "middle": MSO_ANCHOR.MIDDLE, "bottom": MSO_ANCHOR.BOTTOM}[valign]
    set_no_fill(box)
    set_no_line(box)
    set_flat(box)
    mapping.append((obj["id"], box.name, box.shape_id, "label", obj.get("group"), None))

def add_rect(slide, obj, mapping):
    left = Emu(int(obj["x"] * EMU_PER_PX))
    top = Emu(int(obj["y"] * EMU_PER_PX))
    w = Emu(int(obj["width"] * EMU_PER_PX))
    h = Emu(int(obj["height"] * EMU_PER_PX))
    rad = float(obj.get("radius", 0) or 0)
    if obj.get("ellipse"):
        shape = slide.shapes.add_shape(MSO_SHAPE.OVAL, left, top, w, h)
    elif rad > 0:
        shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, left, top, w, h)
        try:
            adj = min(0.5, max(0.0, rad / min(obj["width"], obj["height"])))
            shape.adjustments[0] = adj
        except Exception:
            pass
    else:
        shape = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, left, top, w, h)
    shape.name = obj["id"]
    style_shape(shape, obj)
    mapping.append((obj["id"], shape.name, shape.shape_id, obj.get("role", "module"), obj.get("group"), None))

def add_ellipse(slide, obj, mapping):
    o2 = dict(obj)
    o2["ellipse"] = True
    add_rect(slide, o2, mapping)

def add_polyline(slide, obj, mapping):
    pts = [[int(x * EMU_PER_PX), int(y * EMU_PER_PX)] for x, y in obj["points"]]
    stroke = hexrgb(obj.get("stroke", "#3A4A5E"))
    sw = Pt(max(0.75, float(obj.get("strokeWidth", 2)) * PT_PER_PX))
    dashed = bool(obj.get("dashed"))
    # Always export a polyline as ONE native freeform 'sp' (never a cxnSp
    # connector) so every scene object stays a native editable shape that
    # bound_shapes can select. The arrowhead is a separate triangle part.
    ff = slide.shapes.build_freeform(Emu(pts[0][0]), Emu(pts[0][1]))
    ff.add_line_segments([(Emu(x), Emu(y)) for x, y in pts[1:]], close=False)
    shape = ff.convert_to_shape()
    shape.name = obj["id"]
    set_no_fill(shape)
    shape.line.color.rgb = stroke
    shape.line.width = sw
    if dashed:
        set_dashed(shape)
    set_flat(shape)
    mapping.append((obj["id"], shape.name, shape.shape_id, obj.get("role", "connector"), obj.get("group"), None))
    if obj.get("endArrow"):
        _add_arrowhead(slide, obj, pts, stroke, mapping)

def _add_arrowhead(slide, obj, pts, stroke, mapping):
    import math
    (ax, ay), (bx, by) = pts[-2], pts[-1]
    dx, dy = bx - ax, by - ay
    rot = math.degrees(math.atan2(dy, dx)) + 90
    size = Emu(int(max(float(obj.get("strokeWidth", 2.5)) * 4, 10) * EMU_PER_PX))
    tri = slide.shapes.add_shape(
        MSO_SHAPE.ISOSCELES_TRIANGLE,
        Emu(bx - int(size / 2)), Emu(by - int(size / 2)), size, size)
    tri.name = f"{obj['id']}--arrow"
    tri.rotation = rot
    tri.fill.solid()
    tri.fill.fore_color.rgb = stroke
    set_no_line(tri)
    set_flat(tri)
    mapping.append((obj["id"], tri.name, tri.shape_id, obj.get("role", "connector"), obj.get("group"), "arrowhead"))

def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()

def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", type=Path, required=True)
    ap.add_argument("--output", type=Path, required=True)
    args = ap.parse_args(argv)
    if args.output.exists():
        print(f"refusing to overwrite existing output: {args.output}", file=sys.stderr)
        return 1
    scene = json.loads(args.scene.read_text(encoding="utf-8"))
    ids = set()
    for o in scene["objects"]:
        if o.get("id") in ids:
            raise SystemExit(f"duplicate object id {o['id']}")
        ids.add(o["id"])

    prs = Presentation()
    prs.slide_width = Emu(int(scene["width"] * EMU_PER_PX))
    prs.slide_height = Emu(int(scene["height"] * EMU_PER_PX))
    slide = prs.slides.add_slide(prs.slide_layouts[6])  # blank
    mapping = []
    for o in scene["objects"]:
        t = o["type"]
        if t == "text":
            add_text(slide, o, mapping)
        elif t == "rect":
            add_rect(slide, o, mapping)
        elif t == "ellipse":
            add_ellipse(slide, o, mapping)
        elif t == "polyline":
            add_polyline(slide, o, mapping)
        elif t == "image":
            raise SystemExit("image objects must be handled separately (data-URI only)")
        else:
            raise SystemExit(f"unsupported object type {t}")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(args.output))
    stem = args.output.with_suffix("")
    map_path = Path(str(stem) + ".object-map.json")
    slide_xml_id = slide.slide_id if hasattr(slide, "slide_id") else "1"
    record = [{
        "scene_id": scene["id"],
        "slide_number": 1,
        "scene_sha256": sha256_file(args.scene),
        "source_scene_path": str(args.scene),
        "pptx_sha256": sha256_file(args.output),
        "objects": [
            {"scene_object_id": i, "pptx_shape_name": nm, "pptx_shape_id": str(sid), "role": role, "group": grp, "part": part}
            for (i, nm, sid, role, grp, part) in mapping
        ],
    }]
    map_path.write_text(json.dumps(record, indent=1))
    print(f"wrote {args.output} (+ {map_path.name}), {len(mapping)} native shapes")
    return 0

if __name__ == "__main__":
    sys.exit(main())
