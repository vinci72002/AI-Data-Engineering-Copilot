from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator, field_serializer
from sqlalchemy import select
from sqlalchemy.orm import Session

from .canonical import AcceptanceItem, Detail, Module, TargetTable, declared_relationships, decision_type, module_for, normalize_relationships, project_components, question_key, source_issues, specification, specification_markdown, table_errors, target_tables
from .models import RequirementArtifact
from .phases import AnalysisStageRead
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
        return {key: value for key, value in payload.items() if key not in {"graph_input", "stage_context"}} if self.kind == "run" else payload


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


def generated_summary(payload):
    return (module_for(payload) == "overview" and payload.get("origin") != "HUMAN_SUPPLEMENT"
            and bool((payload.get("detail") or {}).get("business_summary")))


def active_requirements(db, project_id, *, include_superseded=False):
    rows = latest(db, project_id, "requirement")
    if include_superseded:
        return rows
    phase_runs = [row for row in latest(db, project_id, "run") if row.payload.get("analysis_stage")]
    if phase_runs:
        effective = {}
        for run in sorted(phase_runs, key=lambda row: row.created_at):
            if run.payload["state"] == "PHASE_COMPLETED":
                effective[run.payload["analysis_stage"]] = run.payload["result_run_id"]
        if effective:
            return [row for row in rows if row.payload.get("analysis_run_id") in effective.values()
                    or row.payload.get("origin") == "HUMAN_SUPPLEMENT"]
    successful = [run for run in latest(db, project_id, "run") if run.payload["state"] == "HUMAN_REVIEW_PENDING"]
    full = max((run for run in successful if not run.payload.get("request", {}).get("requirement_id")),
               key=lambda run: run.created_at, default=None)
    if full:
        recent = {str(run.artifact_id) for run in successful if run.created_at >= full.created_at}
        rows = [row for row in rows if (not row.payload.get("analysis_run_id")
                                       or row.payload["analysis_run_id"] in recent
                                       or row.payload.get("origin") == "HUMAN_SUPPLEMENT"
                                       or ((row.payload.get("human_detail") is not None or row.payload.get("reviewer"))
                                           and row.payload["review_status"] != "REJECTED"))]
    summaries = [row for row in rows if generated_summary(row.payload) and row.payload["review_status"] != "REJECTED"]
    if len(summaries) < 2:
        return rows
    run_dates = {str(run.artifact_id): run.created_at for run in latest(db, project_id, "run")}
    # Keep the reviewed record as the identity if older imports already have duplicates.
    primary = max(summaries, key=lambda row: (
        bool(row.payload.get("reviewer")),
        run_dates.get(row.payload.get("analysis_run_id"), row.created_at),
        str(row.artifact_id),
    ))
    candidates = {row.artifact_id for row in summaries if row is not primary and not row.payload.get("reviewer")}
    return [row for row in rows if row.artifact_id not in candidates]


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
    reviewer: str = Field(default="Local reviewer", min_length=1, max_length=120)
    human_interpretation: str = Field(default="", max_length=20_000)
    business_rule: str = Field(default="", max_length=20_000)
    acceptance_criteria: list[str] | None = Field(default=None, max_length=100)
    notes: str = Field(default="", max_length=20_000)
    revised_interpretation: str | None = Field(default=None, max_length=20_000)
    detail: Detail | None = None
    module: Module | None = None
    question_id: UUID | None = None


class QuestionResolution(BaseModel):
    expected_version: int = Field(ge=1)
    owner: str = Field(default="Local reviewer", min_length=1, max_length=120)
    answer: str = Field(min_length=1, max_length=20_000)
    disposition: Literal["RESOLVED", "REMOVED"] = "RESOLVED"


class BaselineApproval(BaseModel):
    approver: str = Field(default="Local reviewer", min_length=1, max_length=120)
    requirement_versions: dict[UUID, int]
    overall: bool = False


class AnalysisRequest(BaseModel):
    business_background: str = Field(default="", max_length=10_000)
    data_scale: str = Field(default="", max_length=4000)
    performance_constraints: str = Field(default="", max_length=4000)
    technical_constraints: str = Field(default="", max_length=4000)
    requirement_id: UUID | None = None
    preview_only: bool = False


def deferred_technical(payload):
    return module_for(payload) == "risks" and decision_type(payload) == "TECHNICAL"


def linked_ids(payload):
    return set(payload.get("requirement_ids") or [payload["requirement_id"]])


def current_metadata(db, project_id):
    sources = active_sources(db, project_id)
    return versions(sources), [table for row in sources if row.kind == "METADATA" for table in row.content["tables"]]


def projected_requirement(payload, inputs, tables, requirement_id):
    projected = project_components(payload, requirement_id)
    state = payload["review_status"]
    projected["analysis_status"] = (
        "REMOVED" if state == "REJECTED" else "CONFIRMED" if state == "APPROVED" else
        "NEEDS_CONFIRMATION" if state in {"NEEDS_CLARIFICATION", "STALE"} or
        payload.get("evidence_status") in {"MISSING", "CONFLICTING"} else
        "AI_SUGGESTION" if payload.get("evidence_status") == "INFERRED" else "EXPLICIT"
    )
    if payload["inputs"] == inputs:
        detail = projected["detail"]
        if module_for(payload) == "sources":
            detail["relationships"] = normalize_relationships(
                declared_relationships(tables) + detail.get("relationships", []), tables)
        elif detail.get("relationships"):
            detail["relationships"] = normalize_relationships(detail["relationships"], tables)
        missing, ambiguous = source_issues(payload, tables)
        projected.update(missing_fields=missing, ambiguous_fields=ambiguous)
        if not missing and not ambiguous and payload.get("missing_fields"):
            original = payload.get("finding", {}).get("evidence_status")
            if original == "MISSING":
                projected["metadata_revalidated"] = True
    elif payload["review_status"] != "REJECTED":
        projected["review_status"] = "STALE"
        projected["analysis_status"] = "NEEDS_CONFIRMATION"
    return projected


def classified_questions(db, project_id):
    requirements = {str(row.artifact_id): row.payload for row in active_requirements(db, project_id)}
    inputs, tables = current_metadata(db, project_id)
    groups = {}
    for row in sorted(latest(db, project_id, "question"), key=lambda item: str(item.artifact_id)):
        p = row.payload
        links = linked_ids(p)
        linked = [requirements[key] for key in sorted(links) if key in requirements]
        if not linked:
            continue
        category = p.get("decision_type") or (decision_type(linked[0]) if linked else "BUSINESS")
        key = (category, question_key(p["question"]) or str(row.artifact_id))
        groups.setdefault(key, []).append((row, linked))
    results = []
    for (category, _), group in groups.items():
        row = group[0][0]
        linked = [item for _, items in group for item in items]
        retired = row.payload["question"].startswith("Confirm metadata for: ") and linked and all(
            item["inputs"] == inputs and not any(source_issues(item, tables)) for item in linked)
        payload = {**row.payload, "decision_type": category,
                   "module": module_for(linked[0]) if linked else "risks",
                   **({"phase_module":linked[0]["phase_module"]} if linked and linked[0].get("phase_module") else {}),
                   "requirement_ids": sorted(set().union(*(linked_ids(item.payload) for item, _ in group)) & requirements.keys()),
                   "blocking": not retired and (category != "TECHNICAL" or any(item.payload.get("explicit_blocking") for item, _ in group)) and any(
                       item.payload["blocking"] and item.payload["resolution_status"] == "OPEN" for item, _ in group),
                   "resolution_status": "SUPERSEDED" if retired else
                       "OPEN" if any(item.payload["resolution_status"] == "OPEN" for item, _ in group) else "REMOVED" if all(item.payload["resolution_status"] == "REMOVED" for item, _ in group) else "RESOLVED",
                   "follow_up_stage": "TECHNICAL_DESIGN" if category == "TECHNICAL" else "DEVELOPMENT_REVIEW",
                   "risk_level": max((item.payload["risk_level"] for item, _ in group), key=("LOW", "MEDIUM", "HIGH").index),
                   "evidence": [{"reference": item["source_reference"], "text": item["source_text"]} for item in linked],
                   "fields": sorted({field for item in linked for field in item.get("source_columns", []) + item.get("target_fields", [])}),
                   "metrics": sorted({metric["name"] for item in linked for metric in (item.get("detail") or {}).get("metrics", [])})}
        results.append((ArtifactRead.model_validate(row).model_copy(update={"payload": payload}), [item for item, _ in group]))
    return results


@router.get("/specification/current")
def preview_specification(project_id: UUID, db: Session = Depends(get_session)):
    project = find_project(db, project_id)
    inputs = versions(active_sources(db, project_id))
    approved = [ArtifactRead.model_validate(row).model_dump(mode="json")
                for row in active_requirements(db, project_id) if row.payload["review_status"] == "APPROVED"
                and row.payload["inputs"] == inputs]
    grouped = specification(approved)
    questions = [row.model_dump(mode="json") for row, _ in classified_questions(db, project_id)]
    return {"modules": grouped, "markdown": specification_markdown(project.name, grouped, questions)}


@router.get("/analysis-stages", response_model=list[AnalysisStageRead])
def analysis_stages(project_id: UUID, db: Session = Depends(get_session)):
    from .phases import stage_views

    return stage_views(db, find_project(db, project_id), active_sources(db, project_id))


@router.get("/development-input")
def development_input(project_id: UUID, db: Session = Depends(get_session)):
    project = find_project(db, project_id)
    from .phases import check_admission

    phase_versions = check_admission(analysis_stages(project_id, db))
    snapshots = latest(db, project_id, "baseline")
    if not snapshots:
        raise HTTPException(409, "Confirm the analysis before starting downstream development")
    current = {str(row.artifact_id):row.version for row in active_requirements(db, project_id)}
    sources = {f"{row.source_id}:{row.version}" for row in active_sources(db, project_id)}
    snapshot = max(snapshots, key=lambda row: row.created_at)
    if snapshot.payload.get("stage_versions", {}) != phase_versions:
        raise HTTPException(409, "请审核并确认当前阶段结果后再进入研发。")
    pinned = {f"{row['source_id']}:{row['version']}" for row in snapshot.payload["sources"]}
    if (snapshot.payload.get("reviewed_versions") != current or pinned != sources
            or snapshot.payload.get("project_version", project.version) != project.version):
        raise HTTPException(409, {"reason":"Confirmed input has changed", "analysis_version_id":str(snapshot.artifact_id)})
    if any(row.payload["blocking"] and row.payload["resolution_status"] == "OPEN"
           for row, _ in classified_questions(db, project_id)) or unapplied_proposals(db, project_id):
        raise HTTPException(409, "Resolve blockers and pending proposals before downstream development")
    return {"analysis_version_id":snapshot.artifact_id, "version":snapshot.version, **snapshot.payload}


@router.get("/{kind}", response_model=list[ArtifactRead])
def list_artifacts(project_id: UUID, kind: Kind, include_superseded: bool = False, db: Session = Depends(get_session)):
    find_project(db, project_id)
    if kind == "question":
        return [row for row, _ in classified_questions(db, project_id)]
    if kind == "requirement":
        stage_states = {row["stage"]: row["state"] for row in analysis_stages(project_id, db)}
        result = active_requirements(db, project_id, include_superseded=include_superseded)
        inputs, tables = current_metadata(db, project_id)
        return [ArtifactRead.model_validate(row).model_copy(update={
            "payload": {**projected_requirement(row.payload, inputs, tables, row.artifact_id),
                        **({"stage_state":stage_states.get(row.payload["analysis_stage"])} if row.payload.get("analysis_stage") else {})},
        }) for row in result]
    return latest(db, project_id, kind)


@router.get("/{kind}/{artifact_id}/versions", response_model=list[ArtifactRead])
def artifact_history(project_id: UUID, kind: Kind, artifact_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id)
    get_record(db, project_id, kind, artifact_id)
    return db.scalars(records(db, project_id, kind, artifact_id)).all()


class ManualRequirement(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    module: Module
    rule: str = Field(min_length=1, max_length=12000)
    author: str = Field(default="Local reviewer", min_length=1, max_length=120)
    detail: Detail | None = None


@router.post("/supplements", response_model=ArtifactRead, status_code=201)
def supplement(project_id: UUID, body: ManualRequirement, db: Session = Depends(get_session)):
    if not all(value.strip() for value in (body.title, body.rule, body.author)):
        raise HTTPException(422, "Title, rule and author cannot be blank")
    with db.begin():
        find_project(db, project_id, lock=True)
        sources = active_sources(db, project_id)
        inputs = versions(sources)
        detail = body.detail.model_dump() if body.detail else None
        if detail and detail["quality_checks"] is not None:
            if body.module != "quality":
                raise HTTPException(422, "Acceptance items belong to the quality module")
            references = {section["id"]: section["text"] for source in sources if source.kind == "DOCUMENT"
                          for section in source.content.get("sections", [])}
            for item in detail["quality_checks"]:
                reference = item["source_reference"]
                if reference and reference not in references:
                    raise HTTPException(422, "Invalid acceptance source reference")
                item.update(id=str(uuid4()), origin="HUMAN_SUPPLEMENT", review_status="PENDING_REVIEW",
                            source_text=references.get(reference, ""))
        record = append(db, project_id, "requirement", {
            "title": body.title, "module": body.module, "category": "BUSINESS",
            "source_reference": f"manual:{uuid4()}", "source_text": body.rule,
            "origin": "HUMAN_SUPPLEMENT", "author": body.author,
            "ai_interpretation": "", "business_rule": body.rule,
            "detail": detail,
            "review_status": "PENDING_REVIEW", "evidence_status": "EXPLICIT", "risk_level": "LOW",
            "acceptance_criteria": [], "inputs": inputs,
        })
    return record


class TableReview(BaseModel):
    expected_version: int = Field(ge=1)
    reviewer: str = Field(default="Local reviewer", min_length=1, max_length=120)
    target_tables: list[TargetTable] = Field(max_length=50)


@router.put("/requirement/{artifact_id}/target-tables", response_model=ArtifactRead)
def update_target_tables(project_id: UUID, artifact_id: UUID, body: TableReview, db: Session = Depends(get_session)):
    if not body.reviewer.strip():
        raise HTTPException(422, "Reviewer is required")
    with db.begin():
        find_project(db, project_id, lock=True)
        row = get_record(db, project_id, "requirement", artifact_id, body.expected_version)
        if module_for(row.payload) != "calculation":
            raise HTTPException(422, "Target tables belong to calculation requirements")
        inputs, metadata = current_metadata(db, project_id)
        if row.payload["inputs"] != inputs:
            raise HTTPException(409, "Requirement evidence is stale")
        detail = {**(row.payload.get("detail") or {}), "target_tables": [table.model_dump() for table in body.target_tables]}
        working = {**row.payload, "detail": detail, "target_tables_edited": True}
        saved = target_tables(working, artifact_id)
        reading = [table["id"] for table in saved]
        if len(set(reading)) != len(reading) or any(
                len({field["id"] for field in table["mappings"]}) != len(table["mappings"]) for table in saved):
            raise HTTPException(422, "Table and field IDs must be unique")
        peers = latest(db, project_id, "requirement")
        other = [table for peer in peers if peer.artifact_id != artifact_id and peer.payload["review_status"] != "REJECTED"
                 for table in target_tables(peer.payload, peer.artifact_id)]
        shared = {key for peer in peers for key in (peer.payload.get("detail") or {}).get("common_rules", {})}
        issues = table_errors(saved, saved + other, shared)
        issues.extend(issue for issue in table_errors(other, saved + other, shared) if "invalid target dependency" in issue)
        if issues:
            raise HTTPException(422, issues[:5])
        projected_sources = [{"name": table["name"], "database": None,
                              "columns": [{"name": field["target"]} for field in table["mappings"]]}
                             for table in saved + other if table["name"]]
        for table in saved:
            for field in table["mappings"]:
                if field["review_status"] != "APPROVED":
                    continue
                absent, ambiguous = source_issues({"source_columns": field["sources"]}, metadata + projected_sources)
                if absent or ambiguous or (field["source_type"] in {"DIRECT", "LOOKUP"} and not field["sources"]):
                    raise HTTPException(422, f"{table['name']}.{field['target']}: confirm source fields before approval")
            if table["review_status"] == "APPROVED" and (not table["name"].strip()
                    or not table["mappings"] or any(field["review_status"] != "APPROVED" for field in table["mappings"])):
                raise HTTPException(422, "Name the target table and approve its fields before approving the table")
        detail["target_tables"] = saved
        approved = bool(saved) and all(table["review_status"] == "APPROVED" for table in saved)
        updated = append(db, project_id, "requirement", {
            **working, "detail": detail, "human_detail": detail, "reviewer": body.reviewer,
            "review_status": "APPROVED" if approved else "PENDING_REVIEW" if saved else "REJECTED",
        }, row)
    return updated


class AcceptanceReview(BaseModel):
    requirement_id: UUID
    expected_version: int = Field(ge=1)
    reviewer: str = Field(default="Local reviewer", min_length=1, max_length=120)
    items: list[AcceptanceItem] = Field(max_length=100)


@router.put("/acceptance-checklist", response_model=list[ArtifactRead])
def update_acceptance(project_id: UUID, updates: list[AcceptanceReview], db: Session = Depends(get_session)):
    if not 1 <= len(updates) <= 100 or len({item.requirement_id for item in updates}) != len(updates):
        raise HTTPException(422, "Submit distinct acceptance requirements")
    with db.begin():
        find_project(db, project_id, lock=True)
        sources = active_sources(db, project_id)
        inputs = versions(sources)
        references = {section["id"]: section["text"] for source in sources if source.kind == "DOCUMENT"
                      for section in source.content.get("sections", [])}
        modified = []
        for update in updates:
            row = get_record(db, project_id, "requirement", update.requirement_id, update.expected_version)
            if module_for(row.payload) != "quality" or row.payload["inputs"] != inputs:
                raise HTTPException(409, "Acceptance evidence has changed")
            prior = {item["id"]: item for item in project_components(row.payload, row.artifact_id)["acceptance_items"]}
            saved = []
            for item in update.items:
                old = prior.get(item.id)
                if not item.criterion.strip() or not update.reviewer.strip():
                    raise HTTPException(422, "Criterion and reviewer cannot be blank")
                if item.review_status == "APPROVED" and not (item.subject.strip() and item.verification.strip()):
                    raise HTTPException(422, "Confirm the object and verification method before approval")
                if item.source_reference and item.source_reference not in references and (
                        not old or old["source_reference"] != item.source_reference):
                    raise HTTPException(422, "Invalid acceptance source reference")
                saved.append({**item.model_dump(), "id": item.id if old else str(uuid4()),
                              "source_text": references.get(item.source_reference, old["source_text"] if old else ""),
                              "origin": old["origin"] if old else "HUMAN_SUPPLEMENT"})
            if len({item["id"] for item in saved}) != len(saved):
                raise HTTPException(422, "Duplicate checklist IDs")
            statuses = {item["review_status"] for item in saved}
            status = ("REJECTED" if not statuses or statuses == {"REJECTED"} else
                      "APPROVED" if statuses <= {"APPROVED", "REJECTED"} else
                      "NEEDS_CLARIFICATION" if "NEEDS_CLARIFICATION" in statuses else "PENDING_REVIEW")
            detail = {**(row.payload.get("detail") or {}), "quality_checks": saved}
            modified.append(append(db, project_id, "requirement", {
                **row.payload, "detail": detail, "human_detail": detail, "reviewer": update.reviewer, "review_status": status,
            }, row))
    return modified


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
            changes = review.model_dump(exclude_unset=True, exclude_none=True,
                                        exclude={"requirement_id", "expected_version", "decision", "question_id"})
            payload = {**row.payload, **changes, "review_status": review.decision}
            if review.decision == "APPROVED":
                checks = (payload.get("detail") or {}).get("quality_checks")
                if checks and any(item["review_status"] not in {"APPROVED", "REJECTED"} for item in checks):
                    raise HTTPException(409, "Review the acceptance checklist items first")
                explicit_tables = (payload.get("detail") or {}).get("target_tables", [])
                if explicit_tables and any(table["review_status"] != "APPROVED" for table in explicit_tables):
                    raise HTTPException(409, "Approve the target tables and their fields first")
                payload["business_rule"] = payload.get("business_rule") or payload["ai_interpretation"]
                payload["human_interpretation"] = payload.get("human_interpretation") or payload["ai_interpretation"] or payload["business_rule"]
            if review.detail is not None:
                payload["human_detail"] = changes["detail"]
            if review.decision == "NEEDS_CLARIFICATION" and review.question_id:
                question = get_record(db, project_id, "question", review.question_id)
                if question.payload["resolution_status"] != "OPEN":
                    raise HTTPException(409, "Choose an open clarification")
                links = linked_ids(question.payload) | {str(row.artifact_id)}
                if links != linked_ids(question.payload):
                    append(db, project_id, "question", {**question.payload, "requirement_ids": sorted(links)}, question)
                    db.flush()
            elif review.decision == "NEEDS_CLARIFICATION" and review.notes.strip():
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
        requested = get_record(db, project_id, "question", artifact_id, resolution.expected_version)
        match = next(((group, members) for group, members in classified_questions(db, project_id)
                              if any(row.artifact_id == requested.artifact_id for row in members)), None)
        if match is None:
            raise HTTPException(409, "Clarification is no longer active")
        group, members = match
        if group.payload["resolution_status"] == "SUPERSEDED":
            raise HTTPException(409, "This metadata clarification was superseded")
        prior_answer = [row.payload.get("answer", "") for row in members]
        if all(answer == resolution.answer and row.payload["resolution_status"] == resolution.disposition
               for answer, row in zip(prior_answer, members)):
            return group
        updated = None
        for row in members:
            result = append(db, project_id, "question", {
                **row.payload, "answer": resolution.answer, "owner": resolution.owner,
                "resolution_status": resolution.disposition,
            }, row)
            if row.artifact_id == artifact_id:
                updated = result
        for identifier in group.payload["requirement_ids"]:
            requirement = get_record(db, project_id, "requirement", UUID(identifier))
            payload = requirement.payload
            history = dict(payload.get("clarification_answers", {}))
            history[str(group.artifact_id)] = resolution.answer
            status = "PENDING_REVIEW" if payload["review_status"] == "APPROVED" else payload["review_status"]
            append(db, project_id, "requirement", {**payload, "clarification_answers": history,
                                                  "review_status": status}, requirement)
    return updated


def unapplied_proposals(db, project_id):
    return [run for run in latest(db, project_id, "run") if run.payload["state"] == "PROPOSAL_READY"]


def readiness_issues(db, project_id, requirements):
    inputs, metadata = current_metadata(db, project_id)
    if not requirements:
        return ["No analysis to confirm"]
    questions = [row.payload for row, _ in classified_questions(db, project_id)]
    tables = [table for row in requirements for table in target_tables(row.payload, row.artifact_id) if table["name"]]
    shared = {rule for row in requirements for rule in (row.payload.get("detail") or {}).get("common_rules", {})}
    issues = table_errors(tables, tables, shared)
    projected_sources = [{"name": table["name"], "database": None,
                          "columns": [{"name": field["target"]} for field in table["mappings"]]} for table in tables]
    for row in requirements:
        p = row.payload
        if deferred_technical(p):
            continue
        if p["inputs"] != inputs:
            issues.append(f"{p['title']}: source evidence has changed")
            continue
        absent, _ = source_issues({"source_tables": p.get("source_tables", [])}, metadata + projected_sources)
        if absent:
            issues.append(f"{p['title']}: missing source tables ({', '.join(absent)})")
        related = [question for question in questions if str(row.artifact_id) in question["requirement_ids"]]
        if (p.get("evidence_status") == "CONFLICTING" and p.get("decision_type") != "TECHNICAL"
                and not any(question["resolution_status"] in {"RESOLVED", "REMOVED"} for question in related)
                and p["review_status"] != "APPROVED"):
            issues.append(f"{p['title']}: resolve the conflicting rule")
    for table in tables:
        if not table["mappings"]:
            issues.append(f"{table['name']}: add at least one target field")
        for field in table["mappings"]:
            missing, ambiguous = source_issues({"source_columns": field["sources"]}, metadata + projected_sources)
            if missing or ambiguous or (field.get("source_type") in {"DIRECT","LOOKUP"} and not field["sources"]):
                issues.append(f"{table['name']}.{field['target']}: confirm source fields")
    return list(dict.fromkeys(issues))


class ProposalDecision(BaseModel):
    reviewer: str = Field(default="Local reviewer", min_length=1, max_length=120)
    action: Literal["APPLY", "DISMISS"]


@router.post("/run/{artifact_id}/proposal", response_model=ArtifactRead)
def decide_proposal(project_id: UUID, artifact_id: UUID, body: ProposalDecision, db: Session = Depends(get_session)):
    if not body.reviewer.strip():
        raise HTTPException(422, "Reviewer is required")
    with db.begin():
        find_project(db, project_id, lock=True)
        run = get_record(db, project_id, "run", artifact_id)
        proposal = run.payload.get("proposal")
        if run.payload["state"] != "PROPOSAL_READY" or not proposal:
            raise HTTPException(409, "Analysis proposal is no longer pending")
        if body.action == "APPLY":
            row = get_record(db, project_id, "requirement", UUID(proposal["requirement_id"]), proposal["version"])
            if run.payload.get("plan_id"):
                from .governance import input_matches
                from .models import AIExecutionPlan

                plan = db.get(AIExecutionPlan, UUID(run.payload["plan_id"]))
                if plan is None or not input_matches(db, find_project(db, project_id), plan.payload):
                    raise HTTPException(409, "The proposal's inputs or confirmed decisions changed")
            if run.payload["inputs"] != versions(active_sources(db, project_id)):
                raise HTTPException(409, "Proposal evidence has changed")
            draft = proposal["after"]
            payload = {**row.payload, **draft, "finding": draft, "review_status": "APPROVED",
                       "human_detail": draft.get("detail"), "reviewer": body.reviewer,
                       "document_id": draft["source_reference"].split(":")[0]}
            if run.payload.get("output_language"):
                payload["output_language"] = run.payload["output_language"]
            staged = append(db, project_id, "requirement", payload, row)
            db.flush()
            scope = [candidate for candidate in active_requirements(db, project_id)
                     if candidate.payload["review_status"] != "REJECTED"]
            if staged not in scope:
                raise HTTPException(409, "Requirement is no longer active")
            # Re-open only newly discovered questions on the proposed item.
            previous = {question_key(question.payload["question"]) for question in latest(db, project_id, "question")
                        if str(row.artifact_id) in linked_ids(question.payload)}
            for text in draft.get("open_questions", []):
                key = question_key(text)
                if not key or key in previous:
                    continue
                previous.add(key)
                category = decision_type(draft)
                append(db, project_id, "question", {
                    "requirement_id":str(row.artifact_id), "question":text, "reason":"Scoped analysis update",
                    "business_impact":draft["ai_interpretation"], "risk_level":draft["risk_level"], "decision_type":category,
                    "blocking":category != "TECHNICAL" and draft["evidence_status"] in {"MISSING","CONFLICTING"},
                    "owner":"", "answer":"", "resolution_status":"OPEN",
                })
        updated = append(db, project_id, "run", {**run.payload, "proposal_reviewer":body.reviewer,
                          "state":"PROPOSAL_APPLIED" if body.action == "APPLY" else "PROPOSAL_DISMISSED"}, run)
    return updated


def phase_module_index(rows):
    from .phases import CANONICAL

    index = {module: [] for module in CANONICAL}
    for row in rows:
        module = row["payload"].get("phase_module")
        if module in index:
            index[module].append(row["artifact_id"])
        if module == "target_data_models":
            index["business_rules"].append(row["artifact_id"])
    return index


@router.post("/review-completion", response_model=ArtifactRead, status_code=201)
@router.post("/baselines", response_model=ArtifactRead, status_code=201, deprecated=True)
def lock_baseline(project_id: UUID, approval: BaselineApproval, db: Session = Depends(get_session)):
    with db.begin():
        project = find_project(db, project_id, lock=True)
        sources = active_sources(db, project_id)
        inputs = versions(sources)
        from .phases import check_admission

        phase_versions = check_admission(analysis_stages(project_id, db))
        requirements = active_requirements(db, project_id)
        questions = [row for row, _ in classified_questions(db, project_id)]
        runs = latest(db, project_id, "run")
        if any(run.payload["state"] in {"QUEUED", "ANALYSIS_RUNNING"} for run in runs):
            raise HTTPException(409, "An analysis is in progress")
        if approval.requirement_versions != {row.artifact_id: row.version for row in requirements}:
            raise HTTPException(409, "Requirement versions changed")
        if not approval.overall and (not any(row.payload["review_status"] == "APPROVED" for row in requirements)
                or any(row.payload["review_status"] != "REJECTED" and not deferred_technical(row.payload)
                       and (row.payload["inputs"] != inputs or row.payload["review_status"] != "APPROVED")
                       for row in requirements)):
            raise HTTPException(409, "Review current requirements before locking a baseline")
        if any(row.payload["blocking"] and row.payload["resolution_status"] != "RESOLVED" for row in questions):
            raise HTTPException(409, "Resolve all blocking questions before locking a baseline")
        accepted = [row for row in requirements if row.payload["review_status"] != "REJECTED"] if approval.overall else [
            row for row in requirements if row.payload["review_status"] == "APPROVED"]
        if approval.overall:
            problems = readiness_issues(db, project_id, accepted)
            if problems:
                raise HTTPException(409, problems[:10])
            pending = unapplied_proposals(db, project_id)
            if pending:
                raise HTTPException(409, "Apply or dismiss pending analysis proposals")
        snapshot = lambda rows: [ArtifactRead.model_validate(row).model_dump(mode="json") for row in rows]
        reviewed = {str(row.artifact_id): row.version for row in requirements}
        resolved = snapshot([row for row in questions if row.payload["resolution_status"] in {"RESOLVED", "REMOVED"}])
        deferred = snapshot([row for row in questions if not row.payload["blocking"]
                             and row.payload["resolution_status"] == "OPEN"])
        for previous in latest(db, project_id, "baseline"):
            if (previous.payload.get("stage_versions", {}) == phase_versions and previous.payload.get("reviewed_versions") == reviewed and previous.payload["questions"] == resolved
                    and previous.payload.get("project_version", project.version) == project.version
                    and previous.payload.get("deferred_questions", []) == deferred):
                return previous
        approved = snapshot(accepted)
        if approval.overall:
            for row in approved:
                payload = row["payload"]
                tables = [{**table, "review_status": "APPROVED",
                           "mappings": [{**field, "review_status": "APPROVED"} for field in table["mappings"]]}
                          for table in target_tables(payload, row["artifact_id"]) if table["name"]]
                payload.update(review_status="APPROVED", analysis_status="CONFIRMED")
                if tables:
                    payload["detail"] = {**(payload.get("detail") or {}), "target_tables": tables}
        grouped = specification(approved)
        baseline = append(db, project_id, "baseline", {
            "approver": approval.approver, "state": "BASELINE_LOCKED", "review_completed": True,
            "reviewed_versions": reviewed,
            **({"stage_versions": phase_versions, "analysis_modules": phase_module_index(approved)} if phase_versions else {}),
            "project_version": project.version,
            "run_ids": [str(row.artifact_id) for row in runs if row.payload["state"] == "HUMAN_REVIEW_PENDING"],
            "sources": [{"source_id": str(row.source_id), "version": row.version, "kind": row.kind} for row in sources],
            "requirements": approved,
            "modules": grouped,
            "target_tables": [{**table, "requirement_id": row["artifact_id"], "requirement_version": row["version"]}
                              for row in approved for table in target_tables(row["payload"], row["artifact_id"])],
            "markdown": specification_markdown(project.name, grouped, resolved + deferred),
            "deferred_questions": deferred,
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
    options = payload.model_dump(mode="json", exclude_defaults=True)
    options = {**payload.model_dump(mode="json", exclude={"preview_only"}), **options}
    prior_runs = sorted(latest(db, project_id, "run"), key=lambda row: row.created_at, reverse=True)
    legacy = next((row.payload["request"] for row in prior_runs if row.payload.get("request")
                   and row.payload.get("state") == "HUMAN_REVIEW_PENDING"
                   and not row.payload["request"].get("requirement_id")), {})
    for key in ("business_background", "data_scale", "performance_constraints", "technical_constraints"):
        if not options[key] and legacy.get(key):
            options[key] = legacy[key]
    target = get_record(db, project_id, "requirement", payload.requirement_id) if payload.requirement_id else None
    if payload.preview_only and target is None:
        raise HTTPException(422, "A local proposal requires a target requirement")
    if target and target.payload.get("origin") == "HUMAN_SUPPLEMENT":
        raise HTTPException(409, "Review human supplements directly")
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
               "confirmed_rules": [{"id": str(row.artifact_id), "rule": row.payload["business_rule"],
                                    **({"detail": row.payload["detail"]} if row.payload.get("detail") else {})}
                                   for row in approved],
               "answers": [{"question": row.payload["question"], "answer": row.payload["answer"]}
                           for row in selected_answers]}
    context["source_annotations"] = [
        {"name": row.name, **{key: row.content[key] for key in ("relationships", "change_characteristics", "fictional_sample")
                             if row.content.get(key)}}
        for row in sources if row.kind == "METADATA" and any(row.content.get(key)
            for key in ("relationships", "change_characteristics", "fictional_sample"))
    ]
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
    runs = [row for row in latest(db, project_id, "run") if row.payload.get("operation") != "selection"]
    run = max(runs, key=lambda row: row.created_at, default=None)
    state = "EMPTY"
    if any(source.kind == "DOCUMENT" for source in sources):
        state = "METADATA_READY" if any(source.kind == "METADATA" for source in sources) else "DOCUMENT_IMPORTED"
    if run and run.payload["inputs"] == inputs:
        state = run.payload["state"]
        if state == "HUMAN_REVIEW_PENDING":
            requirements = active_requirements(db, project_id)
            questions = [row for row, _ in classified_questions(db, project_id)]
            if any(question.payload["blocking"] and question.payload["resolution_status"] == "OPEN"
                   for question in questions):
                state = "CLARIFICATION_PENDING"
            elif any(row.payload["review_status"] == "APPROVED" for row in requirements) and all(
                row.payload["review_status"] == "REJECTED" or deferred_technical(row.payload)
                or (row.payload["inputs"] == inputs and row.payload["review_status"] == "APPROVED")
                for row in requirements
            ):
                state = "REQUIREMENT_APPROVED"
    if state not in {"QUEUED", "ANALYSIS_RUNNING", "ANALYSIS_COMPLETED"}:
        try:
            development_input(project_id, db)
        except HTTPException as error:
            if error.status_code != 409:
                raise
        else:
            state = "BASELINE_LOCKED"
    return WorkflowStatus(workflow_id=f"requirements:{project_id}", thread_id=project_id,
                          state=state, analysis_run_id=run.artifact_id if run else None)
