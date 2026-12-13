from fastapi.testclient import TestClient

from app.main import app


def test_cors_allows_only_configured_vite_origins() -> None:
    with TestClient(app) as client:
        allowed = client.get(
            "/api/health", headers={"Origin": "http://localhost:5173"}
        )
        blocked = client.get(
            "/api/health", headers={"Origin": "http://evil.example"}
        )

    assert allowed.status_code == 200
    assert (
        allowed.headers["access-control-allow-origin"]
        == "http://localhost:5173"
    )
    assert blocked.status_code == 200
    assert "access-control-allow-origin" not in blocked.headers
