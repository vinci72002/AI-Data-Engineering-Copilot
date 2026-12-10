"""Provider pricing, immutable execution plans and project cost accounting."""

import json
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from .analysis import DEFAULT_OUTPUT_LANGUAGE, PROMPT_VERSION, GatewayError, OutputLanguage, analysis_messages
from .development import stage_rows
from .models import AIConfiguration, AIExecutionPlan, AIUsageEvent
from .projects import find_project, get_session
from .review import AnalysisRequest, append, build_context, development_input, get_record, latest
from . import phases
from .sources import active_sources
from .selection import Environment, metadata_context, selection_context, selection_messages
from . import selection
from .schemas import utc_timestamp

router = APIRouter(prefix="/api/ai", tags=["AI governance"])
ACTIVE = {"QUEUED", "RUNNING"}
SCHEMA = "canonical-v7"
VALIDATOR = "evidence-v4"
D = Decimal


def now():
    return datetime.now(timezone.utc)


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


class Budget(BaseModel):
    project: Decimal = Field(default=D("1"), ge=0)
    stage: Decimal = Field(default=D("1"), ge=0)
    request: Decimal = Field(default=D("0.10"), ge=0)
    maximum_requests: int = Field(default=100, ge=0)
    maximum_retries: int = Field(default=1, ge=0, le=3)
    warning_threshold: Decimal = Field(default=D("0.8"), gt=0, le=1)


class Price(BaseModel):
    provider: str = Field(min_length=1, max_length=40)
    model: str = Field(min_length=1, max_length=100)
    hit: Decimal = Field(ge=0)
    miss: Decimal = Field(ge=0)
    output: Decimal = Field(ge=0)
    currency: Literal["USD"] = "USD"
    tier: str = "conservative"
    effective_at: datetime = Field(default_factory=now)
    source: str
    thinking_supported: bool = False

    @model_validator(mode="after")
    def check_rates(self):
        if self.hit > self.miss:
            raise ValueError("Cache hit rate cannot exceed cache miss rate")
        return self


class Preflight(AnalysisRequest):
    operation: Literal["requirements", "selection"] = "requirements"
    language: Literal["en", "zh"] | None = None
    output_language: OutputLanguage | None = None
    analysis_stage: int | None = Field(default=None, ge=1, le=4)
    selection_version: int | None = Field(default=None, ge=0)
    model: str | None = Field(default=None, max_length=100)
    thinking: Literal["disabled", "enabled", "provider_default"] = "disabled"
    scope: Literal["full", "focused"] = "focused"
    max_output: int = Field(default=4096, ge=128, le=32768)
    attempts: int = Field(default=1, ge=1, le=4)


class Confirm(BaseModel):
    confirmed: Literal[True]


def configuration(db, key, default):
    row = db.get(AIConfiguration, key)
    return row.payload if row else default


def set_configuration(db, key, payload):
    row = db.get(AIConfiguration, key)
    if row:
        row.payload = payload
    else:
        db.add(AIConfiguration(key=key, payload=payload))


def budget_for(db, project_id):
    return Budget.model_validate(configuration(db, f"budget:{project_id}", configuration(db, "default_budget", {})))


def provider_config():
    endpoint = os.getenv("OPENAI_BASE_URL", "https://api.openai.com/v1").rstrip("/")
    provider = "deepseek" if urlsplit(endpoint).hostname == "api.deepseek.com" else "compatible"
    return provider, endpoint, os.getenv("OPENAI_MODEL", "")


def prices(db, provider=None):
    rows = db.scalars(select(AIConfiguration).where(AIConfiguration.key.startswith("price:"))).all()
    return [row.payload for row in rows if provider is None or row.payload["provider"] == provider]


def current_price(db, provider, model):
    candidates = [row for row in prices(db, provider) if row["model"] == model
                  and datetime.fromisoformat(row["effective_at"]) <= now()]
    if not candidates:
        raise HTTPException(409, "Configure an effective model price in Settings first")
    return max(candidates, key=lambda row: (row["effective_at"], row["version"]))


def cost(price, miss, hit, output):
    return (D(price["miss"]) * miss + D(price["hit"]) * hit + D(price["output"]) * output) / 1_000_000


def plans_for(db, project_id):
    return db.scalars(select(AIExecutionPlan).where(AIExecutionPlan.project_id == project_id)).all()


def usage_events(db, plan_id):
    return db.scalars(select(AIUsageEvent).where(AIUsageEvent.plan_id == plan_id)
                      .order_by(AIUsageEvent.attempt)).all()


def balances(db, project_id, stage):
    project_cost = D(0)
    stage_cost = D(0)
    requests = 0
    for row in plans_for(db, project_id):
        if row.status in ACTIVE:
            amount = D(row.payload["reserved_cost"])
            count = row.payload["attempts"]
        elif row.result:
            amount = D(row.result.get("charged", "0"))
            count = row.result.get("request_count", 0)
        else:
            continue
        project_cost += amount
        requests += count
        if row.payload["stage"] == stage:
            stage_cost += amount
    budget = budget_for(db, project_id)
    return budget, budget.project - project_cost, budget.stage - stage_cost, requests


def public_plan(row):
    return {"id": row.id, "project_id": row.project_id, "run_id": row.run_id, "status": row.status,
            "expires_at": row.expires_at, "result": {key: value for key, value in row.result.items() if key != "findings"} if row.result else None,
            **{key: value for key, value in row.payload.items() if key not in {"graph_input", "endpoint"}}}


def build_plan(db, project, body):
    provider, endpoint, default_model = provider_config()
    model = body.model or default_model
    price = current_price(db, provider, model)
    if body.thinking != "provider_default" and (provider != "deepseek" or not price["thinking_supported"]):
        raise HTTPException(422, "Selected provider or model does not support explicit thinking mode")
    stage = body.operation
    phase = body.analysis_stage
    if phase and (stage != "requirements" or body.requirement_id or body.preview_only):
        raise HTTPException(422, "Stage analysis cannot be combined with selection or a scoped proposal")
    output_language = body.output_language or ("en-US" if body.language == "en" else DEFAULT_OUTPUT_LANGUAGE)
    prompt_version, schema, validator = PROMPT_VERSION, SCHEMA, VALIDATOR
    if stage == "selection":
        snapshot = development_input(project.id, db)
        current = stage_rows(db, project.id).get("selection")
        revision = current.version if current else 0
        if body.selection_version is not None and body.selection_version != revision:
            raise HTTPException(409, "Selection draft changed. Reload before generating.")
        technology = current.payload["content"].get("technology") if current else None
        environment = Environment.model_validate((technology or {}).get("environment", {})).model_dump()
        context = selection_context(snapshot, environment, output_language, metadata_context(db, project.id, snapshot))
        affected = current.payload.get("reassessment_dimensions", []) if current else []
        manual = current.payload.get("manual_technologies", {}) if current else {}
        if technology and (affected or manual):
            context["reassessment"] = {
                "affected_dimensions": affected, "operator_technologies": manual,
                "saved_choices": [{key: choice[key] for key in ("dimension", "state", "technology")}
                                  for choice in technology["choices"]],
                "resolutions": [{"question": issue["question"], "answer": issue["resolution"]}
                                for issue in technology["issues"] if issue.get("resolution")],
            }
        graph_input = {"selection": context}
        messages = selection_messages(context)
        inputs = {"sources": [], "analysis_version_id": str(snapshot["analysis_version_id"]),
                  "analysis_version": snapshot["version"], "selection_version": revision}
        options = {}
        prompt_version, schema, validator = selection.PROMPT_VERSION, selection.SCHEMA_VERSION, selection.VALIDATOR_VERSION
        if len(messages[1]) > 250_000:
            raise HTTPException(413, "Selection context exceeds 250,000 characters")
    else:
        graph_input, inputs, options = build_context(db, project, AnalysisRequest.model_validate(body.model_dump()), body.scope)
        if phase:
            stage = f"requirements_stage_{phase}"
            output_language = DEFAULT_OUTPUT_LANGUAGE
            states = phases.stage_views(db, project, active_sources(db, project.id))
            if states[phase - 1]["reason"]:
                raise HTTPException(409, states[phase - 1]["reason"])
            dependencies = [row["result_run_id"] for row in states[:phase - 1]]
            previous = [item for identifier in dependencies if identifier for item in get_record(
                db, project.id, "run", UUID(identifier),
            ).payload["stage_context"]]
            context = graph_input["context"]
            context["analysis_stage"] = phase
            context["previous_results"] = previous
            if phase > 1:
                searchable = json.dumps([graph_input["sections"], previous], ensure_ascii=False).casefold()
                import re

                names = set(re.findall(r"[a-z_][a-z_0-9]*", searchable))
                related = [table for table in graph_input["tables"] if table["name"].casefold() in names]
                if related:
                    graph_input["tables"] = related
            inputs.update(analysis_stage=phase, dependencies=dependencies, project_version=project.version)
            prompt_version, schema, validator = f"{phases.VERSION}-s{phase}", "stage-findings-v1", "stage-evidence-v1"
        graph_input["context"]["output_language"] = output_language
        messages = analysis_messages(**graph_input)
    breakdown = {"prompt": len(messages[0].encode()), **{
        key: len(json.dumps(value, ensure_ascii=False).encode()) for key, value in graph_input.items()
    }}
    upper_input = sum(breakdown.values()) + 128
    estimate_output = min(body.max_output, 2400 if stage == "selection" else 6000 if body.requirement_id is None else 900)
    # The last accepted full demo used 3,350 input tokens; structured JSON
    # and Chinese prose were underestimated by the former four-byte heuristic.
    estimate_input = (upper_input + 2) // 3
    budget, project_left, stage_left, requests = balances(db, project.id, stage)
    reserve = cost(price, upper_input, 0, body.max_output) * body.attempts
    estimated = cost(price, estimate_input, 0, estimate_output)
    cache_inputs = {key: val for key, val in inputs.items() if key != "selection_version"}
    key = digest([messages, cache_inputs, provider, endpoint, model, body.thinking, body.max_output, prompt_version, schema, validator])
    cached = next((row for row in plans_for(db, project.id) if row.payload["context_digest"] == key
                   and row.status == "SUCCESS" and row.result and row.result.get("valid_output")), None)
    if cached:
        reserve = D(0)
    return {
        "operation": f"Requirement Stage {phase}" if phase else "Technology Selection" if stage == "selection" else
                     "Requirement Re-analysis" if body.requirement_id else "Requirement Analysis",
        "stage": stage, "output_language": output_language, "provider": provider, "endpoint": endpoint, "model": model, "thinking": body.thinking,
        "context_digest": key, "prompt_version": prompt_version, "schema_version": schema, "validator_version": validator,
        "request": options, "inputs": inputs["sources"], "artifact_versions": inputs, "graph_input": graph_input, "scope": body.scope,
        "settings": body.model_dump(mode="json"), "price": price, "pricing_version": price["version"],
        "estimated_input": estimate_input, "estimated_output": estimate_output, "max_output": body.max_output,
        "attempts": body.attempts, "context_breakdown": {key: (value + 2) // 3 for key, value in breakdown.items()},
        "estimated_cost": str(estimated), "reserved_cost": str(reserve), "input_reservation": upper_input,
        "remaining_project_budget": str(project_left), "remaining_stage_budget": str(stage_left),
        "estimation_confidence": "heuristic", "cache_source": str(cached.id) if cached else None,
        "budget_blocked": reserve > min(project_left, stage_left, budget.request)
        or (not cached and (requests + body.attempts > budget.maximum_requests or body.attempts - 1 > budget.maximum_retries)),
    }


@router.post("/projects/{project_id}/preflight", status_code=201)
def preflight(project_id: UUID, body: Preflight, db: Session = Depends(get_session)):
    with db.begin():
        project = find_project(db, project_id, lock=True)
        plan = AIExecutionPlan(id=uuid4(), project_id=project_id, status="PREFLIGHT",
                               payload=build_plan(db, project, body), expires_at=now() + timedelta(minutes=10))
        db.add(plan)
    return public_plan(plan)


@router.post("/projects/{project_id}/plans/{plan_id}/execute", status_code=202)
def execute(project_id: UUID, plan_id: UUID, body: Confirm, request: Request, db: Session = Depends(get_session)):
    with db.begin():
        project = find_project(db, project_id, lock=True)
        plan = db.get(AIExecutionPlan, plan_id)
        if not plan or plan.project_id != project_id:
            raise HTTPException(404, "Plan not found")
        if plan.run_id:
            return public_plan(plan)
        if utc_timestamp(plan.expires_at) <= now():
            raise HTTPException(409, "Execution plan expired")
        current = build_plan(db, project, Preflight.model_validate(plan.payload["settings"]))
        for key in ("context_digest", "pricing_version", "cache_source", "artifact_versions"):
            if current[key] != plan.payload[key]:
                raise HTTPException(409, "Execution plan changed. Run preflight again.")
        if current["budget_blocked"]:
            raise HTTPException(409, "BUDGET_BLOCKED")
        if not current["cache_source"] and not request.app.state.gateway.configured:
            raise HTTPException(503, "LLM credentials or model are missing")
        if any(row.payload["state"] in {"QUEUED", "ANALYSIS_RUNNING"} for row in latest(db, project_id, "run")):
            raise HTTPException(409, "An analysis is already in progress")
        selection_run = ({**current["artifact_versions"], "operation": "selection"} if current["stage"] == "selection" else {})
        phase_run = {key: current["artifact_versions"][key] for key in ("analysis_stage", "dependencies", "project_version")} if current["settings"].get("analysis_stage") else {}
        run = append(db, project_id, "run", {**selection_run, **phase_run, "state": "QUEUED", "output_language": current["output_language"], "inputs": current["inputs"],
                     "request": current["request"], "graph_input": current["graph_input"],
                     "thread_id": str(project_id), "plan_id": str(plan.id)})
        plan.run_id = run.artifact_id
        plan.status = "QUEUED"
    return public_plan(plan)


@router.get("/projects/{project_id}/plans/{plan_id}")
def plan_status(project_id: UUID, plan_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id)
    plan = db.get(AIExecutionPlan, plan_id)
    if plan is None or plan.project_id != project_id:
        raise HTTPException(404, "Plan not found")
    _, remaining, stage, _ = balances(db, project_id, plan.payload["stage"])
    return {**public_plan(plan), "remaining_project_budget": str(remaining), "remaining_stage_budget": str(stage)}


@router.get("/pricing")
def list_prices(db: Session = Depends(get_session)):
    provider, _, model = provider_config()
    return {"provider": provider, "default_model": model, "prices": prices(db)}


@router.post("/pricing", status_code=201)
def save_price(body: Price, db: Session = Depends(get_session)):
    version = str(uuid4())
    payload = {**body.model_dump(mode="json"), "version": version,
               "effective_at": utc_timestamp(body.effective_at).isoformat()}
    with db.begin():
        set_configuration(db, f"price:{version}", payload)
    return payload


@router.get("/budget/default", response_model=Budget)
def default_budget(db: Session = Depends(get_session)):
    return Budget.model_validate(configuration(db, "default_budget", {}))


@router.put("/budget/default", response_model=Budget)
def save_default(body: Budget, db: Session = Depends(get_session)):
    with db.begin():
        set_configuration(db, "default_budget", body.model_dump(mode="json"))
    return body


@router.get("/projects/{project_id}/budget", response_model=Budget)
def project_budget(project_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id)
    return budget_for(db, project_id)


@router.put("/projects/{project_id}/budget", response_model=Budget)
def update_budget(project_id: UUID, body: Budget, db: Session = Depends(get_session)):
    with db.begin():
        find_project(db, project_id, lock=True)
        set_configuration(db, f"budget:{project_id}", body.model_dump(mode="json"))
    return body


@router.get("/projects/{project_id}/usage")
def usage(project_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id)
    budget, remaining, stage, _ = balances(db, project_id, "requirements")
    plans = plans_for(db, project_id)
    entries = []
    for plan in plans:
        events = usage_events(db, plan.id)
        finished = {event.attempt: event for event in events if event.event == "finished"}
        for event in events:
            if event.event == "started":
                final = finished.get(event.attempt)
                metadata = final.payload if final else {"status": "UNCERTAIN_CHARGE", "usage": None}
                if final and plan.status == "FAILED" and plan.result and metadata["status"] == "SUCCESS":
                    metadata = {**metadata, "status": "FAILED", "validation_error": plan.result["error"]}
                entries.append({"plan_id": plan.id, "project_id": project_id, "run_id": plan.run_id,
                                "attempt": event.attempt, "created_at": event.created_at,
                                **{key: plan.payload[key] for key in ("provider", "model", "thinking", "operation", "stage",
                                    "prompt_version", "context_digest", "pricing_version", "estimated_cost")},
                                **metadata})
    return {"budget": budget, "remaining": str(remaining), "remaining_stage": str(stage),
            "reserved": str(sum((D(row.payload["reserved_cost"]) for row in plans if row.status in ACTIVE), D(0))),
            "warning": budget.project > 0 and remaining <= budget.project * (1 - budget.warning_threshold),
            "plans": [public_plan(row) for row in plans if row.run_id], "attempts": entries}


def input_matches(db, project, payload):
    try:
        current = build_plan(db, project, Preflight.model_validate(payload["settings"]))
    except HTTPException:
        return False
    return all(current[field] == payload[field] for field in ("context_digest", "pricing_version", "artifact_versions"))


class ExecutionControl:
    def __init__(self, sessions, plan_id):
        self.sessions = sessions
        self.plan_id = UUID(plan_id)
        with sessions() as db:
            row = db.get(AIExecutionPlan, self.plan_id)
            if row is None or row.status not in ACTIVE:
                raise GatewayError("Execution plan is not active", [])
            self.plan = row.payload

    def start(self):
        with self.sessions.begin() as db:
            row = db.get(AIExecutionPlan, self.plan_id)
            try:
                project = find_project(db, row.project_id, lock=True)
            except HTTPException as error:
                raise GatewayError("Execution project is unavailable", []) from error
            if not input_matches(db, project, self.plan):
                raise GatewayError("Execution plan changed before provider request", [])
            plan = db.get(AIExecutionPlan, self.plan_id, with_for_update=True)
            events = usage_events(db, self.plan_id)
            starts = [event for event in events if event.event == "started"]
            ends = [event for event in events if event.event == "finished"]
            if starts and (len(ends) != len(starts) or not max(ends, key=lambda item: item.attempt).payload.get("retryable")):
                raise GatewayError("Prior attempt cannot be replayed", [])
            attempt = len(starts) + 1
            if attempt > plan.payload["attempts"] or plan.status not in ACTIVE:
                raise GatewayError("Durable attempt limit reached", [])
            budget, project_left, stage_left, requests = balances(db, plan.project_id, plan.payload["stage"])
            if (min(project_left, stage_left) < 0 or requests > budget.maximum_requests
                    or attempt - 1 > budget.maximum_retries or D(plan.payload["reserved_cost"]) > budget.request):
                raise GatewayError("BUDGET_BLOCKED", [])
            plan.status = "RUNNING"
            db.add(AIUsageEvent(plan_id=self.plan_id, attempt=attempt, event="started", payload={}, created_at=now()))
        return attempt

    def finish(self, call):
        usage = call.get("usage") or {}
        prompt, output = usage.get("prompt_tokens"), usage.get("completion_tokens")
        hit, miss = usage.get("prompt_cache_hit_tokens"), usage.get("prompt_cache_miss_tokens")
        if prompt is not None and hit is not None and 0 <= hit <= prompt:
            miss = prompt - hit
        elif prompt is not None and miss is not None and 0 <= miss <= prompt:
            hit = prompt - miss
        elif prompt is not None:
            hit = miss = None
        known = prompt is not None and output is not None
        if known and (hit is None or miss is None):
            if D(self.plan["price"]["miss"]) == D(self.plan["price"]["hit"]):
                hit, miss = 0, prompt
            else:
                known = False
        measured = cost(self.plan["price"], miss, hit, output) if known else None
        status = ("TRUNCATED" if call.get("finish_reason") == "length" else "FAILED" if call.get("error")
                  else "SUCCESS")
        if measured is None and (call.get("uncertain") or 200 <= call.get("http_status", 0) < 300):
            status = "UNCERTAIN_CHARGE" if status != "TRUNCATED" else status
        payload = {**call, "status": status, "cost": str(measured) if measured is not None else None,
                   "uncertain_charge": measured is None and (status in {"UNCERTAIN_CHARGE", "TRUNCATED"}),
                   "retryable": call.get("http_status") == 429 or call.get("error") in {"ConnectError", "ConnectTimeout"}}
        with self.sessions.begin() as db:
            db.add(AIUsageEvent(plan_id=self.plan_id, attempt=call["attempt"], event="finished",
                                payload=payload, created_at=now()))


def settle(db, plan_id, output, status):
    plan = db.get(AIExecutionPlan, UUID(plan_id), with_for_update=True)
    if plan is None or plan.status not in ACTIVE:
        return
    events = usage_events(db, plan.id)
    count = sum(row.event == "started" for row in events)
    ends = [row.payload for row in events if row.event == "finished"]
    observed_costs = [D(row["cost"]) for row in ends if row["cost"] is not None]
    cost_known = sum(observed_costs, D(0))
    uncertain = count - len(ends) + sum(bool(row["uncertain_charge"]) for row in ends)
    if status == "FAILED" and any(row["status"] == "TRUNCATED" for row in ends):
        status = "TRUNCATED"
    elif status == "FAILED" and uncertain:
        status = "UNCERTAIN_CHARGE"
    elif status == "FAILED" and output.get("error") == "BUDGET_BLOCKED":
        status = "BUDGET_BLOCKED"
    reserved = cost(plan.payload["price"], plan.payload["input_reservation"], 0, plan.payload["max_output"])
    source = plan.payload.get("cache_source")
    def total(field):
        values = [(row.get("usage") or {}).get(field) for row in ends]
        if count == 0:
            return 0
        return sum(values) if len(values) == count and all(value is not None for value in values) else None

    plan.status = status
    plan.result = {"charged": str(cost_known + reserved * uncertain), "usage_based_cost": str(cost_known) if observed_costs or not count else None,
                   "request_count": count, "retries": max(0, count - 1), "uncertain_count": uncertain, "uncertain_hold": str(reserved * uncertain),
                   "estimated_saved_cost": plan.payload["estimated_cost"] if source and status == "CACHE_HIT" else "0",
                   "estimated_saved_tokens": plan.payload["estimated_input"] + plan.payload["estimated_output"] if source and status == "CACHE_HIT" else 0,
                   "error": output.get("error"), "valid_output": status in {"SUCCESS", "CACHE_HIT"}, "duration_ms": sum(row["duration_ms"] for row in ends),
                   "finish_reason": ends[-1].get("finish_reason") if ends else None,
                   "usage": {name: total(name) for name in ("prompt_tokens", "completion_tokens", "reasoning_tokens",
                       "content_tokens", "prompt_cache_hit_tokens", "prompt_cache_miss_tokens", "total_tokens")},
                   "findings": output["result"] if status == "SUCCESS" else []}
