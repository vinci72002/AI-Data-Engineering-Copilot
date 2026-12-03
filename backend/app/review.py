from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, field_serializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import RequirementArtifact
from .projects import find_project, get_session
from .schemas import utc_timestamp
from .sources import active_sources

router = APIRouter(prefix="/api/projects/{project_id}/requirements", tags=["Phase 2 Requirements"])
Kind = Literal["requirement", "question", "baseline", "run"]


class ArtifactRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    project_id: UUID
    artifact_id: UUID
    kind: Kind
    version: int
    payload: dict
    created_at: datetime

    _utc = field_validator("created_at")(utc_timestamp)

    @field_serializer("payload")
    def omit_run_context(self, payload):
        return {key: value for key, value in payload.items() if key != "graph_input"} if self.kind == "run" else payload


def records(db, project_id, kind, artifact_id=None):
    query = select(RequirementArtifact).where(RequirementArtifact.project_id == project_id,
                                               RequirementArtifact.kind == kind)
    if artifact_id is not None:
        query = query.where(RequirementArtifact.artifact_id == artifact_id)
    return query.order_by(RequirementArtifact.version.desc(), RequirementArtifact.created_at.desc())


def latest(db, project_id, kind):
    result = {}
    for record in db.scalars(records(db, project_id, kind)):
        result.setdefault(record.artifact_id, record)
    return list(result.values())


def get_record(db, project_id, kind, artifact_id, expected=None):
    record = db.scalar(records(db, project_id, kind, artifact_id).limit(1))
    if record is None:
        raise HTTPException(404, "Record not found")
    if expected is not None and record.version != expected:
        raise HTTPException(409, "Record version changed")
    return record


def append(db, project_id, kind, payload, prior=None):
    record = RequirementArtifact(
        project_id=project_id, kind=kind, artifact_id=prior.artifact_id if prior else uuid4(),
        version=prior.version + 1 if prior else 1, payload=payload, created_at=datetime.now(timezone.utc),
    )
    db.add(record)
    return record


def versions(sources):
    return sorted(f"{item.source_id}:{item.version}" for item in sources)


class Review(BaseModel):
    requirement_id: UUID
    expected_version: int = Field(ge=1)
    decision: Literal["APPROVED", "REJECTED", "NEEDS_CLARIFICATION"]
    reviewer: str = Field(min_length=1, max_length=120)
    human_interpretation: str = Field(max_length=20_000)
    business_rule: str = Field(max_length=20_000)
    acceptance_criteria: list[str] = Field(max_length=100)
    notes: str = Field(default="", max_length=20_000)
    revised_interpretation: str | None = Field(default=None, max_length=20_000)


class QuestionResolution(BaseModel):
    expected_version: int = Field(ge=1)
    owner: str = Field(min_length=1, max_length=120)
    answer: str = Field(min_length=1, max_length=20_000)


class BaselineApproval(BaseModel):
    approver: str = Field(min_length=1, max_length=120)
    requirement_versions: dict[UUID, int]


class AnalysisRequest(BaseModel):
    business_background: str = Field(default="", max_length=10_000)
    data_scale: str = Field(default="", max_length=4000)
    performance_constraints: str = Field(default="", max_length=4000)
    technical_constraints: str = Field(default="", max_length=4000)
    requirement_id: UUID | None = None


@router.get("/{kind}", response_model=list[ArtifactRead])
def list_artifacts(project_id: UUID, kind: Kind, db: Session = Depends(get_session)):
    find_project(db, project_id)
    result = latest(db, project_id, kind)
    if kind == "requirement":
        inputs = versions(active_sources(db, project_id))
        return [ArtifactRead.model_validate(row).model_copy(update={
            "payload": {**row.payload, "review_status": "STALE"}
        }) if row.payload["inputs"] != inputs and row.payload["review_status"] != "REJECTED" else row for row in result]
    return result


@router.get("/{kind}/{artifact_id}/versions", response_model=list[ArtifactRead])
def artifact_history(project_id: UUID, kind: Kind, artifact_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id)
    get_record(db, project_id, kind, artifact_id)
    return db.scalars(records(db, project_id, kind, artifact_id)).all()


@router.post("/reviews", response_model=list[ArtifactRead])
def review_batch(project_id: UUID, reviews: list[Review], db: Session = Depends(get_session)):
    if not 1 <= len(reviews) <= 100 or len({item.requirement_id for item in reviews}) != len(reviews):
        raise HTTPException(422, "Submit 1 to 100 distinct requirements")
    with db.begin():
        find_project(db, project_id, lock=True)
        inputs = versions(active_sources(db, project_id))
        updated = []
        for review in reviews:
            row = get_record(db, project_id, "requirement", review.requirement_id, review.expected_version)
            if row.payload["inputs"] != inputs and review.decision != "REJECTED":
                raise HTTPException(409, "Requirement evidence is stale")
            if review.decision == "APPROVED" and not (review.business_rule.strip() and review.human_interpretation.strip()):
                raise HTTPException(422, "Approval requires human interpretation and a business rule")
            payload = {**row.payload, **review.model_dump(exclude={"requirement_id", "expected_version", "decision"}),
                       "review_status": review.decision}
            if review.decision == "NEEDS_CLARIFICATION" and review.notes.strip():
                existing = any(question.payload["requirement_id"] == str(row.artifact_id)
                               and question.payload["question"] == review.notes
                               for question in latest(db, project_id, "question"))
                if not existing:
                    append(db, project_id, "question", {
                        "requirement_id": str(row.artifact_id), "question": review.notes,
                        "reason": "Human review", "business_impact": "", "suggested_options": [],
                        "risk_level": row.payload["risk_level"], "blocking": True,
                        "owner": review.reviewer, "answer": "", "resolution_status": "OPEN",
                    })
            updated.append(append(db, project_id, "requirement", payload, row))
    return updated


@router.patch("/question/{artifact_id}", response_model=ArtifactRead)
def resolve(project_id: UUID, artifact_id: UUID, resolution: QuestionResolution, db: Session = Depends(get_session)):
    if not resolution.answer.strip():
        raise HTTPException(422, "Answer is blank")
    with db.begin():
        find_project(db, project_id, lock=True)
        row = get_record(db, project_id, "question", artifact_id, resolution.expected_version)
        updated = append(db, project_id, "question",
                         {**row.payload, "answer": resolution.answer, "owner": resolution.owner,
                          "resolution_status": "RESOLVED"}, row)
    return updated


@router.post("/baselines", response_model=ArtifactRead, status_code=201)
def lock_baseline(project_id: UUID, approval: BaselineApproval, db: Session = Depends(get_session)):
    with db.begin():
        find_project(db, project_id, lock=True)
        sources = active_sources(db, project_id)
        inputs = versions(sources)
        requirements = latest(db, project_id, "requirement")
        questions = latest(db, project_id, "question")
        runs = latest(db, project_id, "run")
        if any(run.payload["state"] in {"QUEUED", "ANALYSIS_RUNNING"} for run in runs):
            raise HTTPException(409, "An analysis is in progress")
        if approval.requirement_versions != {row.artifact_id: row.version for row in requirements}:
            raise HTTPException(409, "Requirement versions changed")
        if (not any(row.payload["review_status"] == "APPROVED" for row in requirements)
                or any(row.payload["review_status"] != "REJECTED"
                       and (row.payload["inputs"] != inputs or row.payload["review_status"] != "APPROVED")
                       for row in requirements)):
            raise HTTPException(409, "Review current requirements before locking a baseline")
        if any(row.payload["blocking"] and row.payload["resolution_status"] != "RESOLVED" for row in questions):
            raise HTTPException(409, "Resolve all blocking questions before locking a baseline")
        snapshot = lambda rows: [ArtifactRead.model_validate(row).model_dump(mode="json") for row in rows]
        reviewed = {str(row.artifact_id): row.version for row in requirements}
        resolved = snapshot([row for row in questions if row.payload["resolution_status"] == "RESOLVED"])
        for previous in latest(db, project_id, "baseline"):
            if previous.payload.get("reviewed_versions") == reviewed and previous.payload["questions"] == resolved:
                return previous
        baseline = append(db, project_id, "baseline", {
            "approver": approval.approver, "state": "BASELINE_LOCKED",
            "reviewed_versions": reviewed,
            "run_ids": [str(row.artifact_id) for row in runs if row.payload["state"] == "HUMAN_REVIEW_PENDING"],
            "sources": [{"source_id": str(row.source_id), "version": row.version, "kind": row.kind} for row in sources],
            "requirements": snapshot([row for row in requirements if row.payload["review_status"] == "APPROVED"]),
            "questions": resolved,
        })
    return baseline


def build_context(db, project, payload: AnalysisRequest, scope: str):
    project_id = project.id
    import json
    import re

    sources = sorted(active_sources(db, project_id), key=lambda row: str(row.source_id))
    documents = [row for row in sources if row.kind == "DOCUMENT"]
    tables = [table for row in sources if row.kind == "METADATA" for table in row.content["tables"]]
    if not documents or not tables:
        raise HTTPException(409, "Import a requirement document and DDL first")
    inputs = versions(sources)
    options = payload.model_dump(mode="json")
    target = get_record(db, project_id, "requirement", payload.requirement_id) if payload.requirement_id else None
    if target:
        documents = [row for row in documents if str(row.source_id) == target.payload["document_id"]]
        if not documents:
            raise HTTPException(409, "The original document is unavailable")
    sections = [section for row in documents for section in row.content["sections"]]
    approved = sorted((row for row in latest(db, project_id, "requirement")
                       if row.payload.get("business_rule") and row.payload["review_status"] == "APPROVED"),
                      key=lambda row: str(row.artifact_id))
    answers = sorted((row for row in latest(db, project_id, "question")
                      if row.payload["resolution_status"] == "RESOLVED"), key=lambda row: str(row.artifact_id))
    selected_answers = answers
    if target and scope == "focused":
        index = next((i for i, section in enumerate(sections)
                      if section["id"] == target.payload["source_reference"]), None)
        if index is not None:
            sections = sections[max(0, index - 1):index + 2]
            evidence = json.dumps([sections, target.payload["finding"], project.description,
                                   options, [row.payload["business_rule"] for row in approved]], ensure_ascii=False)
            words = set(re.findall(r"[A-Za-z_][A-Za-z_0-9]*", evidence.casefold()))
            selected = [table for table in tables if table["name"].casefold() in words]
            if selected:
                # Keep both ends of referenced joins, including intermediary tables.
                names = {table["name"].casefold() for table in selected}
                while True:
                    joined = set(names)
                    for table in tables:
                        name = table["name"].casefold()
                        referenced = set(re.findall(r"[a-z_][a-z_0-9]*", " ".join(table["constraints"]).casefold()))
                        if name in names or referenced & names:
                            joined.add(name)
                            joined.update(other["name"].casefold() for other in tables
                                          if other["name"].casefold() in referenced)
                    if joined == names:
                        break
                    names = joined
                tables = [table for table in tables if table["name"].casefold() in names]
            selected_answers = [row for row in answers if row.payload["requirement_id"] == str(target.artifact_id)
                                or row.payload["blocking"]]
    context = {**options, "description": project.description,
               "target": target.payload["finding"] if target else None,
               "confirmed_rules": [row.payload["business_rule"] for row in approved],
               "answers": [{"question": row.payload["question"], "answer": row.payload["answer"]}
                           for row in selected_answers]}
    graph_input = {"sections": sections, "tables": tables, "context": context}
    if len(json.dumps(graph_input, ensure_ascii=False)) > 250_000:
        raise HTTPException(413, "Analysis context exceeds 250,000 characters")
    inputs = {"sources": inputs, "project": project.version,
              "target": [str(target.artifact_id), target.version] if target else None,
              "reviews": [[str(row.artifact_id), row.version] for row in approved],
              "answers": [[str(row.artifact_id), row.version] for row in selected_answers]}
    return graph_input, inputs, options


@router.post("/analysis", status_code=428)
def enqueue(project_id: UUID):
    raise HTTPException(428, "Create and confirm an AI execution plan first")


settings = APIRouter(prefix="/api/llm", tags=["LLM Settings"])


class LLMStatus(BaseModel):
    configured: bool
    prompt_version: str


@settings.get("", response_model=LLMStatus)
def llm_status(request: Request):
    from .analysis import PROMPT_VERSION

    return LLMStatus(configured=request.app.state.gateway.configured, prompt_version=PROMPT_VERSION)


@settings.post("/test", status_code=428)
def test_connection():
    raise HTTPException(428, "Paid connection tests require a project execution plan")


@router.post("/run/{artifact_id}/retry", status_code=428)
def retry_analysis(project_id: UUID, artifact_id: UUID):
    raise HTTPException(428, "Create and confirm a new AI execution plan first")


class WorkflowStatus(BaseModel):
    workflow_id: str
    thread_id: UUID
    state: str
    analysis_run_id: UUID | None = None


@router.get("/workflow/status", response_model=WorkflowStatus)
def workflow_status(project_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id)
    sources = active_sources(db, project_id)
    inputs = versions(sources)
    runs = latest(db, project_id, "run")
    run = max(runs, key=lambda row: row.created_at, default=None)
    state = "EMPTY"
    if any(source.kind == "DOCUMENT" for source in sources):
        state = "METADATA_READY" if any(source.kind == "METADATA" for source in sources) else "DOCUMENT_IMPORTED"
    if run and run.payload["inputs"] == inputs:
        state = run.payload["state"]
        if state == "HUMAN_REVIEW_PENDING":
            requirements = latest(db, project_id, "requirement")
            questions = latest(db, project_id, "question")
            if any(question.payload["blocking"] and question.payload["resolution_status"] == "OPEN"
                   for question in questions):
                state = "CLARIFICATION_PENDING"
            elif any(row.payload["review_status"] == "APPROVED" for row in requirements) and all(
                row.payload["review_status"] == "REJECTED"
                or (row.payload["inputs"] == inputs and row.payload["review_status"] == "APPROVED")
                for row in requirements
            ):
                state = "REQUIREMENT_APPROVED"
                current = {str(row.artifact_id): row.version for row in requirements}
                for baseline in latest(db, project_id, "baseline"):
                    if baseline.payload.get("reviewed_versions") == current:
                        state = "BASELINE_LOCKED"
                        break
    return WorkflowStatus(workflow_id=f"requirements:{project_id}", thread_id=project_id,
                          state=state, analysis_run_id=run.artifact_id if run else None)
