from labor_ai.api import routes
from labor_ai.core.config import Settings


def test_health_contract(monkeypatch: object) -> None:
    monkeypatch.setattr(routes, "check_database", lambda settings: "ok")
    monkeypatch.setattr(routes, "check_ollama", lambda settings: "unreachable")

    body = routes.health_payload(Settings(), routes.check_database, routes.check_ollama)

    assert body["db"] == "ok"
    assert body["ollama"] == "unreachable"
    assert body["embedder"] == "cold"
    assert body["active_model_version"].startswith("ollama:bge-m3@")
    assert body["model_version_match"] is False
    assert body["version"] == "0.1.0"


def test_settings_reject_invalid_context_budget() -> None:
    try:
        Settings(
            context_max_chunks=10,
            chunk_input_max_tokens=2048,
            llm_num_ctx=8192,
        )
    except ValueError as error:
        assert "context token budget" in str(error)
    else:
        raise AssertionError("invalid context budget was accepted")
