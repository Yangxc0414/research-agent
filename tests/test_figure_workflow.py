import json
import tempfile
import unittest
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parents[1]

from research_agent.figure_workflow import (
    FigureWorkflowError,
    list_templates,
    render_template,
)
from research_agent.adapters.astradraw_renderer import render_figure_svg

# the vendored AstraDraw scenes are third-party CC BY-NC content and the release
# bundle intentionally ships without them: figure rendering is license-gated, so
# these tests skip on release checkouts instead of failing
_VENDOR_MISSING = not (ROOT / "research_agent" / "vendor" / "astradraw").is_dir()
_skip_no_vendor = unittest.skipIf(
    _VENDOR_MISSING,
    "vendored astradraw (CC BY-NC) is not part of the release bundle",
)


class FigureWorkflowTest(unittest.TestCase):
    @_skip_no_vendor
    def test_render_preserves_layout_for_modules_with_multiple_labels(self):
        boxes = [
            dict(id=f"module-{left}", type="rect", role="module", x=left, y=10,
                 width=200, height=100, fill="white", stroke="black", strokeWidth=1)
            for left in (10, 230, 450)
        ]
        labels = [
            dict(id=label, type="text", role="label", text=label, x=left, y=top,
                 width=width, height=20, fontFamily="Arial", fontSize=12, fill="black",
                 halign="right", valign="top")
            for label, left, top, width in (
                ("first", 20, 20, 150),
                ("second", 20, 60, 150),
                ("heading", 240, 20, 150),
                ("detail", 240, 60, 60),
                ("single", 460, 20, 150),
            )
        ]
        svg, audit = render_figure_svg(
            {"width": 680, "height": 120, "objects": boxes + labels}, "Layout", "Labels", {}
        )
        rendered = {
            label.get("id"): (float(label.get("x")), float(label.get("y")), label.get("text-anchor"))
            for label in ElementTree.fromstring(svg).findall("{http://www.w3.org/2000/svg}text")
        }
        self.assertEqual(rendered, {
            "first": (170, 27.2, "end"),
            "second": (170, 67.2, "end"),
            "heading": (390, 27.2, "end"),
            "detail": (300, 67.2, "end"),
            "single": (550, 60, "middle"),
        })
        self.assertEqual(audit["legibility"]["centred"], 1)

    @_skip_no_vendor
    def test_template_catalog_contains_vendored_astradraw_scenes(self):
        catalog = list_templates()
        ids = {item["id"] for item in catalog["templates"]}
        self.assertIn("calm-method", ids)
        self.assertIn("framework-example", ids)
        self.assertIn("survey-framework", ids)
        self.assertTrue(all(item["schematic"] for item in catalog["templates"]))
        self.assertIn("visual/layout priors", catalog["boundary"])

    @_skip_no_vendor
    def test_render_template_writes_svg_png_audit_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "figure"
            result = render_template(
                template_id="framework-example",
                output_dir=output,
                title="Rendered Framework",
                description="AstraDraw scene rendered by the research agent",
                formats=("svg", "png"),
            )
            self.assertEqual(result["status"], "rendered")
            self.assertTrue(Path(result["files"]["svg"]).is_file())
            self.assertTrue(Path(result["files"]["png"]).is_file())
            self.assertTrue(Path(result["files"]["audit"]).is_file())
            audit = json.loads(Path(result["files"]["audit"]).read_text(encoding="utf-8"))
            self.assertTrue(audit["ok"])
            manifest = json.loads(Path(result["manifest"]).read_text(encoding="utf-8"))
            self.assertTrue(manifest["schematic"])
            self.assertEqual(manifest["template_id"], "framework-example")
            self.assertIn("visual/layout priors", manifest["boundary"])
            with self.assertRaises(FigureWorkflowError):
                render_template("framework-example", output, formats=("svg",))


if __name__ == "__main__":
    unittest.main()
