import pytest
from sqlalchemy import inspect, text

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
