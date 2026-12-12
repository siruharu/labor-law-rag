from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(Settings().database_url, connect_args={"connect_timeout": 3})
    try:
        connection = engine.connect()
    except OperationalError as error:
        engine.dispose()
        pytest.skip(f"PostgreSQL unavailable for db test: {error}")
    transaction = connection.begin()
    session = Session(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield session
    finally:
        session.close()
        transaction.rollback()
        connection.close()
        engine.dispose()


@pytest.fixture
def db_engine():
    engine = create_engine(Settings().database_url, connect_args={"connect_timeout": 3})
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
    except OperationalError as error:
        engine.dispose()
        pytest.skip(f"PostgreSQL unavailable for db test: {error}")
    try:
        yield engine
    finally:
        engine.dispose()

