"""Bounded DSH composition of an AstraDraw method figure."""

import hashlib
import json
import re
import shutil
import subprocess
import sys
import threading
from pathlib import Path

from .adapters.astradraw_renderer import render_figure_svg
from .figure_workflow import FigureWorkflowError, render_scene
from .paths import REPO_ROOT
from .storage import now_iso, write_json_atomic


SKILL = REPO_ROOT / "research_agent" / "vendor" / "astradraw" / "SKILL.md"
DEFAULT_CATALOG = REPO_ROOT.parent / "材料" / "论文图表素材库" / "catalog.json"


def _write_progress(path, phase):
    """Optional job progress note (design/197 §4.3); failures never break the composition."""
    if not path:
        return
    try:
        write_json_atomic(Path(path), {"phase": phase, "at": now_iso()})
    except OSError:
        pass


def _dsh_command():
    entry = shutil.which("dsh")
    if not entry:
        raise FigureWorkflowError("dsh CLI is not installed")
    if Path(entry).suffix.lower() in (".cmd", ".bat"):
        node = shutil.which("node")
        script = Path(entry).parent / "node_modules" / "@deepseek-ai" / "dsh" / "lib" / "bin.js"
        if not node or not script.is_file():
            raise FigureWorkflowError("cannot locate the Node entry behind dsh.cmd")
        return [node, str(script)]
    return [entry]


def _read_json(path):
    with Path(path).open(encoding="utf-8") as handle:
        return json.load(handle)


def _show_dsh_progress(log, label, done):
    pending = ""
    with log.open(encoding="utf-8") as source:
        while True:
            pending += source.read()
            while "\n" in pending:
                line, pending = pending.split("\n", 1)
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get("type") == "status" and event.get("phase") == "step_start":
                    print("[figure] %s: step %s" % (label, event.get("step")),
                          file=sys.stderr, flush=True)
            if done.is_set():
                break
            done.wait(0.2)


def _run_dsh(prompt, directory, patch, label, timeout):
    command = _dsh_command() + ["headless", "--patch", str(patch), "--json",
                                "--permission-mode", "workspace-write",
                                "--approval-policy", "never", "-"]
    log = directory / (label + ".jsonl")
    try:
        with log.open("w", encoding="utf-8", newline="\n") as handle:
            print("[figure] %s: started" % label, file=sys.stderr, flush=True)
            process = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=handle,
                                       stderr=subprocess.PIPE, cwd=str(directory), text=True,
                                       encoding="utf-8", errors="replace")
            done = threading.Event()
            watcher = threading.Thread(target=_show_dsh_progress, args=(log, label, done),
                                       daemon=True)
            watcher.start()
            try:
                _, stderr = process.communicate(input=prompt, timeout=timeout)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise FigureWorkflowError("DSH %s exceeded %d seconds; see %s" %
                                          (label, timeout, log.name))
            finally:
                done.set()
                watcher.join()
    except OSError as exc:
        raise FigureWorkflowError("DSH %s could not start: %s" % (label, exc))
    if process.returncode:
        raise FigureWorkflowError("DSH %s failed; see %s: %s" %
                                  (label, log.name, stderr.strip()[-300:]))
    print("[figure] %s: finished" % label, file=sys.stderr, flush=True)
    reads = []
    for line in log.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "tool_call" and event.get("tool") == "read_image":
            reads.append(str((event.get("input") or {}).get("file_path") or ""))
    return reads


def _preview(scene, target):
    import fitz

    svg, audit = render_figure_svg(scene, str(scene.get("id") or "method"),
                                    "Schematic method figure", {"schematic": True})
    if not audit.get("ok"):
        raise FigureWorkflowError("AstraDraw SVG audit failed: " +
                                  "; ".join(audit.get("errors") or []))
    svg = svg.replace("<svg ", '<svg xmlns:xlink="http://www.w3.org/1999/xlink" ', 1)
    svg = svg.replace(' href="data:image/', ' xlink:href="data:image/')
    with fitz.open(stream=svg.encode("utf-8"), filetype="svg") as doc:
        page = doc[0]
        zoom = 1800 / page.rect.width
        raw = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False).tobytes("png")
    target.write_bytes(raw)


def _unsupported_formulas(scene, method):
    problems = []
    normalized = re.sub(r"\s+", "", method)
    for shape in scene["objects"]:
        if shape.get("type") != "text":
            continue
        value = str(shape.get("text") or "")
        if "=" in value and re.search(r"[A-Za-zα-ωΑ-ΩλΛ′'−+*/]", value):
            if re.sub(r"\s+", "", value) not in normalized:
                problems.append("unsupported formula in %s: %s" % (shape.get("id"), value))
    return problems


def _legibility_issues(scene, paper_width_mm=183):
    # Font sizes in the scene are SVG units; convert them to the target print width.
    width = float(scene["width"])
    small = [str(shape.get("id")) for shape in scene["objects"]
             if shape.get("type") == "text" and shape.get("fontSize") is not None
             and float(shape["fontSize"]) * (paper_width_mm * 72 / 25.4) / width < 7]
    return (["%d text labels print below 7 pt at %g mm: %s" %
             (len(small), paper_width_mm, ", ".join(small[:5]))] if small else [])


def _selection(path, catalog):
    selected = _read_json(path)
    ids = selected.get("ids") if isinstance(selected, dict) else None
    rows = _read_json(catalog)
    available = {row["id"] for row in rows} if isinstance(rows, list) else set()
    if not isinstance(ids, list) or not ids or any(key not in available for key in ids):
        raise FigureWorkflowError("asset-selection.json must list catalog IDs used as visual references")
    return ids


def _save_pptx(scene, target):
    try:
        from .vendor.astradraw.scripts import scene_to_pptx as ppt
    except ModuleNotFoundError as exc:
        if exc.name == "pptx":
            raise FigureWorkflowError("editable PPTX export requires python-pptx")
        raise
    presentation = ppt.Presentation()
    presentation.slide_width = ppt.Emu(int(scene["width"] * ppt.EMU_PER_PX))
    presentation.slide_height = ppt.Emu(int(scene["height"] * ppt.EMU_PER_PX))
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    writers = {"text": ppt.add_text, "rect": ppt.add_rect,
               "polyline": ppt.add_polyline, "ellipse": ppt.add_ellipse}
    mapping = []
    for item in scene["objects"]:
        shape = dict(item)
        for attribute in ("fill", "stroke"):
            if shape.get(attribute) == "white":
                shape[attribute] = "#FFFFFF"
        if shape["type"] == "image":
            import base64
            import io
            stream = io.BytesIO(base64.b64decode(shape["src"].split(",", 1)[1]))
            pic = slide.shapes.add_picture(stream, *(ppt.Emu(round(shape[key] * ppt.EMU_PER_PX))
                                           for key in ("x", "y", "width", "height")))
            pic.name = shape["id"]
            continue
        if shape["type"] == "text" and "," in shape.get("fontFamily", ""):
            shape["fontFamily"] = "Microsoft YaHei"
        writers[shape["type"]](slide, shape, mapping)
    presentation.save(str(target))
    return True


def compose(method_path, output_dir, patch_path, catalog_path=None, timeout=900,
            kind="method", run_path=None, paper_width_mm=183, progress_path=None):
    output = Path(output_dir).resolve()
    patch = Path(patch_path).resolve()
    catalog = Path(catalog_path or DEFAULT_CATALOG).resolve()
    if bool(method_path) == bool(run_path):
        raise FigureWorkflowError("supply one source: method file or research run")
    if not patch.is_file() or not catalog.is_file() or not SKILL.is_file():
        raise FigureWorkflowError("DSH patch, artwork catalog and AstraDraw Skill must exist")
    scene_path = output / (kind + ".scene.json")
    selection_path = output / "asset-selection.json"
    resume = output.is_dir() and scene_path.is_file() and selection_path.is_file() \
        and not (output / "final").exists() \
        and (not run_path or (output / "method-source.md").is_file())
    if output.exists() and not resume:
        raise FigureWorkflowError("output directory must be new or contain an unfinished scene")
    if timeout <= 0:
        raise FigureWorkflowError("timeout must be positive")
    if paper_width_mm <= 0:
        raise FigureWorkflowError("paper width must be positive")
    if kind not in ("method", "framework"):
        raise FigureWorkflowError("kind must be method or framework")
    if not shutil.which("dsh"):
        raise FigureWorkflowError("dsh CLI is not installed")
    if run_path:
        from .paper_tables import ResearchInputs
        source = ResearchInputs(Path(run_path))
        method = next(section["text"] for section in source.paper["sections"]
                      if section["id"] == "method")
    else:
        method_path = Path(method_path).resolve()
        if not method_path.is_file():
            raise FigureWorkflowError("method file does not exist")
        method = method_path.read_text(encoding="utf-8")
    if not resume:
        output.mkdir(parents=True)
    if run_path:
        method_path = output / "method-source.md"
        if resume and method_path.read_text(encoding="utf-8") != method:
            raise FigureWorkflowError("run method changed since the unfinished scene")
        if not resume:
            method_path.write_text(method, encoding="utf-8")
    preview_path = output / "preview.png"
    review_path = output / "review.json"
    base = (
        "Use the AstraDraw Skill at %s. Read the scientific source at %s and visual asset catalog at %s. "
        "Create a publication-quality, editable AstraDraw schema-v1 %s scene at %s. "
        "The final figure prints at %g mm width; every text label must remain at least 7 pt. "
        "Write %s as {\"ids\":[catalog IDs actually used as visual references]}. "
        "Select one layout reference and at most one icon from the catalog. "
        "Use read_image only on those selected previews; avoid opening other reference images. "
        "Make the main flow clear at a glance: arrange the essential stages in a clear reading order "
        "and make the key transitions easy to follow. Group supporting details near the stage they explain. "
        "Use short labels and leave space between groups. Keep secondary branches only if they explain how the method works. "
        "Keep text that advances the scientific argument or changes how the method should be interpreted. "
        "Remove wording whose only purpose is to preempt criticism. "
        "Make a focused figure with at most four panels and 120 native shapes. "
        "The platform handles rendering and PPTX export: do not inspect exporter scripts, fonts, "
        "or rendering utilities. Do not survey the vendor repository. "
        "Write the first complete scene promptly, then stop. "
        "Use references for visual design, the paper for scientific facts. "
        "All example values must be marked schematic. Never invent an exact equation or measured result. "
        "Do not reuse another paper's mechanism. Only write the requested scene and selection files."
    ) % (SKILL, method_path, catalog, kind, scene_path, paper_width_mm, selection_path)
    issues = []
    accepted = False
    for attempt in range(3):
        if attempt == 0:
            prompt = base
        else:
            prompt = (
                "Revise the AstraDraw scene at %s using these concrete issues: %s. "
                "Read the source %s and inspect the rendered preview %s with read_image. "
                "Keep the main flow easy to follow. Simplify crowded areas by shortening labels, grouping supporting details, "
                "or dropping secondary branches that add no explanation. "
                "Remove wording that only preempts criticism and retain conditions needed to interpret the method. "
                "Keep the asset selection file %s current. Write the complete corrected scene to the same path."
            ) % (scene_path, json.dumps(issues, ensure_ascii=False), method_path,
                 preview_path, selection_path)
        if not (resume and attempt == 0):
            _write_progress(progress_path, "draw-%d" % (attempt + 1))
            _run_dsh(prompt, output, patch, "draw-%d" % attempt, timeout)
        from .figure_workflow import _load_scene
        scene = _load_scene(scene_path)
        selected = _selection(selection_path, catalog)
        _preview(scene, preview_path)
        print("[figure] preview: ready", file=sys.stderr, flush=True)
        if review_path.exists():
            review_path.unlink()
        _write_progress(progress_path, "review-%d" % (attempt + 1))
        review_prompt = (
            "Independently review this scientific figure. Read source %s, scene %s, and asset selection %s. "
            "Inspect the rendered preview %s with read_image. "
            "Check whether a reader can trace the main flow at a glance and understand the key transitions. "
            "Flag crowded regions, branches that obscure the main flow, and wording that only preempts criticism. "
            "For each such issue, name the specific text or region and what could be cut, shortened, or grouped. "
            "Keep conditions needed to interpret the method. "
            "Check scientific arrow direction, unsupported formulas or results, "
            "and obvious visual overlap at %g mm print width. The platform already checks font size. "
            "Do not run geometry or text-width measurement tools. Name at most three critical issues, "
            "write %s as JSON immediately, then stop: "
            "{\"accepted\":true|false,\"issues\":[specific actionable strings]}. "
            "Accept only if scientifically faithful and visually readable. Do not modify the scene."
        ) % (method_path, scene_path, selection_path, preview_path, paper_width_mm, review_path)
        reads = _run_dsh(review_prompt, output, patch, "review-%d" % attempt, timeout)
        verdict = _read_json(review_path)
        if not isinstance(verdict, dict) or type(verdict.get("accepted")) is not bool or not isinstance(verdict.get("issues"), list):
            raise FigureWorkflowError("DSH review must return accepted and issues")
        issues = (_unsupported_formulas(scene, method) + _legibility_issues(scene, paper_width_mm) +
                  [str(item) for item in verdict["issues"]])
        if str(preview_path) not in reads:
            issues.append("reviewer did not inspect the rendered preview with read_image")
        accepted = verdict["accepted"] and not issues
        if accepted:
            break
    final = output / "final"
    print("[figure] export: started", file=sys.stderr, flush=True)
    _write_progress(progress_path, "export")
    render_scene(scene_path, final, formats=("svg",), output_name=kind)
    png = final / (kind + ".png")
    shutil.copyfile(str(preview_path), str(png))
    pptx = final / (kind + ".pptx")
    editable = _save_pptx(scene, pptx)
    manifest_path = final / (kind + ".manifest.json")
    manifest = _read_json(manifest_path)
    manifest["status"] = "ready" if accepted else "needs_review"
    manifest["review_issues"] = issues
    manifest["asset_ids"] = selected
    notices = []
    entries = {row["id"]: row for row in _read_json(catalog)}
    for key in selected:
        notice = entries[key].get("license")
        if notice:
            source = catalog.parent / notice
            licenses = final / "licenses"
            licenses.mkdir(exist_ok=True)
            target = licenses / source.name
            shutil.copyfile(str(source), str(target))
            notices.append(str(target))
    manifest["license_notices"] = sorted(set(notices))
    manifest["files"]["png"] = str(png)
    manifest["png_sha256"] = hashlib.sha256(png.read_bytes()).hexdigest()
    manifest["files"]["pptx"] = str(pptx) if editable else ""
    write_json_atomic(manifest_path, manifest)
    print("[figure] export: finished (%s)" % manifest["status"],
          file=sys.stderr, flush=True)
    return {"status": manifest["status"], "issues": issues, "files": manifest["files"],
            "asset_ids": selected, "manifest": str(manifest_path)}
