from uuid import UUID

from fastapi.testclient import TestClient

from app.analysis import Finding, Findings, verify
from app.canonical import MODULES, source_issues
from app.db import Base, session_factory
from app.main import create_app
from app.projects import find_project
from app.review import append, current_metadata


def test_source_identifiers_and_proposed_target_columns():
    tables = [
        {"name": "users", "database": "app", "columns": [{"name": "user_id"}]},
        {"name": "transactions", "database": "app", "columns": [{"name": "user_id"}, {"name": "amount"}]},
    ]
    finding = Finding(source_reference="section-1", module="mapping", title="Daily report",
                      category="DATA_ENGINEERING", ai_interpretation="Report per user and day",
                      source_tables=["transactions"], source_columns=["amount", "user_id"], target_fields=["report_date"],
                      acceptance_criteria=[], assumptions=[], open_questions=[], risk_level="LOW",
                      priority="HIGH", evidence_status="EXPLICIT",
                      detail={"target_table": "daily_report", "mappings": [
                          {"target": "report_date", "sources": [], "transformation": "Reporting business day"}]})
    checked = verify(Findings(requirements=[finding]), [{"id": "section-1", "text": "One row per user/day"}], tables)[0]
    assert checked["source_text"] == "One row per user/day"
    assert checked["missing_fields"] == []
    assert checked["ambiguous_fields"] == []
    assert source_issues({"source_columns": ["user_id", "missing"]}, tables) == (["missing"], ["user_id"])


def test_dedup_review_baseline_and_technical_deferral(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'canonical.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project_id = UUID(client.post("/api/projects", json={"name": "Daily report"}).json()["id"])
        root = f"/api/projects/{project_id}"
        requirements = root + "/requirements"
        with sessions.begin() as db:
            find_project(db, project_id, lock=True)
            evidence = {"source_reference": "section-1", "source_text": "Review daily results",
                        "ai_interpretation": "Count settled sales", "risk_level": "HIGH",
                        "evidence_status": "EXPLICIT", "acceptance_criteria": ["One row per day"],
                        "inputs": current_metadata(db, project_id)[0], "review_status": "PENDING_REVIEW"}
            rows = [append(db, project_id, "requirement", {**evidence, "title": title, "module": module,
                    "detail": detail}) for title, module, detail in (
                        ("Metric", "metrics", {"metrics": [{"name": "Count", "formula": "COUNT(*)", "filters": "", "time_basis": ""}]}),
                        ("Mapping", "mapping", {}),
                        ("Rollback", "risks", {"decision_type": "TECHNICAL"}),
                    )]
            for index, question in enumerate(["Which timezone?", "which timezone", "Which transaction strategy?"]):
                append(db, project_id, "question", {"requirement_id": str(rows[index].artifact_id),
                    "question": question, "blocking": True, "risk_level": "HIGH", "resolution_status": "OPEN"})
        members = [row for row in client.get(requirements + "/requirement").json() if row["payload"]["module"] != "risks"]
        ids = {row["artifact_id"] for row in members}
        reviews = [{"requirement_id": row["artifact_id"], "expected_version": 1,
                    "decision": "APPROVED", "reviewer": "Engineer"} for row in members]
        assert client.post(requirements + "/reviews", json=reviews).status_code == 200
        questions = client.get(requirements + "/question").json()
        assert len(questions) == 2
        business = next(row for row in questions if row["payload"]["decision_type"] == "BUSINESS")
        assert set(business["payload"]["requirement_ids"]) == ids
        technical = next(row for row in questions if row["payload"]["decision_type"] == "TECHNICAL")
        assert technical["payload"]["blocking"] is False
        assert client.patch(requirements + f"/question/{business['artifact_id']}", json={
            "expected_version": 1, "owner": "Owner", "answer": "UTC",
        }).status_code == 200
        updated = [row for row in client.get(requirements + "/requirement").json() if row["artifact_id"] in ids]
        assert all(row["version"] == 3 and row["payload"]["review_status"] == "PENDING_REVIEW" for row in updated)
        assert client.post(requirements + "/reviews", json=[{**review, "expected_version": 3} for review in reviews]).status_code == 200
        current = client.get(requirements + "/requirement").json()
        response = client.post(requirements + "/baselines", json={
            "approver": "Engineer", "requirement_versions": {row["artifact_id"]: row["version"] for row in current},
        })
        assert response.status_code == 201, response.text
        baseline = response.json()
        assert tuple(baseline["payload"]["modules"]) == MODULES
        assert "COUNT(*)" in baseline["payload"]["markdown"]
        assert "Which transaction strategy?" in baseline["payload"]["markdown"]
        assert client.get(requirements + "/specification/current").status_code == 200
        assert client.get(f"/api/ai/projects/{project_id}/usage").json()["attempts"] == []


def test_review_completion_preserves_component_ids_and_human_evidence(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'completion.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project = client.post("/api/projects", json={"name": "Report"}).json()["id"]
        root = f"/api/projects/{project}/requirements"
        response = client.post(root + "/supplements", json={
            "title": "Daily revenue", "rule": "Sum settled revenue", "author": "Engineer", "module": "calculation",
            "detail": {"mappings": [{"target": "daily_revenue", "transformation": "", "formula": "SUM(amount)",
                                  "source_type": "AGGREGATE", "rule_ids": ["settled"]}],
                       "common_rules": {"settled": "Count only settled transactions"}},
        })
        assert response.status_code == 201, response.text
        row = client.get(root + "/requirement").json()[0]
        field = row["payload"]["detail"]["mappings"][0]
        identifier = row["artifact_id"]
        assert row["payload"]["origin"] == "HUMAN_SUPPLEMENT"
        request = {"approver": "Engineer", "requirement_versions": {identifier: 1}}
        assert client.post(root + "/review-completion", json=request).status_code == 409
        approved = client.post(root + "/reviews", json=[{"requirement_id": identifier, "expected_version": 1,
            "decision": "APPROVED", "reviewer": "Engineer", "detail": {"mappings": [{**field,
                "formula": "SUM(net_amount)"}]}}])
        assert approved.status_code == 200
        request["requirement_versions"][identifier] = 2
        complete = client.post(root + "/review-completion", json=request)
        assert complete.status_code == 201, complete.text
        payload = complete.json()["payload"]
        assert payload["review_completed"]
        assert tuple(payload["modules"]) == MODULES
        assert payload["modules"]["calculation"][0]["payload"]["detail"]["mappings"][0]["id"] == field["id"]
        assert "SUM(net_amount)" in payload["markdown"]
        assert client.post(root + "/review-completion", json=request).json()["artifact_id"] == complete.json()["artifact_id"]
        assert client.get(f"/api/ai/projects/{project}/usage").json()["attempts"] == []


def test_multitable_review_validates_and_exports_target_scopes(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'target-tables.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project = client.post("/api/projects", json={"name": "Multi table"}).json()["id"]
        root = f"/api/projects/{project}/requirements"
        response = client.post(root + "/supplements", json={
            "title": "Two outputs", "rule": "Produce raw and daily outputs", "author": "Engineer", "module": "calculation",
            "detail": {"target_tables": [
                {"name": "raw_output", "mappings": [{"target": "id", "source_type": "SYSTEM"}]},
                {"name": "daily_output", "dependencies": ["raw_output"], "mappings": [{"target": "daily_id", "source_type": "SYSTEM"}]},
            ]},
        })
        assert response.status_code == 201, response.text
        row = client.get(root + "/requirement").json()[0]
        endpoint = root + f"/requirement/{row['artifact_id']}/target-tables"
        tables = row["payload"]["detail"]["target_tables"]
        assert [table["mappings"][0]["target"] for table in tables] == ["id", "daily_id"]
        def save(items, version=1):
            return client.put(endpoint, json={"expected_version":version, "reviewer":"Engineer", "target_tables":items})
        assert save(tables[1:]).status_code == 422
        assert save([{**tables[0], "mappings":tables[0]["mappings"] * 2}, tables[1]]).status_code == 422
        assert save([{**tables[0], "dependencies":["daily_output"]}, tables[1]]).status_code == 422
        approved = [{**table, "review_status":"APPROVED", "mappings":[
            {**field,"review_status":"APPROVED"} for field in table["mappings"]]} for table in tables]
        assert save(approved).status_code == 200
        assert save(approved).status_code == 409
        snapshot = client.post(root + "/review-completion", json={
            "approver":"Engineer", "requirement_versions":{row["artifact_id"]:2},
        })
        assert snapshot.status_code == 201, snapshot.text
        assert [table["id"] for table in snapshot.json()["payload"]["target_tables"]] == [table["id"] for table in tables]


def test_only_latest_unreviewed_business_summary_is_active(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'summary.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project = UUID(client.post("/api/projects", json={"name": "Report"}).json()["id"])
        root = f"/api/projects/{project}/requirements"
        with sessions.begin() as db:
            base = {"module": "overview", "inputs": [], "review_status": "PENDING_REVIEW",
                    "detail": {"business_summary": {"goal": "Daily report"}}}
            old = append(db, project, "requirement", {**base, "title": "Report v1"})
            latest = append(db, project, "requirement", {**base, "title": "Daily report"})
            append(db, project, "requirement", {**base, "title": "Human note", "origin": "HUMAN_SUPPLEMENT"})
        rows = client.get(root + "/requirement").json()
        assert {row["payload"]["title"] for row in rows} == {"Daily report", "Human note"}
        assert len(client.get(root + "/requirement?include_superseded=true").json()) == 3
        assert client.get(root + f"/requirement/{old.artifact_id}/versions").status_code == 200


def test_relationship_aliases_preserve_different_join_conditions():
    from app.canonical import normalize_relationships

    tables = [{"name": name, "database": "shop", "columns": [{"name": "user_id"}]}
              for name in ("transactions", "users")]
    condition = "transactions.user_id = users.user_id"
    rows = [
        {"source": "transactions", "target": "users", "condition": condition},
        {"source": "shop.transactions.user_id", "target": "users.user_id", "condition": condition},
        {"source": "transactions", "target": "users", "condition": condition + " AND users.enabled = 1"},
    ]
    normalized = normalize_relationships(rows, tables)
    assert len(normalized) == 2
    assert normalized[0] == {"source": "shop.transactions", "target": "shop.users", "condition": condition}


def test_full_analysis_replaces_unreviewed_drafts_and_preserves_manual_history(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'draft-scope.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project = UUID(client.post("/api/projects", json={"name": "Report"}).json()["id"])
        root = f"/api/projects/{project}/requirements"
        with sessions.begin() as db:
            old = append(db, project, "run", {"state": "HUMAN_REVIEW_PENDING", "request": {}})
            latest = append(db, project, "run", {"state": "HUMAN_REVIEW_PENDING", "request": {}})
            append(db, project, "run", {"state": "FAILED", "request": {}})
            base = {"module":"calculation", "inputs":[], "review_status":"PENDING_REVIEW"}
            prior = append(db, project, "requirement", {**base,"title":"Old draft","analysis_run_id":str(old.artifact_id)})
            append(db, project, "requirement", {**base,"title":"New draft","analysis_run_id":str(latest.artifact_id)})
            append(db, project, "requirement", {**base,"title":"Human revision","analysis_run_id":str(old.artifact_id),"human_detail":{}})
        current = client.get(root + "/requirement").json()
        assert {row["payload"]["title"] for row in current} == {"New draft", "Human revision"}
        assert client.get(root + f"/requirement/{prior.artifact_id}/versions").status_code == 200


def test_declared_relationships_require_a_real_foreign_key():
    from app.canonical import declared_relationships

    tables = [
        {"name":"users","database":"shop","columns":[{"name":"user_id"}]},
        {"name":"transactions","database":"shop","columns":[{"name":"user_id"}],
         "constraints":["CONSTRAINT fk_user FOREIGN KEY (user_id) REFERENCES users (user_id)"]},
        {"name":"unrelated","database":"shop","columns":[{"name":"user_id"}]},
    ]
    assert declared_relationships(tables) == [{
        "source":"shop.transactions","target":"shop.users",
        "condition":"transactions.user_id = users.user_id","origin":"DDL",
    }]


def test_acceptance_checklist_review_is_versioned_and_preserves_evidence(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'checks.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project = client.post("/api/projects", json={"name":"Report"}).json()["id"]
        root = f"/api/projects/{project}"
        source = client.post(root + "/sources/text", json={"name":"Spec","text":"全量任务在 60 秒内完成。"}).json()
        reference = source["content"]["sections"][0]["id"]
        payload = {"title":"性能验收","rule":"全量任务在 60 秒内完成","module":"quality","author":"Reviewer",
                   "detail":{"quality_checks":[{"category":"PERFORMANCE","criterion":"全量任务在 60 秒内完成",
                      "subject":"全量任务","verification":"记录执行时长","source_reference":reference}]}}
        response = client.post(root + "/requirements/supplements",json=payload)
        assert response.status_code == 201,response.text
        requirement = client.get(root + "/requirements/requirement").json()[0]
        item = requirement["payload"]["acceptance_items"][0]
        assert item["source_text"] == "全量任务在 60 秒内完成。"
        put = [{"requirement_id":requirement["artifact_id"],"expected_version":1,"reviewer":"Reviewer",
                "items":[{**item,"review_status":"APPROVED"}]}]
        endpoint = root + "/requirements/acceptance-checklist"
        updated = client.put(endpoint,json=put)
        assert updated.status_code == 200,updated.text
        assert updated.json()[0]["payload"]["review_status"] == "APPROVED"
        assert client.put(endpoint,json=put).status_code == 409


def test_overall_confirmation_does_not_require_row_approval_and_input_becomes_stale(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'overall.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project = client.post("/api/projects", json={"name":"Report"}).json()["id"]
        root = f"/api/projects/{project}/requirements"
        row = client.post(root + "/supplements", json={
            "title":"Business objective","rule":"Produce a daily report","author":"Engineer","module":"overview",
        }).json()
        assert client.get(root + "/development-input").status_code == 409
        confirmed = client.post(root + "/review-completion", json={
            "approver":"Engineer","overall":True,"requirement_versions":{row["artifact_id"]:row["version"]},
        })
        assert confirmed.status_code == 201,confirmed.text
        downstream = client.get(root + "/development-input").json()
        assert downstream["analysis_version_id"] == confirmed.json()["artifact_id"]
        assert downstream["modules"]["overview"][0]["payload"]["analysis_status"] == "CONFIRMED"
        client.patch(f"/api/projects/{project}", json={"description":"New scope"})
        assert client.get(root + "/development-input").status_code == 409


def test_overall_confirmation_requires_structured_source_correction(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'source-correction.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        project = client.post("/api/projects", json={"name": "Daily report"}).json()["id"]
        root = f"/api/projects/{project}/requirements"
        created = client.post(root + "/supplements", json={
            "title": "Daily report", "rule": "Produce a daily report", "module": "calculation",
            "detail": {"target_tables": [{"name": "daily_report", "mappings": [
                {"target": "report_date", "source_type": "SYSTEM"},
                {"target": "vip_level", "source_type": "LOOKUP"},
            ]}]},
        })
        assert created.status_code == 201, created.text
        row = client.get(root + "/requirement").json()[0]
        identifier = row["artifact_id"]

        def confirm(version):
            return client.post(root + "/review-completion", json={
                "overall": True, "requirement_versions": {identifier: version},
            })

        blocked = confirm(row["version"])
        assert blocked.status_code == 409
        assert blocked.json()["detail"] == ["daily_report.vip_level: confirm source fields"]
        table = row["payload"]["detail"]["target_tables"][0]
        endpoint = f"{root}/requirement/{identifier}/target-tables"
        attempted = {**table, "review_status": "APPROVED", "mappings": [
            {**field, "review_status": "APPROVED"} for field in table["mappings"]]}
        assert client.put(endpoint, json={
            "expected_version": row["version"], "target_tables": [attempted],
        }).status_code == 422
        assert client.get(root + "/requirement").json()[0]["version"] == row["version"]
        corrected_table = {**table, "mappings": [table["mappings"][0]]}
        corrected = client.put(endpoint, json={
            "expected_version": row["version"], "target_tables": [corrected_table],
        })
        assert corrected.status_code == 200, corrected.text
        complete = confirm(corrected.json()["version"])
        assert complete.status_code == 201, complete.text
        downstream = client.get(root + "/development-input").json()
        assert downstream["analysis_version_id"] == complete.json()["artifact_id"]
        confirmed_table, = downstream["target_tables"]
        assert confirmed_table["review_status"] == "APPROVED"
        assert [(item["target"], item["review_status"]) for item in confirmed_table["mappings"]] == [
            ("report_date", "APPROVED"),
        ]
        assert client.get(root + "/workflow/status").json()["state"] == "BASELINE_LOCKED"
        renamed = client.put(endpoint, json={
            "expected_version": corrected.json()["version"],
            "target_tables": [{**corrected_table, "description": "Changed scope"}],
        })
        assert renamed.status_code == 200, renamed.text
        assert client.get(root + "/development-input").status_code == 409
        assert client.get(root + "/workflow/status").json()["state"] != "BASELINE_LOCKED"
