"""Select a local table reference and design M5 tables in one DSH session."""

import json
from base64 import b64decode

from . import artwork_assets, figure_dsh
from .paper_tables import _load, request_tables
from .storage import write_json_atomic


class _DshTableDesigner:
    def __init__(self, directory, patch, library, progress_path=None):
        self.directory = directory.resolve()
        self.patch = patch.resolve()
        self.library = library
        self.progress_path = progress_path
        self.reference = None
        self.attempt = 0
        self.paths = {}
        self.directory.mkdir(parents=True, exist_ok=True)
        for identifier, item in library.items.items():
            if item["category"] != "实验表格" or not (library.root / item["preview"]).is_file():
                continue
            _, image = library.previews([{"id": identifier}])
            png = self.directory / ("reference-%d.png" % (len(self.paths) + 1))
            png.write_bytes(b64decode(image["image_url"]["url"].split(",", 1)[1]))
            self.paths[identifier] = png
        if not self.paths:
            raise ValueError("范表库中没有本地预览图")

    def complete(self, messages, json_mode=False):
        system, user = messages
        self.attempt += 1
        figure_dsh._write_progress(self.progress_path, "table-design-%d" % self.attempt)
        label = "table-%d" % self.attempt
        response = self.directory / (label + ".json")
        options = [self.reference["id"]] if self.reference else self.paths
        menu = [{"id": key, "title": self.library.items[key]["title"],
                 "note": self.library.items[key]["note"], "preview": str(self.paths[key])} for key in options]
        prompt = (
            "Follow the instructions below for the design member of your output.\n\n"
            + system["content"] + "\n\n" + user["content"] + "\n\n"
            "Choose one reference that fits the comparison structure from this menu. "
            "Use read_image on only its preview path. Borrow layout only. "
            "Use only the supplied experiment table data and the selected reference. "
            f'Write UTF-8 JSON to "{response}" and stop. Wrap the table design as '
            '{"reference":{"id":"catalog ID","borrow":"specific layout idea"},'
            '"design":{"labels":{},"captions":{},"layouts":{}}}.\n' + json.dumps(menu, ensure_ascii=False)
        )
        try:
            reads = figure_dsh._run_dsh(prompt, self.directory, self.patch, label, timeout=300)
        except figure_dsh.FigureWorkflowError:
            raise ValueError("DSH 子进程未完成绘表任务，请检查 DSH 配置和 table-dsh 事件日志") from None
        if not response.is_file():
            raise ValueError("DSH 未写出版式 JSON，请查看 table-dsh 事件日志")
        reply = _load(response)
        reference = reply.get("reference")
        identifier = reference.get("id") if isinstance(reference, dict) else None
        borrow = reference.get("borrow") if isinstance(reference, dict) else None
        if not isinstance(identifier, str) or identifier not in options or not isinstance(borrow, str) or not borrow.strip():
            raise ValueError("DSH 必须记录一张有效的范表及借鉴点")
        if {(self.directory / name).resolve() for name in reads if name} != {self.paths[identifier]}:
            raise ValueError("DSH 必须只读取选定的范表预览")
        item = self.library.items[identifier]
        self.reference = {"id": identifier, "borrow": borrow.strip(), "source": item["source"], "note": item["note"]}
        return json.dumps(reply.get("design"), ensure_ascii=False)


def design_m5_tables(plan, paper, language, *, directory, patch, progress_path=None):
    if not patch.is_file():
        raise ValueError("找不到 M5 的 DSH 补丁")
    designer = _DshTableDesigner(directory, patch, artwork_assets.ArtworkLibrary(artwork_assets.DEFAULT_CATALOG),
                                 progress_path=progress_path)
    inputs = {
        "rq_details": {rq: {key: detail[key] for key in ("question", "kind")}
                       for rq, detail in paper["rq_details"].items()},
        "slots": paper["slots"],
    }
    design, tables = request_tables(designer, plan, inputs, language)
    design["references"] = [designer.reference]
    write_json_atomic(directory / "table-design-final.json", design)
    return design, tables
