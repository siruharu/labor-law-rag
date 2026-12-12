from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings, get_settings
from labor_ai.db.models import IngestionJob
from labor_ai.ingest.service import IngestTarget, build_service

router = APIRouter()


class IngestRequest(BaseModel):
    law_name: str
    as_of: date | None = None


def check_database(settings: Settings) -> str:
    try:
        engine = create_engine(settings.database_url, pool_pre_ping=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        engine.dispose()
    except Exception:
        return "unreachable"
    return "ok"


def check_ollama(settings: Settings) -> str:
    try:
        response = httpx.get(f"{settings.ollama_url.rstrip('/')}/api/tags", timeout=0.2)
        response.raise_for_status()
    except Exception:
        return "unreachable"
    return "ok"


def health_payload(
    settings: Settings,
    database_checker: Callable[[Settings], str] = check_database,
    ollama_checker: Callable[[Settings], str] = check_ollama,
) -> dict[str, Any]:
    return {
        "db": database_checker(settings),
        "ollama": ollama_checker(settings),
        "embedder": settings.embedder_status,
        "active_model_version": settings.active_model_version,
        "version": settings.app_version,
        "checked_at": datetime.now(UTC).isoformat(),
    }


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", get_settings())
    return health_payload(settings, check_database, check_ollama)


@router.post("/ingest", status_code=202)
def ingest(payload: IngestRequest, request: Request) -> dict[str, Any]:
    settings: Settings = getattr(request.app.state, "settings", get_settings())
    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        engine = create_engine(settings.database_url, pool_pre_ping=True)
    with Session(engine) as session:
        service = build_service(session, settings)
        target = IngestTarget(payload.law_name, payload.as_of)
        job, created = service.create_job_with_created(target)
        if created:
            job = service.run(target, job)
        return {"job_id": job.id, "status": job.status, "kind": job.kind}


@router.get("/ingest/{job_id}")
def ingest_status(job_id: int, request: Request) -> dict[str, Any]:
    settings: Settings = getattr(request.app.state, "settings", get_settings())
    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        engine = create_engine(settings.database_url, pool_pre_ping=True)
    with Session(engine) as session:
        job = session.get(IngestionJob, job_id)
        if job is None:
            from fastapi import HTTPException

            raise HTTPException(status_code=404, detail="job not found")
        return {
            "job_id": job.id,
            "status": job.status,
            "kind": job.kind,
            "step": job.step,
            "attempt": job.attempt,
            "counts": job.counts,
            "error": job.error,
        }
