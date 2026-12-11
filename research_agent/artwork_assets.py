"""Visual references for experiment-table layout decisions."""

import base64
import io
import json
from pathlib import Path
from urllib.request import urlopen

from .adapters.research_models import _json_object
from .paths import REPO_ROOT


DEFAULT_CATALOG = REPO_ROOT / "assets" / "paper-artwork" / "catalog.json"


class ArtworkLibrary:
    def __init__(self, catalog):
        self.root = catalog.parent if catalog else None
        self.items = {item["id"]: item for item in json.loads(catalog.read_text(encoding="utf-8-sig"))} if catalog else {}

    def select(self, model, workflow, brief):
        candidates = {key: row for key, row in self.items.items()
                      if row["category"] == "实验表格"}
        menu = [[key, row["category"], row["title"], row["note"]]
                for key, row in candidates.items()]
        prompt = ("Choose one relevant experiment-table visual reference. Return "
                  '{"references":[{"id":"catalog ID","borrow":"specific layout idea"}]}. '
                  "Use the source only for visual layout, never for scientific facts.\n" +
                  json.dumps([menu, brief], ensure_ascii=False))
        reply = _json_object(model.complete([{"role": "user", "content": prompt}], json_mode=True)) or {}
        rows = reply.get("references")
        if not isinstance(rows, list) or len(rows) != 1:
            raise ValueError("select one valid table visual reference")
        choice = rows[0]
        if not isinstance(choice, dict) or choice.get("id") not in candidates or not str(choice.get("borrow") or "").strip():
            raise ValueError("select one valid table visual reference")
        item = candidates[choice["id"]]
        return [{"id": choice["id"], "borrow": choice["borrow"],
                 "source": item["source"], "note": item["note"]}]

    def previews(self, selection):
        from PIL import Image
        import fitz

        content = []
        for choice in selection:
            path = self.items[choice["id"]]["preview"]
            if path.startswith("https://"):
                with urlopen(path, timeout=25) as response:
                    raw = response.read()
            else:
                source = Path(path)
                raw = (source if source.is_absolute() else self.root / source).read_bytes()
            if path.lower().endswith(".svg"):
                with fitz.open(stream=raw.replace(b"currentColor", b"#263746"), filetype="svg") as doc:
                    page = doc[0]
                    raw = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False).tobytes("png")
            with Image.open(io.BytesIO(raw)) as image:
                image.thumbnail((1152, 850))
                output = io.BytesIO()
                image.convert("RGB").save(output, format="PNG")
                encoded = base64.b64encode(output.getvalue()).decode("ascii")
                content.extend([{"type": "text", "text": choice["id"]},
                                {"type": "image_url", "image_url": {"url": "data:image/png;base64," + encoded}}])
        return content


def design_message(instruction, references, previews):
    if not references:
        return instruction
    value = instruction + "\nVisual references only; use the paper for facts.\n" + json.dumps(references, ensure_ascii=False)
    return [{"type": "text", "text": value}] + previews if previews else value
