import pytest
from conftest import refuse_parallel_run, resolve_test_database_url
from sqlalchemy import inspect, text

from labor_ai.core.config import Settings
from labor_ai.db.models import Base

pytestmark = pytest.mark.db


def test_all_phase1_tables_exist(db_engine) -> None:
    expected = {
        "source",
        "legal_document",
        "document_version",
        "provision",
        "chunk",
        "embedding",
        "chunk_embedding",
        "ingestion_job",
        "answer_audit",
    }
    actual = set(Base.metadata.tables)
    assert actual == expected
    assert set(inspect(db_engine).get_table_names()).issuperset(expected)


def test_vector_index_is_hnsw_cosine(db_engine) -> None:
    with db_engine.connect() as connection:
        row = connection.execute(
            text(
                """
                SELECT indexdef
                FROM pg_indexes
                WHERE indexname = 'chunk_embedding_cos_idx'
                """
            )
        ).scalar_one()
    assert "using hnsw" in row.lower()
    assert "vector_cosine_ops" in row


def test_tests_run_on_the_test_database_not_the_development_one(db_engine) -> None:
    with db_engine.connect() as connection:
        name = connection.execute(text("SELECT current_database()")).scalar()

    assert name.endswith("_test")
    # The application under test resolves to the same database.
    assert Settings().database_url == db_engine.url.render_as_string(hide_password=False)


@pytest.mark.parametrize(
    "explicit",
    [
        "postgresql+psycopg://u:p@127.0.0.1:5432/labor_ai",  # the development database
        "postgresql+psycopg://u:p@127.0.0.1:5432/other",  # not marked as a test database
    ],
)
def test_a_database_that_is_not_a_test_database_is_refused(explicit: str) -> None:
    development = "postgresql+psycopg://u:p@127.0.0.1:5432/labor_ai"

    with pytest.raises(pytest.UsageError):
        resolve_test_database_url(development, explicit)


def test_test_database_defaults_to_the_development_name_with_a_suffix() -> None:
    development = "postgresql+psycopg://u:p@127.0.0.1:5432/labor_ai"

    assert resolve_test_database_url(development, None).database == "labor_ai_test"
    explicit = "postgresql+psycopg://u:p@db:5432/ci_test"
    assert resolve_test_database_url(development, explicit).database == "ci_test"


def test_parallel_workers_are_refused() -> None:
    refuse_parallel_run({})

    with pytest.raises(pytest.UsageError):
        refuse_parallel_run({"PYTEST_XDIST_WORKER": "gw0"})
