import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import delete

from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.db import Base, session_factory
from app.main import create_app
from app.models import AIExecutionPlan, AIUsageEvent, Project, ProjectRevision, RequirementArtifact, SourceVersion
from app.workflow import checkpoint_store, graph_for, process


class TestGateway:
    __test__ = False
    configured = True
    count = 0

    def analyze(self, sections, tables, context):
        self.count += 1
        return [{
            "source_reference": sections[0]["id"], "source_text": sections[0]["text"],
            "title": "Trading day", "category": "RISK", "ai_interpretation": f"Model version {self.count}",
            "source_tables": ["transactions"], "source_columns": [], "target_fields": [],
            "acceptance_criteria": ["Compare totals"], "assumptions": [], "open_questions": ["Which time?"],
            "risk_level": "HIGH", "priority": "HIGH", "evidence_status": "MISSING",
        }], [{"attempt": 1}]


def configure_pricing(client, monkeypatch):
    monkeypatch.setenv("OPENAI_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("OPENAI_MODEL", "deepseek-flash")
    response = client.post("/api/ai/pricing", json={"provider": "deepseek", "model": "deepseek-flash",
        "hit": "0.006", "miss": "0.30", "output": "1.20", "source": "test", "thinking_supported": True})
    assert response.status_code == 201, response.text


def authorize(client, project, options):
    prefix = f"/api/ai/projects/{project}"
    response = client.post(prefix + "/preflight", json=options)
    assert response.status_code == 201, response.text
    identifier = response.json()["id"]
    response = client.post(prefix + f"/plans/{identifier}/execute", json={"confirmed": True})
    assert response.status_code == 202, response.text
    return response.json()


def test_workflow_review_baseline_and_reanalysis(tmp_path, monkeypatch):
    sessions = session_factory(f"sqlite:///{tmp_path / 'workflow.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    gateway = TestGateway()
    saver = InMemorySaver()
    graph = graph_for(gateway, saver, sessions)
    with TestClient(create_app(sessions, gateway)) as client:
        configure_pricing(client, monkeypatch)
        project = client.post("/api/projects", json={"name": "ABC"}).json()["id"]
        path = f"/api/projects/{project}"
        sources = path + "/sources/text"
        requirements = path + "/requirements"
        assert client.post(requirements + "/analysis", json={}).status_code == 428
        assert client.post(sources, json={"name": "Report", "text": "Daily report"}).status_code == 201
        assert client.post(sources + "?ddl=true", json={"name": "Schema", "text": "CREATE TABLE transactions (id INT)"}).status_code == 201
        authorize(client, project, {"business_background": "Operator context"})
        process(sessions, graph)
        config = {"configurable": {"thread_id": project}}
        assert graph.get_state(config).tasks[0].interrupts
        current = client.get(requirements + "/requirement").json()[0]
        assert current["payload"]["supplements"]["business_background"] == "Operator context"
        key = current["artifact_id"]
        approval = {"requirement_id": key, "expected_version": 1, "decision": "APPROVED",
                    "reviewer": "A", "human_interpretation": "UTC", "business_rule": "Use occurrence day",
                    "acceptance_criteria": ["human choice"]}
        assert client.post(requirements + "/reviews", json=[approval]).status_code == 200
        assert client.post(requirements + "/reviews", json=[approval]).status_code == 409
        baseline_request = {"approver": "A", "requirement_versions": {key: 2}}
        assert client.post(requirements + "/baselines", json=baseline_request).status_code == 409
        question = client.get(requirements + "/question").json()[0]
        assert client.patch(requirements + f"/question/{question['artifact_id']}", json={
            "expected_version": 1, "owner": "PM", "answer": "UTC occurrence day",
        }).status_code == 200
        assert client.post(requirements + "/baselines", json=baseline_request).status_code == 409
        assert client.post(requirements + "/reviews", json=[{**approval, "expected_version": 3}]).status_code == 200
        baseline_request["requirement_versions"][key] = 4
        baseline_response = client.post(requirements + "/baselines", json=baseline_request)
        assert baseline_response.status_code == 201, baseline_response.text
        baseline = baseline_response.json()
        graph = graph_for(gateway, saver, sessions)
        process(sessions, graph)
        assert not graph.get_state(config).next
        authorize(client, project, {"requirement_id": key})
        process(sessions, graph)
        revised = client.get(requirements + "/requirement").json()[0]
        assert revised["version"] == 5
        assert revised["payload"]["review_status"] == "PENDING_REVIEW"
        assert revised["payload"]["business_rule"] == "Use occurrence day"
        assert revised["payload"]["acceptance_criteria"] == ["human choice"]
        assert client.get(requirements + "/baseline").json() == [baseline]
        assert len(client.get(requirements + f"/requirement/{key}/versions").json()) == 5


@pytest.mark.skipif(not os.getenv("COPILOT_TEST_POSTGRES_URL"), reason="Dedicated PostgreSQL required")
def test_postgres_checkpoint_survives_connection_restart(monkeypatch):
    url = os.environ["COPILOT_TEST_POSTGRES_URL"]
    monkeypatch.setenv("DATABASE_URL", url)
    command.upgrade(Config("alembic.ini"), "head")
    sessions = session_factory(url)
    gateway = TestGateway()
    with TestClient(create_app(sessions, gateway)) as client:
        from uuid import UUID

        configure_pricing(client, monkeypatch)
        project = UUID(client.post("/api/projects", json={"name": "Checkpoint restart integration"}).json()["id"])
        path = f"/api/projects/{project}"
        records = path + "/requirements"
        try:
            for suffix, data in (
                ("", {"name": "Report", "text": "Daily report"}),
                ("?ddl=true", {"name": "DDL", "text": "CREATE TABLE transactions(id INT)"}),
            ):
                assert client.post(path + "/sources/text" + suffix, json=data).status_code == 201
            prefix = f"/api/ai/projects/{project}"
            plans = [client.post(prefix + "/preflight", json={"business_background": label}).json()
                     for label in ("A", "B")]
            maximum = max(plans, key=lambda plan: float(plan["reserved_cost"]))["reserved_cost"]
            budget = {"project": maximum, "stage": maximum}
            assert client.put(prefix + "/budget", json=budget).status_code == 200
            plan_ids = [plan["id"] for plan in plans]

            def confirm(plan_id):
                response = client.post(prefix + f"/plans/{plan_id}/execute", json={"confirmed": True})
                return response.status_code, response.json()

            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(confirm, plan_ids))
            assert sorted(code for code, _ in results) == [202, 409], results
            assert next(body for code, body in results if code == 409)["detail"] == "BUDGET_BLOCKED"
            assert float(client.get(prefix + "/usage").json()["reserved"]) > 0
            config = {"configurable": {"thread_id": str(project)}}
            with checkpoint_store(sessions) as store:
                process(sessions, graph_for(gateway, store, sessions))
            with checkpoint_store(sessions) as store:
                graph = graph_for(gateway, store, sessions)
                assert graph.get_state(config).tasks[0].interrupts
                requirement = client.get(records + "/requirement").json()[0]
                question = client.get(records + "/question").json()[0]
                key = requirement["artifact_id"]
                review = {
                    "requirement_id": key, "expected_version": 1, "decision": "APPROVED",
                    "reviewer": "PM", "human_interpretation": "UTC", "business_rule": "Use occurrence day",
                    "acceptance_criteria": [],
                }

                def approve(reviewer):
                    return client.post(records + "/reviews", json=[{**review, "reviewer": reviewer}]).status_code

                with ThreadPoolExecutor(max_workers=2) as executor:
                    assert sorted(executor.map(approve, ["PM A", "PM B"])) == [200, 409]
                assert client.patch(records + f"/question/{question['artifact_id']}", json={
                    "expected_version": 1, "owner": "PM", "answer": "UTC",
                }).status_code == 200
                assert client.post(records + "/reviews", json=[{**review, "expected_version": 3}]).status_code == 200
                assert client.post(records + "/baselines", json={
                    "approver": "PM", "requirement_versions": {key: 4},
                }).status_code == 201
                process(sessions, graph)
                assert not graph.get_state(config).next
                assert gateway.count == 1
                store.delete_thread(str(project))
        finally:
            with sessions.begin() as db:
                from sqlalchemy import select
                db.execute(delete(AIUsageEvent).where(AIUsageEvent.plan_id.in_(
                    select(AIExecutionPlan.id).where(AIExecutionPlan.project_id == project))))
                db.execute(delete(AIExecutionPlan).where(AIExecutionPlan.project_id == project))
                for model in (RequirementArtifact, SourceVersion, ProjectRevision):
                    db.execute(delete(model).where(model.project_id == project))
                db.execute(delete(Project).where(Project.id == project))
            sessions.kw["bind"].dispose()


def test_scoped_proposal_requires_explicit_application(tmp_path, monkeypatch):
    sessions = session_factory(f"sqlite:///{tmp_path / 'proposal.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    gateway = TestGateway()
    graph = graph_for(gateway, InMemorySaver(), sessions)
    with TestClient(create_app(sessions, gateway)) as client:
        configure_pricing(client, monkeypatch)
        project = client.post("/api/projects",json={"name":"Report"}).json()["id"]
        path = f"/api/projects/{project}"
        records = path + "/requirements"
        assert client.post(path + "/sources/text",json={"name":"Report","text":"Daily report"}).status_code == 201
        assert client.post(path + "/sources/text?ddl=true",json={"name":"DDL","text":"CREATE TABLE transactions (id INT)"}).status_code == 201
        authorize(client, project, {})
        process(sessions, graph)
        initial = client.get(records + "/requirement").json()[0]
        plan = authorize(client,project,{"requirement_id":initial["artifact_id"],"preview_only":True})
        process(sessions,graph)
        assert client.get(records + "/requirement").json()[0]["version"] == initial["version"]
        history = client.get(records + "/run").json()
        proposed = next(row for row in history if row["artifact_id"] == plan["run_id"])
        assert proposed["payload"]["state"] == "PROPOSAL_READY"
        assert proposed["payload"]["proposal"]["after"]["ai_interpretation"] != initial["payload"]["ai_interpretation"]
        result = client.post(records + f"/run/{plan['run_id']}/proposal",json={"reviewer":"Engineer","action":"APPLY"})
        assert result.status_code == 200,result.text
        assert client.get(records + "/requirement").json()[0]["version"] == initial["version"] + 1
