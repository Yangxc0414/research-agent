import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from research_agent.artwork_assets import DEFAULT_CATALOG as TABLE_CATALOG
from research_agent.figure_dsh import DEFAULT_CATALOG as FIGURE_CATALOG
from research_agent.figure_dsh import _legibility_issues, _run_dsh, compose
from research_agent.adapters.astradraw_renderer import render_figure_svg
from research_agent.paper_tables import build_tables, render_table_latex, render_table_svg


class FigureDshTests(unittest.TestCase):
    def test_default_artwork_library_is_shipped_and_self_contained(self):
        self.assertEqual(FIGURE_CATALOG, TABLE_CATALOG)
        self.assertTrue(FIGURE_CATALOG.is_file())
        root = FIGURE_CATALOG.parent
        items = json.loads(FIGURE_CATALOG.read_text(encoding="utf-8-sig"))
        self.assertTrue(items)
        local_refs = []
        for item in items:
            for key in ("preview", "path", "license", "data"):
                values = item.get(key, [])
                if isinstance(values, str):
                    values = [values]
                for value in values:
                    if isinstance(value, str) and not value.startswith(("https://", "http://")):
                        local_refs.append(value)
                        self.assertTrue((root / value).is_file(),
                                        "%s: missing %s" % (item["id"], value))
        self.assertTrue(local_refs)

    def test_dsh_steps_print_to_console_and_remain_in_log(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)

            def fake_popen(command, **kwargs):
                def communicate(**_):
                    handle = kwargs["stdout"]
                    handle.write(json.dumps({"type": "status", "phase": "step_start",
                                             "step": 1}) + "\n")
                    handle.write(json.dumps({"type": "tool_call", "tool": "read_image",
                                             "input": {"file_path": "preview.png"}}) + "\n")
                    handle.flush()
                    return "", ""

                return SimpleNamespace(returncode=0, communicate=communicate)

            console = io.StringIO()
            with patch("research_agent.figure_dsh._dsh_command", return_value=["dsh"]), \
                 patch("research_agent.figure_dsh.subprocess.Popen", side_effect=fake_popen), \
                 redirect_stderr(console):
                reads = _run_dsh("draw", root, root / "patch.yml", "draw-0", 20)
            self.assertEqual(reads, ["preview.png"])
            self.assertIn("[figure] draw-0: step 1", console.getvalue())
            self.assertIn("[figure] draw-0: finished", console.getvalue())
            self.assertIn('"step": 1', (root / "draw-0.jsonl").read_text(encoding="utf-8"))

    def test_scene_title_id_does_not_collide_with_svg_title(self):
        scene = {"schema_version": 1, "id": "sample", "width": 300, "height": 100,
                 "objects": [{"id": "fig-title", "type": "text", "role": "label",
                              "x": 10, "y": 10, "width": 100, "height": 20,
                              "text": "Title", "fontFamily": "Arial", "fontSize": 14,
                              "fill": "#111111"}]}
        svg, audit = render_figure_svg(scene, "Figure title", "Figure description", {})
        self.assertTrue(audit["ok"], audit["errors"])
        self.assertIn('id="scene-fig-title"', svg)

    def test_windows_dsh_command_uses_resolved_cmd_path(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            entry = root / "dsh.CMD"
            entry.write_text("@echo off", encoding="utf-8")
            script = root / "node_modules" / "@deepseek-ai" / "dsh" / "lib" / "bin.js"
            script.parent.mkdir(parents=True)
            script.write_text("", encoding="utf-8")
            result = SimpleNamespace(returncode=0, communicate=lambda **kwargs: ("", ""))
            with patch("research_agent.figure_dsh.shutil.which",
                       side_effect=lambda name: str(entry) if name == "dsh" else "C:/node/node.exe"), \
                 patch("research_agent.figure_dsh.subprocess.Popen", return_value=result) as run:
                _run_dsh("draw", root, root / "patch.yml", "draw-0", 20)
            self.assertEqual(run.call_args.args[0][:2], ["C:/node/node.exe", str(script)])

    def test_print_width_rejects_tiny_labels(self):
        scene = {"width": 1440, "objects": [
            {"id": "tiny", "type": "text", "fontSize": 11},
            {"id": "readable", "type": "text", "fontSize": 24},
        ]}
        self.assertIn("tiny", _legibility_issues(scene)[0])
        self.assertNotIn("readable", _legibility_issues(scene)[0])

    def test_unsupported_formula_causes_revision_before_ready(self):
        with tempfile.TemporaryDirectory() as scratch:
            root = Path(scratch)
            method = root / "method.md"
            method.write_text("分层误报反馈降低建议分数。", encoding="utf-8")
            config = root / "dsh.patch.yml"
            config.write_text("model: flash\n", encoding="utf-8")
            catalog = root / "catalog.json"
            catalog.write_text(json.dumps([{"id": "layout-a"}]), encoding="utf-8")
            calls = []

            def fake_dsh(prompt, directory, patch_path, label, timeout):
                calls.append(label)
                if label.startswith("draw"):
                    text = "s′ = clip(s − λ·c)" if label == "draw-0" else "反馈降低建议分数"
                    (directory / "method.scene.json").write_text(json.dumps({
                        "schema_version": 1, "id": "method", "width": 800, "height": 400,
                        "objects": [{"id": "score", "type": "text", "text": text}],
                    }), encoding="utf-8")
                    (directory / "asset-selection.json").write_text('{"ids":["layout-a"]}', encoding="utf-8")
                else:
                    (directory / "review.json").write_text('{"accepted":true,"issues":[]}', encoding="utf-8")
                    return [str(directory / "preview.png")]

            def fake_render(scene_path, output, **kwargs):
                output.mkdir()
                (output / "method.svg").write_text("<svg/>", encoding="utf-8")
                (output / "method.manifest.json").write_text(json.dumps({
                    "files": {"scene": str(scene_path), "svg": str(output / "method.svg")},
                }), encoding="utf-8")
                return {}

            def fake_preview(scene, target):
                target.write_bytes(b"png")

            def fake_pptx(scene, target):
                target.write_bytes(b"pptx")
                return True

            with patch("research_agent.figure_dsh._run_dsh", side_effect=fake_dsh), \
                 patch("research_agent.figure_dsh._preview", side_effect=fake_preview), \
                 patch("research_agent.figure_dsh.render_scene", side_effect=fake_render), \
                 patch("research_agent.figure_dsh._save_pptx", side_effect=fake_pptx), \
                 patch("research_agent.figure_dsh.shutil.which", return_value="dsh"):
                result = compose(method, root / "output", config, catalog)
            self.assertEqual(result["status"], "ready")
            self.assertEqual(calls, ["draw-0", "review-0", "draw-1", "review-1"])
            self.assertTrue(Path(result["files"]["pptx"]).is_file())

            calls.clear()

            def reject_dsh(prompt, directory, patch_path, label, timeout):
                reads = fake_dsh(prompt, directory, patch_path, label, timeout)
                if label.startswith("review"):
                    (directory / "review.json").write_text(
                        '{"accepted":false,"issues":["label overlaps arrow"]}', encoding="utf-8")
                return reads

            with patch("research_agent.figure_dsh._run_dsh", side_effect=reject_dsh), \
                 patch("research_agent.figure_dsh._preview", side_effect=fake_preview), \
                 patch("research_agent.figure_dsh.render_scene", side_effect=fake_render), \
                 patch("research_agent.figure_dsh._save_pptx", side_effect=fake_pptx), \
                 patch("research_agent.figure_dsh.shutil.which", return_value="dsh"):
                result = compose(method, root / "output-needs-review", config, catalog)
            self.assertEqual(result["status"], "needs_review")
            self.assertEqual(calls, ["draw-0", "review-0", "draw-1", "review-1",
                                     "draw-2", "review-2"])

            calls.clear()
            fake_run = SimpleNamespace(paper={"sections": [
                {"id": "method", "text": "分层误报反馈降低建议分数。"}]})
            with patch("research_agent.paper_tables.ResearchInputs", return_value=fake_run), \
                 patch("research_agent.figure_dsh._run_dsh", side_effect=fake_dsh), \
                 patch("research_agent.figure_dsh._preview", side_effect=fake_preview), \
                 patch("research_agent.figure_dsh.render_scene", side_effect=fake_render), \
                 patch("research_agent.figure_dsh._save_pptx", side_effect=fake_pptx), \
                 patch("research_agent.figure_dsh.shutil.which", return_value="dsh"):
                result = compose(None, root / "output-from-run", config, catalog,
                                 run_path=root / "run")
            self.assertEqual(result["status"], "ready")
            self.assertEqual((root / "output-from-run" / "method-source.md").read_text(encoding="utf-8"),
                             "分层误报反馈降低建议分数。")

            resumed = root / "unfinished"
            resumed.mkdir()
            (resumed / "method-source.md").write_text("分层误报反馈降低建议分数。", encoding="utf-8")
            (resumed / "method.scene.json").write_text(json.dumps({
                "schema_version": 1, "id": "method", "width": 800, "height": 400,
                "objects": [{"id": "score", "type": "text", "text": "反馈降低建议分数"}],
            }), encoding="utf-8")
            (resumed / "asset-selection.json").write_text('{"ids":["layout-a"]}', encoding="utf-8")
            calls.clear()
            with patch("research_agent.paper_tables.ResearchInputs", return_value=fake_run), \
                 patch("research_agent.figure_dsh._run_dsh", side_effect=fake_dsh), \
                 patch("research_agent.figure_dsh._preview", side_effect=fake_preview), \
                 patch("research_agent.figure_dsh.render_scene", side_effect=fake_render), \
                 patch("research_agent.figure_dsh._save_pptx", side_effect=fake_pptx), \
                 patch("research_agent.figure_dsh.shutil.which", return_value="dsh"):
                result = compose(None, resumed, config, catalog, run_path=root / "run")
            self.assertEqual(result["status"], "ready")
            self.assertEqual(calls, ["review-0"])

    def test_table_migration_keeps_registered_cells(self):
        cells = [dict(cell_id=key, rq_id="RQ", method=method, dataset="data",
                      condition="same", split_id="default", metric="error", unit="ratio")
                 for key, method in (("a", "baseline"), ("b", "proposed"))]
        slots = [dict(cell, display="待测") for cell in cells]
        tables = build_tables({"cells": cells, "rq_ids": ["RQ"], "seeds": [1]},
                              slots, {}, "zh")
        self.assertEqual([row["cell_ids"] for row in tables[0]["rows"]], [["a"], ["b"]])
        self.assertIn("待测", render_table_latex(tables[0]))
        self.assertIn("待测", render_table_svg(tables[0]))


if __name__ == "__main__":
    unittest.main()
