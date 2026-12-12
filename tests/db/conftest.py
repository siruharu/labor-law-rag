from collections.abc import Generator

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from labor_ai.core.config import Settings


@pytest.fixture
def db_session() -> Generator[Session, None, None]:
    engine = create_engine(Settings().database_url)
    with Session(engine) as session:
        yield session
        session.rollback()
    engine.dispose()


@pytest.fixture
def db_engine():
    engine = create_engine(Settings().database_url)
    yield engine
    engine.dispose()

