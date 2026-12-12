"""The six-task research product, separate from publication and signature tooling."""

import json
import logging
import os
import re
import shutil
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Optional
from urllib.parse import urlparse

from .canonical import canonical_sha256
from .models import ModelRequiredError, ModelTurnPending
from .project import init_project, new_run_dir, run_dir
from .research_flow_activity import RadarActivity, RadarModelCall
from .run_events import append_event, read_events, verify_events, write_events
from .storage import now_iso, read_json, sha256_bytes, sha256_file, write_json_atomic

SCHEMA = "research-session-0.1"
STAGES = (
    ("problem", "抽取问题空间"), ("radar", "技术雷达与改进方案"),
    ("method", "方法准备与静态验收"), ("experiment", "实验方案与RQ统计"),
    ("paper", "全篇占位论文与图表"), ("results", "正式实验与自动填表"),
)
STAGE_IDS = tuple(item[0] for item in STAGES)
SOURCES = {"local", "real", "arxiv", "fixture"}
# Design/197: post-placeholder optional artwork jobs. One slot per kind; the two kinds may run
# concurrently (disjoint read/write fields) while same-kind jobs stay serial.
ASSET_KINDS = ("figure", "table")
ASSET_ACTIONS = {"optimize_paper_figure": "figure", "optimize_paper_tables": "table"}
INSERT_ACTIONS = {"insert_paper_figure": "figure"}
ASSET_JOB_STATUSES = ("running", "succeeded", "needs_review", "failed", "stale", "abandoned")
_PROMPTS = Path(__file__).resolve().parents[1] / "modules" / "research-flow" / "prompts"
LOG = logging.getLogger(__name__)
MAX_CONTEXT_CHARS = 180000


class ResearchFlowError(ValueError):
    pass


class ResearchFlowConflict(ResearchFlowError):
    pass


class StageModelConfigError(ModelRequiredError):
    """A configuration issue that can be shown directly in the stage UI."""


def _require(condition, message):
    if not condition:
        raise ResearchFlowError(message)


def _decision(checkpoint, object_id, content_sha256, dependency_sha256, payload, stage, source="product_confirmation"):
    """A scoped product decision record; it is not a formal G1/G2/S5b/G5 signature."""
    reason = str(payload.get("human_reason") or "").strip()[:1000]
    return {
        "checkpoint": checkpoint,
        "object_id": str(object_id or ""),
        "content_sha256": str(content_sha256 or ""),
        "dependency_sha256": [str(item) for item in (dependency_sha256 or []) if item],
        "decision": "accept",
        "human_reason": reason,
        "stage": stage,
        "at": now_iso(),
        "source": source
    }


def _review_design(design):
    if not isinstance(design, dict):
        return design
    result = {key: design.get(key) for key in ("methods", "datasets", "metrics", "conditions",
            "rationale", "decision_criteria", "answerability")}
    if design.get("splits") and design["splits"] != ["default"]:
        result["splits"] = design["splits"]
    return result


def _inside(root, path):
    root, path = Path(root).resolve(), Path(path).resolve()
    try:
        path.relative_to(root)
    except ValueError:
        raise ResearchFlowError("路径必须在本研究项目范围内")
    return path


def _repository_url(value):
    text = str(value or "").strip()
    if not text:
        return ""
    parsed = urlparse(text)
    parts = parsed.path.strip("/").split("/")
    _require(parsed.scheme == "https" and parsed.hostname == "github.com"
             and not parsed.username and not parsed.password and not parsed.query
             and not parsed.fragment and len(parts) >= 2,
             "请提供不含登录信息的公开 GitHub 仓库地址")
    owner, repository = parts[:2]
    if repository.endswith(".git"):
        repository = repository[:-4]
    _require(all(re.fullmatch(r"[A-Za-z0-9_.-]+", part) and part not in (".", "..")
                 for part in (owner, repository)), "仓库地址无效")
    return "https://github.com/%s/%s" % (owner, repository)


def _source_context(literature, observations="", *, whole_papers=False, byte_budget=None, include_partial=False):
    blocked = {item.get("source_id") for item in literature.get("hits", [])
               if item.get("full_text") is False}
    documents = []
    for document in literature.get("documents") or []:
        if document.get("source_id") in blocked:
            continue
        for index, section in enumerate(document.get("sections") or []):
            text = str(section.get("text") or "").strip()
            if text:
                documents.append({
                    "ref": "%s-P%d" % (document["source_id"], index + 1),
                    "source_id": document["source_id"], "title": document.get("title", ""),
                    "section": section.get("name", ""), "page": section.get("page"),
                    "text": text, "kind": "literature",
                })
    complete_sources = {document["source_id"] for document in documents}
    if not documents or whole_papers or include_partial:
        grouped = {}
        titles = {hit.get("source_id"): hit.get("title", "") for hit in literature.get("hits") or []}
        for span in literature.get("spans") or []:
            source = str(span.get("source_id") or "")
            if not source or source in blocked or source in complete_sources:
                continue
            key = (source, str(span.get("section") or ""), span.get("page"))
            grouped.setdefault(key, []).append(str(span.get("text") or ""))
        for index, (key, parts) in enumerate(grouped.items()):
            source, section, page = key
            documents.append({"ref": "%s-C%d" % (source, index + 1), "source_id": source,
                              "title": titles.get(source, ""), "section": section,
                              "page": page, "text": "\n".join(parts), "kind": "literature"})
    if observations.strip():
        documents.append({"ref": "OBS-USER", "source_id": "OBS-USER", "title": "用户实验与讨论观察",
                          "section": "User observations", "page": None,
                          "text": observations.strip(), "kind": "unverified_observation"})
    if whole_papers:
        return _whole_paper_context(documents, complete_sources, byte_budget)
    def section_priority(document):
        heading = str(document.get("section") or "") + "\n" + document["text"]
        preferred = re.search(r"(?im)^\s*(?:\d+(?:\.\d+)*[ .]*)?(?:discussion|limitations?|experimental|experiments?|evaluation|results|讨论|局限|实验|结果)(?:\b|\s|：|:)", heading)
        return 0 if preferred else 1
    documents.sort(key=section_priority)
    sources = list(dict.fromkeys(item["source_id"] for item in documents))
    remaining = {source: MAX_CONTEXT_CHARS // max(1, len(sources)) for source in sources}
    selected, omitted = [], []
    for document in documents:
        available = remaining[document["source_id"]]
        if available <= 0:
            omitted.append(document["ref"])
            continue
        row = dict(document)
        row["text"] = row["text"][:available]
        row["truncated"] = len(row["text"]) < len(document["text"])
        remaining[row["source_id"]] -= len(row["text"])
        selected.append(row)
    return selected, {"omitted_refs": omitted, "truncated_refs": [row["ref"] for row in selected if row["truncated"]],
                      "source_count": len(sources), "text_characters": sum(len(row["text"]) for row in selected)}


def _whole_paper_context(documents, complete_sources, byte_budget=None):
    from .research_flow_reading import json_bytes

    grouped = {}
    for document in documents:
        grouped.setdefault(document["source_id"], []).append(document)
    selected, omitted = [], []
    remaining = MAX_CONTEXT_CHARS if byte_budget is None else byte_budget
    for source_id, rows in grouped.items():
        text = "\n\n".join(row["text"] for row in rows)
        ref = source_id + "-FULL" if source_id in complete_sources else source_id + "-AVAILABLE"
        position, sections = 0, []
        for row in rows:
            sections.append({"section": row["section"], "page": row["page"], "offset": position})
            position += len(row["text"]) + 2
        paper = dict(rows[0], ref=ref, text=text, sections=sections,
                     complete_text=source_id in complete_sources, truncated=False)
        cost = len(text) if byte_budget is None else json_bytes(paper) + 2
        if cost > remaining:
            omitted.append(ref)
            continue
        selected.append(paper)
        remaining -= cost
    return selected, {"omitted_refs": omitted, "truncated_refs": [],
                      "incomplete_refs": [row["ref"] for row in selected
                                          if row["kind"] == "literature" and not row["complete_text"]],
                      "source_count": len(grouped), "text_characters": sum(len(row["text"]) for row in selected),
                      "paper_budget_bytes": byte_budget}


def _resolve_context_ref(raw_ref, by_ref):
    raw = str(raw_ref or "").strip()
    if not raw:
        raise ResearchFlowError("模型引文缺少来源编号")
    candidates = [raw]
    patterns = (
        r"\s*[,;:#/]\s*(?:section|sec\.?|chapter|page|p\.?)\s*.*$",
        r"\s+(?:section|sec\.?|chapter|page|p\.?)\s*.*$",
        r"\s*[（(]\s*(?:section|sec\.?|chapter|page|p\.?|第)\s*.*$",
        r"\s*§\s*.*$",
    )
    for pattern in patterns:
        base = re.sub(pattern, "", raw, flags=re.IGNORECASE).strip()
        if base and base not in candidates:
            candidates.append(base)
    matches = [candidate for candidate in candidates if candidate in by_ref]
    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        raise ResearchFlowError("模型引文的来源编号存在歧义：%s" % raw[:120])
    raise ResearchFlowError("模型引用的来源编号不在本轮阅读材料中：%s" % raw[:120])


_PDF_HYPHEN_BREAK = re.compile(r"(?<=[A-Za-z])-[ \t]*(?:\r?\n|\r)[ \t]*(?=[A-Za-z])")


def _normalize_pdf_quote_text(value, drop_hyphen):
    chars, offsets = [], []
    index = 0
    while index < len(value):
        char = value[index]
        if char == "-" and index > 0 and value[index - 1].isalpha():
            following = index + 1
            while following < len(value) and value[following] in " \t\r\n":
                following += 1
            if following < len(value) and value[following].isalpha():
                if not drop_hyphen:
                    chars.append("-")
                    offsets.append(index)
                index = following
                continue
        if char.isspace():
            if chars and chars[-1] != " ":
                chars.append(" ")
                offsets.append(index)
            index += 1
            continue
        chars.append(char)
        offsets.append(index)
        index += 1
    if chars and chars[-1] == " ":
        chars.pop()
        offsets.pop()
    return "".join(chars), offsets


def _find_quote_match(quote, source, normalized_cache):
    original = source["text"]
    position = original.find(quote)
    if position >= 0:
        return position, quote
    pattern = r"\s+".join(re.escape(part) for part in quote.split())
    match = re.search(pattern, original)
    if match is not None:
        return match.start(), match.group()
    if _PDF_HYPHEN_BREAK.search(original) is None:
        return None
    ref = source["ref"]
    if ref not in normalized_cache:
        normalized_cache[ref] = {
            True: _normalize_pdf_quote_text(original, True),
            False: _normalize_pdf_quote_text(original, False),
        }
    normalized_quote = " ".join(quote.split())
    for drop_hyphen in (True, False):
        normalized_source, offsets = normalized_cache[ref][drop_hyphen]
        position = normalized_source.find(normalized_quote)
        if position < 0:
            continue
        start = offsets[position]
        end = offsets[position + len(normalized_quote) - 1] + 1
        return start, original[start:end]
    return None


def _quote_spans(quotes, context, prefix):
    _require(isinstance(quotes, list) and quotes, "模型需要给出可核对的原文引句")
    by_ref = {row["ref"]: row for row in context}
    normalized_cache = {}
    spans = []
    for quote in quotes:
        _require(isinstance(quote, dict), "原文引用格式不正确")
        ref = _resolve_context_ref(quote.get("ref"), by_ref)
        source = by_ref[ref]
        text = str(quote.get("quote") or "").strip()
        _require(len(" ".join(text.split())) >= 12, "模型引用的引文不足 12 个字符")
        match = _find_quote_match(text, source, normalized_cache)
        _require(match is not None, "模型引文未在指定来源的已读文本中找到")
        position, text = match
        location = next((section for section in reversed(source.get("sections", []))
                         if section["offset"] <= position), source)
        span_id = prefix + canonical_sha256({"ref": ref, "quote": text})[:16]
        spans.append({"span_id": span_id, "source_id": source["source_id"], "section": location["section"],
                      "page": location["page"], "text": text, "context_ref": ref,
                      "text_start": position, "origin_kind": source["kind"]})
    return spans


def _local_retrieval(literature):
    receipt = literature.get("retrieval_receipt")
    if not receipt or not literature.get("local_corpus"):
        return None
    downloads = receipt["downloaded"]
    return {"corpus_path": literature["local_corpus"], "candidate_count": receipt["candidate_count"],
            "downloaded_count": len(downloads),
            "routes": [dict(row, downloaded=sum(paper.get("query_id") == row["query_id"] for paper in downloads))
                       for row in receipt["query_plan"]]}


def _repositories(context, role):
    found = {}
    for document in context:
        for raw in re.findall(r"https://github\.com/[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+", document["text"]):
            try:
                url = _repository_url(raw.rstrip(".,;"))
            except ResearchFlowError:
                continue
            found.setdefault(url, {"url": url, "source_ref": document["ref"], "role": role})
    return list(found.values())


class ResearchFlowService:
    def __init__(self, project: Path, *, source_root: Path, local_corpus=None, real_corpus=None,
                 gateway=None, executor=None, asset_executor=None):
        self.project = Path(project).resolve()
        self.source_root = Path(source_root).resolve()
        self.executor_settings_path = self.source_root / "runtime_data" / "method-executor.json"
        self.local_corpus = Path(local_corpus) if local_corpus else None
        self.real_corpus = Path(real_corpus) if real_corpus else None
        self.gateway = gateway
        self.executor = executor or ThreadPoolExecutor(max_workers=2, thread_name_prefix="research-flow")
        self._owns_executor = executor is None
        # Asset jobs get their own pool: two long DSH tasks must not starve whole-paper
        # generation for other sessions on the shared executor (design/197 §4.3).
        self.asset_executor = asset_executor or ThreadPoolExecutor(max_workers=2, thread_name_prefix="research-flow-asset")
        self._owns_asset_executor = asset_executor is None
        self._futures = {}
        self._asset_futures = {}
        self._mutex = threading.RLock()

    def shutdown(self):
        if self._owns_executor:
            self.executor.shutdown(wait=False)
        if self._owns_asset_executor:
            self.asset_executor.shutdown(wait=False)

    def capabilities(self):
        return {"local_corpus": bool(self.local_corpus and self.local_corpus.is_dir()),
                "real_corpus": bool(self.real_corpus and self.real_corpus.is_file()),
                "network_sources": ["arxiv"], "project_label": self.project.name,
                "rq_matrix_reuse": True, "paper_asset_optimization": True,
                "stages": [{"id": key, "label": label} for key, label in STAGES]}

    def _domain_decision(self, domain, config, payload):
        scope = {"domain": domain, "source": config["source"], "technology_source": config["technology_source"]}
        return dict(_decision("H0", domain, canonical_sha256(scope), [], payload,
                              "problem", source="research_input"), value=domain, scope="research_input")

    def _root(self, session_id):
        return run_dir(self.project, session_id)

    @contextmanager
    def _lock(self, session_id):
        root = self._root(session_id)
        if not root.is_dir():
            raise FileNotFoundError(session_id)
        lock = root / ".research-session.lock"
        token = "%s:%s" % (os.getpid(), uuid.uuid4().hex)
        try:
            descriptor = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
        except FileExistsError:
            raise ResearchFlowConflict("研究状态正在更新，请刷新后再操作")
        try:
            os.write(descriptor, token.encode("ascii"))
            os.close(descriptor)
            yield root
        finally:
            if lock.is_file() and lock.read_text(encoding="ascii") == token:
                lock.unlink()

    def _load(self, session_id):
        root = self._root(session_id)
        path = _inside(root, root / "research-session.json")
        events = read_events(root / "research-events.ndjson")
        _require(verify_events(events)["ok"], "研究事件记录已损坏，不能继续")
        if events and isinstance(events[-1].get("payload", {}).get("session"), dict):
            state = events[-1]["payload"]["session"]
        else:
            state = read_json(path)
        if not isinstance(state, dict):
            raise FileNotFoundError(session_id)
        _require(state.get("schema_version") == SCHEMA and state.get("session_id") == session_id,
                 "研究会话格式不正确")
        return deepcopy(state)

    def _commit(self, state, kind):
        root = self._root(state["session_id"])
        state["revision"] += 1
        state["updated_at"] = now_iso()
        events = read_events(root / "research-events.ndjson")
        _require(verify_events(events)["ok"], "研究事件记录已损坏")
        append_event(events, kind, state["current_stage"], {"session": deepcopy(state)})
        write_events(root / "research-events.ndjson", events)
        write_json_atomic(root / "research-session.json", state)

    def _stage(self, state, stage_id=None):
        return next(item for item in state["stages"] if item["id"] == (stage_id or state["current_stage"]))

    def _read_ref(self, state, reference):
        root = self._root(state["session_id"])
        path = _inside(root, root / reference["path"])
        _require(path.is_file(), "上游产物缺失，请回到对应阶段重新生成")
        content = path.read_bytes()
        _require(sha256_bytes(content) == reference["sha256"], "上游产物已变化，请回到对应阶段重新生成")
        return json.loads(content.decode("utf-8"))

    def _artifact(self, state, stage_id):
        reference = self._stage(state, stage_id).get("artifact_ref")
        _require(reference is not None, "需要先完成上游阶段：" + stage_id)
        return self._read_ref(state, reference)

    def _write(self, state, stage_id, name, value, kind="json"):
        root = self._root(state["session_id"])
        attempt = self._stage(state, stage_id)["attempt"]
        path = _inside(root, root / "stages" / stage_id / str(attempt) / name)
        path.parent.mkdir(parents=True, exist_ok=True)
        if kind == "json":
            write_json_atomic(path, value)
        elif kind == "pdf":
            path.write_bytes(value)
        else:
            with open(str(path), "w", encoding="utf-8", newline="\n") as handle:
                handle.write(value)
        reference = {"id": "%s-%d-%s" % (stage_id, attempt, name), "name": name, "stage": stage_id,
                     "path": path.relative_to(root).as_posix(), "sha256": sha256_file(path), "kind": kind}
        state["artifacts"].append(reference)
        return reference

    def _save_stage(self, state, stage_id, artifact):
        name = "artifact-%s.json" % canonical_sha256(artifact)[:16]
        reference = self._write(state, stage_id, name, artifact)
        self._stage(state, stage_id)["artifact_ref"] = reference
        paper = artifact.get("paper") if stage_id == "results" else artifact if stage_id == "paper" else None
        if paper and paper.get("markdown"):
            self._write(state, stage_id, "working-paper.md" if stage_id == "results" else "pre-experiment-paper.md", paper["markdown"], "markdown")
            if paper.get("latex"):
                basename = "working-paper" if stage_id == "results" else "pre-experiment-paper"
                source = self._write(state, stage_id, basename + ".tex", paper["latex"], "latex")
                if paper.get("latex_template"):
                    from .research_flow_latex import LatexCompileError, compile_working_latex, paper_latex_assets

                    compile_status = {"engine": "XeTeX", "source_sha256": source["sha256"]}
                    try:
                        assets = tuple(paper_latex_assets(paper))
                        content = compile_working_latex(paper["latex"], assets)
                        pdf = self._write(state, stage_id, basename + ".pdf", content, "pdf")
                        for asset_name, asset_bytes in assets:
                            self._write(state, stage_id, asset_name, asset_bytes, "pdf")
                        compile_status.update(status="compiled", pdf_sha256=pdf["sha256"])
                    except LatexCompileError as exc:
                        compile_status.update(status="compile_failed", error=str(exc))
                    self._write(state, stage_id, basename + "-compile.json", compile_status)
            for figure in paper.get("figures") or []:
                identifier = str(figure.get("figure_id") or "")
                if figure.get("svg") and re.fullmatch(r"[A-Za-z0-9_-]+", identifier):
                    self._write(state, stage_id, identifier + ".svg", figure["svg"], "image")

    def _public(self, state):
        public = deepcopy(state)
        for stage in public["stages"]:
            stage["artifact"] = None
            if stage["id"] == "radar" and stage["attempt"]:
                stage["activity"] = RadarActivity.history(self._root(state["session_id"]), stage["attempt"])
            if stage.get("artifact_ref"):
                try:
                    stage["artifact"] = self._read_ref(state, stage["artifact_ref"])
                    if stage["id"] == "results" and stage["status"] in ("needs_input", "needs_execution"):
                        self._show_execution_inputs(state, stage["artifact"]["execution_plan"])
                except ResearchFlowError as exc:
                    stage["status"], stage["error"] = "needs_input", str(exc)
            stage.pop("artifact_ref", None)
        future = self._futures.get(state["session_id"])
        stage_running = any(item.get("status") == "running" for item in public["stages"])
        asset_active = bool(self._active_asset_kinds(state["session_id"]))
        if public["status"] == "running" and stage_running and (future is None or future.done()):
            public["interrupted"] = True
        elif public["status"] == "running" and not stage_running and not asset_active:
            # Session-level running came only from (now interrupted or finished) asset jobs;
            # readers see a waiting workspace while the old draft stays readable (design/197 §4.3).
            public["status"] = "waiting"
        public["paper_asset_jobs"] = self._public_asset_jobs(state)
        for artifact in public["artifacts"]:
            artifact["url"] = "/api/research/flows/%s/artifacts/%s" % (state["session_id"], artifact["id"])
            artifact.pop("path", None)
        public.pop("input_refs", None)
        public.pop("generation_token", None)
        return public

    def _show_execution_inputs(self, state, plan):
        from .research_flow_execution import REPLAY_DATASET, execution_failure, replay_data_input

        attempt = self._root(state["session_id"]) / "execution" / "confirmatory" / plan["attempt_id"]
        receipt = read_json(attempt / "receipt.json")
        if receipt and receipt.get("plan_sha256") == plan["plan_sha256"] and not receipt.get("verified"):
            plan["execution_error"] = execution_failure(attempt, receipt)
        if "data_input" not in plan and plan.get("harness", {}).get("datasets") == [REPLAY_DATASET]:
            experiment = self._read_ref(state, state["input_refs"]["experiment_plan"])
            workspace = self.project / plan["paths"]["workspace"]
            data_input = replay_data_input(plan["harness"], experiment, workspace)
            if data_input and (data_input["missing_files"] or data_input.get("error")):
                plan["data_input"] = data_input

    def _public_asset_jobs(self, state):
        jobs = deepcopy(state.get("paper_asset_jobs") or {})
        root = self._root(state["session_id"])
        for kind in ASSET_KINDS:
            job = jobs.get(kind)
            if job is None:
                jobs[kind] = None
                continue
            job.pop("job_token", None)
            if job.get("status") == "running":
                future = self._asset_futures.get((state["session_id"], kind))
                if future is None or future.done():
                    job["interrupted"] = True
                else:
                    # Live progress comes from the job directory only; it never commits and so
                    # never bumps the revision other buttons depend on (design/197 §4.3).
                    phase = ""
                    try:
                        progress = read_json(_inside(root, root / "stages" / "paper" / "jobs"
                                                     / str(job.get("job_id") or "") / "progress.json"))
                        candidate = progress.get("phase") if isinstance(progress, dict) else None
                        phase = candidate if isinstance(candidate, str) else ""
                    except (ResearchFlowError, OSError, ValueError):
                        phase = ""
                    job["progress"] = phase
        return jobs

    def get(self, session_id):
        with self._mutex:
            return self._public(self._load(session_id))

    def list(self):
        sessions = []
        if (self.project / "runs").is_dir():
            for path in sorted((self.project / "runs").glob("RUN-*/research-session.json"), reverse=True)[:100]:
                try:
                    state = self._load(path.parent.name)
                except (ResearchFlowError, OSError, ValueError):
                    continue
                sessions.append({key: state[key] for key in ("session_id", "domain", "status", "current_stage", "updated_at", "revision")})
        return {"sessions": sessions, "capabilities": self.capabilities()}

    def artifact_path(self, session_id, artifact_id):
        state = self._load(session_id)
        reference = next((item for item in state["artifacts"] if item["id"] == artifact_id), None)
        if reference is None:
            raise FileNotFoundError(artifact_id)
        root = self._root(session_id)
        path = _inside(root, root / reference["path"])
        _require(path.is_file() and sha256_file(path) == reference["sha256"], "产物已变化，无法作为原版本下载")
        return path

    def create(self, payload):
        domain = str(payload.get("domain") or "").strip()
        source = str(payload.get("source") or "local")
        technology_source = str(payload.get("technology_source") or source)
        legacy_count = payload.get("max_sources")
        count = 32 if legacy_count is None else legacy_count
        technology_count = payload.get("technology_max_sources")
        if technology_count is None:
            technology_count = 24 if legacy_count is None else count
        _require(2 <= len(domain) <= 500, "研究领域需要2至500个字符")
        _require(source in SOURCES and technology_source in SOURCES, "请选择受支持的文献来源")
        _require(all(type(value) is int and 1 <= value <= 50 for value in (count, technology_count)),
                 "领域和跨域的全文预算各为1至50篇")
        _require((source == "fixture") == (technology_source == "fixture"), "演练资料与真实技术资料不能混用")
        _require(isinstance(payload.get("allow_network", False), bool), "联网许可必须明确选择")
        _require("arxiv" not in (source, technology_source) or payload.get("allow_network") is True, "arXiv检索需要明确同意联网")
        _require(type(payload.get("allow_publication_lookup", False)) is bool, "发表记录联网许可必须明确选择")
        observations = str(payload.get("observations") or "").strip()
        _require(len(observations) <= 20000, "实验与讨论观察最多20000字符")
        layout = payload.get("layout") or {}
        _require(isinstance(layout, dict), "篇幅设置必须为对象")
        from .research_flow_writing import default_paper_layout

        layout = dict(default_paper_layout(), **layout)
        config = {"source": source, "technology_source": technology_source,
                  "allow_publication_lookup": bool(payload.get("allow_publication_lookup")),
                  "allow_network": bool(payload.get("allow_network")), "max_sources": count,
                  "technology_max_sources": technology_count,
                  "observations": observations, "repository_url": _repository_url(payload.get("repository_url")),
                  "repository_path": "", "execution": {}, "layout": dict(layout)}
        reading_path = str(payload.get("reading_repository_path") or "").strip()
        if reading_path:
            self._set_repository({"config": config}, {"repository_path": reading_path})
        config["reading_repository_path"] = config["repository_path"]
        with self._mutex:
            init_project(self.project, "六阶段研究工作区")
            root = new_run_dir(self.project)
        state = {"schema_version": SCHEMA, "session_id": root.name, "run_id": root.name,
                 "domain": domain, "revision": 0, "created_at": now_iso(), "updated_at": now_iso(),
                 "status": "waiting", "current_stage": "problem", "config": config,
                 "stages": [{"id": key, "label": label, "status": "pending", "attempt": 0,
                             "error": "", "artifact_ref": None} for key, label in STAGES],
                 "decisions": {"domain": self._domain_decision(domain, config, payload)},
                 "input_refs": {}, "artifacts": [], "warnings": [], "submission_ready": False,
                 "paper_asset_jobs": {}}
        with self._lock(root.name):
            self._commit(state, "research.domain_selected")
        return self._start(root.name, "problem", state["revision"])

    def _model(self, module, purpose):
        from urllib.parse import urlsplit

        from .adapters.research_models import model_for_profile
        from .models import GatewayModelPort, GatewayStore, ModelGateway
        from .models.store import default_store_path

        gateway = self.gateway or ModelGateway(GatewayStore(default_store_path()))
        store = gateway.store
        bound = store.bindings.get(module)
        if bound:
            profile = store.profiles.get(bound)
            if profile and store.provider(profile.provider_id).kind == "host_agent":
                raise StageModelConfigError("当前阶段绑定了宿主模型，请在阶段绑定中选择 API 模型。")
            model, _ = model_for_profile(bound, module=module, purpose=purpose, gateway=gateway, strict=False)
            if model is None:
                raise StageModelConfigError("阶段绑定的模型 %s 不可用，请检查模型档案和供应商密钥。" % bound)
            if isinstance(model, GatewayModelPort):
                # Research-stage JSON generation can take minutes; connectivity probes keep the gateway default.
                model.request_timeout = 600
            return model
        profile_ids = dict.fromkeys(
            ["deepseek-flash-max", "deepseek"] + sorted(store.profiles)
        )
        for profile_id in profile_ids:
            profile = store.profiles.get(profile_id)
            if profile is None:
                continue
            provider = store.provider(profile.provider_id)
            endpoint = urlsplit(provider.base_url)
            if (provider.kind != "openai_compatible" or endpoint.scheme != "https"
                    or endpoint.netloc.lower() not in ("api.deepseek.com", "api.deepseek.com:443")):
                continue
            model, _ = model_for_profile(profile_id, module=module, purpose=purpose, gateway=gateway, strict=False)
            if model is not None:
                if isinstance(model, GatewayModelPort):
                    model.request_timeout = 600
                return model
        raise StageModelConfigError("当前阶段尚未绑定模型，也没有可用的 DeepSeek 默认配置。请在阶段绑定中选择模型。")

    def _bound_model(self, module, purpose):
        """Model for an optional role: only an explicit binding counts, and an unusable one falls back to None."""
        from .models import GatewayStore, ModelGateway
        from .models.store import default_store_path

        gateway = self.gateway or ModelGateway(GatewayStore(default_store_path()))
        if not gateway.store.bindings.get(module):
            return None
        try:
            return self._model(module, purpose)
        except StageModelConfigError:
            return None

    def _retrieve(self, state, role, query, model, activity=None):
        from .adapters.research_models import _complete_json
        from .adapters.fixture_retriever import FixtureRetriever
        from .adapters.local_document_retriever import LocalDocumentRetriever
        from .adapters.real_corpus_retriever import RealCorpusRetriever
        from .adapters.simple_parser import SimpleParser
        from .modules.literature import LiteratureAgent, LiteratureRequest
        from .specs import SpecStore

        config = state["config"]
        source = config["source" if role == "problem" else "technology_source"]
        count = config["max_sources"] if role == "problem" else config.get("technology_max_sources", config["max_sources"])
        if source == "arxiv":
            from .arxiv_harvest import harvest, write_receipt
            lookup = None
            if role == "problem" and state["config"].get("allow_publication_lookup"):
                from .adapters.ccf_publication import ccf_verifier
                lookup = ccf_verifier()
            prompt = (_PROMPTS / "literature-search-routes.md").read_text(encoding="utf-8")
            inputs = {"scope": query, "role": role}
            if role == "problem":
                inputs["coverage_feedback"] = config.get("feedback", {}).get("problem", "")
            if role == "technology":
                decision = state["decisions"].get("problem", {})
                stage_card = decision.get("stage_card") or {}
                inputs["stage_card"] = dict(stage_card, label="functional intervention") if decision.get("cross_domain_function") else stage_card
                if decision.get("cross_domain_function"):
                    inputs["retrieval_target"] = {
                        "function_goal": decision.get("cross_domain_function") or stage_card.get("purpose", ""),
                        "inputs": stage_card.get("inputs", []), "outputs": stage_card.get("outputs", []),
                        "constraints": stage_card.get("constraints", []),
                    }
            query_model = RadarModelCall(model, activity, "生成 arXiv 检索词", inputs) if activity else model
            terms = _complete_json(query_model, prompt, inputs, strict=True)
            def parse_routes(payload):
                routes, invalid, seen = [], [], set()
                raw_routes = payload.get("routes")
                if not isinstance(raw_routes, list):
                    raw_routes = [{"query": payload.get(key), "purpose": ""} for key in ("query", "alternate_query")]
                for row in raw_routes[:4]:
                    if not isinstance(row, dict) or not isinstance(row.get("query"), str):
                        continue
                    term = row["query"].strip()
                    normalized = " ".join(term.casefold().split())
                    if not term or normalized in seen:
                        continue
                    seen.add(normalized)
                    if 1 <= len(term) <= 160 and re.search(r"[A-Za-z]", term):
                        routes.append({"query": term, "purpose": str(row.get("purpose") or "")})
                    else:
                        invalid.append(term)
                return routes, invalid

            routes, invalid_queries = parse_routes(terms)
            if invalid_queries:
                repaired = _complete_json(query_model, prompt + "\n\nRepair the invalid search routes. Return the same JSON shape with non-empty English queries of at most 160 characters. Prefer short focused phrases, use established acronyms or method names when needed, and do not join multiple requirements with AND.",
                                          {"task": "repair_search_routes", "routes": terms.get("routes") if isinstance(terms.get("routes"), list) else routes,
                                           "invalid_queries": invalid_queries}, strict=True)
                routes, _ = parse_routes(repaired)
            _require(routes, "模型未给出有效检索词")
            stage_id = "problem" if role == "problem" else "radar"
            attempt = self._stage(state, stage_id)["attempt"]
            target = self._root(state["session_id"]) / "inputs" / role / ("attempt-%d" % attempt)
            search_query = routes[0]["query"]
            receipt = harvest(search_query, target, allow_network=config["allow_network"],
                              planned_routes=routes, expand=False, max_sources=count,
                              max_results_per_query=min(count * 3, 50), publication_lookup=lookup,
                              sort_by="relevance", **({"on_progress": activity.report} if activity else {}))
            adaptation = None
            route_stats = [{"query": row.get("query"), "hits": row.get("hits"), "status": row.get("status")}
                           for row in receipt.query_plan]
            zero_hit_routes = [row["query"] for row in route_stats if row["hits"] == 0 and row["status"] == "ok"]
            stopwords = {"a", "an", "the", "and", "or", "of", "for", "in", "on", "to", "with", "using"}
            token_sets = [set(re.findall(r"[a-z0-9]+", row["query"].casefold())) - stopwords for row in routes]
            pair_scores = []
            for index, left in enumerate(token_sets):
                for right in token_sets[index + 1:]:
                    pair_scores.append(len(left & right) / max(1, len(left | right)))
            lexical_homogeneous = len(routes) >= 2 and bool(pair_scores) and sum(pair_scores) / len(pair_scores) >= 0.45
            search_errors = [detail for detail in receipt.errors if detail.startswith("search failed")]
            forced_reasons = []
            if zero_hit_routes:
                forced_reasons.append("zero_hit_routes")
            if search_errors and (receipt.candidates or receipt.downloaded):
                forced_reasons.append("partial_search_failure")
            if receipt.status == "ok" and receipt.literature is None and not receipt.candidates:
                forced_reasons.append("no_candidates")
            candidate_titles_by_route = {}
            for candidate in receipt.candidates:
                candidate_titles_by_route.setdefault(candidate.get("query_id", ""), []).append(candidate.get("title", ""))
            low_yield = bool(receipt.candidates) and len(receipt.candidates) < max(4, count // 2)
            should_audit = bool(forced_reasons or (len(routes) >= 2 and (lexical_homogeneous or low_yield)))
            if should_audit and receipt.status != "blocked" and (not search_errors or receipt.candidates or receipt.downloaded):
                target.mkdir(parents=True, exist_ok=True)
                write_json_atomic(target / "harvest-receipt-initial.json", receipt.to_dict())
                initial_receipt = receipt.to_dict()
                initial_candidate_count = len(receipt.candidates)
                initial_downloaded_count = len(receipt.downloaded)
                try:
                    reviewed = _complete_json(query_model, prompt + "\n\nReview the real retrieval receipt before deciding whether a follow-up is needed. Candidate titles are clues, not evidence. Decide whether the routes cover materially different mechanisms or evaluation angles; lexical overlap is only a hint. Return JSON {\"needs_followup\":true|false,\"reason\":\"...\",\"routes\":[{\"query\":\"...\",\"purpose\":\"...\"}]}. If a follow-up is needed, rewrite only the missing or weak routes, preserve useful coverage, broaden zero-hit or request-failed routes by dropping modifiers and using established broader terms, and keep the download budget. Do not merely add more constraints to an already narrow query. Do not invent article titles or results.",
                                             {"task": "review_search_routes", "routes": routes, "route_stats": route_stats,
                                              "candidate_titles_by_route": candidate_titles_by_route,
                                              "candidate_count": initial_candidate_count, "downloaded_count": initial_downloaded_count,
                                              "lexical_homogeneous_hint": lexical_homogeneous,
                                              "forced_reasons": forced_reasons,
                                              "previous_candidate_titles": [row.get("title") for row in initial_receipt.get("candidates", [])[:12]]},
                                             strict=True)
                except (ValueError, ModelRequiredError):
                    reviewed = None
                reviewed = reviewed if isinstance(reviewed, dict) else {}
                needs_followup = reviewed.get("needs_followup") is True or bool(forced_reasons)
                repaired_routes = parse_routes(reviewed)[0] if reviewed else []
                if needs_followup and repaired_routes:
                    routes = repaired_routes
                    search_query = routes[0]["query"]
                    receipt = harvest(search_query, target, allow_network=config["allow_network"],
                                      planned_routes=routes, expand=False, max_sources=count,
                                      max_results_per_query=min(count * 3, 50), publication_lookup=lookup,
                                      previous_receipt=initial_receipt,
                                      sort_by="relevance", **({"on_progress": activity.report} if activity else {}))
                    adaptation = {"reasons": forced_reasons + ["model_gap_audit"], "model_reason": str(reviewed.get("reason") or ""),
                                  "lexical_homogeneous_hint": lexical_homogeneous,
                                  "initial_route_stats": route_stats,
                                  "initial_candidate_count": initial_candidate_count,
                                  "initial_downloaded_count": initial_downloaded_count,
                                  "new_candidate_titles": [row.get("title", "") for row in receipt.candidates
                                                           if (row.get("arxiv_id") or row.get("title", "").casefold()) not in
                                                           {prior.get("arxiv_id") or prior.get("title", "").casefold()
                                                            for prior in initial_receipt.get("candidates", [])}][:12],
                                  "repaired_routes": routes,
                                  "final_candidate_count": len(receipt.candidates),
                                  "final_downloaded_count": len(receipt.downloaded),
                                  "new_downloaded_count": receipt.new_downloaded_count,
                                  "reused_existing_count": receipt.reused_existing_count,
                                  "final_route_stats": [{"query": row.get("query"), "hits": row.get("hits"), "status": row.get("status")}
                                                        for row in receipt.query_plan]}
                else:
                    adaptation = {"reasons": forced_reasons + ["model_gap_audit"], "model_reason": str(reviewed.get("reason") or ""),
                                  "needs_followup": False, "lexical_homogeneous_hint": lexical_homogeneous,
                                  "initial_route_stats": route_stats}
            write_receipt(receipt, target)
            if receipt.literature is None:
                if receipt.status == "blocked":
                    raise ResearchFlowError("当前会话未允许 arXiv 联网检索。")
                search_errors = [detail for detail in receipt.errors if detail.startswith("search failed")]
                if search_errors and len(search_errors) == len(receipt.query_plan):
                    raise ResearchFlowError("arXiv 查询请求失败（%s）。请重试当前步骤。" % search_errors[0][:180])
                if receipt.downloaded:
                    raise ResearchFlowError("已下载 %d 篇 arXiv 论文，正文解析失败。可查看本轮检索回执。" % len(receipt.downloaded))
                if receipt.candidates:
                    raise ResearchFlowError("arXiv 命中 %d 篇候选，但未下载到 PDF。可查看本轮检索回执。" % len(receipt.candidates))
                raise ResearchFlowError("arXiv 未返回候选论文（%s）。可重试当前步骤。" % "；".join(row["query"] for row in routes))
            result = dict(receipt.literature)
            result["retrieval_receipt"] = receipt.to_dict()
            if adaptation is not None:
                result["retrieval_adaptation"] = adaptation
            result["local_corpus"] = (target / "corpus").relative_to(self._root(state["session_id"])).as_posix()
            result["query"] = search_query
            result["documents"] = self._full_documents(result, LocalDocumentRetriever(target / "corpus"))
            if role == "problem":
                priority_dois = {row["publication"].get("doi") for row in receipt.downloaded
                                 if row.get("publication", {}).get("status") == "verified_ccf_a"}
                result["documents"].sort(
                    key=lambda row: str(row.get("doi") or "").strip().casefold() in priority_dois, reverse=True)
            return result
        if source == "local":
            _require(self.local_corpus is not None and self.local_corpus.is_dir(), "本地全文语料尚未配置")
            retriever, scope = LocalDocumentRetriever(self.local_corpus), "local"
        elif source == "real":
            _require(self.real_corpus is not None and self.real_corpus.is_file(), "真实冻结语料尚未配置")
            retriever, scope = RealCorpusRetriever(self.real_corpus), "real"
        else:
            retriever, scope = FixtureRetriever(), "fixture"
        result = LiteratureAgent(SpecStore().load("literature"), retriever,
                                 SimpleParser(max_spans_per_source=4000)).run(LiteratureRequest(
            question=query, max_sources=count, source_scope=[scope], coverage_plan=True,
        )).to_dict()
        result["query"] = query
        result["documents"] = self._full_documents(result, retriever)
        return result

    @staticmethod
    def _full_documents(result, retriever):
        documents = []
        for hit in result.get("hits") or []:
            if hit.get("full_text"):
                document = retriever.full_text(hit["source_id"])
                if isinstance(document, dict):
                    documents.append(dict(document, source_id=hit["source_id"], title=hit.get("title", "")))
        return documents

    def _problem(self, state):
        from .adapters.research_models import _complete_json
        from .research_frame_generic import compile_generic_research_frame
        from .research_flow_m1 import (audit_and_repair, build_paper_reading_notes, build_reading_plan,
            compact_spans, document_reading_context, evidence_spans, flatten_problem_map,
            load_m1_schema, resolve_candidate_evidence, resolve_problem_map)
        from .research_flow_radar import solution_stage_card
        from .research_flow_reading import model_input_budget, repository_context, repository_matches
        model = self._model("literature", "M1 domain problems from experimental/discussion context")
        repair_base = state["config"].get("problem_repair_base")
        previous_candidate, validation_issues = None, []
        if repair_base:
            literature = self._read_ref(state, state["input_refs"]["problem_literature"])
            reading_input = self._read_ref(state, state["input_refs"]["paper_reading_notes"])
            reading_plan = reading_input["plan"]
            reading_notes = reading_input["notes"]
            evidence_candidates = reading_input["evidence_candidates"]
            reading_trace = reading_input.get("model_trace", [])
            reading_context = document_reading_context(literature)
            base_artifact = read_json(self.artifact_path(state["session_id"], repair_base["artifact_id"]))
            previous_candidate = (base_artifact.get("frame") or {}).get("problem_map")
            validation_issues = (base_artifact.get("validation") or {}).get("issues", [])
        else:
            literature = self._retrieve(state, "problem", state["domain"], model)
            reading_plan = build_reading_plan(literature, model=model)
            reading_notes, evidence_candidates, reading_trace = build_paper_reading_notes(
                model, literature, reading_plan, _PROMPTS,
                cache_dir=self._root(state["session_id"]) / "reading-cache", max_workers=4)
            reading_context = document_reading_context(literature)
        reading_path = state["config"].get("reading_repository_path")
        input_budget = model_input_budget(model)
        repo_budget = (32000 if input_budget is None else input_budget // 4) if reading_path else 0
        paper_budget = None if input_budget is None else input_budget - repo_budget
        context, coverage = _source_context(literature, state["config"]["observations"],
                                            whole_papers=True, byte_budget=paper_budget)
        _require(context or any(note.get("status") == "complete" for note in reading_notes),
                 "没有领域全文或实验观察可供阅读，请补充资料")
        reading, excerpts = {"status": "no_local_repository", "files": [], "matches": []}, []
        if reading_path:
            root = _inside(self.source_root, self.source_root / reading_path)
            _require(root != self.source_root and root != self.project and root not in self.project.parents
                     and self.project not in root.parents, "请选择独立的原论文仓库目录")
            _require(root.is_dir(), "用于论文核对的本地仓库路径不存在")
            reading, excerpts = repository_context(root, context, model, byte_budget=repo_budget)
        available_spans = evidence_spans(reading_context)
        span_by_id = {row["span_id"]: row for row in available_spans}
        schema = load_m1_schema()
        response = _complete_json(model,
            (_PROMPTS / "m1-problem-space.md").read_text(encoding="utf-8"),
            {"task": "m1_problem_space", "domain": state["domain"], "contexts": context,
             "available_spans": compact_spans(available_spans), "coverage": coverage,
             "repository_files": excerpts,
             "repository_notes": reading.get("notes", ""),
             "paper_reading_plan": reading_plan, "paper_reading_notes": reading_notes,
             "evidence_candidates": evidence_candidates,
             "previous_candidate": previous_candidate, "validation_issues": validation_issues,
             "revision_feedback": state["config"].get("feedback", {}).get("problem", "")}, strict=True)
        if isinstance(response, dict):
            response.setdefault("repository_matches", [])
        if repair_base and isinstance(response, dict):
            ref_by_source = {row["source_id"]: row["ref"] for row in reading_context}
            preserved = []
            for row in (base_artifact.get("corpus_screening") or {}).get("papers", []):
                if row.get("source_id") in ref_by_source:
                    preserved.append({"ref": ref_by_source[row["source_id"]],
                                      "decision": row.get("decision", "undecided"),
                                      "reason": row.get("reason", "")})
            response["screening"] = preserved
        readable_refs = [row["ref"] for row in reading_context]
        screening_repair = None
        if isinstance(response, dict) and readable_refs and not isinstance(response.get("screening"), list):
            screening_repair = _complete_json(model, (_PROMPTS / "m1-screening-repair.md").read_text(encoding="utf-8"),
                                              {"task": "m1_screening_repair", "domain": state["domain"],
                                               "readable_refs": readable_refs,
                                               "candidate_without_screening": response}, strict=True)
            _require(isinstance(screening_repair, dict) and isinstance(screening_repair.get("screening"), list),
                     "M1 筛选表补全失败")
            response["screening"] = screening_repair["screening"]
        candidate, validation, model_trace = audit_and_repair(
            model, response, span_by_id, schema, _PROMPTS,
            reviewer=self._bound_model("judge", "M1 evidence and counterevidence review"))
        if screening_repair is not None:
            model_trace["screening_repair_response"] = screening_repair
        readable = {row["ref"]: row for row in reading_context}
        refs_by_id = {row["source_id"]: ref for ref, row in readable.items()}
        decisions = {}
        duplicated = set()
        screen_rows = candidate.get("screening")
        _require(isinstance(screen_rows, list) or not readable, "模型未返回领域语料筛选表")
        for row in screen_rows or []:
            if not isinstance(row, dict) or not isinstance(row.get("ref"), str):
                continue
            ref = refs_by_id.get(row["ref"], row["ref"])
            if ref not in readable:
                continue
            if ref in decisions:
                duplicated.add(ref)
            if (row.get("decision") in ("include", "exclude", "undecided")
                    and isinstance(row.get("reason"), str) and row["reason"].strip()):
                decisions[ref] = row
        for ref in readable:
            if ref not in decisions or ref in duplicated:
                decisions[ref] = {"decision": "undecided", "reason": "模型未给出唯一且可核对的筛选决定"}
        included = {ref for ref, row in decisions.items() if row["decision"] == "include"}
        gap = candidate.get("coverage_gap")
        if not isinstance(gap, dict) or not all(isinstance(gap.get(key), str) for key in ("missing", "query")):
            gap = {"missing": "", "query": ""}
        publications_by_title = {row["title"]: row.get("publication", {})
                                 for row in literature.get("retrieval_receipt", {}).get("downloaded", [])}
        by_source = {row["source_id"]: row for row in readable.values()}
        screened = []
        for hit in literature.get("hits", []):
            source = by_source.get(hit["source_id"])
            if source:
                decision = decisions[source["ref"]]
                coverage_kind = "full" if source["complete_text"] else "partial"
            else:
                decision = {"decision": "undecided", "reason": "本轮未读取可定位的正文"}
                coverage_kind = "omitted" if hit.get("full_text") else "unavailable"
            screened.append({"source_id": hit["source_id"], "title": hit["title"],
                             "decision": decision["decision"], "reason": decision["reason"],
                             "reading": coverage_kind, "characters": len(source["text"]) if source else 0,
                             "pages": sorted({row["page"] for row in source.get("sections", []) if row["page"] is not None})
                             if source else [],
                             "publication": publications_by_title.get(hit["title"], {"status": "not_checked"}),
                             "repositories": _repositories([source], "domain_baseline") if source else []})
        context = [row for row in context if row["kind"] != "literature" or row["ref"] in included]
        selected_ids = {row["source_id"] for row in reading_context if row["ref"] in included}
        literature = dict(literature)
        for key in ("hits", "documents", "spans"):
            if key in literature:
                literature[key] = [row for row in literature[key] if row["source_id"] in selected_ids]
        literature["corpus_screening"] = {"papers": screened, "coverage_gap": gap}
        if excerpts:
            reading["matches"] = repository_matches(candidate.get("repository_matches", []), excerpts, context)
        problem_map, selected_spans, map_stats = resolve_problem_map(candidate, span_by_id, included)
        if problem_map is not None:
            problems = flatten_problem_map(problem_map)
            unresolved_evidence = map_stats["unresolved_evidence"]
            incomplete_stages = map_stats["incomplete_stages"]
        else:
            problems, selected_spans, unresolved_evidence, incomplete_stages = resolve_candidate_evidence(
                candidate, span_by_id, included)
        coverage["rejected_problem_citations"] = unresolved_evidence
        coverage["rejected_problem_stages"] = incomplete_stages
        coverage["m1_relationship_errors"] = map_stats["relationship_errors"]
        coverage["m1_duplicate_ids"] = map_stats["duplicate_ids"]
        coverage["m1_incomplete_objects"] = map_stats["incomplete_objects"]
        coverage["m1_basis_corrections"] = map_stats.get("basis_corrections", 0)
        model_issues = validation.get("issues")
        coverage["m1_validation_errors"] = sum(
            isinstance(item, dict) and item.get("severity") == "error"
            for item in model_issues
        ) if isinstance(model_issues, list) else 0
        anchored = dict(literature, spans=selected_spans)
        if state["config"]["observations"]:
            anchored["hits"] = list(literature.get("hits") or []) + [{"source_id": "OBS-USER", "title": "用户实验与讨论观察", "full_text": True}]
        frame = compile_generic_research_frame(state["domain"], anchored, state["session_id"],
                                              problem_proposer=lambda _payload: [], language="zh")
        problem_cards = []
        for index, problem in enumerate(problems, 1):
            card = {"id": problem.get("problem_map_id") or "GP-%02d" % index,
                    "statement": problem["statement"], "problem_stage": problem["problem_stage"],
                    "source": "model", "evidence_refs": problem["evidence_refs"]}
            if problem.get("stage_card"):
                card["stage_card"] = solution_stage_card(card["problem_stage"], problem["stage_card"], card["id"], card["evidence_refs"])
            for key in ("confidence", "research_need", "minimum_validation", "evidence", "counter_evidence", "direction_id"):
                if key in problem:
                    card[key] = problem[key]
            problem_cards.append(card)
        frame["problem_space"]["problems"] = problem_cards
        frame["problem_space"]["source"] = "model" if problem_cards else "needs_evidence"
        frame["status"] = "needs_problem_selection" if problem_cards else "needs_evidence"
        frame["problem_evidence"] = [{
            "ref": "P:" + span["span_id"], "source_id": span["source_id"], "section": span["section"],
            "page": span["page"], "text": span["text"], "truncated": False,
            "text_start": 0, "text_end": len(span["text"]), "original_text_length": len(span["text"]),
        } for span in selected_spans]
        frame["problem_evidence_selection"] = {
            "available_span_count": len(selected_spans), "selected_span_count": len(selected_spans),
            "omitted_span_count": 0, "omitted_source_ids": [], "truncated_refs": [],
            "max_spans": len(selected_spans), "max_excerpt_chars": max([len(span["text"]) for span in selected_spans] or [0]),
            "strategy": "all M1 problem-map evidence spans retained for selected-route traceability",
        }
        frame["warnings"] = [warning for warning in frame.get("warnings", [])
                             if not str(warning).startswith("problem evidence truncated:")]
        if problem_map is not None:
            frame["problem_map"] = problem_map
            frame["problem_map_sha256"] = problem_map["sha256"]
        from .research_flow_m1 import verified_comparisons
        frame["cross_paper_comparisons"] = verified_comparisons(
            candidate.get("cross_paper_comparisons", []), span_by_id, selected_ids)
        frame["paper_reading_plan"] = reading_plan
        frame["paper_reading_notes"] = reading_notes
        frame["evidence_candidates"] = evidence_candidates
        frame["reading_coverage"] = coverage
        frame["m1_validation"] = validation
        frame["problem_literature_sha256"] = canonical_sha256(literature)
        frame["frame_sha256"] = canonical_sha256({key: value for key, value in frame.items() if key != "frame_sha256"})
        repositories = _repositories(context, "domain_baseline")
        if state["config"].get("repository_url"):
            repositories.insert(0, {"url": state["config"]["repository_url"], "source_ref": "user_supplied", "role": "domain_baseline"})
        publications = [dict(row["publication"], title=row["title"])
                        for row in literature.get("retrieval_receipt", {}).get("downloaded", []) if row.get("publication")]
        return {"frame": frame, "literature_summary": {"source_count": len(literature.get("hits") or []),
                 "span_count": len(selected_spans)}, "repositories": repositories,
                "repository_reading": reading, "publications": publications,
                "corpus_screening": literature["corpus_screening"],
                "validation": validation,
                 "local_retrieval": _local_retrieval(literature)}, {
                     "problem_literature": literature,
                     "problem_validation": validation,
                     "paper_reading_notes": {"plan": reading_plan, "notes": reading_notes,
                                              "evidence_candidates": evidence_candidates, "model_trace": reading_trace},
                      "problem_model_trace": model_trace,
                 }

    def _radar_indexes(self, session_id, fixture):
        from .research_flow_radar import INDEX_SCHEMA, extraction_prompt_sha256

        indexes = {}
        paths = sorted((self.project / "runs").glob("RUN-*/research-session.json"), reverse=True)
        for path in paths[:24]:
            prior_id = path.parent.name
            if prior_id == session_id:
                continue
            try:
                prior = self._load(prior_id)
                reference = prior["input_refs"].get("technology_index")
                plan = prior["decisions"].get("plan")
                if not reference or not plan or self._stage(prior, "radar")["status"] != "completed":
                    continue
                index = self._read_ref(prior, reference)
                radar_product = self._stage(prior, "radar")["artifact_ref"]
                index_spans = (index.get("literature") or {}).get("spans") or []
                source_hashes = {source_id: canonical_sha256("\n".join(row["text"] for row in index_spans if row["source_id"] == source_id))
                                 for source_id in {row["source_id"] for row in index_spans}}
                if (index.get("fixture_mode") == fixture and radar_product["sha256"] == plan["artifact_sha256"]
                        and index.get("schema_version") == INDEX_SCHEMA
                        and index.get("extraction_prompt_sha256") == extraction_prompt_sha256()
                        and index.get("source_hashes_verified") is True
                        and index.get("source_hashes") == source_hashes):
                    indexes[prior_id] = {"sha256": reference["sha256"], "index": index}
                    if len(indexes) >= 12:
                        break
            except (ValueError, OSError, KeyError, TypeError):
                continue
        return indexes

    def _radar(self, state, activity):
        from .adapters.research_models import _complete_json, solution_proposer_from_model
        from .research_frame_generic import build_solution_space
        from .research_flow_radar import make_index, merge_technology, plan_search, solution_stage_card

        activity.report("准备技术雷达，读取已确认的问题与解决阶段")
        model = self._model("idea", "M2 cross-domain stage index and adaptation plans")
        decision = state["decisions"]["problem"]
        problem = self._artifact(state, "problem")
        selected = next(row for row in problem["frame"]["problem_space"]["problems"] if row["id"] == decision["problem_id"])
        stage_card = decision.get("stage_card") or solution_stage_card(
            decision["problem_stage"], None, decision["problem_id"], selected["evidence_refs"])
        retrieval_target = None
        if decision.get("cross_domain_function"):
            retrieval_target = {
                "function_goal": decision["cross_domain_function"],
                "inputs": stage_card["inputs"], "outputs": stage_card["outputs"],
                "constraints": stage_card["constraints"],
            }
        search_stage_card = dict(stage_card, label="functional intervention") if retrieval_target else stage_card
        adaptation_context = {
            "problem_id": decision["problem_id"], "problem": selected["statement"],
            "domain_description": decision.get("domain_description", ""),
            "pipeline_stage_ids": decision.get("pipeline_stage_ids", []),
            "intervention_reason": decision.get("intervention_reason", ""),
            "expected_observation": decision.get("expected_observation", ""),
            "selection_evidence_refs": decision.get("selection_evidence_refs", []),
            "problem_map_sha256": decision.get("problem_map_sha256", ""),
        }
        problem_map = problem["frame"].get("problem_map") or {}
        pipeline_by_id = {row["id"]: row for row in problem_map.get("pipeline_stages", [])}
        adaptation_context["pipeline_stages"] = [pipeline_by_id[identifier] for identifier in adaptation_context["pipeline_stage_ids"]
                                                  if identifier in pipeline_by_id]
        evidence_by_ref = {row["ref"]: row for row in problem["frame"].get("problem_evidence", [])}
        adaptation_context["selection_evidence"] = []
        for item in decision.get("selection_evidence", []):
            excerpt = evidence_by_ref.get("P:" + str(item.get("span_id") or ""), {})
            adaptation_context["selection_evidence"].append(dict(item, text=excerpt.get("text", ""),
                                                                  page=excerpt.get("page"), section=excerpt.get("section", "")))
        fixture = problem["frame"]["fixture_mode"]
        indexes = self._radar_indexes(state["session_id"], fixture)
        planning = RadarModelCall(model, activity, "判断技术索引是否需要补查",
                                  {"解决阶段": stage_card, "检索功能目标": retrieval_target, "可复用索引": list(indexes)})
        retrieval_plan = plan_search(planning, search_stage_card, indexes, retrieval_target=retrieval_target)
        reused = [indexes[key] for key in retrieval_plan["reuse_ids"]]
        sources = [item["index"]["literature"] for item in reused]
        if retrieval_plan["needs_supplement"]:
            activity.report("补查技术文献", detail=retrieval_plan["gap"], inputs={
                "来源": state["config"]["technology_source"], "检索词": retrieval_plan["query"],
                "复用索引": retrieval_plan["reuse_ids"]})
            sources.append(self._retrieve(state, "technology", retrieval_plan["query"], model, activity))
            supplemental, _ = _source_context(sources[-1])
            _require(supplemental, "技术雷达补查未取得可用全文：" + retrieval_plan["gap"])
        else:
            activity.report("已复用技术索引，跳过补查", inputs=retrieval_plan["reuse_ids"])
        technology = merge_technology(sources, fixture)
        from .research_flow_reading import model_input_budget

        from .research_flow_m1 import build_paper_reading_notes, build_reading_plan
        from .research_flow_reading import json_bytes

        input_budget = model_input_budget(model)
        technical_notes, technical_trace = [], []
        if technology.get("documents"):
            plan = build_reading_plan(technology, model=model)
            activity.report("逐篇阅读技术文献", inputs={"论文数": len(plan)})
            technical_notes, _, technical_trace = build_paper_reading_notes(
                model, technology, plan, _PROMPTS, technical=True,
                cache_dir=self._root(state["session_id"]) / "technology-reading-cache")
        paper_budget = input_budget
        if input_budget is not None:
            paper_budget = max(0, input_budget - json_bytes(technical_notes))
        context, coverage = _source_context(technology, include_partial=True,
                                            whole_papers=input_budget is not None, byte_budget=paper_budget)
        _require(context, "该解决阶段尚无技术全文；请补充跨领域技术来源")
        extraction = RadarModelCall(model, activity, "从已读文献提取技术",
                                    {"解决阶段": stage_card["label"], "阅读材料": list(dict.fromkeys(
                                        row.get("title") or row["source_id"] for row in context))})
        prompt = (_PROMPTS / "m2-radar-index.md").read_text(encoding="utf-8")
        payload = {"problem_stage": decision["problem_stage"], "stage_card": stage_card,
                   "contexts": context, "coverage": coverage,
                   "available_refs": [row["ref"] for row in context]}
        if technical_notes:
            payload["technical_reading_notes"] = technical_notes
        indexed = _complete_json(extraction, prompt, payload, strict=True)
        components = (indexed or {}).get("components")
        _require(isinstance(components, list) and components, "没有找到与所选解决阶段相关的技术部件")

        def collect_components(items):
            collected_spans, collected_index, errors = [], [], []
            for index, component in enumerate(items):
                if not isinstance(component, dict) or not all(
                    isinstance(component.get(key), str) and component[key].strip()
                    for key in ("name", "input", "output", "mechanism", "prerequisites", "change_point",
                                "required_data", "minimum_validation", "source_claim", "transfer_hypothesis",
                                "minimum_transfer_test")):
                    activity.report("技术卡字段校验失败", detail="技术卡缺少机制、接口、原文结论或迁移假设", inputs={"candidate": index + 1})
                    errors.append({"component": index + 1, "detail": "missing required text fields"})
                    continue
                if any(not isinstance(component.get(key), list) or not component[key]
                       or any(not isinstance(value, str) or not value.strip() for value in component[key])
                       for key in ("required_assumptions", "transfer_failure_conditions")):
                    activity.report("技术卡字段校验失败", detail="迁移前提或失效条件为空", inputs={"candidate": index + 1})
                    errors.append({"component": index + 1, "detail": "missing transfer assumptions or failure conditions"})
                    continue
                quotes = component.get("quotes", component.get("evidence"))
                activity.report("核验技术引文", detail=component["name"], inputs=quotes)
                try:
                    anchors = _quote_spans(quotes, context, "TECH-")
                except ResearchFlowError as exc:
                    activity.report("技术引文校验失败", detail=str(exc), inputs=component["name"])
                    errors.append({"component": component["name"], "detail": str(exc)})
                    continue
                activity.report("技术引文已核验", detail=component["name"], inputs=anchors)
                collected_spans.extend(anchors)
                details = ("prerequisites", "change_point", "required_data", "minimum_validation",
                           "source_claim", "transfer_hypothesis", "minimum_transfer_test")
                collected_index.append({key: component[key] for key in ("name", "input", "output", "mechanism") + details})
                collected_index[-1].update({"id": "TECH-%02d" % (index + 1), "problem_stage": decision["problem_stage"],
                                           "source_domain": str(component.get("source_domain") or "").strip()[:150],
                                           "required_assumptions": list(component["required_assumptions"]),
                                           "transfer_failure_conditions": list(component["transfer_failure_conditions"]),
                                           "evidence_refs": ["T:" + item["span_id"] for item in anchors]})
            return collected_spans, collected_index, errors

        spans, stage_index, errors = collect_components(components)
        if not stage_index:
            activity.report("修复技术卡引文格式", detail="首轮技术卡未通过核验，按原来源允许一次格式修复",
                            inputs={"errors": errors[:8]})
            repair_instruction = (
                "The previous components did not pass source-reference validation. Repair the JSON once. "
                "Every quotes.ref must exactly equal one of available_refs; never append section, page, "
                "or location suffixes. Keep quotes verbatim and do not invent new sources. Drop cards whose "
                "source is unavailable. Return the same components JSON shape."
            )
            repair_payload = dict(payload, previous_components=components, validation_errors=errors[:8],
                                  repair_instruction=repair_instruction)
            indexed = _complete_json(extraction, prompt + "\n\n" + repair_instruction, repair_payload, strict=True)
            components = (indexed or {}).get("components")
            _require(isinstance(components, list) and components, "修复后的技术卡格式仍不正确")
            spans, stage_index, errors = collect_components(components)
        _require(stage_index, "技术卡未通过字段或原文引文核验，请查看本轮记录")
        proposal_model = RadarModelCall(model, activity, "生成改进方案",
                                       {"研究问题": selected["statement"], "解决阶段": stage_card,
                                        "原领域适配上下文": adaptation_context, "技术索引": stage_index})
        problem_sources = {row["source_id"] for row in problem["frame"].get("problem_evidence", [])
                           if row["ref"] in selected["evidence_refs"]}
        source_refs = {ref for source in problem_sources for ref in (source + "-FULL", source + "-AVAILABLE")}
        baseline = [row for row in problem["repositories"] if row["source_ref"] in source_refs
                    or row["source_ref"] == "user_supplied"]
        if state["config"].get("repository_url"):
            url = state["config"]["repository_url"]
            if not any(row["url"] == url for row in baseline):
                baseline.insert(0, {"url": url, "source_ref": "user_supplied", "role": "domain_baseline"})
        guidance = (_PROMPTS / "m2-compare-proposals.md").read_text(encoding="utf-8")
        proposer = solution_proposer_from_model(proposal_model, strict=True, guidance=guidance)
        def propose(payload):
            return proposer(dict(payload, stage_index=stage_index,
                                 stage_card=stage_card, baseline_repository_clues=baseline,
                                 adaptation_context=adaptation_context,
                                 revision_feedback=state["config"].get("feedback", {}).get("radar", "")))
        result = build_solution_space(problem["frame"], dict(technology, spans=spans),
                                      problem_id=decision["problem_id"], problem_stage=decision["problem_stage"],
                                      solution_proposer=propose, language="zh")
        activity.report("校验改进方案", inputs={"候选方案": result["technical_combinations"],
                                           "核验提示": result.get("warnings", [])})
        _require(result["technical_combinations"], "技术部件尚未形成有双来源依据的方案，请补充来源或调整阶段")
        result["technical_reading_notes"] = technical_notes
        result["technical_reading_trace"] = [{key: value for key, value in row.items() if key != "response"}
                                             for row in technical_trace]
        result["stage_index"], result["reading_coverage"] = stage_index, coverage
        result["stage_card"] = stage_card
        result["retrieval_target"] = retrieval_target
        result["adaptation_context"] = adaptation_context
        result["selected_relation"] = {
            "problem_id": decision["problem_id"], "stage_id": decision.get("stage_id", ""),
            "relation_id": decision.get("relation_id", ""),
            "problem_map_sha256": decision.get("problem_map_sha256", ""),
            "intervention_reason": decision.get("intervention_reason", ""),
            "expected_observation": decision.get("expected_observation", ""),
            "selection_evidence_refs": decision.get("selection_evidence_refs", []),
        }
        if retrieval_plan["needs_supplement"]:
            result["local_retrieval"] = _local_retrieval(sources[-1])
        result["baseline_repository_clues"] = baseline
        result["baseline_local_path"] = state["config"].get("repository_path", "")
        result["retrieval_trace"] = {
            "stage_sha256": stage_card["sha256"],
            "reused": [{"run_id": key, "sha256": indexes[key]["sha256"]} for key in retrieval_plan["reuse_ids"]],
            "supplement": state["config"]["technology_source"] if retrieval_plan["needs_supplement"] else None,
            "query": (sources[-1].get("query") or retrieval_plan["query"]) if retrieval_plan["needs_supplement"] else "",
            "gap": retrieval_plan["gap"],
        }
        transfer_repositories = _repositories(context, "transfer_source")
        known_urls = {row["url"] for row in transfer_repositories}
        for run_id in retrieval_plan["reuse_ids"]:
            for row in indexes[run_id]["index"].get("repositories", []):
                if row["url"] not in known_urls:
                    transfer_repositories.append(dict(row, source_ref=run_id + "/" + row["source_ref"]))
                    known_urls.add(row["url"])
        result["repositories"] = problem["repositories"] + transfer_repositories
        result["technology_literature_sha256"] = canonical_sha256(technology)
        return result, {"technology_literature": technology,
                        "technology_index": make_index(technology, stage_index, spans, fixture, transfer_repositories)}

    def _selected(self, state):
        problem = self._artifact(state, "problem")
        choice = state["decisions"]["problem"]
        card = next(row for row in problem["frame"]["problem_space"]["problems"] if row["id"] == choice["problem_id"])
        solution = self._artifact(state, "radar")
        plan = next(row for row in solution["technical_combinations"] if row["proposal_id"] == state["decisions"]["plan"]["proposal_id"])
        return dict(card, problem_stage=choice["problem_stage"]), plan

    def _research_context(self, state):
        problem, solution = self._selected(state)
        problem = dict(problem, problem_id=state["decisions"]["problem"]["problem_id"],
                       stage_id=state["decisions"]["problem"].get("stage_id", ""),
                       relation_id=state["decisions"]["problem"].get("relation_id", ""),
                       research_judgment=state["decisions"]["problem"].get("research_judgment", {}),
                       main_rq_draft=state["decisions"]["plan"].get("main_rq_draft", {}))
        solution = dict(solution, contrast_contract=self._artifact(state, "method").get("contrast_contract", {}),
                        scope_contract=state["decisions"]["plan"].get("scope_contract", {}))
        return problem, solution

    def _fresh_method(self, state, *, verified_workspace=None):
        from .research_flow_execution import ingest_prepared
        recorded = self._artifact(state, "method").get("receipt") or {}
        current = ingest_prepared(self.project, state["session_id"], "validation",
                                  verified_workspace=verified_workspace)
        _require(current.get("verified") is True and all(current.get(key) == recorded.get(key)
                 for key in ("plan_sha256", "code_sha256", "execution_sha256")),
                 "方法或验证回执已变化，请回到方法验证阶段，重新核对后续实验与论文")
        return current

    def _prepare(self, state, purpose):
        from .research_flow_execution import RECEIPT_GRACE_SECONDS, prepare_execution
        problem, solution = self._selected(state)
        bindings = {"problem_sha256": self._stage(state, "problem")["artifact_ref"]["sha256"],
                    "solution_sha256": self._stage(state, "radar")["artifact_ref"]["sha256"]}
        task = {"domain": state["domain"], "problem": problem, "solution": solution,
                "fixture_mode": state["config"]["source"] == "fixture",
                "revision_feedback": state["config"].get("feedback", {}).get("method", ""),
                "acceptance_criteria": [
                    "Prepare baseline and proposed experiment entry points and supported component ablations.",
                    "Declare available methods, datasets, metrics and conditions in harness.json; never invent unavailable capabilities.",
                    "The experiment runner must consume each planned rq_id/method/dataset/condition/metric/seed, not duplicate one evaluation under several RQ names.",
                    "Perform only code preparation. Do not run validation commands or experiments, and do not generate sample measurements.",
                ]}
        if purpose == "validation":
            task.update(research_judgment=state["decisions"]["problem"].get("research_judgment", {}),
                        main_rq_draft=state["decisions"]["plan"].get("main_rq_draft", {}),
                        scope_contract=state["decisions"]["plan"].get("scope_contract", {}))
        if purpose == "confirmatory":
            self._fresh_method(state)
            experiment_plan = self._read_ref(state, state["input_refs"]["experiment_plan"])
            paper = self._artifact(state, "paper")
            _require(state["decisions"].get("paper", {}).get("paper_sha256") == paper["paper_sha256"], "需要先确认当前占位论文")
            bindings.update({"experiment_plan_sha256": experiment_plan["plan_sha256"], "paper_sha256": paper["paper_sha256"]})
            task["experiment_plan"] = experiment_plan
        config = dict(state["config"]["execution"], repository_path=state["config"]["repository_path"],
                      repository_url="" if state["config"]["repository_path"] else state["config"]["repository_url"])
        if purpose == "validation":
            config["validation_mode"] = "static"
        if purpose == "confirmatory":
            config["timeout_seconds"] = experiment_plan["budget_seconds"]
            config["data_directory"] = state["config"].get("data_directory", "")
        plan = prepare_execution(self.project, state["session_id"], purpose, config, bindings, task,
                                 source_root=self.source_root)
        relative_project = self.project.relative_to(self.source_root).as_posix()
        plan["broker_command"] = {"argv": [sys.executable, "-m", "research_agent", "research-flow", "execute",
            "--project", relative_project, "--run-id", state["session_id"], "--purpose", purpose,
            "--plan-sha", plan["plan_sha256"], "--allow-execute"], "cwd": ".",
            "timeout_sec": plan["timeout_seconds"] + RECEIPT_GRACE_SECONDS}
        return {"execution_plan": plan}, {}

    def _generate(self, state, stage_id, activity=None):
        if stage_id == "problem":
            return self._problem(state)
        if stage_id == "radar":
            return self._radar(state, activity)
        if stage_id in ("method", "results"):
            return self._prepare(state, "validation" if stage_id == "method" else "confirmatory")
        from .research_flow_writing import generate_rq_matrix, generate_preexperiment_paper, _paper_contexts
        from .research_flow_rq_lab import run_rq_lab
        verified_workspace = {} if stage_id == "paper" else None
        method_receipt = self._fresh_method(state, verified_workspace=verified_workspace)
        problem, solution = self._research_context(state)
        if stage_id == "experiment":
            literature = self._read_ref(state, state["input_refs"]["problem_literature"])
            receipt = self._artifact(state, "method")["receipt"]
            harness = dict(receipt["harness"], code_sha256=receipt["code_sha256"],
                           data_readiness=receipt.get("data_readiness", {}))
            papers, contexts, _disclosure, _warnings, _fixture = _paper_contexts(literature)
            rq_lab = run_rq_lab(self._model("experiment", "M4a RQ candidate formation and screening"),
                                papers, contexts, problem, solution)
            matrix = generate_rq_matrix(literature, problem, solution, harness,
                                        model=self._model("experiment", "M4b semantic experiment questions and source frequency"),
                                        rq_brief=rq_lab.get("rq_brief", []))
            config = {"methods": harness.get("methods") or [], "datasets": harness.get("datasets") or [],
                      "metrics": harness.get("metrics") or [], "seeds": [1, 2, 3], "budget_seconds": 600}
            return {"matrix": matrix, "plan_config": config, "rq_lab": rq_lab}, {}
        matrix = self._artifact(state, "experiment")["matrix"]
        plan = self._read_ref(state, state["input_refs"]["experiment_plan"])
        from .research_flow_paper_inputs import load_reference_cards, method_writing_material, selected_technology_material

        index_ref = state["input_refs"].get("technology_index")
        technology = selected_technology_material(self._read_ref(state, index_ref), solution) if index_ref else None
        method_facts, read_code = method_writing_material(method_receipt, verified_workspace)

        rewrite = state["config"].get("paper_rewrite") or {}
        previous_paper = read_json(self.artifact_path(state["session_id"], rewrite["artifact_id"])) if rewrite.get("artifact_id") else None
        # Design/197 §4.4: the first draft always ships the default method figure and default
        # tables; DSH table styling is an explicit post-draft action, not a silent first call.
        paper = generate_preexperiment_paper(state["domain"], problem, solution, matrix, plan,
                    layout=state["config"]["layout"], model=self._model("paper", "M5 complete pre-experiment paper"),
                    technology=technology, method_facts=method_facts, read_code=read_code,
                    reference_cards=load_reference_cards() if previous_paper is None else None,
                    previous_paper=previous_paper, rewrite_sections=rewrite.get("sections"),
                    review_model=self._bound_model("judge", "M5 independent manuscript review"))
        return paper, {}

    def _start(self, session_id, stage_id, revision):
        with self._mutex:
            with self._lock(session_id):
                state = self._load(session_id)
                if state["revision"] != revision:
                    raise ResearchFlowConflict("研究版本已变化，请刷新后继续")
                future = self._futures.get(session_id)
                if future is not None and not future.done():
                    raise ResearchFlowConflict("本研究正在生成，请等待当前任务完成")
                if self._active_asset_kinds(session_id):
                    raise ResearchFlowConflict("图表优化任务正在运行，请等待任务完成后再启动整稿生成")
                stage = self._stage(state, stage_id)
                stage.update({"status": "running", "error": "", "attempt": stage["attempt"] + 1})
                state.update({"status": "running", "current_stage": stage_id, "generation_token": uuid.uuid4().hex})
                state.pop("pending_turn", None)
                self._commit(state, "research.stage_started")
                snapshot = deepcopy(state)
            self._futures[session_id] = self.executor.submit(self._work, snapshot, stage_id)
            return self.get(session_id)

    def _work(self, snapshot, stage_id):
        activity = None
        try:
            if stage_id == "radar":
                activity = RadarActivity(self._root(snapshot["session_id"]), self._stage(snapshot, stage_id)["attempt"])
            artifact, inputs = self._generate(snapshot, stage_id, activity)
            status = "awaiting_confirmation"
            if stage_id in ("method", "results"):
                status = "needs_execution" if artifact["execution_plan"]["status"] == "prepared" else "needs_input"
            if stage_id == "radar":
                status = "ready"
            error, pending = "", None
            if stage_id == "paper" and (artifact.get("audit") or {}).get("ok") is not True:
                status = "needs_input"
                error = "论文未通过硬性审计；草稿已保留，请查看审计阻断项。"
            if stage_id == "problem":
                problem_map = artifact["frame"].get("problem_map")
                selectable = bool(problem_map.get("interventions")) if problem_map else bool(artifact["frame"]["problem_space"]["problems"])
                validation = artifact["frame"].get("m1_validation") or {}
                validation_errors = [item for item in validation.get("issues", [])
                                     if isinstance(item, dict) and item.get("severity") == "error"] if isinstance(validation.get("issues"), list) else []
                if validation_errors:
                    status = "needs_input"
                    error = "M1 证据校验未通过：%d 处 error，请修复后再确认 H1。" % len(validation_errors)
                elif not selectable:
                    status = "needs_input"
                    error = "当前语料未形成可选择的问题与介入阶段关系，请查看筛选表与覆盖缺口。"
            if stage_id == "experiment":
                matrix = artifact.get("matrix") or {}
                if matrix.get("revision_conflicts"):
                    status = "needs_input"
                    error = "RQ 修订改变了研究对象、主对照或目标结果，请人工确认原问题与可回答子问题。"
                elif matrix.get("status") == "needs_rq":
                    status = "needs_input"
                    error = "M4a 未形成合格 RQ，请查看候选池、拒绝理由和证据缺口。"
                elif matrix.get("design_status") != "ready":
                    status = "needs_input"
                    error = "M4 实验设计仍有能力缺口，请查看 design gaps 并返回 M3 补齐 Harness。"
                elif self._artifact(snapshot, "method").get("scientific_readiness") == "incomplete":
                    status = "needs_input"
                    error = "M3 科学对照契约未完成，暂不能确认实验设计。"
        except ModelTurnPending as exc:
            artifact, inputs, status, error = None, {}, "needs_model", "等待宿主模型答卷后继续当前步骤"
            pending = {"turn_id": exc.turn_id, "messages_sha256": exc.messages_sha256}
        except StageModelConfigError as exc:
            artifact, inputs, status, error, pending = None, {}, "needs_model", str(exc), None
        except ModelRequiredError as exc:
            detail = str(exc).replace(str(self.source_root), ".").replace(str(self.project), self.project.name)
            artifact, inputs, status, error, pending = None, {}, "needs_model", detail[:600] or "阶段模型调用失败，请检查模型连接后重试。", None
        except ValueError as exc:
            detail = str(exc).replace(str(self.source_root), ".").replace(str(self.project), self.project.name)
            artifact, inputs, status, error, pending = None, {}, "needs_input", detail[:600], None
        except Exception as exc:
            LOG.exception("research flow stage %s failed", stage_id)
            artifact, inputs, status, error, pending = None, {}, "failed", "该阶段失败（%s），请检查输入或执行环境后重试" % type(exc).__name__, None
        try:
            with self._mutex, self._lock(snapshot["session_id"]):
                state = self._load(snapshot["session_id"])
                if state.get("generation_token") != snapshot["generation_token"]:
                    return
                stage = self._stage(state, stage_id)
                for key, value in inputs.items():
                    state["input_refs"][key] = self._write(state, stage_id, key + ".json", value)
                if artifact is not None:
                    self._save_stage(state, stage_id, artifact)
                stage.update({"status": status, "error": error})
                state["status"] = "failed" if status == "failed" else "waiting"
                if pending:
                    state["pending_turn"] = pending
                if activity:
                    activity.finish("completed" if status == "ready" else status, error)
                self._commit(state, "research.stage_finished")
        except Exception:
            LOG.exception("cannot persist research stage outcome")

    def _validate_revision(self, state, revision):
        if isinstance(revision, bool) or state["revision"] != revision:
            raise ResearchFlowConflict("页面不是最新版本，请刷新后继续；不会覆盖其他操作")
        future = self._futures.get(state["session_id"])
        if future is not None and not future.done():
            raise ResearchFlowConflict("当前步骤仍在运行")

    def action(self, session_id, action, revision, payload):
        if action in ASSET_ACTIONS:
            kind = ASSET_ACTIONS[action]
            with self._mutex, self._lock(session_id):
                state = self._load(session_id)
                self._validate_revision(state, revision)
                if kind in self._active_asset_kinds(session_id):
                    raise ResearchFlowConflict("同类图表优化任务正在运行，请等待当前任务完成")
                current = state["current_stage"]
                stage = self._stage(state)
                snapshot = self._start_asset_job(state, session_id, kind, payload, current, stage)
            # The session file lock is released before submitting so an inline executor cannot
            # deadlock the worker on its own commit (design/197 §4.3); the mutex still keeps the
            # same-kind gate atomic with the submission.
            with self._mutex:
                self._asset_futures[(session_id, kind)] = self.asset_executor.submit(self._asset_work, snapshot, kind)
            return self.get(session_id)
        if action == "relayout_paper":
            # Synchronous, content-preserving upgrade for drafts created before design/198.
            with self._mutex, self._lock(session_id):
                state = self._load(session_id)
                self._validate_revision(state, revision)
                self._relayout_paper(state, session_id, payload)
            return self.get(session_id)
        if action in INSERT_ACTIONS:
            # Manual candidate insertion is synchronous: it reads an already exported job
            # directory and commits the merged draft in one locked step (design/197 v3).
            kind = INSERT_ACTIONS[action]
            with self._mutex, self._lock(session_id):
                state = self._load(session_id)
                self._validate_revision(state, revision)
                self._insert_paper_figure(state, session_id, kind, payload)
            return self.get(session_id)
        next_stage = None
        reuse_matrix = False
        with self._mutex, self._lock(session_id):
            state = self._load(session_id)
            self._validate_revision(state, revision)
            current = state["current_stage"]
            stage = self._stage(state)
            active_assets = self._active_asset_kinds(session_id)
            if active_assets:
                # Design/197 §4.3: whole-paper operations wait while any artwork job runs; the
                # other artwork kind stays available and read requests are never blocked.
                if action in ("confirm_paper", "reopen_paper", "revise", "retry"):
                    raise ResearchFlowConflict("图表优化任务正在运行，请等待任务完成后再做整稿操作")
            if action == "select_problem":
                from .research_flow_radar import solution_stage_card

                _require(current == "problem", "当前不在问题选择阶段")
                frame = self._artifact(state, "problem")["frame"]
                validation = frame.get("m1_validation") or {}
                validation_errors = [item for item in validation.get("issues", [])
                                     if isinstance(item, dict) and item.get("severity") == "error"] if isinstance(validation.get("issues"), list) else []
                _require(not validation_errors, "M1 证据校验未通过：%d 处 error，请修复后再确认 H1。" % len(validation_errors))
                _require(stage["status"] == "awaiting_confirmation", "当前不在问题选择阶段")
                problem_id = str(payload.get("problem_id") or "")
                problem_map = frame.get("problem_map")
                if problem_map:
                    stage_id = str(payload.get("stage_id") or "")
                    if not stage_id and payload.get("problem_stage"):
                        raw_stage = str(payload.get("problem_stage") or "").strip()
                        stage_id = next((row["id"] for row in problem_map.get("intervention_stages", [])
                                         if row["id"] == raw_stage), "")
                        if not stage_id:
                            stage_id = next((row["id"] for row in problem_map.get("intervention_stages", [])
                                             if row["label"] == raw_stage
                                             and any(relation["problem_id"] == problem_id and relation["stage_id"] == row["id"]
                                                     for relation in problem_map.get("interventions", []))), "")
                    selected = next((row for row in problem_map.get("problems", []) if row["id"] == problem_id), None)
                    selected_stage = next((row for row in problem_map.get("intervention_stages", []) if row["id"] == stage_id), None)
                    relation = next((row for row in problem_map.get("interventions", [])
                                     if row["problem_id"] == problem_id and row["stage_id"] == stage_id), None)
                    _require(selected is not None, "所选问题不属于当前问题地图")
                    _require(selected_stage is not None, "所选介入阶段不属于当前问题地图")
                    _require(relation is not None, "所选问题与阶段没有有效关系")
                    evidence_refs = ["P:" + item["span_id"] for item in relation.get("selection_evidence", [])]
                    card = solution_stage_card(selected_stage["label"], {
                        "purpose": selected_stage["cross_domain_function"],
                        "inputs": selected_stage["inputs"], "outputs": selected_stage["outputs"],
                        "constraints": selected_stage["constraints"],
                    }, problem_id, evidence_refs)
                    from .research_flow_research_design import build_research_judgment
                    evidence_spans = frame.get("problem_evidence") or relation.get("selection_evidence") or selected.get("evidence") or []
                    if evidence_spans:
                        research_judgment = build_research_judgment(
                            self._model("literature", "H1 research judgment"), selected, selected_stage,
                            relation, evidence_spans)
                    else:
                        research_judgment = {"status": "insufficient_evidence", "phenomenon": selected["statement"],
                                             "context": selected_stage["domain_description"], "evidence": [],
                                             "alternative_explanations": [], "decision_affected": "",
                                             "minimum_distinguishing_observation": ""}
                    payload = dict(payload, research_judgment=research_judgment)
                    state["decisions"]["problem"] = dict(_decision(
                        "H1", problem_id + ":" + stage_id, frame.get("problem_map_sha256", ""),
                        [frame.get("problem_map_sha256", ""), frame.get("problem_literature_sha256", ""),
                         state["decisions"]["domain"].get("content_sha256", ""), research_judgment.get("sha256", "")],
                        payload, "problem"), problem_id=problem_id, stage_id=stage_id, relation_id=relation["id"],
                        problem_stage=selected_stage["label"], stage_card=card,
                        problem_map_sha256=frame.get("problem_map_sha256", ""),
                        problem_statement=selected["statement"], direction_id=selected["direction_id"],
                        domain_description=selected_stage["domain_description"],
                        cross_domain_function=selected_stage["cross_domain_function"],
                        intervention_reason=relation["intervention_reason"],
                        expected_observation=relation["expected_observation"],
                        selection_evidence_refs=evidence_refs,
                        selection_evidence=relation.get("selection_evidence", []),
                        pipeline_stage_ids=selected_stage.get("pipeline_stage_ids", []),
                        research_judgment=research_judgment,
                        frame_sha256=frame["frame_sha256"])
                else:
                    problem_stage = str(payload.get("problem_stage") or "").strip()
                    selected = next((row for row in frame["problem_space"]["problems"] if row["id"] == problem_id), None)
                    _require(selected is not None, "所选问题不属于当前版本")
                    _require(1 <= len(problem_stage) <= 200, "请明确要改进的一般解决环节")
                    proposed = selected.get("stage_card")
                    card = solution_stage_card(problem_stage, proposed if proposed and proposed["status"] == "defined" else None,
                                               problem_id, selected["evidence_refs"])
                    state["decisions"]["problem"] = dict(_decision(
                        "H1", problem_id, frame["frame_sha256"],
                        [frame.get("problem_literature_sha256", ""), state["decisions"]["domain"].get("content_sha256", "")],
                        payload, "problem"), problem_id=problem_id, problem_stage=problem_stage, stage_card=card,
                        frame_sha256=frame["frame_sha256"])
                self._set_repository(state, payload)
                stage["status"], next_stage = "completed", "radar"
            elif action == "select_plan":
                _require(current == "radar" and stage["status"] in ("ready", "awaiting_confirmation"), "当前不在方案选择阶段")
                radar = self._artifact(state, "radar")
                proposal_id = str(payload.get("proposal_id") or "")
                _require(any(row["proposal_id"] == proposal_id for row in radar["technical_combinations"]), "所选方案不属于当前版本")
                proposal = next(row for row in radar["technical_combinations"] if row["proposal_id"] == proposal_id)
                from .research_flow_research_design import build_main_rq_draft, build_scope_contract
                main_rq_draft = build_main_rq_draft(
                    self._model("idea", "H2 main research question draft"),
                    state["decisions"]["problem"].get("research_judgment", {}),
                    state["decisions"]["problem"], proposal)
                scope_contract = build_scope_contract(
                    self._model("idea", "H2 research scope contract"),
                    state["decisions"]["problem"].get("research_judgment", {}),
                    main_rq_draft, state["decisions"]["problem"], proposal, domain=state["domain"])
                payload = dict(payload, main_rq_draft=main_rq_draft, scope_contract=scope_contract)
                self._set_repository(state, payload)
                if "execution" in payload:
                    _require(isinstance(payload["execution"], dict), "执行器配置必须为对象")
                    state["config"]["execution"] = deepcopy(payload["execution"])
                state["decisions"]["plan"] = dict(_decision(
                    "H2", proposal_id, stage["artifact_ref"]["sha256"],
                    [state["decisions"]["problem"].get("content_sha256", ""),
                     main_rq_draft.get("sha256", ""), scope_contract.get("sha256", "")],
                    payload, "radar", source="plan_selection"), proposal_id=proposal_id,
                    artifact_sha256=stage["artifact_ref"]["sha256"], main_rq_draft=main_rq_draft,
                    scope_contract=scope_contract)
                stage["status"], next_stage = "completed", "method"
            elif action == "confirm_rqs":
                from .research_flow_writing import build_experiment_plan
                _require(current == "experiment" and stage["status"] in ("awaiting_confirmation", "needs_input"), "请先生成RQ统计表")
                config_payload = payload.get("config") or {}
                _require(isinstance(config_payload, dict), "实验配置必须是对象")
                selected_ids = payload.get("selected_ids") or []
                _require(isinstance(selected_ids, list) and selected_ids
                         and all(isinstance(rid, str) for rid in selected_ids)
                         and len(set(selected_ids)) == len(selected_ids), "请选择 1–3 条不重复的 RQ")
                matrix = self._artifact(state, "experiment")["matrix"]
                by_id = {row["id"]: row for row in matrix["dimensions"]}
                _require(all(rid in by_id for rid in selected_ids), "所选 RQ 不属于当前矩阵")
                question_overrides = config_payload.get("rq_questions", {})
                _require(isinstance(question_overrides, dict) and not (set(question_overrides) - set(selected_ids)),
                         "rq_questions 只能修改所选 RQ")
                design_overrides = config_payload.get("rq_designs", [])
                _require(isinstance(design_overrides, list), "rq_designs 必须是列表")
                design_ids = [row.get("rq_id") for row in design_overrides if isinstance(row, dict)]
                _require(len(design_ids) == len(design_overrides) and len(set(design_ids)) == len(design_ids)
                         and not (set(design_ids) - set(selected_ids)), "rq_designs 包含未知或重复 RQ")
                design_override_map = {row["rq_id"]: row for row in design_overrides}
                method = self._fresh_method(state)["harness"]
                method_receipt = self._artifact(state, "method").get("receipt") or {}
                harness_review = dict(method, code_sha256=method_receipt.get("code_sha256", ""),
                                      data_readiness=method_receipt.get("data_readiness", {}))
                _require(not matrix.get("revision_conflicts"), "RQ 修订改变了研究目标，请先人工确认原问题与可回答子问题")
                _require(self._artifact(state, "method").get("scientific_readiness") != "incomplete", "M3 科学对照契约未完成，暂不能确认实验设计")
                if question_overrides:
                    from .research_flow_research_design import review_question_override
                    override_audit = {}
                    for rid, revised in question_overrides.items():
                        if rid not in by_id:
                            raise ResearchFlowError("rq_questions 包含未知 RQ")
                        dimension = by_id[rid]
                        design = design_override_map.get(rid, dimension.get("design"))
                        if isinstance(design, dict):
                            design = dict(design, splits=design_override_map.get(rid, {}).get("splits", config_payload.get("splits", ["default"])))
                        override_audit[rid] = review_question_override(
                            self._model("experiment", "H4 question override review"),
                            dimension["question"], revised, design, harness_review)
                    state["config"]["rq_question_override_audit"] = override_audit
                    blocked = {rid: audit for rid, audit in override_audit.items()
                               if audit["revision_level"] == "research_target" or not audit["ok"]}
                    if blocked:
                        stage["status"] = "needs_input"
                        stage["error"] = "H4 问题改写需要重新核对实验设计：" + "；".join(
                            "%s %s" % (rid, "；".join(audit["issues"]) or audit["summary"]) for rid, audit in blocked.items())[:900]
                        self._commit(state, "research.h4_question_override_blocked")
                        return self.get(session_id)
                    config_payload["question_override_audit"] = override_audit
                    payload["config"] = config_payload
                experiment_artifact = self._artifact(state, "experiment")
                prior_set_review = (experiment_artifact.get("rq_lab") or {}).get("set_review") or {}
                selected_brief = []
                for rid in selected_ids:
                    design = design_override_map.get(rid, by_id[rid].get("design"))
                    if isinstance(design, dict):
                        design = dict(design, splits=design_override_map.get(rid, {}).get("splits", config_payload.get("splits", ["default"])))
                    selected_brief.append({"candidate_id": rid,
                                           "question": question_overrides.get(rid, by_id[rid]["question"]),
                                           "candidate_type": by_id[rid].get("candidate_type", ""),
                                           "h1_link": by_id[rid].get("h1_link", {}),
                                           "design": _review_design(design)})
                final_questions_hash = canonical_sha256([{"candidate_id": row["candidate_id"], "question": row["question"]}
                                                         for row in selected_brief])
                final_design_hash = canonical_sha256([{"rq_id": row["candidate_id"], "design": row["design"]}
                                                      for row in selected_brief])
                set_review = prior_set_review
                if selected_ids and (not set_review.get("reviewed_questions_sha256")
                                     or set_review.get("reviewed_questions_sha256") != final_questions_hash
                                     or set_review.get("reviewed_design_sha256") != final_design_hash
                                     or set_review.get("reviewed_rq_ids") != selected_ids):
                    from .research_flow_rq_lab import review_rq_set
                    set_review = review_rq_set(self._model("experiment", "H4 final RQ set review"),
                                               selected_brief, *self._research_context(state),
                                               design_sha256=final_design_hash)
                state["config"]["rq_set_review"] = set_review
                from .research_flow_rq_lab import claim_scope_from_review
                claim_scope = claim_scope_from_review(set_review)
                config_payload["claim_scope"] = claim_scope
                payload["config"] = config_payload
                if selected_ids and not set_review.get("coherent") and set_review.get("affects_main_claim", True):
                    stage["status"] = "needs_input"
                    stage["error"] = "最终 RQ 集合缺少主主张必需的关键比较：" + (set_review.get("missing_comparison") or set_review.get("summary", ""))[:900]
                    self._commit(state, "research.h4_rq_set_blocked")
                    return self.get(session_id)
                plan = build_experiment_plan(matrix, payload.get("selected_ids") or [], payload.get("config") or {})
                _require(plan["status"] == "ready", "实验设计仍有缺口：" + "；".join(
                    "%s %s" % (gap["rq_id"], gap["detail"]) for gap in plan["design_gaps"])[:500])
                _require(set(plan["methods"]).issubset(method["methods"]) and set(plan["datasets"]).issubset(method["datasets"]),
                         "实验方法或数据集超出已验证Harness；请先完善方法执行")
                available_metrics = {(item["id"], item["unit"]) for item in method["metrics"]}
                _require(all((item["id"], item["unit"]) in available_metrics for item in plan["metrics"]), "指标或单位不在已验证Harness中")
                _require(10 <= plan["budget_seconds"] <= 3600, "当前本地执行器的单次预算为10至3600秒")
                state["input_refs"]["experiment_plan"] = self._write(state, "experiment", "experiment-plan.json", plan)
                state["decisions"]["rq"] = dict(_decision(
                    "H4", plan["plan_sha256"], matrix["matrix_sha256"],
                    [state["decisions"]["plan"].get("content_sha256", ""),
                     (self._artifact(state, "method").get("receipt") or {}).get("execution_sha256", ""),
                     claim_scope.get("sha256", "")],
                    payload, "experiment"), matrix_sha256=matrix["matrix_sha256"], plan_sha256=plan["plan_sha256"])
                layout = payload.get("layout") or {}
                _require(isinstance(layout, dict), "版面设置必须为对象")
                state["config"]["layout"].update(deepcopy(layout))
                stage["status"], next_stage = "completed", "paper"
            elif action == "confirm_paper":
                _require(current == "paper" and stage["status"] == "awaiting_confirmation", "请先生成完整占位论文")
                self._fresh_method(state)
                self._abandon_interrupted_asset_jobs(state, session_id)
                paper = self._artifact(state, "paper")
                _require(payload.get("paper_sha256") == paper.get("paper_sha256") and (paper.get("audit") or {}).get("ok"), "请先核对当前版本论文和章节预算")
                for item in state["artifacts"]:
                    if item["stage"] == "paper" and item["id"].startswith("paper-%d-" % stage["attempt"]):
                        self.artifact_path(session_id, item["id"])
                state["decisions"]["paper"] = dict(_decision(
                    "H5", paper["paper_sha256"], paper["paper_sha256"],
                    [paper["experiment_plan_sha256"], state["decisions"]["rq"].get("content_sha256", "")],
                    payload, "paper"), paper_sha256=paper["paper_sha256"],
                    experiment_plan_sha256=paper["experiment_plan_sha256"])
                stage["status"], next_stage = "completed", "results"
            elif action == "reopen_paper":
                _require(current == "results" and (stage["status"] == "needs_execution" or
                         (stage["status"] == "needs_input" and stage.get("artifact_ref") and
                          self._artifact(state, "results")["execution_plan"].get("data_input"))),
                         "只能从待执行的正式实验返回当前论文")
                paper_stage = self._stage(state, "paper")
                paper = self._artifact(state, "paper")
                _require(paper_stage["status"] == "completed" and
                         state["decisions"].get("paper", {}).get("paper_sha256") == paper["paper_sha256"],
                         "当前论文与 H5 确认不一致")
                plan = self._artifact(state, "results")["execution_plan"]
                base = self._root(session_id) / "execution" / "confirmatory"
                pointer = base / "active-plan.json"
                active = read_json(pointer) or {}
                _require(active.get("attempt_id") == plan["attempt_id"] and
                         active.get("plan_sha256") == plan["plan_sha256"], "正式实验计划已变化，请先核对当前计划")
                attempt = base / plan["attempt_id"]
                if (attempt / "started.json").exists():
                    receipt = read_json(attempt / "receipt.json")
                    _require(receipt is not None, "正式实验已启动，请等待执行结束")
                    _require(receipt.get("verified") is False, "正式实验已有结果，请先核对回执")
                pointer.unlink()
                stage.update(status="pending", artifact_ref=None, error="")
                paper_stage.update(status="awaiting_confirmation", error="")
                state["decisions"].pop("paper")
                state.update(current_stage="paper", status="waiting")
            elif action == "ingest_execution":
                from .research_flow_execution import ingest_prepared
                purpose = "validation" if current == "method" else "confirmatory"
                _require(current in ("method", "results") and payload.get("purpose") == purpose
                         and stage["status"] == "needs_execution", "执行回执阶段不匹配或已经摄取")
                artifact = self._artifact(state, current)
                receipt = ingest_prepared(self.project, session_id, purpose)
                _require(receipt.get("verified") is True, receipt.get("error") or "执行尚未通过验证；请查看日志、产物及代码版本")
                _require(receipt.get("plan_sha256") == artifact["execution_plan"]["plan_sha256"], "回执不属于当前执行计划")
                artifact["receipt"] = receipt
                if current == "method":
                    _require(isinstance(receipt.get("harness"), dict), "验证回执缺少可运行Harness")
                    _require(len(receipt["harness"].get("methods") or []) >= 2, "Harness 需要登记基线和改进方法")
                    state["decisions"].setdefault("plan", {}).update({
                        "harness_receipt_sha256": receipt.get("execution_sha256", ""),
                        "harness_verified_at": now_iso()
                    })
                    problem, solution = self._selected(state)
                    workspace = artifact["execution_plan"]["paths"].get("workspace", "")
                    workspace_path = Path(workspace)
                    if not workspace_path.is_absolute():
                        workspace_path = self.project / workspace_path
                    try:
                        from .research_flow_research_design import build_contrast_contract
                        artifact["contrast_contract"] = build_contrast_contract(
                            self._model("experiment", "M3 scientific contrast contract"),
                            state["decisions"]["problem"].get("research_judgment", {}),
                            state["decisions"]["plan"].get("main_rq_draft", {}),
                            problem, solution, receipt["harness"], workspace_path)
                        artifact["scientific_readiness"] = "ready"
                    except (ModelRequiredError, ValueError) as exc:
                        artifact["contrast_contract"] = {"status": "incomplete", "error": str(exc)[:600]}
                        artifact["scientific_readiness"] = "incomplete"
                    next_stage = "experiment"
                else:
                    from .research_flow_writing import fill_working_draft, apply_interpretation_audit
                    from .research_flow_research_design import audit_result_interpretation
                    paper = self._artifact(state, "paper")
                    plan = self._read_ref(state, state["input_refs"]["experiment_plan"])
                    filled = fill_working_draft(paper, plan, receipt)
                    try:
                        interpretation = audit_result_interpretation(
                            self._model("experiment", "M6 result interpretation audit"), filled, plan)
                    except (ModelRequiredError, ValueError) as exc:
                        interpretation = {"status": "incomplete", "error": str(exc)[:600]}
                    artifact["paper"] = apply_interpretation_audit(filled, interpretation)
                    state["decisions"].setdefault("paper", {}).update({
                        "result_receipt_sha256": receipt.get("execution_sha256", ""),
                        "result_verified_at": now_iso()
                    })
                    state["status"] = "completed"
                self._save_stage(state, current, artifact)
                stage["status"] = "completed"
            elif action == "retry":
                _require(stage["status"] in ("failed", "needs_input", "needs_model", "needs_execution", "running"), "此步骤无需重试；若修改内容请回到相应阶段")
                if "data_directory" in payload:
                    directory = payload["data_directory"]
                    _require(current == "results" and isinstance(directory, str) and Path(directory).is_absolute(),
                             "请在正式实验阶段填写本机数据目录的绝对路径")
                    state["config"]["data_directory"] = directory
                if current == "method":
                    self._set_repository(state, payload)
                if current == "method" and payload.get("reuse_workspace") is True:
                    artifact = self._artifact(state, "method")
                    plan = artifact.get("execution_plan") or {}
                    receipt_path = plan.get("paths", {}).get("receipt", "")
                    receipt = artifact.get("receipt") or (read_json(self.project / receipt_path) if receipt_path else {}) or {}
                    workspace = plan.get("paths", {}).get("workspace")
                    code_hash = receipt.get("code_sha256")
                    _require(isinstance(workspace, str) and isinstance(code_hash, str) and re.fullmatch(r"[0-9a-f]{64}", code_hash),
                             "当前方法尝试没有可复用的已生成工作副本")
                    workspace_path = Path(workspace)
                    if not workspace_path.is_absolute():
                        workspace_path = self.project / workspace_path
                    state["config"]["execution"] = dict(state["config"]["execution"], command=[],
                        reuse_workspace={"path": str(workspace_path), "sha256": code_hash})
                if current in ("method", "results") and payload.get("execution"):
                    _require(isinstance(payload["execution"], dict), "执行器配置必须为对象")
                    state["config"]["execution"] = deepcopy(payload["execution"])
                if current in ("method", "results"):
                    stage["artifact_ref"] = None
                next_stage = current
            elif action == "revise":
                target = str(payload.get("from_stage") or "")
                _require(target in STAGE_IDS and STAGE_IDS.index(target) <= STAGE_IDS.index(current), "只能修改已经到达的阶段")
                self._abandon_interrupted_asset_jobs(state, session_id)
                reuse_matrix = payload.get("reuse_matrix", False)
                _require(type(reuse_matrix) is bool, "reuse_matrix 必须为布尔值")
                _require(not reuse_matrix or (target == "experiment" and current in ("paper", "results")),
                         "只有从论文或结果阶段返回 RQ 时才能复用 M4 矩阵")
                matrix_artifact_ref = None
                if reuse_matrix:
                    matrix_stage = self._stage(state, "experiment")
                    matrix_artifact = self._artifact(state, "experiment")
                    _require(matrix_stage["status"] == "completed" and isinstance(matrix_artifact.get("matrix"), dict),
                             "当前没有可复用的 M4 矩阵")
                    matrix_artifact_ref = deepcopy(matrix_stage["artifact_ref"])
                if "layout" in payload:
                    from .research_flow_writing import _layout
                    _require(target == "paper" and isinstance(payload["layout"], dict), "只能在论文阶段调整版面")
                    paper = self._artifact(state, "paper")
                    plan = self._read_ref(state, state["input_refs"]["experiment_plan"])
                    _, solution = self._selected(state)
                    revised_layout = dict(state["config"]["layout"], **payload["layout"])
                    _layout(revised_layout, paper["references"], plan, len(solution["components"]))
                    state["config"]["layout"] = deepcopy(revised_layout)
                if target == "paper":
                    sections = payload.get("sections")
                    if isinstance(sections, list) and sections:
                        _require(stage.get("artifact_ref") is not None, "没有可复用的已有论文")
                        state["config"]["paper_rewrite"] = {"artifact_id": stage["artifact_ref"]["id"], "sections": sections}
                    else:
                        state["config"].pop("paper_rewrite", None)
                repair_base = None
                if target == "problem" and stage.get("artifact_ref") is not None:
                    repair_base = {"artifact_id": stage["artifact_ref"]["id"],
                                   "input_refs": deepcopy(state["input_refs"])}
                for item in state["stages"][STAGE_IDS.index(target):]:
                    item.update({"status": "pending", "artifact_ref": None, "error": ""})
                if reuse_matrix:
                    experiment_stage = self._stage(state, "experiment")
                    experiment_stage.update({
                        "status": "awaiting_confirmation", "artifact_ref": matrix_artifact_ref, "error": "",
                        "attempt": experiment_stage["attempt"] + 1})
                decision_stage = {"problem": "problem", "plan": "radar", "rq": "experiment", "paper": "paper"}
                for key, source_stage in decision_stage.items():
                    if STAGE_IDS.index(source_stage) >= STAGE_IDS.index(target):
                        state["decisions"].pop(key, None)
                for key, reference in list(state["input_refs"].items()):
                    if STAGE_IDS.index(reference["stage"]) >= STAGE_IDS.index(target):
                        del state["input_refs"][key]
                if repair_base is not None:
                    state["config"]["problem_repair_base"] = repair_base
                    state["input_refs"] = repair_base["input_refs"]
                else:
                    state["config"].pop("problem_repair_base", None)
                if STAGE_IDS.index(target) <= STAGE_IDS.index("method"):
                    state["config"].pop("data_directory", None)
                    plan_decision = state["decisions"].get("plan", {})
                    plan_decision.pop("harness_receipt_sha256", None)
                    plan_decision.pop("harness_verified_at", None)
                paper_decision = state["decisions"].get("paper", {})
                paper_decision.pop("result_receipt_sha256", None)
                paper_decision.pop("result_verified_at", None)
                if target == "problem" and payload.get("domain"):
                    domain = str(payload["domain"]).strip()
                    _require(2 <= len(domain) <= 500, "研究领域需要2至500字符")
                    state["domain"] = domain
                    if domain != state["decisions"]["domain"].get("value"):
                        state["decisions"]["domain"] = self._domain_decision(domain, state["config"], payload)
                if "feedback" in payload:
                    state["config"].setdefault("feedback", {})[target] = str(payload["feedback"] or "").strip()[:4000]
                if target == "radar":
                    _require("problem" in state["decisions"], "先选定问题和解决环节")
                state["status"], next_stage = "waiting", target
                if reuse_matrix:
                    state["current_stage"] = target
            else:
                raise ResearchFlowError("不支持此阶段动作")
            if next_stage == "method":
                if "execution" not in payload:
                    defaults = read_json(self.executor_settings_path)
                    if defaults is not None:
                        state["config"]["execution"] = defaults
                refresh = payload.get("refresh_baseline", False)
                _require(type(refresh) is bool, "刷新基线选项无效")
                state["config"]["execution"].pop("refresh_baseline", None)
                if refresh:
                    _require(state["config"]["repository_url"] and not state["config"]["repository_path"],
                             "刷新基线需要选择 GitHub 仓库")
                    state["config"]["execution"]["refresh_baseline"] = True
            state.pop("pending_turn", None)
            state["generation_token"] = uuid.uuid4().hex
            self._commit(state, "research." + action)
            revision = state["revision"]
        return self._start(session_id, next_stage, revision) if next_stage and not reuse_matrix else self.get(session_id)

    def _set_repository(self, state, payload):
        if payload.get("repository_url") is not None:
            state["config"]["repository_url"] = _repository_url(payload["repository_url"])
        if payload.get("repository_path") is not None:
            raw = str(payload["repository_path"] or "").strip()
            if raw:
                path = _inside(self.source_root, self.source_root / raw)
                _require(path.is_dir(), "本地仓库路径不存在或不在允许根目录内")
                raw = path.relative_to(self.source_root).as_posix()
            state["config"]["repository_path"] = raw

    # ------------------------------------------------------------------ artwork asset jobs

    def _active_asset_kinds(self, session_id):
        """Kinds whose in-memory job future is still running; interrupted jobs do not count."""
        active = []
        for kind in ASSET_KINDS:
            future = self._asset_futures.get((session_id, kind))
            if future is not None and not future.done():
                active.append(kind)
        return active

    def _dsh_patch_path(self):
        configured = os.environ.get("RESEARCH_M5_DSH_PATCH")
        if configured:
            return Path(configured).expanduser()
        return self.source_root.parent / "产出" / "dsh-credentials.patch.yml"

    def _asset_capabilities(self, kind):
        """Local prerequisites for a DSH artwork job; callers report the missing list verbatim."""
        from .figure_dsh import DEFAULT_CATALOG, SKILL

        patch = self._dsh_patch_path()
        missing = []
        if not patch.is_file():
            missing.append("DSH 补丁（%s）" % patch.name)
        if not Path(DEFAULT_CATALOG).is_file():
            missing.append("论文图表素材库 catalog")
        if not SKILL.is_file():
            missing.append("AstraDraw Skill")
        if not shutil.which("dsh"):
            missing.append("dsh CLI")
        return patch, missing

    def _abandon_interrupted_asset_jobs(self, state, session_id):
        """Confirming H5 or revising abandons interrupted jobs; their work is never auto-applied."""
        for kind in ASSET_KINDS:
            job = (state.get("paper_asset_jobs") or {}).get(kind)
            if isinstance(job, dict) and job.get("status") == "running" \
                    and kind not in self._active_asset_kinds(session_id):
                job.update(status="abandoned", finished_at=now_iso(), progress="",
                           error="用户在优化中断后推进了整稿操作，任务已放弃；半成品未装入论文")

    def _asset_job_inputs(self, state, kind, paper):
        if kind == "figure":
            method_text = next((row.get("text") for row in paper.get("sections") or []
                                if row.get("id") == "method"), "")
            _require(isinstance(method_text, str) and method_text.strip(), "当前稿没有可绘制的方法节")
            # A1's artifact_plan carries the intended placement; drafts without a plan entry
            # still have a FIG-METHOD slot, so fall back to the double-column text width.
            plan_entry = next((row for row in paper.get("artifact_plan") or []
                               if isinstance(row, dict) and row.get("artifact") == "FIG-METHOD"), None)
            _, solution = self._selected(state)
            labels = [str(item.get("name", item.get("title")) if isinstance(item, dict) else item)
                      for item in (solution.get("components") or [])]
            return {"kind": kind, "method_section": method_text, "components": labels,
                    "artifact_plan_entry": deepcopy(plan_entry),
                    "paper_width_mm": 85 if isinstance(plan_entry, dict)
                    and plan_entry.get("width") == "single" else 183,
                    "language": (paper.get("layout") or {}).get("language", "zh")}
        return {"kind": kind, "rq_details": deepcopy(paper.get("rq_details") or {}),
                "slots": deepcopy(paper.get("slots") or []),
                "language": (paper.get("layout") or {}).get("language", "zh")}

    def _start_asset_job(self, state, session_id, kind, payload, current, stage):
        """Validate and register one artwork job, then return the committed snapshot to submit.

        The caller submits the worker after the session file lock is released; the job is
        already durable in the session state at that point, so a crash between commit and
        submit simply shows up as an interrupted (recoverable) job.
        """
        _require(current == "paper" and stage["status"] == "awaiting_confirmation",
                 "只有当前论文阶段已生成且待确认时才能优化图表")
        paper = self._artifact(state, "paper")
        _require((paper.get("audit") or {}).get("ok") is True,
                 "论文未通过硬性审计，请先处理阻断项；不能借图表优化推进")
        provided = str(payload.get("paper_sha256") or "")
        if provided != paper.get("paper_sha256"):
            raise ResearchFlowConflict("页面稿件不是最新版本，请刷新后再优化图表")
        resume = payload.get("resume", False)
        _require(type(resume) is bool, "resume 必须为布尔值")
        _unused_patch, missing = self._asset_capabilities(kind)
        _require(not missing, "图表优化缺少本地能力：" + "、".join(missing))
        root = self._root(session_id)
        jobs = state.setdefault("paper_asset_jobs", {})
        prior = jobs.get(kind)
        reuse_job = None
        # Resumable: an interrupted (running-but-dead) job, or a failed job the user explicitly
        # wants to continue — a timed-out draw may have already written a complete scene, and
        # reusing the directory lets compose continue at preview/review instead of redrawing.
        resumable = isinstance(prior, dict) and prior.get("status") in ("running", "failed") \
            and kind not in self._active_asset_kinds(session_id)
        if resumable and resume:
            reuse_job = prior
        elif isinstance(prior, dict) and prior.get("status") == "running" \
                and kind not in self._active_asset_kinds(session_id):
            prior.update(status="abandoned", finished_at=now_iso(), progress="",
                         error="中断后未续跑，本槽已按新任务重新开始")
        job_id = str(reuse_job.get("job_id")) if reuse_job else "asset-" + uuid.uuid4().hex[:12]
        job_dir = _inside(root, root / "stages" / "paper" / "jobs" / job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        inputs = self._asset_job_inputs(state, kind, paper)
        if reuse_job:
            # A resumed job keeps its directory and input snapshot; anything the current draft
            # changed in this job's read fields means the snapshot is no longer the baseline.
            saved = read_json(job_dir / "inputs.json") or {}
            comparable = ("method_section", "components", "artifact_plan_entry", "paper_width_mm",
                          "rq_details", "slots", "language")
            _require(all(saved.get(key) == inputs.get(key) for key in comparable),
                     "中断任务与当前稿基线不一致，请改用重新优化")
        else:
            # The base draft hash is bookkeeping for manual candidate insertion (design/197 v3)
            # and deliberately stays outside the resume comparability tuple above.
            write_json_atomic(job_dir / "inputs.json",
                              dict(inputs, base_paper_sha256=paper["paper_sha256"]))
        if kind == "figure":
            method_path = job_dir / "method-source.md"
            if not method_path.is_file() or method_path.read_text(encoding="utf-8") != inputs["method_section"]:
                with open(str(method_path), "w", encoding="utf-8", newline="\n") as handle:
                    handle.write(inputs["method_section"])
        job = dict(reuse_job or {})
        job.update({"job_id": job_id, "kind": kind, "status": "running",
                    "base_paper_sha256": paper["paper_sha256"], "result_paper_sha256": "",
                    "progress": "", "candidate_artifact_ids": [], "error": "",
                    "started_at": (reuse_job or {}).get("started_at") or now_iso(),
                    "finished_at": "", "job_token": uuid.uuid4().hex})
        jobs[kind] = job
        state["status"] = "running"  # drives polling; the paper stage stays awaiting_confirmation
        self._commit(state, "research.optimize_paper_%s" % ("figure" if kind == "figure" else "tables"))
        return deepcopy(state)

    def _asset_work(self, snapshot, kind):
        session_id = snapshot["session_id"]
        job = (snapshot.get("paper_asset_jobs") or {}).get(kind) or {}
        job_id = str(job.get("job_id") or "")
        root = self._root(session_id)
        job_dir = _inside(root, root / "stages" / "paper" / "jobs" / job_id)
        try:
            base_paper = self._artifact(snapshot, "paper")
            if base_paper.get("paper_sha256") != job.get("base_paper_sha256"):
                raise ResearchFlowError("图表优化的基线稿已变化，不能装回本次候选")
            if kind == "figure":
                outcome = self._run_figure_job(snapshot, job, job_dir, base_paper)
            else:
                outcome = self._run_table_job(snapshot, job, job_dir, base_paper)
        except Exception as exc:
            LOG.exception("research paper asset job %s failed", job_id)
            error = self._asset_error_text(exc, snapshot)
            outcome = {"status": "failed", "error": error}
            try:
                error_path = job_dir / "job-error.json"
                logs = sorted(path.name for path in job_dir.rglob("*.jsonl"))
                write_json_atomic(error_path, {"job_id": job_id, "kind": kind, "error": error,
                                               "logs": logs, "at": now_iso()})
                outcome["candidates"] = [("job-error", error_path)]
            except OSError:
                pass
        try:
            with self._mutex, self._lock(session_id):
                state = self._load(session_id)
                self._commit_asset_outcome(state, session_id, kind, job, outcome, snapshot)
        except Exception:
            LOG.exception("cannot persist research asset job outcome")

    def _run_figure_job(self, snapshot, job, job_dir, base_paper):
        from .figure_dsh import DEFAULT_CATALOG, compose

        inputs = read_json(job_dir / "inputs.json") or {}
        width_mm = inputs.get("paper_width_mm")
        if not isinstance(width_mm, (int, float)) or width_mm <= 0:
            width_mm = 183
        figure_dir = job_dir / "figure"
        scene = figure_dir / "method.scene.json"
        selection = figure_dir / "asset-selection.json"
        if figure_dir.is_dir() and not (scene.is_file() and selection.is_file()
                                        and not (figure_dir / "final").is_dir()):
            # Nothing resumable (crash before the first scene); drop DSH scratch and start clean.
            shutil.rmtree(figure_dir, ignore_errors=True)
        patch, missing = self._asset_capabilities("figure")
        if missing:
            raise ResearchFlowError("本机能力缺失：" + "、".join(missing))
        result = compose(method_path=str(job_dir / "method-source.md"), output_dir=str(figure_dir),
                         patch_path=str(patch), catalog_path=str(DEFAULT_CATALOG),
                         timeout=_figure_step_timeout(), kind="method", paper_width_mm=float(width_mm),
                         progress_path=str(job_dir / "progress.json"))
        manifest_path = Path(str(result.get("manifest") or ""))
        manifest = read_json(manifest_path) or {}
        files = manifest.get("files") if isinstance(manifest.get("files"), dict) else {}
        svg_path = Path(str(files.get("svg") or ""))
        if not svg_path.is_file():
            raise ResearchFlowError("DSH manifest 未登记最终 SVG")
        if str(manifest.get("svg_sha256") or "") != sha256_file(svg_path):
            raise ResearchFlowError("候选 SVG 与 manifest 哈希不一致")
        candidates = [("manifest", manifest_path), ("svg", svg_path), ("review", figure_dir / "review.json")]
        for key in ("png", "pptx"):
            extra = Path(str((result.get("files") or {}).get(key) or ""))
            if extra.is_file():
                candidates.append((key, extra))
        outcome = {"status": str(result.get("status") or "needs_review"),
                   "issues": [str(item) for item in (result.get("issues") or [])][:8],
                   "asset_ids": [str(item) for item in (result.get("asset_ids") or [])],
                   "manifest_sha256": sha256_file(manifest_path), "candidates": candidates}
        if outcome["status"] == "ready":
            outcome["svg"] = svg_path.read_text(encoding="utf-8")
        return outcome

    def _run_table_job(self, snapshot, job, job_dir, base_paper):
        from .paper_table_dsh import design_m5_tables

        patch, missing = self._asset_capabilities("table")
        if missing:
            raise ResearchFlowError("本机能力缺失：" + "、".join(missing))
        progress = job_dir / "progress.json"
        _write_asset_progress(progress, "table-select")
        plan = self._read_ref(snapshot, snapshot["input_refs"]["experiment_plan"])
        language = (base_paper.get("layout") or {}).get("language", "zh")
        design, tables = design_m5_tables(
            plan, {"rq_details": deepcopy(base_paper.get("rq_details") or {}),
                   "slots": deepcopy(base_paper.get("slots") or [])},
            language, directory=job_dir / "table-dsh", patch=patch, progress_path=progress)
        _write_asset_progress(progress, "table-validate")
        record = job_dir / "table-design.json"
        write_json_atomic(record, {"table_design": design, "rq_ids": [table.get("rq_id") for table in tables],
                                   "table_ids": [table.get("id") for table in tables]})
        return {"status": "ready", "table_design": design, "display_tables": tables,
                "candidates": [("table-design", record)]}

    def _commit_asset_outcome(self, state, session_id, kind, job, outcome, snapshot):
        current = (state.get("paper_asset_jobs") or {}).get(kind)
        if not isinstance(current, dict) or current.get("job_token") != job.get("job_token"):
            return  # the job was abandoned or superseded while running; discard its result
        stage = self._stage(state, "paper")
        status = str(outcome.get("status") or "failed")
        if status == "ready":
            target = None
            if (state["current_stage"] == "paper" and stage["status"] == "awaiting_confirmation"
                    and self._asset_upstream_unchanged(snapshot, state)):
                paper_now = self._artifact(state, "paper")
                target = self._resolve_asset_target(state, kind, current["base_paper_sha256"], paper_now)
            if target is None:
                current.update(status="stale", finished_at=now_iso(), progress="",
                               error="提交时基线已不可叠加，候选保留为审计产物；请在最新稿上重新优化")
            else:
                from .research_flow_writing import apply_method_figure, apply_table_design

                asset_revision = {"kind": kind, "parent_paper_sha256": target["paper_sha256"],
                                  "job_base_paper_sha256": current["base_paper_sha256"],
                                  "job_id": current["job_id"]}
                if kind == "figure":
                    asset_revision["manifest_sha256"] = outcome["manifest_sha256"]
                    merged = apply_method_figure(
                        target, svg=outcome["svg"], manifest_sha256=outcome["manifest_sha256"],
                        asset_ids=outcome.get("asset_ids") or [], review_issues=[],
                        asset_revision=asset_revision)
                else:
                    asset_revision["design_sha256"] = canonical_sha256(outcome["table_design"])
                    merged = apply_table_design(target, outcome["table_design"],
                                                outcome["display_tables"], asset_revision=asset_revision)
                stage["attempt"] = stage["attempt"] + 1
                self._save_stage(state, "paper", merged)
                # Same status rule as _work: never hard-code awaiting_confirmation (design/197 §5.4).
                if (merged.get("audit") or {}).get("ok") is True:
                    stage.update({"status": "awaiting_confirmation", "error": ""})
                else:
                    stage.update({"status": "needs_input",
                                  "error": "图表装回后未通过整稿审计；草稿已保留，请查看审计阻断项。"})
                current.update(status="succeeded", result_paper_sha256=merged["paper_sha256"],
                               finished_at=now_iso(), progress="")
        elif status == "needs_review":
            current.update(status="needs_review", finished_at=now_iso(), progress="",
                           error="；".join(outcome.get("issues") or [])[:600])
        else:
            current.update(status="failed", error=str(outcome.get("error") or "")[:600],
                           finished_at=now_iso(), progress="")
        refs = []
        for _label, path in outcome.get("candidates") or []:
            try:
                refs.append(self._register_job_file(state, current["job_id"], Path(path)))
            except (ResearchFlowError, OSError, ValueError):
                continue
        if refs:
            current["candidate_artifact_ids"] = [reference["id"] for reference in refs]
        others_active = [other for other in ASSET_KINDS if other != kind
                         and other in self._active_asset_kinds(session_id)]
        if not others_active and not any(item.get("status") == "running" for item in state["stages"]):
            state["status"] = "waiting"
        self._commit(state, "research.paper_asset_finished")

    def _relayout_paper(self, state, session_id, payload):
        from .research_flow_writing import relayout_paper

        current = state["current_stage"]
        stage = self._stage(state)
        _require(current == "paper" and stage["status"] == "awaiting_confirmation",
                 "只有当前论文阶段已生成且待确认时才能按新版式重排")
        paper = self._artifact(state, "paper")
        _require((paper.get("audit") or {}).get("ok") is True,
                 "论文未通过硬性审计，请先处理阻断项；不能借重排推进")
        if self._active_asset_kinds(session_id):
            raise ResearchFlowConflict("图表优化任务正在运行，请等待任务完成后再按新版式重排")
        provided = str(payload.get("paper_sha256") or "")
        if provided != paper.get("paper_sha256"):
            raise ResearchFlowConflict("页面稿件不是最新版本，请刷新后再按新版式重排")
        _require((paper.get("asset_rendering") or {}).get("float_layout") != "v1",
                 "当前稿件已经使用新版式，无需重复重排")
        merged = relayout_paper(paper)
        stage["attempt"] = stage["attempt"] + 1
        self._save_stage(state, "paper", merged)
        if (merged.get("audit") or {}).get("ok") is True:
            stage.update({"status": "awaiting_confirmation", "error": ""})
        else:
            stage.update({"status": "needs_input",
                          "error": "新版式重排后未通过整稿审计；草稿已保留，请查看审计阻断项。"})
        if not any(item.get("status") == "running" for item in state["stages"]):
            state["status"] = "waiting"
        self._commit(state, "research.relayout_paper")

    def _insert_paper_figure(self, state, session_id, kind, payload):
        """Install an already exported figure-job candidate into the current draft (design/197 v3).

        needs_review candidates are never silently applied; this action is the explicit human
        confirmation, so it installs the chosen job's exported SVG without redrawing, verifies
        the product hashes against the job manifest, and requires the job's saved read
        fields to still match the current draft.
        """
        from .research_flow_writing import apply_method_figure

        current = state["current_stage"]
        stage = self._stage(state)
        _require(current == "paper" and stage["status"] == "awaiting_confirmation",
                 "只有当前论文阶段已生成且待确认时才能插入方法图")
        paper = self._artifact(state, "paper")
        _require((paper.get("audit") or {}).get("ok") is True,
                 "论文未通过硬性审计，请先处理阻断项；不能借图表插入推进")
        provided = str(payload.get("paper_sha256") or "")
        _require(provided == paper.get("paper_sha256"), "页面稿件不是最新版本，请刷新后再插入方法图")
        if kind in self._active_asset_kinds(session_id):
            raise ResearchFlowConflict("同类图表优化任务正在运行，请等待当前任务完成后再插入")
        job_id = str(payload.get("job_id") or "")
        _require(job_id.startswith("asset-") and not any(character in job_id for character in ("/", "\\")),
                 "无效的图表任务编号")
        root = self._root(session_id)
        job_dir = _inside(root, root / "stages" / "paper" / "jobs" / job_id)
        manifest_path = job_dir / "figure" / "final" / "method.manifest.json"
        _require(manifest_path.is_file(), "该任务没有已导出的最终产物，无法插入；请重新优化")
        manifest = read_json(manifest_path) or {}
        svg_path = Path(str((manifest.get("files") or {}).get("svg") or ""))
        if not svg_path.is_file():
            svg_path = job_dir / "figure" / "final" / "method.svg"
        _require(svg_path.is_file(), "该任务的 SVG 产物缺失，无法插入")
        _require(str(manifest.get("svg_sha256") or "") == sha256_file(svg_path),
                 "候选 SVG 与 manifest 哈希不一致，产物可能已损坏；请重新优化")
        saved = read_json(job_dir / "inputs.json") or {}
        inputs = self._asset_job_inputs(state, kind, paper)
        comparable = ("method_section", "components", "artifact_plan_entry", "paper_width_mm", "language")
        _require(all(saved.get(key) == inputs.get(key) for key in comparable),
                 "候选与当前稿的方法节或版式不一致，不能直接插入；请重新优化")
        review = read_json(job_dir / "figure" / "review.json") or {}
        accepted = review.get("accepted") is True
        issues = [str(item) for item in (review.get("issues") or [])][:8]
        asset_revision = {"kind": kind, "parent_paper_sha256": paper["paper_sha256"],
                          "job_base_paper_sha256": str(saved.get("base_paper_sha256")
                                                        or paper["paper_sha256"]),
                          "job_id": job_id, "manual_insert": True}
        merged = apply_method_figure(
            paper, svg=svg_path.read_text(encoding="utf-8"),
            manifest_sha256=sha256_file(manifest_path),
            asset_ids=[str(item) for item in (manifest.get("asset_ids") or [])],
            review_issues=issues, review_passed=accepted, asset_revision=asset_revision)
        stage["attempt"] = stage["attempt"] + 1
        self._save_stage(state, "paper", merged)
        # Same status rule as _commit_asset_outcome: never hard-code awaiting_confirmation (design/197 §5.4).
        if (merged.get("audit") or {}).get("ok") is True:
            stage.update({"status": "awaiting_confirmation", "error": ""})
        else:
            stage.update({"status": "needs_input",
                          "error": "图表装回后未通过整稿审计；草稿已保留，请查看审计阻断项。"})
        candidate_ids = [reference["id"] for reference in state["artifacts"]
                         if isinstance(reference, dict)
                         and str(reference.get("id", "")).startswith("paper-%s-" % job_id)]
        state.setdefault("paper_asset_jobs", {})[kind] = {
            "job_id": job_id, "kind": kind, "status": "succeeded", "manual_insert": True,
            "base_paper_sha256": asset_revision["job_base_paper_sha256"],
            "result_paper_sha256": merged["paper_sha256"], "progress": "",
            "candidate_artifact_ids": candidate_ids, "error": "",
            "started_at": now_iso(), "finished_at": now_iso()}
        others_active = [other for other in ASSET_KINDS if other != kind
                         and other in self._active_asset_kinds(session_id)]
        if not others_active and not any(item.get("status") == "running" for item in state["stages"]):
            state["status"] = "waiting"
        self._commit(state, "research.insert_paper_figure")

    def _resolve_asset_target(self, state, kind, base_hash, paper_now):
        """Direct commit when the draft is unchanged, else stack along asset_revision links.

        Stacking requires every link to be the *other* artwork kind and this job's read fields
        to be deep-equal between base and current; anything else (whole-paper rewrite, layout
        change, same-kind replacement, unreachable base) returns None → stale (design/197 §5.4).
        """
        from .research_flow_writing import asset_read_fields_equal

        if paper_now.get("paper_sha256") == base_hash:
            return paper_now
        versions = {}
        root = self._root(state["session_id"])
        for reference in state["artifacts"]:
            if reference.get("stage") != "paper" or not str(reference.get("name", "")).startswith("artifact-"):
                continue
            try:
                data = read_json(_inside(root, root / reference["path"]))
            except (ResearchFlowError, OSError, ValueError):
                continue
            if isinstance(data, dict) and isinstance(data.get("paper_sha256"), str):
                versions.setdefault(data["paper_sha256"], data)
        node, hops = paper_now, 0
        while isinstance(node, dict) and node.get("paper_sha256") != base_hash:
            revision = node.get("asset_revision")
            if not isinstance(revision, dict) or revision.get("kind") == kind:
                return None
            node = versions.get(str(revision.get("parent_paper_sha256") or ""))
            hops += 1
            if node is None or hops > 64:
                return None
        base = versions.get(base_hash)
        if not isinstance(base, dict) or not asset_read_fields_equal(base, paper_now, kind):
            return None
        return paper_now

    def _asset_upstream_unchanged(self, snapshot, state):
        """Cheap invariants: the confirmed plan, method receipt and decisions still bind the draft."""
        before = (snapshot.get("input_refs") or {}).get("experiment_plan") or {}
        now = (state.get("input_refs") or {}).get("experiment_plan") or {}
        if before.get("sha256") != now.get("sha256"):
            return False
        for stage_id in ("problem", "radar", "method", "experiment"):
            previous = (self._stage(snapshot, stage_id).get("artifact_ref") or {})
            current = (self._stage(state, stage_id).get("artifact_ref") or {})
            if previous.get("sha256") != current.get("sha256"):
                return False
        for key in ("problem", "plan", "rq"):
            if (snapshot.get("decisions") or {}).get(key) != (state.get("decisions") or {}).get(key):
                return False
        return True

    def _register_job_file(self, state, job_id, path):
        root = self._root(state["session_id"])
        path = _inside(root, Path(path))
        _require(path.is_file(), "job product file is missing: %s" % path.name)
        kinds = {".svg": "image", ".png": "image", ".pdf": "pdf", ".json": "json",
                 ".jsonl": "log", ".md": "markdown", ".pptx": "binary"}
        reference = {"id": "paper-%s-%s" % (job_id, path.name), "name": path.name, "stage": "paper",
                     "path": path.relative_to(root).as_posix(), "sha256": sha256_file(path),
                     "kind": kinds.get(path.suffix.lower(), "binary")}
        existing = next((item for item in state["artifacts"] if item["id"] == reference["id"]), None)
        if existing is not None:
            return existing
        state["artifacts"].append(reference)
        return reference

    def _asset_error_text(self, exc, snapshot):
        detail = str(exc) or type(exc).__name__
        root = str(self._root(snapshot["session_id"]))
        for absolute, relative in ((root + os.sep, ""), (root, "run:"), (str(self.source_root) + os.sep, ""),
                                   (str(self.source_root), "."), (str(self.project), self.project.name)):
            detail = detail.replace(absolute, relative)
        return detail.strip()[:600] or type(exc).__name__


def _figure_step_timeout():
    """Per-step DSH budget; 900s proved too tight for slow reasoning models (a finished scene
    was killed 13s after being written), so the default doubles and stays overridable."""
    try:
        value = int(os.environ.get("RESEARCH_M5_FIGURE_TIMEOUT") or 0)
    except ValueError:
        value = 0
    return value if value > 0 else 1800


def _write_asset_progress(path, phase):
    """Job-local progress notes; read-only for _public and never part of a commit."""
    try:
        write_json_atomic(Path(path), {"phase": phase, "at": now_iso()})
    except OSError:
        pass
