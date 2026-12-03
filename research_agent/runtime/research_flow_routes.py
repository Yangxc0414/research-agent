"""HTTP adapter for the six-task research workspace."""

from pathlib import Path
from typing import Any, Dict, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field

from ..research_flow import ResearchFlowConflict, ResearchFlowError, ResearchFlowService


class ResearchFlowCreate(BaseModel):
    domain: str = Field(min_length=2, max_length=500)
    source: Literal["local", "real", "arxiv", "fixture"] = "local"
    technology_source: Literal["local", "real", "arxiv", "fixture"] = "local"
    allow_network: bool = False
    allow_publication_lookup: bool = False
    max_sources: int = Field(default=6, ge=1, le=12)
    observations: str = Field(default="", max_length=20000)
    repository_url: str = Field(default="", max_length=500)
    reading_repository_path: str = Field(default="", max_length=500)


class ResearchFlowAction(BaseModel):
    action: Literal["select_problem", "select_plan", "confirm_rqs", "confirm_paper", "ingest_execution", "retry", "revise"]
    expected_revision: int = Field(ge=1, strict=True)
    payload: Dict[str, Any] = Field(default_factory=dict)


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
        media = "image/svg+xml" if Path(path).suffix == ".svg" else "application/octet-stream"
        return FileResponse(path, filename=Path(path).name, media_type=media, headers={"X-Content-Type-Options": "nosniff"})

    return router
