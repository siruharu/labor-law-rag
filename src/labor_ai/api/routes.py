from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from zoneinfo import ZoneInfo

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings, get_settings
from labor_ai.db.models import ChunkEmbedding, IngestionJob
from labor_ai.embedding.index_service import IndexBuildService, get_token_counter
from labor_ai.embedding.ollama_bge_m3 import (
    EmbeddingNetworkError,
    OllamaBgeM3Embedder,
    model_version_from_settings,
)
from labor_ai.generate.prompt import Prompter, get_llm_token_counter
from labor_ai.generate.providers.claude import ClaudeProvider
from labor_ai.generate.providers.ollama import OllamaProvider
from labor_ai.ingest.service import IngestTarget, build_service
from labor_ai.query.coverage import unindexed_named_laws
from labor_ai.query.intent import is_legal_advice_request
from labor_ai.query.service import QueryService, QueryState
from labor_ai.retrieve.pgvector import ModelVersionMismatchError, Retriever

router = APIRouter()


class IngestRequest(BaseModel):
    law_name: str
    as_of: date | None = None


class IndexBuildRequest(BaseModel):
    version_id: int


class QueryRequest(BaseModel):
    q: str = Field(min_length=1, max_length=2000)
    as_of: date | None = None
    k: int = Field(default=10, ge=1, le=50)
    provider: Literal["ollama", "claude"] | None = None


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
    index_model_versions: list[str] | None = None,
) -> dict[str, Any]:
    embedder_model_version = model_version_from_settings(
        settings,
        settings.tokenizer_revision,
    )
    indexed = sorted(set(index_model_versions or []))
    return {
        "db": database_checker(settings),
        "ollama": ollama_checker(settings),
        "embedder": settings.embedder_status,
        "active_model_version": embedder_model_version,
        "embedder_model_version": embedder_model_version,
        "index_model_versions": indexed,
        "model_version_match": bool(indexed) and indexed == [embedder_model_version],
        "version": settings.app_version,
        "checked_at": datetime.now(UTC).isoformat(),
    }


@router.get("/health")
def health(request: Request) -> dict[str, Any]:
    settings = getattr(request.app.state, "settings", get_settings())
    engine = getattr(request.app.state, "engine", None)
    indexed: list[str] = []
    if engine is not None:
        with Session(engine) as session:
            indexed = list(
                session.scalars(
                    select(ChunkEmbedding.model_version).where(ChunkEmbedding.active.is_(True))
                ).unique()
            )
    return health_payload(settings, check_database, check_ollama, indexed)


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


@router.post("/index/build", status_code=202)
def index_build(payload: IndexBuildRequest, request: Request) -> dict[str, Any]:
    settings: Settings = getattr(request.app.state, "settings", get_settings())
    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        engine = create_engine(settings.database_url, pool_pre_ping=True)
    with Session(engine) as session:
        job = IndexBuildService.from_settings(session, settings).build(payload.version_id)
        return {"job_id": job.id, "status": job.status, "kind": job.kind}


@router.post("/query")
def query(payload: QueryRequest, request: Request) -> dict[str, Any]:
    settings: Settings = getattr(request.app.state, "settings", get_settings())
    # An omitted provider falls back to LLM_PROVIDER (ARCHITECTURE 7.1). Claude is an external
    # service, so it is refused unless the operator opted in with ALLOW_EXTERNAL_LLM=true.
    provider = payload.provider or settings.llm_provider
    if provider == "claude" and not settings.allow_external_llm:
        raise HTTPException(status_code=403, detail={"state": QueryState.PROVIDER_NOT_ALLOWED})
    as_of = payload.as_of or datetime.now(ZoneInfo("Asia/Seoul")).date()
    if as_of > datetime.now(ZoneInfo("Asia/Seoul")).date() + timedelta(days=365):
        raise HTTPException(status_code=422, detail="as_of is too far in the future")
    engine = getattr(request.app.state, "engine", None)
    if engine is None:
        engine = create_engine(settings.database_url, pool_pre_ping=True)
    with Session(engine) as session:
        tokenizer = get_token_counter(settings.tokenizer_model, settings.tokenizer_revision)
        model_version = model_version_from_settings(settings, settings.tokenizer_revision)
        embedder = OllamaBgeM3Embedder(
            settings,
            tokenizer,
            model_version=model_version,
            keep_alive=settings.query_embedding_keep_alive,
        )
        try:
            qwen_counter = get_llm_token_counter(
                settings.llm_tokenizer_model,
                settings.llm_tokenizer_revision,
            )
            service = QueryService(
                session,
                settings,
                Retriever(session, settings, model_version),
                Prompter(settings, qwen_counter),
                ClaudeProvider(settings) if provider == "claude" else OllamaProvider(settings),
            )
            if is_legal_advice_request(payload.q):
                # Decided before any model call: no embedding, no retrieval, no generation.
                result = service.refuse_legal_advice(payload.q, as_of, payload.k)
            elif unindexed := unindexed_named_laws(session, payload.q, as_of):
                # The question names statutes and none of them is indexed on as_of.
                result = service.refuse_unindexed_laws(payload.q, as_of, unindexed, payload.k)
            else:
                vector = embedder.embed([payload.q]).vectors[0]
                result = service.run(payload.q, as_of, vector, payload.k)
        except EmbeddingNetworkError as error:
            raise HTTPException(
                status_code=503,
                detail={"state": QueryState.LLM_UNAVAILABLE},
            ) from error
        except ValueError as error:
            raise HTTPException(status_code=400, detail=str(error)) from error
        except ModelVersionMismatchError as error:
            raise HTTPException(
                status_code=503,
                detail={
                    "state": QueryState.INDEX_MODEL_MISMATCH,
                    "reason": str(error),
                },
            ) from error
        if result.state == QueryState.LLM_UNAVAILABLE:
            raise HTTPException(status_code=503, detail={"state": result.state})
        if result.state == QueryState.CONTEXT_OVERFLOW:
            raise HTTPException(status_code=500, detail={"state": result.state})
        return {
            "request_id": result.request_id,
            "state": result.state,
            "answer": result.answer,
            "citations": result.citations,
            "retrieved": result.retrieved,
            "grounding_ok": result.grounding_ok,
            "llm_model_version": result.llm_model_version,
            "embedder_model_version": result.embedder_model_version,
            "provider": result.provider,
            "notice": result.notice,
        }
