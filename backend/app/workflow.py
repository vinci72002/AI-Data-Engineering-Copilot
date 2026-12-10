"""Durable analysis queue with a LangGraph checkpoint per project."""
from contextlib import contextmanager
import json
from threading import Event, Thread
from typing import TypedDict

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt
from psycopg import Connection
from pydantic import ValidationError
from sqlalchemy import select, text

from .canonical import decision_type, module_for, question_key
from .analysis import GatewayError, execution_control, parse_model_output
from .development import Selection, stage_rows
from .governance import ExecutionControl, input_matches, settle
from .models import AIExecutionPlan
from uuid import UUID
from .models import RequirementArtifact
from .projects import find_project
from .review import active_requirements, append, generated_summary, get_record, latest, versions
from .sources import active_sources
from . import phases
from .selection import Alternative, Choice, Issue, Route, SelectionOutput, Technology, selection_messages, validate_output


class State(TypedDict, total=False):
    run_id: str
    sections: list[dict]
    tables: list[dict]
    context: dict
    selection: dict
    result: list[dict]
    calls: list[dict]
    error: str
    baseline_id: str
    plan_id: str


def graph_for(gateway, checkpointer, sessions=None):
    def analyze(state):
        token = None
        try:
            plan_id = state.get("plan_id")
            if not plan_id or sessions is None:
                raise GatewayError("Analysis requires an authorized execution plan", [])
            control = ExecutionControl(sessions, plan_id)
            if control.plan.get("cache_source"):
                with sessions() as db:
                    cached = db.get(AIExecutionPlan, UUID(control.plan["cache_source"]))
                    return {"result": cached.result["findings"], "calls": [], "error": ""}
            token = execution_control.set(control)
            if selection := state.get("selection"):
                response, calls = gateway.request(*selection_messages(selection), structured=True)
                try:
                    result = [validate_output(parse_model_output(response), selection)]
                except json.JSONDecodeError as error:
                    raise GatewayError(f"Selection output is not valid JSON (line {error.lineno}, column {error.colno})", calls) from error
                except ValidationError as error:
                    known = {key for model in (SelectionOutput, Choice, Route, Alternative, Issue) for key in model.model_fields}
                    details = []
                    for item in error.errors(include_input=False, include_context=False, include_url=False)[:4]:
                        path = ".".join(str(key) if isinstance(key, int) or key in known else "<unknown field>"
                                        for key in item["loc"])
                        reason = "duplicate dimensions" if not path and item["type"] == "value_error" else item["type"]
                        details.append(f"{path or 'response'} ({reason})")
                    raise GatewayError("Selection output schema validation failed: " + "; ".join(details), calls) from error
                except ValueError as error:
                    raise GatewayError(f"Selection output validation failed: {error}", calls) from error
            else:
                result, calls = gateway.analyze(state["sections"], state["tables"], state["context"])
            return {"result": result, "calls": calls, "error": ""}
        except GatewayError as error:
            return {"result": [], "calls": error.calls, "error": str(error)}
        finally:
            if token is not None:
                execution_control.reset(token)

    def human_review(state):
        return {"baseline_id": interrupt({"run_id": state["run_id"], "state": "HUMAN_REVIEW_PENDING"})}

    graph = StateGraph(State)
    graph.add_node("analyze", analyze)
    graph.add_node("human_review", human_review)
    graph.add_edge(START, "analyze")
    graph.add_conditional_edges("analyze", lambda state: END if state["error"] or state.get("selection") or state.get("context", {}).get("analysis_stage") else "human_review")
    graph.add_edge("human_review", END)
    return graph.compile(checkpointer=checkpointer)


def publish_selection(db, run, output, project_row):
    project = run.project_id
    plan = db.get(AIExecutionPlan, UUID(run.payload["plan_id"]))
    error = output["error"]
    if not error and (project_row.deleted_at or not input_matches(db, project_row, plan.payload)):
        error = "Confirmed selection inputs changed before publication"
    state = "FAILED"
    status = "FAILED"
    if not error:
        previous = stage_rows(db, project).get("selection")
        prior = previous.payload["content"] if previous else {"stage": "selection"}
        selection_input = run.payload["graph_input"]["selection"]
        content = Selection.model_validate({**prior, "technology": Technology(
            environment=selection_input["environment"], **output["result"][0],
        )})
        append(db, project, "development", {
            "stage": "selection", "state": "PENDING_CONFIRMATION", "content": content.model_dump(),
            "analysis_version_id": run.payload["analysis_version_id"],
            "analysis_version": run.payload["analysis_version"], "upstream_id": None, "upstream_version": None,
            **({"output_language": run.payload["output_language"]} if run.payload.get("output_language") else {}),
            **({"manual_technologies": previous.payload["manual_technologies"]}
               if previous and previous.payload.get("manual_technologies") else {}),
        }, previous)
        state = "SELECTION_READY"
        status = "CACHE_HIT" if plan.payload.get("cache_source") else "SUCCESS"
    elif any(call.get("finish_reason") == "length" for call in output["calls"]):
        state = "TRUNCATED"
    settle(db, run.payload["plan_id"], {**output, "error": error}, status)
    append(db, project, "run", {**run.payload, "state": state, "calls": output["calls"], "error": error}, run)


def publish(db, run, output, project_row):
    if run.payload.get("operation") == "selection":
        return publish_selection(db, run, output, project_row)

    project = run.project_id
    phase = run.payload.get("analysis_stage")
    target = run.payload["request"].get("requirement_id")
    prior_rows = latest(db, project, "requirement") if target else active_requirements(db, project)
    if phase:
        prior_rows = []
    duplicate_summaries = not target and sum(generated_summary(finding) for finding in output["result"]) > 1
    successful = not output["error"] and not duplicate_summaries and (not target or len(output["result"]) == 1)
    error = output["error"] or ("" if successful else "Single requirement analysis must return one finding")
    if duplicate_summaries:
        error = "Full analysis returned more than one business summary"
    if run.payload["inputs"] != versions(active_sources(db, project)):
        successful = False
        error = "Analysis inputs changed while the model was running"
    plan = db.get(AIExecutionPlan, UUID(run.payload["plan_id"])) if run.payload.get("plan_id") else None
    if successful and plan and not input_matches(db, project_row, plan.payload):
        successful = False
        error = "Execution plan changed before publication"
    if project_row.deleted_at:
        successful = False
        error = "Project deleted before publication"
    phase_result = {}
    if successful and phase:
        digest = phases.fingerprint(output["result"])
        previous = max((row for row in latest(db, project, "run")
                        if row.payload.get("analysis_stage") == phase and row.payload["state"] == "PHASE_COMPLETED"),
                       key=lambda row: row.created_at, default=None)
        if previous and previous.payload["result_digest"] == digest and all(
                previous.payload[key] == run.payload[key] for key in ("inputs", "project_version", "dependencies")):
            settle(db, run.payload["plan_id"], output, "CACHE_HIT" if plan.payload.get("cache_source") else "SUCCESS")
            append(db, project, "run", {**run.payload, **{key: previous.payload[key] for key in
                   ("result_run_id", "result_digest", "stage_context")}, "state":"PHASE_COMPLETED",
                   "calls":output["calls"], "error":""}, run)
            return
        phase_result = {"result_run_id": str(run.artifact_id), "result_digest": digest,
                        "stage_context": phases.compact_previous(output["result"])}
    if successful and target and run.payload["request"].get("preview_only"):
        prior = get_record(db, project, "requirement", UUID(target))
        finding = output["result"][0]
        if module_for(finding) != module_for(prior.payload):
            successful = False
            error = "Scoped proposal changed the requirement module"
        else:
            keys = ("title", "ai_interpretation", "detail", "acceptance_criteria", "source_reference", "source_text",
                    "source_tables", "source_columns", "target_fields", "evidence_status", "open_questions", "risk_level")
            proposal = {"requirement_id":target, "version":prior.version,
                        "before":{key:prior.payload.get(key) for key in keys},
                        "after":{key:finding[key] for key in keys if key in finding}}
            if plan:
                settle(db, run.payload["plan_id"], output, "CACHE_HIT" if plan.payload.get("cache_source") else "SUCCESS")
            append(db, project, "run", {**run.payload, "state":"PROPOSAL_READY", "proposal":proposal,
                                        "calls":output["calls"], "error":""}, run)
            return
    if successful:
        matched = set()
        for finding in output["result"]:
            prior = next((row for row in prior_rows if str(row.artifact_id) == target
                          or (not target and row.artifact_id not in matched
                              and row.payload.get("origin") != "HUMAN_SUPPLEMENT"
                              and row.payload["review_status"] != "REJECTED"
                              and row.payload["source_reference"].rsplit(":", 2)[0] == finding["source_reference"].rsplit(":", 2)[0]
                              and row.payload["title"].casefold() == finding["title"].casefold())), None)
            if not target:
                names = {table["name"].strip().casefold() for table in (finding.get("detail") or {}).get("target_tables", [])
                         if table["name"].strip()}
                if names:
                    prior = next((row for row in prior_rows if row.artifact_id not in matched
                                  and row.payload.get("origin") != "HUMAN_SUPPLEMENT"
                                  and row.payload["review_status"] != "REJECTED"
                                  and names == {table["name"].strip().casefold()
                                                for table in (row.payload.get("detail") or {}).get("target_tables", [])
                                                if table["name"].strip()}), prior)
            if not target and generated_summary(finding):
                prior = next((row for row in prior_rows if generated_summary(row.payload)
                              and row.payload["review_status"] != "REJECTED"), prior)
            if prior:
                matched.add(prior.artifact_id)
                if prior.payload.get("finding") == finding and prior.payload["inputs"] == run.payload["inputs"] and prior.payload.get("output_language") == run.payload.get("output_language"):
                    if not target:
                        append(db, project, "requirement", {**prior.payload, "analysis_run_id": str(run.artifact_id)}, prior)
                    continue
            payload = {
                **(prior.payload if prior else {}),
                **finding, "finding": finding,
                **({"output_language": run.payload["output_language"]} if run.payload.get("output_language") else {}),
                "inputs": run.payload["inputs"], "review_status": "PENDING_REVIEW",
                "document_id": str(UUID(finding["source_reference"].split(":")[0])),
                "module": module_for(finding),
                "supplements": {key: value for key, value in
                                {**run.payload["request"], "project_description": project_row.description}.items()
                                if key != "requirement_id" and value},
                "analysis_run_id": str(run.artifact_id),
                **({"analysis_stage": phase} if phase else {}),
            }
            if prior and prior.payload.get("human_detail") is not None:
                payload["detail"] = prior.payload["human_detail"]
            if prior and prior.payload.get("reviewer"):
                payload["acceptance_criteria"] = prior.payload["acceptance_criteria"]
            record = append(db, project, "requirement", payload, prior)
            category = decision_type(finding)
            detail = finding.get("detail") or {}
            for question in dict.fromkeys(finding["open_questions"]):
                if not question.strip():
                    continue
                existing = None if phase else next((row for row in latest(db, project, "question")
                                 if row.payload.get("decision_type", "BUSINESS") == category
                                 and question_key(row.payload["question"]) == question_key(question)), None)
                if existing is not None:
                    links = set(existing.payload.get("requirement_ids") or [existing.payload["requirement_id"]])
                    if str(record.artifact_id) not in links:
                        links.add(str(record.artifact_id))
                        append(db, project, "question", {
                            **existing.payload, "requirement_ids": sorted(links),
                            "blocking": existing.payload["blocking"] or category != "TECHNICAL"
                            and (finding["priority"] == "HIGH" or finding["evidence_status"] != "EXPLICIT"),
                        }, existing)
                        db.flush()
                else:
                    append(db, project, "question", {
                        "requirement_id": str(record.artifact_id), "question": question,
                        "reason": finding["evidence_status"], "business_impact": detail.get("impact") or finding["ai_interpretation"],
                        "decision_type": category, "recommendation": detail.get("recommendation", ""),
                        "suggested_options": detail.get("suggested_options", []), "risk_level": finding["risk_level"],
                        "blocking": finding.get("blocking", category != "TECHNICAL" and (finding["priority"] == "HIGH" or finding["evidence_status"] != "EXPLICIT")),
                        **({"issue_id":finding["issue_id"], "related_modules":finding["related_modules"], "explicit_blocking":True}
                           if phase == 4 else {}),
                        "owner": "", "answer": "", "resolution_status": "OPEN",
                    })
                    db.flush()
    if plan:
        status = "FAILED" if not successful else "CACHE_HIT" if plan.payload.get("cache_source") else "SUCCESS"
        settle(db, run.payload["plan_id"], {**output, "error": error}, status)
    if successful and not phase:
        append(db, project, "run", {**run.payload, "state": "ANALYSIS_COMPLETED",
                                      "calls": output["calls"]}, run)
        db.flush()
        run = get_record(db, project, "run", run.artifact_id)
    truncated = any(call.get("finish_reason") == "length" for call in output["calls"])
    state = ("PHASE_COMPLETED" if phase else "HUMAN_REVIEW_PENDING") if successful else "TRUNCATED" if truncated else "FAILED"
    append(db, project, "run", {**run.payload, **phase_result, "state": state,
                                 "calls": output["calls"], "error": error}, run)


def process(sessions, graph):
    with sessions() as db:
        ids = db.scalars(select(RequirementArtifact.project_id).where(
            RequirementArtifact.kind == "run").distinct()).all()
    for project_id in ids:
        engine = sessions.kw["bind"]
        with engine.connect() as lease:
            if engine.dialect.name == "postgresql" and not lease.scalar(
                text("SELECT pg_try_advisory_lock(hashtextextended(:key, 2026))"), {"key": str(project_id)}
            ):
                continue
            try:
                process_project(sessions, graph, project_id)
            finally:
                if engine.dialect.name == "postgresql":
                    lease.execute(text("SELECT pg_advisory_unlock(hashtextextended(:key, 2026))"),
                                  {"key": str(project_id)})


def process_project(sessions, graph, project_id):
    from fastapi import HTTPException

    config = {"configurable": {"thread_id": str(project_id)}, "recursion_limit": 8}
    with sessions.begin() as db:
        try:
            project_row = find_project(db, project_id, lock=True, include_deleted=True)
        except HTTPException:
            return
        run = next((row for row in latest(db, project_id, "run")
                    if row.payload["state"] in {"QUEUED", "ANALYSIS_RUNNING"}), None)
        if project_row.deleted_at:
            if run:
                publish(db, run, {"result": [], "calls": [], "error": "Project deleted"}, project_row)
            return
        baseline = max(latest(db, project_id, "baseline"), key=lambda row: row.created_at, default=None)
        if run and run.payload["state"] == "QUEUED":
            run = append(db, project_id, "run", {**run.payload, "state": "ANALYSIS_RUNNING"}, run)
    if run and run.payload.get("operation") == "selection":
        config["configurable"]["thread_id"] += ":selection"
    if run and run.payload.get("analysis_stage"):
        config["configurable"]["thread_id"] += f':stage-{run.payload["analysis_stage"]}'
    checkpoint = graph.get_state(config)
    if run is None:
        if baseline and checkpoint.next == ("human_review",) and checkpoint.values.get("run_id") in baseline.payload["run_ids"]:
            graph.invoke(Command(resume=str(baseline.artifact_id)), config)
        return
    run_id = str(run.artifact_id)
    if checkpoint.values.get("run_id") != run_id:
        output = graph.invoke({"run_id": run_id, "plan_id": run.payload.get("plan_id"), **run.payload["graph_input"]}, config)
    elif "analyze" in checkpoint.next or (checkpoint.next and not checkpoint.tasks[0].interrupts):
        output = graph.invoke(None, config)
    else:
        output = checkpoint.values
    with sessions.begin() as db:
        try:
            project_row = find_project(db, project_id, lock=True, include_deleted=True)
        except HTTPException:
            return
        publish(db, run, output, project_row)


@contextmanager
def checkpoint_store(sessions):
    engine = sessions.kw["bind"]
    if engine.dialect.name != "postgresql":
        yield InMemorySaver()
        return
    params = engine.dialect.create_connect_args(engine.url)[1]
    with Connection.connect(**params, autocommit=True) as connection:
        store = PostgresSaver(connection)
        store.setup()
        yield store


def start_worker(sessions, gateway, stop: Event):
    import logging

    logger = logging.getLogger("uvicorn.error")

    def run():
        while not stop.is_set():
            try:
                with checkpoint_store(sessions) as store:
                    graph = graph_for(gateway, store, sessions)
                    while not stop.is_set():
                        process(sessions, graph)
                        stop.wait(1)
            except Exception as error:
                logger.error("Analysis worker failure: %s", type(error).__name__)
                stop.wait(5)

    worker = Thread(target=run, daemon=True, name="analysis-worker")
    worker.start()
    return worker
