import pytest
from fastapi.testclient import TestClient

from app.main import app


@pytest.fixture
def cliente():
    cliente_teste = TestClient(app)
    yield cliente_teste
    app.dependency_overrides.clear()
