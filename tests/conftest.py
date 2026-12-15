import os
import socket
from collections.abc import Generator, Mapping
from pathlib import Path

import pytest
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings, get_settings

TEST_DATABASE_SUFFIX = "_test"


def resolve_test_database_url(development_url: str, explicit: str | None) -> URL:
    """The database the tests use: TEST_DATABASE_URL, else the development one plus "_test".

    Tests never run on the development database: its rows are real indexed statutes, and
    rows a test inserts and rolls back stay in the HNSW index as dead entries.
    """
    development = make_url(development_url)
    target = (
        make_url(explicit)
        if explicit
        else development.set(database=f"{development.database}{TEST_DATABASE_SUFFIX}")
    )
    name = target.database or ""
    if not name.endswith(TEST_DATABASE_SUFFIX) or name == development.database:
        raise pytest.UsageError(
            f"tests need a database whose name ends with {TEST_DATABASE_SUFFIX!r}, "
            f"got {name!r}; set TEST_DATABASE_URL"
        )
    return target


def refuse_parallel_run(environ: Mapping[str, str]) -> None:
    """All tests share one test database and one HNSW index: one process at a time."""
    if environ.get("PYTEST_XDIST_WORKER"):
        raise pytest.UsageError(
            "the tests share one test database and cannot run in parallel (pytest-xdist)"
        )


def server_is_reachable(url: URL) -> bool:
    try:
        with socket.create_connection((url.host or "127.0.0.1", url.port or 5432), timeout=3):
            return True
    except OSError:
        return False


refuse_parallel_run(os.environ)

# Resolved before the application is imported: everything that reads Settings().database_url
# during the tests (the app, the migrations, the fixtures) then gets the test database.
_DEVELOPMENT_URL = Settings().database_url
_TEST_URL = resolve_test_database_url(_DEVELOPMENT_URL, os.environ.get("TEST_DATABASE_URL"))
os.environ["DATABASE_URL"] = _TEST_URL.render_as_string(hide_password=False)
get_settings.cache_clear()

from fastapi.testclient import TestClient  # noqa: E402

from labor_ai.main import app  # noqa: E402


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture(scope="session")
def test_database() -> str:
    """Create the test database if it is missing and migrate it to head. Returns its URL."""
    from alembic import command
    from alembic.config import Config

    name = _TEST_URL.database
    assert name is not None
    # CREATE DATABASE cannot run inside a transaction and needs a connection to some other
    # database of the same server; the development database is only used for this statement.
    # Only a server that is not there skips the database tests. Anything else that goes
    # wrong from here on (credentials, missing CREATEDB right, a failed migration) is an
    # error: skipping would report a run that tested nothing as green.
    if not server_is_reachable(_TEST_URL):
        pytest.skip(f"PostgreSQL unavailable for db test: {_TEST_URL.host}:{_TEST_URL.port}")
    explicit = os.environ.get("TEST_DATABASE_URL") is not None
    # With TEST_DATABASE_URL the statement is sent through that server's "postgres" database.
    admin = create_engine(
        _TEST_URL.set(database="postgres") if explicit else _DEVELOPMENT_URL,
        isolation_level="AUTOCOMMIT",
        connect_args={"connect_timeout": 3},
    )
    try:
        with admin.connect() as connection:
            exists = connection.execute(
                text("SELECT 1 FROM pg_database WHERE datname = :name"), {"name": name}
            ).scalar()
            if not exists:
                quoted = connection.dialect.identifier_preparer.quote(name)
                connection.execute(text(f"CREATE DATABASE {quoted}"))
    finally:
        admin.dispose()

    # No ini file: env.py then leaves pytest's logging setup alone.
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).parent.parent / "migrations"))
    command.upgrade(config, "head")

    # Rows that earlier test sessions inserted and rolled back are still in the HNSW index.
    # An index scan that meets enough of them returns fewer rows than asked for
    # (docs/evaluation/phase12_test_isolation_2026-12-14.md section 2), so each session
    # starts from a rebuilt index and vacuumed tables. Cheap: the test database holds no
    # rows between sessions. This does not remove what the running session itself rolls
    # back; those entries stay until the next session starts.
    url = _TEST_URL.render_as_string(hide_password=False)
    maintenance = create_engine(url, isolation_level="AUTOCOMMIT")
    try:
        with maintenance.connect() as connection:
            connection.execute(text("REINDEX INDEX chunk_embedding_cos_idx"))
            connection.execute(text("VACUUM"))
    finally:
        maintenance.dispose()
    return url


@pytest.fixture
def db_engine(test_database: str) -> Generator[Engine, None, None]:
    engine = create_engine(test_database, connect_args={"connect_timeout": 3})
    try:
        yield engine
    finally:
        engine.dispose()


@pytest.fixture
def db_session(db_engine: Engine) -> Generator[Session, None, None]:
    """A session whose work is rolled back when the test ends."""
    connection = db_engine.connect()
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
