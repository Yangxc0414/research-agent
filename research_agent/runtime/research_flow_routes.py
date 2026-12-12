"""HTTP adapter for the six-task research workspace."""

import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..research_flow import ResearchFlowConflict, ResearchFlowError, ResearchFlowService
from ..research_flow_execution import _argv, _dsh_launch, _resolve_executable, workspace_root_path
from ..storage import read_json, write_json_atomic


class ResearchFlowCreate(BaseModel):
    domain: str = Field(min_length=2, max_length=500)
    source: Literal["local", "real", "arxiv", "fixture"] = "local"
    technology_source: Literal["local", "real", "arxiv", "fixture"] = "local"
    allow_network: bool = False
    allow_publication_lookup: bool = False
    assess_rq_coverage: bool = Field(default=False, strict=True)
    max_sources: Optional[int] = Field(default=None, ge=1, le=50, strict=True)
    technology_max_sources: Optional[int] = Field(default=None, ge=1, le=50, strict=True)
    observations: str = Field(default="", max_length=20000)
    repository_url: str = Field(default="", max_length=500)
    reading_repository_path: str = Field(default="", max_length=500)


class ResearchFlowAction(BaseModel):
    action: Literal["select_problem", "select_plan", "confirm_rqs", "confirm_paper", "ingest_execution",
                    "retry", "revise", "optimize_paper_figure", "optimize_paper_tables", "insert_paper_figure"]
    expected_revision: int = Field(ge=1, strict=True)
    payload: Dict[str, Any] = Field(default_factory=dict)


class MethodExecutorSettings(BaseModel):
    backend: Literal["dsh-headless", "opencode", "command"]
    workspace_root: str = ""
    command: list = Field(default_factory=list)
    dsh: Dict[str, str] = Field(default_factory=dict)
    timeout_seconds: int = Field(default=600, ge=10, le=3600)
    allow_network: bool = False


def _choose_executor_path(field):
    # The native dialog owns its Tk interpreter on a main thread, outside the HTTP worker.
    picker = Path(__file__).with_name("executor_picker.py")
    result = subprocess.run([sys.executable, str(picker), field], capture_output=True,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise ResearchFlowError("无法打开选择框，请检查运行服务的桌面环境和 Tk 安装。")
    return json.loads(result.stdout)


def research_flow_router(service: ResearchFlowService):
    router = APIRouter(prefix="/api/research/flows")

    def invoke(callback, *args):
        try:
            return callback(*args)
        except ResearchFlowConflict as exc:
            raise HTTPException(status_code=409, detail=str(exc))
        except FileNotFoundError:
            raise HTTPException(status_code=404, detail="研究项目或产物不存在")
        except ResearchFlowError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        except ValueError as exc:
            detail = str(exc).replace(str(service.project), service.project.name).replace(str(service.source_root), ".")
            raise HTTPException(status_code=400, detail=detail[:600])

    @router.get("")
    def list_sessions():
        return invoke(service.list)

    @router.get("/settings/executor")
    def get_executor():
        return invoke(read_json, service.executor_settings_path)

    @router.post("/settings/executor")
    def save_executor(payload: MethodExecutorSettings):
        config = payload.model_dump(exclude_defaults=True)
        if payload.workspace_root:
            config["workspace_root"] = str(invoke(workspace_root_path, payload.workspace_root))
        config.update(backend=payload.backend, timeout_seconds=payload.timeout_seconds, allow_network=payload.allow_network)
        if payload.dsh:
            if payload.backend != "dsh-headless" or payload.command:
                raise HTTPException(400, "DSH 配置与命令只能选择一种")
            argv, _ = invoke(_dsh_launch, payload.dsh)
        else:
            argv = invoke(_argv, payload.command)
        if not invoke(_resolve_executable, "python" if argv[0] == "{python}" else argv[0]):
            raise HTTPException(400, "找不到执行程序，请检查程序名或绝对路径")
        write_json_atomic(service.executor_settings_path, config)
        return config

    @router.post("/settings/executor/pick/{field}")
    def pick_executor_path(field: Literal["executable", "entry", "overlay", "workspace_root"]):
        return {"path": invoke(_choose_executor_path, field)}

    @router.post("", status_code=202)
    def create_session(payload: ResearchFlowCreate):
        return invoke(service.create, payload.model_dump())

    @router.get("/{session_id}")
    def get_session(session_id: str):
        return invoke(service.get, session_id)

    @router.post("/{session_id}/actions")
    def act_on_session(session_id: str, payload: ResearchFlowAction):
        return invoke(service.action, session_id, payload.action, payload.expected_revision, payload.payload)

    @router.get("/{session_id}/artifacts/{artifact_id}")
    def download_artifact(session_id: str, artifact_id: str):
        path = invoke(service.artifact_path, session_id, artifact_id)
        media = {".svg": "image/svg+xml", ".pdf": "application/pdf"}.get(Path(path).suffix, "application/octet-stream")
        return FileResponse(path, filename=Path(path).name, media_type=media, headers={"X-Content-Type-Options": "nosniff"})

    return router
