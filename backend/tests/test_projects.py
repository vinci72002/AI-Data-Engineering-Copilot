import os
from concurrent.futures import ThreadPoolExecutor
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import delete

from app.db import Base, session_factory
from app.main import create_app
from app.models import Project, ProjectRevision


@pytest.fixture
def client(tmp_path, monkeypatch):
    postgres_url = os.getenv("COPILOT_TEST_POSTGRES_URL")
    url = postgres_url or f"sqlite:///{tmp_path / 'app.db'}"
    sessions = session_factory(url)
    engine = sessions.kw["bind"]
    if postgres_url:
        monkeypatch.setenv("DATABASE_URL", postgres_url)
        command.upgrade(Config("alembic.ini"), "head")
    else:
        Base.metadata.create_all(engine)

    # PostgreSQL integration tests require a dedicated, disposable database.
    created_ids = []

    class ProjectTestClient(TestClient):
        def post(self, url, **kwargs):
            response = super().post(url, **kwargs)
            if url == "/api/projects" and response.status_code == 201:
                created_ids.append(UUID(response.json()["id"]))
            return response

    try:
        with ProjectTestClient(create_app(sessions)) as test_client:
            if postgres_url and test_client.get("/api/projects").json():
                pytest.fail("PostgreSQL integration database must be empty")
            yield test_client
    finally:
        if postgres_url:
            with sessions.begin() as db:
                for project_id in created_ids:
                    db.execute(delete(ProjectRevision).where(ProjectRevision.project_id == project_id))
                    db.execute(delete(Project).where(Project.id == project_id))
        engine.dispose()


def test_project_lifecycle_and_revision_history(client):
    assert client.get("/api/health").json()["database"] == "reachable"
    assert client.get("/api/projects").json() == []
    response = client.post("/api/projects", json={"name": "  Daily trades  ", "description": "Original"})
    assert response.status_code == 201
    assert response.headers["X-Request-ID"]
    project = response.json()
    assert project["name"] == "Daily trades"
    assert project["status"] == "DRAFT"
    path = f"/api/projects/{project['id']}"
    assert client.get(path).json() == project
    modified = client.patch(path, json={"status": "ACTIVE", "description": "Reviewed"}).json()
    assert modified["version"] == 2
    assert client.patch(path, json={"status": "ACTIVE"}).json() == modified
    assert client.get("/api/projects").json() == [modified]
    assert client.delete(path).status_code == 204
    assert client.get(path).status_code == 404
    assert client.delete(path).status_code == 404
    assert client.get("/api/projects").json() == []
    revisions = client.get(path + "/revisions").json()
    assert [item["operation"] for item in revisions] == ["DELETE", "UPDATE", "CREATE"]
    assert [item["version"] for item in revisions] == [3, 2, 1]
    assert revisions[0]["snapshot"]["deleted_at"]
    assert revisions[1]["snapshot"] == modified
    assert revisions[2]["snapshot"] == project


def test_validation_and_missing_records(client):
    assert client.get("/openapi.json").status_code == 200
    assert client.post("/api/projects", json={"name": "   "}).status_code == 422
    assert client.post("/api/projects", json={"name": "x", "status": "UNKNOWN"}).status_code == 422
    assert client.get("/api/projects/invalid").status_code == 422
    assert client.get(f"/api/projects/{uuid4()}/revisions").status_code == 404
    item = client.post("/api/projects", json={"name": "Valid"}).json()
    path = f"/api/projects/{item['id']}"
    for payload in ({}, {"name": None}, {"description": "x" * 10001}, {"version": 99}):
        assert client.patch(path, json=payload).status_code == 422
    assert client.get(path).json()["version"] == 1


@pytest.mark.skipif(not os.getenv("COPILOT_TEST_POSTGRES_URL"), reason="Requires PostgreSQL row locks")
def test_parallel_postgres_updates_preserve_history(client):
    item = client.post("/api/projects", json={"name": "Concurrent"}).json()
    path = f"/api/projects/{item['id']}"
    with ThreadPoolExecutor(max_workers=2) as executor:
        first = executor.submit(client.patch, path, json={"description": "New context"})
        second = executor.submit(client.patch, path, json={"status": "ACTIVE"})
    assert {first.result().json()["version"], second.result().json()["version"]} == {2, 3}
    current = client.get(path).json()
    assert current["description"] == "New context"
    assert current["status"] == "ACTIVE"
    assert [item["version"] for item in client.get(path + "/revisions").json()] == [3, 2, 1]
