from io import BytesIO
from zipfile import ZipFile

from fastapi.testclient import TestClient

from app.db import Base, session_factory
from app.main import create_app


def test_development_dependencies_versions_and_archive(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'development.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project = client.post("/api/projects", json={"name":"Report"}).json()["id"]
        root = f"/api/projects/{project}"
        dev = root + "/development"

        def states():
            return {row["stage"]:row for row in client.get(dev).json()}

        def save(stage, expected_version=0, **fields):
            return client.put(dev + f"/{stage}", json={
                "expected_version":expected_version, "content":{"stage":stage, **fields},
            })

        def confirm(stage, version):
            response = client.post(dev + f"/{stage}/confirm", json={"expected_version":version,"reviewer":"Engineering"})
            assert response.status_code == 200, response.text
            return response.json()

        first = states()
        assert set(first) == {"selection","design","code","tests"}
        assert all(row["state"] == "NOT_STARTED" and row["blocker"] == "ANALYSIS_REQUIRED" for row in first.values())
        assert client.post(dev + "/code/generate").status_code == 409
        assert client.get(dev + "/selection/preview").status_code == 409
        assert save("selection", stack="MySQL").status_code == 409

        requirement = client.post(root + "/requirements/supplements", json={
            "module":"overview","author":"Engineer","title":"Report","rule":"Show settled totals",
            "detail":{"overview":{"environment":"Warehouse SQL"}},
        }).json()

        def snapshot(version):
            response = client.post(root + "/requirements/review-completion",json={
                "approver":"Engineer","overall":True,"requirement_versions":{requirement["artifact_id"]:version},
            })
            assert response.status_code == 201,response.text
            return response.json()["artifact_id"]

        approved_input = snapshot(1)
        assert states()["design"]["blocker"] == "SELECTION_REQUIRED"
        assert client.post(dev + "/selection/generate").status_code == 428
        preview = client.get(dev + "/selection/preview?language=zh")
        assert preview.status_code == 200, preview.text
        draft = preview.json()
        assert draft["analysis_version_id"] == approved_input
        assert "已确认技术环境 · Warehouse SQL" in draft["content"]["environment"]
        assert client.get(dev + "/selection/versions").json() == []
        selected = save("selection", stack="MySQL", processing="Batch")
        assert selected.status_code == 200,selected.text
        assert save("selection", stack="different").status_code == 409
        selected = confirm("selection", 1)
        assert selected["analysis_version_id"] == approved_input
        assert states()["tests"]["blocker"] == "DESIGN_REQUIRED"
        design = save("design", architecture="Daily aggregation")
        assert design.json()["upstream_version"] == selected["version"]
        designed = confirm("design", 1)
        assert save("code",files=[{"path":"../unsafe.sql","content":""}]).status_code == 422
        code = save("code",files=[{"path":"sql/report.sql","content":"SELECT 1;"}])
        assert code.status_code == 200,code.text
        assert code.json()["upstream_version"] == designed["version"]
        assert save("tests",scenarios="Compare settled totals").status_code == 200
        confirm("code", 1)
        confirm("tests", 1)
        assert save("selection",2,stack="MySQL, alternate schedule").status_code == 200
        assert {states()[key]["state"] for key in ("design","code","tests")} == {"STALE"}
        assert client.post(dev + "/tests/generate").status_code == 409
        with ZipFile(BytesIO(client.get(dev + "/code/versions/2/archive").content)) as zip_file:
            assert zip_file.read("sql/report.sql") == b"SELECT 1;"
        assert [row["version"] for row in client.get(dev + "/code/versions").json()] == [2,1]

        client.post(root + "/requirements/reviews", json=[{"requirement_id":requirement["artifact_id"],
            "expected_version":1,"decision":"APPROVED","reviewer":"Engineer"}]).raise_for_status()
        new_input = snapshot(2)
        assert new_input != approved_input
        assert states()["selection"]["state"] == "STALE"
        assert client.put(dev + "/selection", json={
            "expected_version":3, "expected_analysis_version_id":approved_input, "content":draft["content"],
        }).status_code == 409
        assert save("selection",3,stack="MySQL").json()["analysis_version_id"] == new_input
        other = client.post("/api/projects", json={"name":"Other"}).json()["id"]
        assert client.get(f"/api/projects/{other}/development/code/versions/2/archive").status_code == 404
        assert client.get(root + "/requirements/requirement").status_code == 200
        assert client.get(f"/api/ai/projects/{project}/usage").json()["attempts"] == []


def test_governed_selection_uses_confirmed_snapshot_and_gates_design(tmp_path, monkeypatch, request):
    import json
    import os

    import httpx
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import delete, select
    from uuid import UUID

    from app.analysis import Gateway
    from app.models import AIExecutionPlan, AIUsageEvent, Project, ProjectRevision, RequirementArtifact
    from app.review import append
    from app.selection import DIMENSIONS
    from app.workflow import checkpoint_store, graph_for, process
    from test_workflow import configure_pricing

    postgres_url = os.getenv("COPILOT_TEST_POSTGRES_URL")
    url = postgres_url or f"sqlite:///{tmp_path / 'selection.db'}"
    sessions = session_factory(url)
    if postgres_url:
        monkeypatch.setenv("DATABASE_URL", postgres_url)
        command.upgrade(Config("alembic.ini"), "head")
    else:
        Base.metadata.create_all(sessions.kw["bind"])
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")
    provider_calls = []

    def transport(request):
        body = json.loads(request.content)
        system = body["messages"][0]["content"]
        assert "technology selection specialist" in system
        assert "Identify the workload" in system
        assert "Check compatibility end to end" in system
        assert "Never claim a performance target is met without measurements" in system
        assert "Mark dependent steps pending" in system
        context = json.loads(body["messages"][1]["content"])
        provider_calls.append(context)
        alias = context["requirements"][0]["id"]
        assert alias == "REQ1" and alias in context["evidence_ids"]
        evidence = "missing-id" if context["environment"]["target"] else alias
        choices = [
            {"dimension": dimension, "state": "NOT_APPLICABLE", "technology": "",
             "rationale": "Outside the fixture's scope", "evidence": [evidence]}
            for dimension in sorted(DIMENSIONS)
        ]
        for choice in choices:
            if choice["dimension"] == "compute_processing":
                choice.update(state="RECOMMENDED", technology="Existing SQL engine", rationale="Suitable for daily batch")
            elif choice["dimension"] == "storage_architecture":
                choice.update(state="OPEN", rationale="Confirm target write compatibility")
        result = {
            "choices": choices,
            "rationale": "Use the existing SQL environment.",
            "route": [{"title":"Daily computation", "action":"Aggregate daily and reconcile totals",
                       "stage":"compute", "dimensions":["compute_processing"]},
                      {"title":"Write daily results", "action":"Confirm the target write path",
                       "stage":"target", "pending": True, "dimensions":["storage_architecture"]}],
            "issues": [{"question": "Confirm target write access", "impact": "Execution permissions", "blocking": True},
                       {"question": "Benchmark peak batch volume", "impact": "Establish batch duration",
                        "decision_stage": "design", "blocking": False}],
        }
        return httpx.Response(200, json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(result)}}],
            "usage": {"prompt_tokens": 120, "completion_tokens": 40, "total_tokens": 160,
                      "prompt_cache_hit_tokens": 0, "prompt_cache_miss_tokens": 120},
        })

    gateway = Gateway(httpx.MockTransport(transport))
    with TestClient(create_app(sessions, gateway)) as client:
        configure_pricing(client, monkeypatch)
        project = client.post("/api/projects", json={"name": "Structured selection fixture"}).json()["id"]
        if postgres_url:
            def clean_project():
                identifier = UUID(project)
                with checkpoint_store(sessions) as store:
                    store.delete_thread(project + ":selection")
                with sessions.begin() as db:
                    plans = select(AIExecutionPlan.id).where(AIExecutionPlan.project_id == identifier)
                    db.execute(delete(AIUsageEvent).where(AIUsageEvent.plan_id.in_(plans)))
                    for model in (AIExecutionPlan, RequirementArtifact, ProjectRevision):
                        db.execute(delete(model).where(model.project_id == identifier))
                    db.execute(delete(Project).where(Project.id == identifier))
                sessions.kw["bind"].dispose()
            request.addfinalizer(clean_project)
        root = f"/api/projects/{project}"
        stage = root + "/development/selection"
        ai = f"/api/ai/projects/{project}"
        params = {"operation": "selection", "language": "zh", "selection_version": 1}
        assert client.post(ai + "/preflight", json=params).status_code == 409
        requirement = client.post(root + "/requirements/supplements", json={
            "module": "processing", "title": "Daily report", "rule": "Reconcile totals",
            "detail": {"processing": {"schedule": "Existing scheduler at 02:00"}},
        }).json()
        with sessions.begin() as db:
            append(db, UUID(project), "question", {
                "requirement_id": requirement["artifact_id"], "question": "What status counts as success?",
                "answer": "status = 3", "resolution_status": "RESOLVED", "decision_type": "BUSINESS",
                "risk_level": "MEDIUM", "blocking": False, "reason": "Status mapping", "business_impact": "Daily totals",
            })
        baseline = client.post(root + "/requirements/review-completion", json={
            "overall": True, "requirement_versions": {requirement["artifact_id"]: requirement["version"]},
        })
        assert baseline.status_code == 201, baseline.text
        snapshot_id = baseline.json()["artifact_id"]
        content = {"stage": "selection", "technology": {"environment": {"source": "Existing MySQL"}}}
        assert client.put(stage, json={"expected_version": 0, "expected_analysis_version_id": snapshot_id,
                                       "content": content}).status_code == 200
        response = client.post(ai + "/preflight", json=params)
        assert response.status_code == 201, response.text
        plan = response.json()
        assert plan["stage"] == "selection" and plan["prompt_version"] == "technology-selection-v6"
        assert provider_calls == []
        execute = ai + f"/plans/{plan['id']}/execute"
        client.put(ai + "/budget", json={"stage": "0"})
        assert client.post(execute, json={"confirmed": True}).json()["detail"] == "BUDGET_BLOCKED"
        client.put(ai + "/budget", json={})
        assert client.post(execute, json={"confirmed": True}).status_code == 202
        with checkpoint_store(sessions) as store:
            process(sessions, graph_for(gateway, store, sessions))
        assert len(provider_calls) == 1
        context = provider_calls[0]
        assert context["environment"]["source"] == "Existing MySQL"
        assert context["decisions"][0]["answer"] == "status = 3"
        assert context["requirements"][0]["processing"]["schedule"] == "Existing scheduler at 02:00"
        assert client.get(ai + f"/plans/{plan['id']}").json()["status"] == "SUCCESS"
        assert client.get(ai + "/usage").json()["attempts"][0]["stage"] == "selection"
        assert client.get(root + "/requirements/workflow/status").json()["state"] == "BASELINE_LOCKED"
        pending = client.get(stage + "/versions").json()[0]
        assert pending["analysis_version_id"] == snapshot_id
        assert pending["content"]["technology"]["environment"]["source"] == "Existing MySQL"
        assert pending["content"]["technology"]["choices"][0]["evidence"] == [requirement["artifact_id"]]
        technology = pending["content"]["technology"]
        storage = next(choice for choice in technology["choices"] if choice["dimension"] == "storage_architecture")
        assert storage["state"] == "OPEN" and storage["technology"] == ""
        assert technology["route"][1]["pending"] and technology["route"][1]["dimensions"] == ["storage_architecture"]
        assert technology["issues"][1]["decision_stage"] == "design" and not technology["issues"][1]["blocking"]
        confirm = {"expected_version": pending["version"], "reviewer": "Engineer"}
        assert client.post(stage + "/confirm", json=confirm).status_code == 409
        pending["content"]["technology"]["issues"][0]["resolution"] = "Service account is provisioned"
        saved = client.put(stage, json={"expected_version":pending["version"],"content":pending["content"]})
        assert saved.status_code == 200, saved.text
        confirm["expected_version"] = saved.json()["version"]
        assert client.post(stage + "/confirm", json=confirm).status_code == 200
        stages = {item["stage"]: item for item in client.get(root + "/development").json()}
        assert stages["design"]["blocker"] is None
        assert stages["selection"]["confirmed_schedule"] == ["Existing scheduler at 02:00"]
        assert client.put(root + "/development/design", json={
            "expected_version": 0, "content": {"stage": "design", "architecture": "Daily report"},
        }).status_code == 200
        current = stages["selection"]["revision"]
        current["content"]["technology"]["environment"]["target"] = "Reviewed warehouse"
        compute = next(choice for choice in current["content"]["technology"]["choices"] if choice["dimension"] == "compute_processing")
        compute["technology"] = "Manually selected SQL"
        revised = client.put(stage, json={"expected_version":current["version"],"content":current["content"]})
        assert revised.status_code == 200
        assert "compute_processing" in revised.json()["reassessment_dimensions"]
        confirmation = {"expected_version":revised.json()["version"],"reviewer":"Engineer"}
        assert client.post(stage + "/confirm", json=confirmation).status_code == 409
        stages = {item["stage"]: item for item in client.get(root + "/development").json()}
        assert stages["design"]["state"] == "STALE" and stages["design"]["blocker"] == "SELECTION_REQUIRED"
        assert stages["selection"]["state"] == "STALE"
        assert len(client.get(stage + "/versions").json()) == 5
        assert client.post(ai + "/preflight", json=params).status_code == 409
        new_plan = client.post(ai + "/preflight", json={**params, "selection_version": current["version"] + 1})
        assert new_plan.status_code == 201, new_plan.text
        assert new_plan.json()["cache_source"] is None
        assert len(provider_calls) == 1
        rejected_plan = new_plan.json()["id"]
        assert client.post(ai + f"/plans/{rejected_plan}/execute", json={"confirmed": True}).status_code == 202
        with checkpoint_store(sessions) as store:
            process(sessions, graph_for(gateway, store, sessions))
        rejected = client.get(ai + f"/plans/{rejected_plan}").json()
        assert rejected["status"] == "FAILED"
        assert rejected["result"]["error"] == "Selection output validation failed: choices[1].evidence refers to an unknown evidence ID"
        assert provider_calls[-1]["reassessment"]["operator_technologies"] == {"compute_processing": "Manually selected SQL"}
        assert len(client.get(stage + "/versions").json()) == 5
        manual = client.post(stage + "/confirm", json={**confirmation,"reviewed_reassessment":True})
        assert manual.status_code == 200, manual.text
        assert manual.json()["reassessment_dimensions"] == []
