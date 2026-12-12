from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Request
from sqlalchemy import create_engine, text

from labor_ai.core.config import Settings, get_settings

router = APIRouter()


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
