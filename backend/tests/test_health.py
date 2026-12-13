from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app


def test_root() -> None:
    with TestClient(app) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.json()["health"] == "/api/health"


def test_health_reports_database_and_config_without_secret() -> None:
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["database"] == "ok"
    assert body["key_configured"] is False
    assert body["models"]["main"] == get_settings().llm_model_main
    assert "nvapi-" not in response.text
    assert "api_key" not in response.text.lower()
