from __future__ import annotations

from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api import router


class FakeSyncManager:
    def __init__(self) -> None:
        self.running = False
        self.calls = 0

    def run(self, sources=None, force=False):  # noqa: ANN001, ANN201
        self.calls += 1
        return {"phase": "done", "sources": sources, "force": force}

    def status(self):  # noqa: ANN201
        return {"phase": "idle"}


def make_client(cron_secret: str = "", admin_token: str = "") -> TestClient:
    app = FastAPI()
    app.include_router(router)
    app.state.settings = SimpleNamespace(
        cron_secret=cron_secret,
        admin_token=admin_token,
        serverless=True,
        source_list=["owasp-top10"],
    )
    app.state.sync_manager = FakeSyncManager()
    return TestClient(app)


def test_cron_rejected_without_secret() -> None:
    with make_client() as client:
        response = client.post("/api/cron/sync")
    assert response.status_code == 403


def test_cron_rejects_wrong_token() -> None:
    with make_client(cron_secret="rahasia") as client:
        response = client.post("/api/cron/sync", headers={"Authorization": "Bearer salah"})
    assert response.status_code == 401


def test_cron_accepts_bearer_token() -> None:
    with make_client(cron_secret="rahasia") as client:
        response = client.post("/api/cron/sync", headers={"Authorization": "Bearer rahasia"})
    assert response.status_code == 200
    assert response.json()["ok"] is True


def test_admin_sync_requires_token() -> None:
    with make_client(admin_token="admin") as client:
        assert client.post("/api/admin/sync").status_code == 401
        ok = client.post("/api/admin/sync", headers={"X-Admin-Token": "admin"})
    assert ok.status_code == 202
    assert ok.json()["completed"] is True
