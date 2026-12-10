import json
from datetime import timedelta
from uuid import UUID

import httpx
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.analysis import Gateway, GatewayError
from app.db import Base, session_factory
from app.governance import ExecutionControl, now
from app.main import create_app
from app.models import AIExecutionPlan
from app.workflow import graph_for, process
from test_workflow import authorize, configure_pricing


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    sessions = session_factory(f"sqlite:///{tmp_path / 'governance.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    requests = []
    output = {"truncated": False}

    def transport(request):
        body = json.loads(request.content)
        requests.append(body)
        user = json.loads(body["messages"][1]["content"])
        section = user["sections"][0]
        finding = {"source_reference": section["id"], "source_text": section["text"],
                   "title": "Date", "category": "RISK", "module": "risks", "ai_interpretation": "Date is ambiguous",
                   "source_tables": [], "source_columns": [], "target_fields": [], "acceptance_criteria": [],
                   "assumptions": [], "open_questions": ["Which date?"], "risk_level": "HIGH",
                   "priority": "HIGH", "evidence_status": "MISSING"}
        usage = {"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150,
                 "prompt_cache_hit_tokens": 20, "prompt_cache_miss_tokens": 80,
                 "completion_tokens_details": {"reasoning_tokens": 35}}
        if output.get("unknown"):
            usage = None
        return httpx.Response(200, json={"id": "provider-attempt", "usage": usage, "choices": [{
            "finish_reason": "length" if output["truncated"] else "stop",
            "message": {"content": None if output["truncated"] else json.dumps({"requirements": [finding]})},
        }]})

    gateway = Gateway(httpx.MockTransport(transport))
    with TestClient(create_app(sessions, gateway)) as client:
        configure_pricing(client, monkeypatch)
        project, other = [client.post("/api/projects", json={"name": title}).json()["id"] for title in ("A", "B")]
        for suffix, name, text in (("", "report", "Daily sales"), ("?ddl=true", "schema", "CREATE TABLE sales(id INT)")):
            response = client.post(f"/api/projects/{project}/sources/text{suffix}", json={"name": name, "text": text})
            assert response.status_code == 201
        yield client, project, other, requests, output, sessions, gateway


def test_preflight_authorization_budget_and_context(workspace):
    client, project, other, calls, output, sessions, gateway = workspace
    root = f"/api/ai/projects/{project}"
    plan = client.post(root + "/preflight", json={}).json()
    assert plan["status"] == "PREFLIGHT"
    assert plan["output_language"] == "zh-CN"
    english = client.post(root + "/preflight", json={"output_language": "en-US"}).json()
    assert english["output_language"] == "en-US"
    assert english["context_digest"] != plan["context_digest"]
    assert calls == []
    execute = root + f"/plans/{plan['id']}/execute"
    assert client.post(execute, json={}).status_code == 422
    assert client.post(f"/api/ai/projects/{other}/plans/{plan['id']}/execute", json={"confirmed": True}).status_code == 404
    assert client.put(root + "/budget", json={"project": "0"}).status_code == 200
    assert client.post(execute, json={"confirmed": True}).json()["detail"] == "BUDGET_BLOCKED"
    client.put(root + "/budget", json={})
    with sessions.begin() as db:
        db.get(AIExecutionPlan, UUID(plan["id"])).expires_at = now() - timedelta(minutes=1)
    assert "expired" in client.post(execute, json={"confirmed": True}).json()["detail"]
    newer = client.post(root + "/preflight", json={}).json()
    client.patch(f"/api/projects/{project}", json={"description": "New constraints"})
    assert client.post(root + f"/plans/{newer['id']}/execute", json={"confirmed": True}).status_code == 409
    assert calls == []


def test_cache_ledger_and_truncation(workspace):
    client, project, other, calls, output, sessions, gateway = workspace
    graph = graph_for(gateway, InMemorySaver(), sessions)
    root = f"/api/ai/projects/{project}"
    first = authorize(client, project, {})
    process(sessions, graph)
    assert len(calls) == 1 and calls[0]["thinking"] == {"type": "disabled"}
    usage = client.get(root + "/usage").json()
    assert len(usage["attempts"]) == 1
    assert usage["attempts"][0]["usage"]["content_tokens"] == 15
    assert usage["attempts"][0]["cost"] == "0.00008412"
    second = authorize(client, project, {})
    assert second["cache_source"] == first["id"]
    process(sessions, graph)
    assert len(calls) == 1
    assert client.get(root + f"/plans/{second['id']}").json()["status"] == "CACHE_HIT"
    assert client.get(f"/api/ai/projects/{other}/usage").json()["attempts"] == []
    output["truncated"] = True
    third = authorize(client, project, {"thinking": "enabled", "attempts": 2})
    process(sessions, graph)
    assert len(calls) == 2 and calls[-1]["thinking"] == {"type": "enabled"}
    report = client.get(root + f"/plans/{third['id']}").json()
    assert report["status"] == "TRUNCATED"
    history = client.get(f"/api/projects/{project}/requirements/run").json()
    assert next(row for row in history if row["artifact_id"] == report["run_id"])["payload"]["state"] == "TRUNCATED"
    assert report["result"]["usage_based_cost"] == "0.00008412"
    assert report["result"]["request_count"] == 1


def test_durable_uncertainty_and_unknown_usage(workspace):
    client, project, _, calls, output, sessions, gateway = workspace
    root = f"/api/ai/projects/{project}"
    plan = authorize(client, project, {"attempts": 2})
    assert ExecutionControl(sessions, plan["id"]).start() == 1
    with pytest.raises(GatewayError, match="cannot be replayed"):
        ExecutionControl(sessions, plan["id"]).start()
    process(sessions, graph_for(gateway, InMemorySaver(), sessions))
    result = client.get(root + f"/plans/{plan['id']}").json()
    assert result["status"] == "UNCERTAIN_CHARGE" and result["result"]["usage"]["prompt_tokens"] is None
    assert not calls
    output["unknown"] = True
    plan = authorize(client, project, {"max_output": 1024})
    process(sessions, graph_for(gateway, InMemorySaver(), sessions))
    attempt = next(row for row in client.get(root + "/usage").json()["attempts"] if row["plan_id"] == plan["id"])
    assert attempt["status"] == "UNCERTAIN_CHARGE" and attempt["cost"] is None


def test_retry_cap_persists_and_price_change_invalidates_plan(workspace):
    client, project, _, calls, _, sessions, _ = workspace
    root = f"/api/ai/projects/{project}"
    preflight = client.post(root + "/preflight", json={}).json()
    price = client.post("/api/ai/pricing", json={"provider": "deepseek", "model": "deepseek-flash",
        "hit": "0.006", "miss": "0.30", "output": "1.25", "source": "updated test rate", "thinking_supported": True})
    assert price.status_code == 201
    assert client.post(root + f"/plans/{preflight['id']}/execute", json={"confirmed": True}).status_code == 409
    plan = authorize(client, project, {"attempts": 2})
    for expected in (1, 2):
        control = ExecutionControl(sessions, plan["id"])
        assert control.start() == expected
        control.finish({"attempt": expected, "error": "ConnectError", "duration_ms": 10})
    with pytest.raises(GatewayError, match="Durable attempt limit"):
        ExecutionControl(sessions, plan["id"]).start()
    assert not calls


def test_budget_reduction_before_provider_dispatch(workspace):
    client, project, _, calls, _, sessions, gateway = workspace
    root = f"/api/ai/projects/{project}"
    plan = authorize(client, project, {})
    assert client.put(root + "/budget", json={"project": "0"}).status_code == 200
    process(sessions, graph_for(gateway, InMemorySaver(), sessions))
    outcome = client.get(root + f"/plans/{plan['id']}").json()
    assert outcome["status"] == "BUDGET_BLOCKED"
    assert not calls
