from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient

from labor_ai.main import app


@pytest.fixture
def client() -> Generator[TestClient, None, None]:
    with TestClient(app) as test_client:
        yield test_client
