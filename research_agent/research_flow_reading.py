"""Bounded, read-only M1 repository inspection guided by the paper."""

import hashlib
import json
from pathlib import PurePosixPath

from .adapters.research_models import _complete_json
from .paths import REPO_ROOT

_PRIVATE_FILES = {"credentials.json", "secrets.json", "tokens.json", "passwords.json", "api-keys.json"}
_PRIVATE_SUFFIXES = {".pem", ".pfx", ".key"}
_MAX_ROUNDS = 6
_MAX_FILE_BYTES = 2 * 1024 * 1024
_PAGE_SIZE = 80

_READING_PROMPT_PATH = REPO_ROOT / "modules" / "research-flow" / "prompts" / "m1-repository-reading.md"
_MODEL_INPUT_BYTES_PER_TOKEN = 3


def json_bytes(value):
    """Conservative length estimate for UTF-8 model input, including JSON framing."""
    return len(json.dumps(value, ensure_ascii=False).encode("utf-8"))


def model_input_budget(model):
    """Return a conservative UTF-8 byte budget for the model context window."""
    gateway = getattr(model, "gateway", None)
    profile_id = getattr(model, "profile_id", None)
    if gateway is None or profile_id is None:
        return None
    profile = gateway.store.profile(profile_id)
    overhead = max(profile.context_window // 32, min(16384, profile.context_window // 8))
    available_tokens = max(0, profile.context_window - profile.max_tokens - overhead)
    return available_tokens * _MODEL_INPUT_BYTES_PER_TOKEN


def _public_name(name):
    return (not name.startswith(".") and name.lower() not in _PRIVATE_FILES
            and PurePosixPath(name).suffix.lower() not in _PRIVATE_SUFFIXES)


def _repo_path(root, raw):
    if not isinstance(raw, str) or not raw or len(raw) > 500 or "\\" in raw or ":" in raw:
        raise ValueError("use a repository-relative path")
    relative = PurePosixPath(raw)
    if relative.is_absolute() or any(not _public_name(part) for part in relative.parts):
        raise ValueError("path outside the readable repository scope")
    path = root.joinpath(*relative.parts)
    if path.resolve() != path:
        raise ValueError("linked paths are outside the readable scope")
    return path


def _range(request, start_key, end_key, minimum, width):
    start, end = request.get(start_key), request.get(end_key)
    if type(start) is not int or type(end) is not int or not minimum <= start <= end <= start + width:
        raise ValueError("invalid or oversized read range")
    return start, end


def _read_request(root, papers, request):
    if not isinstance(request, dict):
        raise ValueError("operation must be an object")
    op = request.get("op")
    if op == "paper":
        ref = request.get("ref")
        source = papers.get(ref) if isinstance(ref, str) else None
        if source is None:
            raise ValueError("unknown paper reference")
        start, end = _range(request, "start", "end", 0, 8000)
        if start >= len(source["text"]):
            raise ValueError("paper range starts past the end")
        end = min(end, len(source["text"]))
        return {"op": op, "ref": ref, "start": start, "end": end, "text": source["text"][start:end]}
    if op not in ("list", "read"):
        raise ValueError("unknown read-only operation")
    path = _repo_path(root, request.get("path"))
    relative = path.relative_to(root).as_posix()
    if op == "list":
        offset = request.get("offset", 0)
        if type(offset) is not int or offset < 0:
            raise ValueError("invalid directory offset")
        entries = sorted((entry for entry in path.iterdir()
                          if _public_name(entry.name) and entry.resolve() == entry),
                         key=lambda entry: entry.name)
        return {"op": op, "path": relative, "offset": offset,
                "entries": [entry.name + ("/" if entry.is_dir() else "")
                            for entry in entries[offset:offset + _PAGE_SIZE]],
                "next_offset": offset + _PAGE_SIZE if offset + _PAGE_SIZE < len(entries) else None}
    start, end = _range(request, "start_line", "end_line", 1, 199)
    if not path.is_file():
        raise ValueError("requested path is not a regular file")
    with path.open("rb") as handle:
        raw = handle.read(_MAX_FILE_BYTES + 1)
    if len(raw) > _MAX_FILE_BYTES or b"\0" in raw:
        raise ValueError("file exceeds the read limit or is binary")
    lines = raw.decode("utf-8-sig").splitlines(keepends=True)
    if start > len(lines):
        raise ValueError("file range starts past the end")
    end = min(end, len(lines))
    return {"op": op, "path": relative, "start_line": start, "end_line": end,
            "sha256": hashlib.sha256(raw).hexdigest(), "text": "".join(lines[start - 1:end])}


def repository_context(root, papers, model, *, byte_budget=32000):
    root = root.resolve()
    prompt = _READING_PROMPT_PATH.read_text(encoding="utf-8")
    by_ref = {row["ref"]: row for row in papers if row["kind"] == "literature"}
    paper_index = [{"ref": row["ref"], "title": row["title"], "characters": len(row["text"]),
                    "sections": row.get("sections", [])} for row in by_ref.values()]
    payload = {"task": "m1_repository_reading", "papers": papers, "repository_root": "."}
    excerpts, trace = [], []
    file_hashes = {}
    remaining, notes = byte_budget, ""
    budget_reached = False
    for _ in range(_MAX_ROUNDS):
        response = _complete_json(model, prompt, payload, strict=True)
        requests = response.get("requests")
        notes = response.get("notes")
        if not isinstance(requests, list) or len(requests) > 8 or not isinstance(notes, str) or len(notes) > 4000:
            raise ValueError("阶段模型返回的只读核对动作格式错误")
        if not requests:
            break
        results = []
        for request in requests:
            try:
                result = _read_request(root, by_ref, request)
                cost = json_bytes(result)
                if cost > remaining:
                    budget_reached = True
                    results.append({"status": "read_budget_exceeded"})
                    continue
                remaining -= cost
            except (ValueError, OSError):
                results.append({"status": "unavailable", "request": str(request)[:500]})
                continue
            results.append(result)
            trace.append({key: value for key, value in result.items() if key != "text" and key != "entries"})
            if result["op"] == "read" and result not in excerpts:
                if file_hashes.setdefault(result["path"], result["sha256"]) != result["sha256"]:
                    raise ValueError("仓库文件在核对期间发生变化，请重试")
                excerpts.append(result)
        payload = {"task": "m1_repository_reading", "paper_index": paper_index, "notes": notes,
                   "last_reads": results, "remaining_read_bytes": remaining}
    else:
        budget_reached = True
    return {"status": "read" if excerpts else "no_selected_text",
            "files": [{key: row[key] for key in ("path", "sha256", "start_line", "end_line")} for row in excerpts],
            "matches": [], "read_trace": trace, "notes": notes, "budget_reached": budget_reached}, excerpts


def repository_matches(matches, excerpts, papers):
    if not isinstance(matches, list) or len(matches) > 12:
        raise ValueError("论文与代码对应清单格式错误")
    references = {row["ref"] for row in papers if row["kind"] == "literature"}
    verified = []
    for row in matches:
        if not isinstance(row, dict) or any(not isinstance(row.get(key), str)
                                            for key in ("path", "paper_ref", "quote", "detail")):
            raise ValueError("论文与代码对应项目需要文件、论文出处、代码引句和说明")
        quote = row["quote"].strip()
        source = next((item for item in excerpts if item["path"] == row["path"] and quote in item["text"]), None)
        if source is None or row["paper_ref"] not in references or len(quote) < 8:
            raise ValueError("代码对应项未能定位到本轮已读文件或论文")
        verified.append(dict(row, quote=quote, line=source["start_line"] + source["text"].count("\n", 0, source["text"].index(quote)),
                             sha256=source["sha256"]))
    return verified
