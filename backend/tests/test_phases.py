import json

import httpx
import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver

from app.analysis import EvidenceError, Gateway
from app.db import Base, session_factory
from app.main import create_app
from app.phases import MODULES, validate
from app.workflow import graph_for, process
from test_workflow import configure_pricing


def test_independent_stage_runs_review_and_invalidation(tmp_path, monkeypatch):
    sessions = session_factory(f"sqlite:///{tmp_path / 'stages.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    calls = []
    changes = {"summary": "日报", "fail_stage": None}
    monkeypatch.setenv("OPENAI_API_KEY", "mock-key")

    def respond(request):
        messages = json.loads(request.content)["messages"]
        data = json.loads(messages[1]["content"])
        context = data["context"]
        stage = context["analysis_stage"]
        calls.append(stage)
        assert len(context["previous_results"]) == [0, 2, 3, 6][stage - 1]
        assert "output_language: zh-CN" in messages[0]["content"]
        reference = data["sections"][0]["id"]
        assert reference == "S1"
        assert all(item["source_reference"] == "S1" for item in context["previous_results"])
        mapped = {"name":"report", "mappings":[{"target":"user_id","sources":["users.id"],"source_type":"DIRECT"}]}
        details = {
            "business_overview":{"business_summary":{"name":changes["summary"]}},
            "data_sources":{},
            "target_data_models":{"target_tables":[{"name":"report","grain":"每个用户一行","unique_key":["user_id"],
                                                    "mappings":[{"target":"user_id","data_type":"INT"}]}]},
            "business_rules":{"target_tables":[mapped]},
            "data_processing":{"processing":{"idempotency":"重跑结果不重复"}},
            "quality_and_acceptance":{"quality_checks":[{"subject":"report.user_id","criterion":"用户唯一",
                                                        "verification":"对比记录数与去重计数","source_reference":reference}]},
            "non_functional_requirements":{"overview":{"performance":"UNSPECIFIED"}},
        }
        findings = [
            {"module":module,"title":module,"source_reference":reference,"category":"DATA_ENGINEERING",
             "ai_interpretation":"用户交易日报","source_tables":[],"source_columns":[],"target_fields":[],
             "acceptance_criteria":[],"assumptions":[],"open_questions":[],"risk_level":"LOW",
             "priority":"MEDIUM","evidence_status":"EXPLICIT","detail":details[module]}
            for module in MODULES[stage] if stage != 4
        ]
        content = "{" if stage == changes["fail_stage"] else json.dumps({"requirements":findings})
        return httpx.Response(200, json={"choices":[{"finish_reason":"stop","message":{"content":content}}],
                                        "usage":{"prompt_tokens":50,"completion_tokens":10,"prompt_cache_hit_tokens":0}})

    gateway = Gateway(httpx.MockTransport(respond))
    graph = graph_for(gateway, InMemorySaver(), sessions)
    with TestClient(create_app(sessions, gateway)) as client:
        configure_pricing(client, monkeypatch)
        project = client.post("/api/projects", json={"name":"阶段测试"}).json()["id"]
        base = f"/api/projects/{project}"
        root = base + "/requirements"
        ai = f"/api/ai/projects/{project}"
        assert client.post(base + "/sources/text", json={"name":"日报","text":"生成 report，每个用户一行"}).status_code == 201
        assert client.post(base + "/sources/text?ddl=true", json={"name":"DDL","text":"CREATE TABLE users(id INT PRIMARY KEY)"}).status_code == 201
        assert client.post(ai + "/preflight", json={"analysis_stage":2}).status_code == 409

        def stage_rows():
            return client.get(root + "/analysis-stages").json()

        def run(stage, **settings):
            response = client.post(ai + "/preflight", json={"analysis_stage":stage, **settings})
            assert response.status_code == 201, response.text
            plan = response.json()
            started = client.post(ai + f"/plans/{plan['id']}/execute", json={"confirmed":True})
            assert started.status_code == 202, started.text
            process(sessions, graph)
            return client.get(ai + f"/plans/{plan['id']}").json()

        assert run(1)["status"] == "SUCCESS"
        assert calls == [1]
        assert [item["state"] for item in stage_rows()] == ["COMPLETED","PENDING","PENDING","PENDING"]
        assert client.get(root + "/development-input").status_code == 409
        for stage in (2,3,4):
            assert run(stage)["status"] == "SUCCESS"
        assert calls == [1,2,3,4]
        assert run(4)["status"] == "CACHE_HIT"
        assert calls == [1,2,3,4]
        requirements = client.get(root + "/requirement").json()
        target = next(item for item in requirements if item["payload"].get("phase_module") == "target_data_models")
        assert target["payload"]["detail"]["target_tables"][0]["mappings"][0]["sources"] == ["users.id"]
        quality = next(item for item in requirements if item["payload"].get("phase_module") == "quality_and_acceptance")
        assert quality["payload"]["detail"]["quality_checks"][0]["source_reference"] == target["payload"]["source_reference"]
        assert target["payload"]["source_reference"] != "S1"
        confirmed = client.post(root + "/review-completion", json={
            "overall":True,"requirement_versions":{item["artifact_id"]:item["version"] for item in requirements},
        })
        assert confirmed.status_code == 201, confirmed.text
        assert client.get(root + "/development-input").status_code == 200

        original = stage_rows()[0]["result_run_id"]
        assert run(1)["status"] == "CACHE_HIT"
        assert stage_rows()[0]["result_run_id"] == original
        changes["fail_stage"] = 1
        assert run(1, max_output=2048)["status"] == "FAILED"
        assert stage_rows()[0]["result_run_id"] == original
        assert [item["state"] for item in stage_rows()] == ["FAILED","COMPLETED","COMPLETED","COMPLETED"]
        assert client.get(root + "/development-input").status_code == 409
        changes.update(summary="改版日报", fail_stage=None)
        assert run(1, max_output=2048)["status"] == "SUCCESS"
        assert [item["state"] for item in stage_rows()] == ["COMPLETED","STALE","STALE","STALE"]
        assert stage_rows()[1]["result_run_id"]
        assert client.get(root + "/development-input").status_code == 409
        assert client.put(base + "/development/selection", json={
            "expected_version":0,"content":{"stage":"selection","stack":"MySQL"},
        }).status_code == 409
        assert client.post(base + "/sources/text", json={"name":"追加需求","text":"新增需求版本"}).status_code == 201
        assert stage_rows()[0]["state"] == "STALE"


def test_invalid_evidence_alias_reports_field_position():
    row = {"module":"risks_and_open_questions","title":"统计日期", "issue_id":"R1",
           "related_modules":["business_rules"],"blocking":True,"source_reference":"S9",
           "category":"RISK","ai_interpretation":"日期待确认","source_tables":[],"source_columns":[],
           "target_fields":[],"acceptance_criteria":[],"assumptions":[],"open_questions":["使用哪个日期？"],
           "risk_level":"HIGH","priority":"HIGH","evidence_status":"MISSING",
           "detail":{"impact":"日期归属不明确"}}
    with pytest.raises(EvidenceError, match=r"requirements\[0\]\.source_reference: expected a supplied section ID"):
        validate({"requirements":[row]}, [{"id":"original:1:1","text":"生成日报"}], [], {"analysis_stage":4})
    row["source_reference"] = "S1"
    result = validate({"requirements":[row]}, [{"id":"original:1:1","text":"生成日报"}], [], {"analysis_stage":4})
    assert result[0]["source_reference"] == "original:1:1"


def test_stage_one_requires_one_nonempty_structured_overview():
    from pydantic import ValidationError

    base = {"title":"日报","source_reference":"S1","category":"BUSINESS","ai_interpretation":"交易日报",
            "source_tables":[],"source_columns":[],"target_fields":[],"acceptance_criteria":[],
            "assumptions":[],"open_questions":[],"risk_level":"LOW","priority":"LOW","evidence_status":"EXPLICIT"}
    sources = {**base, "module":"data_sources"}
    overview = {**base, "module":"business_overview", "detail":{"business_summary":{"goal":"汇总交易"}}}
    sections = [{"id":"original:1:1","text":"汇总交易"}]

    def check(*rows):
        return validate({"requirements":list(rows)}, sections, [], {"analysis_stage":1})

    assert len(check(overview, sources)) == 2
    with pytest.raises(ValidationError, match=r"business_overview\.detail\.business_summary"):
        check({**overview, "detail":{}}, sources)
    with pytest.raises(EvidenceError, match="缺少有效内容"):
        check({**overview, "detail":{"business_summary":{}}}, sources)
    with pytest.raises(EvidenceError, match="实际返回 2 条"):
        check(overview, overview, sources)
