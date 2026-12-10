"""Versioned manual development artifacts and dependency gates."""

from datetime import datetime
from io import BytesIO
from pathlib import PurePosixPath
import re
from typing import Annotated, Literal
from uuid import UUID
from zipfile import ZIP_DEFLATED, ZipFile

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy.orm import Session

from .projects import find_project, get_session
from .review import append, development_input, latest, records
from .analysis import OutputLanguage
from .schemas import utc_timestamp
from .selection import DIMENSIONS, LEGACY_GROUPS, Technology, metadata_context, selection_context

router = APIRouter(prefix="/api/projects/{project_id}/development", tags=["Development"])
Stage = Literal["selection", "design", "code", "tests"]
State = Literal["NOT_STARTED", "GENERATING", "PENDING_CONFIRMATION", "CONFIRMED", "GENERATION_FAILED", "STALE"]
STAGES = ("selection", "design", "code", "tests")
UPSTREAM = {"design": "selection", "code": "design", "tests": "design"}
Notes = Annotated[str, Field(max_length=20_000)]


class Content(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Selection(Content):
    stage: Literal["selection"]
    environment: Notes = ""
    stack: Notes = ""
    processing: Notes = ""
    recommendation: Notes = ""
    technology: Technology | None = None


class Design(Content):
    stage: Literal["design"]
    architecture: Notes = ""
    physical_model: Notes = ""
    processing: Notes = ""
    scheduling: Notes = ""
    error_handling: Notes = ""
    deployment: Notes = ""


class CodeFile(Content):
    path: str = Field(min_length=1, max_length=250)
    content: str = Field(max_length=100_000)

    @field_validator("path")
    @classmethod
    def safe_path(cls, value):
        path = PurePosixPath(value)
        if (path.is_absolute() or any(not part or part.endswith((".", " ")) for part in value.split("/"))
                or any(ord(char) < 32 or char in "\\:" for char in value)):
            raise ValueError("Use a relative project path")
        return value


class Code(Content):
    stage: Literal["code"]
    files: list[CodeFile] = Field(default_factory=list, max_length=50)

    @model_validator(mode="after")
    def validate_files(self):
        paths = [file.path for file in self.files]
        if len({path.casefold() for path in paths}) != len(paths):
            raise ValueError("Duplicate file paths")
        folded = {path.casefold() for path in paths}
        if any(str(parent).casefold() in folded for path in paths for parent in PurePosixPath(path).parents):
            raise ValueError("A file path cannot also be a directory")
        if sum(len(file.content.encode()) for file in self.files) > 2_000_000:
            raise ValueError("Project files exceed 2 MB")
        return self


class Tests(Content):
    stage: Literal["tests"]
    scenarios: Notes = ""
    cases: Notes = ""
    fixtures: Notes = ""
    validation_sql: Notes = ""
    acceptance_matrix: Notes = ""


ArtifactContent = Annotated[Selection | Design | Code | Tests, Field(discriminator="stage")]


class Draft(BaseModel):
    expected_version: int = Field(ge=0)
    expected_analysis_version_id: UUID | None = None
    content: ArtifactContent


class Confirmation(BaseModel):
    expected_version: int = Field(ge=1)
    reviewer: str = Field(min_length=1, max_length=120)
    reviewed_reassessment: bool = False


class Revision(BaseModel):
    id: UUID
    version: int
    created_at: datetime
    state: State
    analysis_version_id: UUID
    analysis_version: int
    upstream_id: UUID | None = None
    upstream_version: int | None = None
    reviewer: str | None = None
    output_language: OutputLanguage | None = None
    reassessment_dimensions: list[str] = Field(default_factory=list)
    content: ArtifactContent

    _utc = field_validator("created_at")(utc_timestamp)


class StageView(BaseModel):
    stage: Stage
    state: State
    blocker: Literal["ANALYSIS_REQUIRED", "SELECTION_REQUIRED", "DESIGN_REQUIRED"] | None
    analysis_version_id: UUID | None
    generation_available: bool = False
    revision: Revision | None
    generation_error: str | None = None
    blocker_detail: str | None = None
    inherited_constraints: list[str] = Field(default_factory=list)
    evidence_labels: dict[str, str] = Field(default_factory=dict)
    inherited_environment: dict[str, str] = Field(default_factory=dict)
    confirmed_schedule: list[str] = Field(default_factory=list)
    analysis_version: int | None = None


class SelectionPreview(BaseModel):
    analysis_version_id: UUID
    content: Selection


def serialized(row):
    data = row.payload
    return Revision(id=row.artifact_id, version=row.version, created_at=row.created_at,
                    **{key: value for key, value in data.items() if key != "stage"})


def stage_rows(db, project_id):
    return {row.payload["stage"]: row for row in latest(db, project_id, "development")}


def stage_views(db, project_id):
    find_project(db, project_id)
    blocker_detail = None
    try:
        confirmed = development_input(project_id, db)
    except HTTPException as error:
        if error.status_code != 409:
            raise
        confirmed = None
        if isinstance(error.detail, str) and error.detail.startswith(("请完成", "请审核")):
            blocker_detail = error.detail
    analysis = confirmed["analysis_version_id"] if confirmed else None
    rows = stage_rows(db, project_id)
    selection_run = max((run for run in latest(db, project_id, "run")
                         if run.payload.get("operation") == "selection"
                         and run.payload.get("analysis_version_id") == str(analysis)),
                        key=lambda run: run.created_at, default=None)
    views = {}
    for stage in STAGES:
        row = rows.get(stage)
        parent = views.get(UPSTREAM.get(stage))
        revision = serialized(row) if row else None
        blocker = ("ANALYSIS_REQUIRED" if not analysis else
                   "SELECTION_REQUIRED" if stage == "design" and parent.state != "CONFIRMED" else
                   "DESIGN_REQUIRED" if stage in {"code", "tests"} and parent.state != "CONFIRMED" else None)
        state = revision.state if revision else "NOT_STARTED"
        if revision and (blocker or revision.analysis_version_id != analysis or
                         (parent and (revision.upstream_id, revision.upstream_version) !=
                          (parent.revision.id, parent.revision.version))):
            state = "STALE"
        generation_error = None
        inherited = []
        evidence_labels = {}
        inherited_environment = {}
        schedule = []
        if stage == "selection" and confirmed:
            metadata = metadata_context(db, project_id, confirmed)
            context = selection_context(confirmed, {}, "zh-CN", metadata)
            for item in context["requirements"]:
                inherited.extend(item["constraints"].values())
                inherited.extend(value for key, value in item.get("overview", {}).items()
                                 if key in {"environment", "scale", "performance"})
                if item.get("processing", {}).get("schedule"):
                    schedule.append(item["processing"]["schedule"])
                if item.get("processing", {}).get("timezone"):
                    schedule.append(item["processing"]["timezone"])
                evidence_labels[item["id"]] = item["title"]
            for item in metadata:
                inherited.append(" · ".join(part for part in (item["name"], item["source_type"],
                                                              ", ".join(item["objects"])) if part))
                evidence_labels[item["id"]] = item["name"]
            evidence_labels.update((item["id"], item["name"]) for item in context["targets"] if item.get("id"))
            evidence_labels.update((item["id"], item["question"] + (" → " + item["answer"] if item["answer"] else ""))
                                   for item in context["decisions"])
            source_types = {item["source_type"] for item in metadata if item["source_type"]}
            if len(source_types) == 1:
                source_type = next(iter(source_types))
                inherited_environment["source"] = "MySQL" if source_type == "MYSQL" else source_type
            schedulers = {match.casefold(): match for match in re.findall(
                r"\b(?:DolphinScheduler|Airflow|Dagster|Prefect)\b", " ".join(schedule), flags=re.IGNORECASE)}
            if len(schedulers) == 1:
                inherited_environment["scheduler"] = next(iter(schedulers.values()))
            if selection_run and selection_run.payload.get("selection_version") == (revision.version if revision else 0):
                if selection_run.payload["state"] in {"QUEUED", "ANALYSIS_RUNNING"}:
                    state = "GENERATING"
                elif selection_run.payload["state"] in {"FAILED", "TRUNCATED"}:
                    if not revision:
                        state = "GENERATION_FAILED"
                    generation_error = selection_run.payload.get("error")
        views[stage] = StageView(stage=stage, state=state, blocker=blocker,
                                 analysis_version_id=analysis, revision=revision,
                                 generation_available=stage == "selection" and not blocker,
                                 generation_error=generation_error, blocker_detail=blocker_detail, inherited_constraints=list(dict.fromkeys(inherited)),
                                 evidence_labels=evidence_labels, inherited_environment=inherited_environment,
                                 confirmed_schedule=list(dict.fromkeys(schedule)),
                                 analysis_version=confirmed["version"] if confirmed else None)
    return views


def require_ready(views, stage):
    blocker = views[stage].blocker
    if blocker:
        raise HTTPException(409, views[stage].blocker_detail or blocker)


@router.get("", response_model=list[StageView])
def read_stages(project_id: UUID, db: Session = Depends(get_session)):
    return list(stage_views(db, project_id).values())


@router.get("/selection/preview", response_model=SelectionPreview)
def preview_selection(project_id: UUID, language: Literal["en", "zh"] = "zh", db: Session = Depends(get_session)):
    snapshot = development_input(project_id, db)
    rows = [row["payload"] for row in snapshot["requirements"]]
    details = [row.get("detail") or {} for row in rows]
    tables = [table for table in snapshot.get("target_tables", []) if (table.get("name") or "").strip()]
    decisions = [row["payload"] for row in snapshot.get("questions", [])
                 if row["payload"].get("resolution_status") == "RESOLVED" and row["payload"].get("answer")]

    def label(en, zh):
        return zh if language == "zh" else en

    def lines(values):
        return "\n".join(dict.fromkeys(value for value in values if value))[:20_000]

    sources = sorted({name for row in rows for name in row.get("source_tables", [])})
    overview = [detail.get("overview") or {} for detail in details]
    processing = [detail.get("processing") or {} for detail in details]
    environment = lines([
        *(f"{label('Confirmed environment', '已确认技术环境')} · {item['environment']}"
          for item in overview if item.get("environment")),
        *(f"{label('Scale', '数据规模')} · {item['scale']}" for item in overview if item.get("scale")),
        *(f"{label('Performance', '性能要求')} · {item['performance']}"
          for item in overview if item.get("performance")),
        f"{label('Source objects', '源数据对象')} · {', '.join(sources)}" if sources else "",
        *(f"{label('Target dataset', '目标数据集')} · {table['dataset']}"
          for table in tables if table.get("dataset")),
    ]) or label("Deployment environment and source platform to be confirmed.", "部署环境和源数据平台待确认。")
    stack = lines([
        *(f"{label('Scheduling requirement', '调度要求')} · {item['schedule']}"
          for item in processing if item.get("schedule")),
        label("Candidate · SQL for relational aggregation. Confirm the engine and dialect before design.",
              "建议 · 关系型聚合可采用 SQL，进入技术方案前确认执行引擎与方言。")
        if tables and sources else label("Choose the engine after confirming the data platforms.", "确认数据平台后再选定执行引擎。"),
    ])
    mode = lines([
        *(item.get("processing_mode", "") for item in overview),
        *(value for item in processing for value in item.values()),
    ]) or label("Processing mode and scheduling to be confirmed.", "处理模式与调度待确认。")
    recommendation = lines([
        *(f"{label('Target table', '目标表')} · {table['name']}"
          + (f" · {label('Grain', '粒度')} {table['grain']}" if table.get("grain") else "")
          + (f" · {label('Unique key', '唯一键')} {', '.join(table['unique_key'])}" if table.get("unique_key") else "")
          for table in tables),
        *(f"{label('Confirmed answer', '人工确认')} · {item['question']} → {item['answer']}" for item in decisions),
        *(f"{label('Target rule', '目标表规则')} · {table['name']} / {key} · {value}"
          for table in tables for key, value in (table.get("rules") or {}).items()),
        *(f"{label('Metric', '指标')} · {table['name']}.{field['target']} · "
          + " · ".join(value for value in (field.get("formula"), field.get("filters"),
                                           ", ".join(field.get("rule_ids") or [])) if value)
          for table in tables for field in table.get("mappings", [])
          if field.get("formula") or field.get("filters") or field.get("rule_ids")),
        *(f"{label('Deferred decision', '后续待处理')} · {row['payload']['question']}"
          for row in snapshot.get("deferred_questions", [])),
        label("Reconcile the confirmed answers with any earlier rules before implementing calculations.",
              "实现指标前，核对人工确认内容与原分析规则是否一致。") if decisions else "",
    ])
    return SelectionPreview(analysis_version_id=snapshot["analysis_version_id"], content=Selection(
        stage="selection", environment=environment, stack=stack, processing=mode, recommendation=recommendation,
    ))


@router.put("/{stage}", response_model=Revision)
def save_draft(project_id: UUID, stage: Stage, body: Draft, db: Session = Depends(get_session)):
    if body.content.stage != stage:
        raise HTTPException(422, "Artifact content must match the requested stage")
    with db.begin():
        find_project(db, project_id, lock=True)
        views = stage_views(db, project_id)
        require_ready(views, stage)
        existing = stage_rows(db, project_id).get(stage)
        if body.expected_version != (existing.version if existing else 0):
            raise HTTPException(409, "Development artifact version changed")
        parent = views.get(UPSTREAM.get(stage))
        confirmed = development_input(project_id, db)
        if (body.expected_analysis_version_id is not None
                and body.expected_analysis_version_id != confirmed["analysis_version_id"]):
            raise HTTPException(409, "Confirmed analysis changed. Reload the current version before saving")
        state = "PENDING_CONFIRMATION"
        content = body.content.model_dump()
        affected = set()
        manual_technologies = {}
        if stage == "selection" and existing:
            previous = existing.payload["content"].get("technology") or {}
            current = content.get("technology") or {}
            affected.update(existing.payload.get("reassessment_dimensions", []))
            manual_technologies = dict(existing.payload.get("manual_technologies", {}))
            old = {item["dimension"]: " ".join(item["technology"].casefold().split())
                   for item in previous.get("choices", [])}
            new = {item["dimension"]: " ".join(item["technology"].casefold().split())
                   for item in current.get("choices", [])}
            changed = {key for key in old.keys() | new.keys() if old.get(key, "") != new.get(key, "")}
            if previous.get("route"):
                affected.update(LEGACY_GROUPS.get(key, key) for key in changed)
            for choice in current.get("choices", []):
                key = choice["dimension"]
                if key in changed and key in DIMENSIONS and choice["technology"]:
                    manual_technologies[key] = choice["technology"]
            manual_technologies = {key: val for key, val in manual_technologies.items() if new.get(key)}
            old_environment = {key: val for key, val in previous.get("environment", {}).items() if val}
            new_environment = {key: val for key, val in current.get("environment", {}).items() if val}
            if previous.get("choices") and old_environment != new_environment:
                affected.update(DIMENSIONS)
            if affected:
                state = "STALE"
        data = {"stage":stage, "state":state, "content":content,
                "analysis_version_id":str(confirmed["analysis_version_id"]), "analysis_version":confirmed["version"],
                "upstream_id":str(parent.revision.id) if parent else None,
                "upstream_version":parent.revision.version if parent else None}
        if existing and existing.payload.get("output_language"):
            data["output_language"] = existing.payload["output_language"]
        if affected:
            data["reassessment_dimensions"] = sorted(affected)
        if manual_technologies:
            data["manual_technologies"] = manual_technologies
        if existing and existing.payload == data:
            return serialized(existing)
        saved = append(db, project_id, "development", data, existing)
    return serialized(saved)


@router.post("/{stage}/confirm", response_model=Revision)
def confirm_stage(project_id: UUID, stage: Stage, body: Confirmation, db: Session = Depends(get_session)):
    if not body.reviewer.strip():
        raise HTTPException(422, "Reviewer is required")
    with db.begin():
        find_project(db, project_id, lock=True)
        views = stage_views(db, project_id)
        require_ready(views, stage)
        row = stage_rows(db, project_id).get(stage)
        requires_reassessment = stage == "selection" and row and bool(row.payload.get("reassessment_dimensions"))
        can_review = requires_reassessment and row.payload["analysis_version_id"] == str(views[stage].analysis_version_id)
        if not row or row.version != body.expected_version or (
                views[stage].state != "PENDING_CONFIRMATION" and not (can_review and views[stage].state == "STALE")):
            raise HTTPException(409, "Save a current draft before confirming")
        if requires_reassessment and not body.reviewed_reassessment:
            raise HTTPException(409, "Review the affected choices, route and risks before confirming")
        if stage == "selection" and row.payload["content"].get("technology") is not None:
            selection = Technology.model_validate(row.payload["content"]["technology"])
            if any(issue.blocking and not issue.resolution for issue in selection.issues):
                raise HTTPException(409, "Resolve blocking technology decisions before confirming")
            if not selection.route or not any(choice.state != "NOT_APPLICABLE" and choice.technology for choice in selection.choices):
                raise HTTPException(422, "Add a recommendation and a processing route")
            snapshot = development_input(project_id, db)
            targets = {table["name"] for table in snapshot.get("target_tables", []) if table["name"].strip()}
            active_dimensions = {LEGACY_GROUPS.get(choice.dimension, choice.dimension) for choice in selection.choices
                                 if choice.state != "NOT_APPLICABLE"}
            for step in selection.route:
                if set(step.targets) - targets:
                    raise HTTPException(422, "Processing route refers to a target outside the confirmed requirements")
                if {LEGACY_GROUPS.get(key, key) for key in step.dimensions} - active_dimensions:
                    raise HTTPException(422, "Processing route refers to a missing or inapplicable selection dimension")
        if not any(value.strip() if isinstance(value, str) else bool(value)
                   for key, value in row.payload["content"].items() if key != "stage"):
            raise HTTPException(422, "Add artifact content before confirming")
        confirmed = append(db, project_id, "development",
                           {**row.payload, "state":"CONFIRMED", "reviewer":body.reviewer.strip(),
                            **({"reassessment_dimensions": []} if requires_reassessment else {})}, row)
    return serialized(confirmed)


@router.get("/{stage}/versions", response_model=list[Revision])
def stage_history(project_id: UUID, stage: Stage, db: Session = Depends(get_session)):
    find_project(db, project_id)
    current = stage_rows(db, project_id).get(stage)
    if current is None:
        return []
    return [serialized(row) for row in db.scalars(records(db, project_id, "development", current.artifact_id))]


@router.get("/code/versions/{version}/archive")
def code_archive(project_id: UUID, version: int, db: Session = Depends(get_session)):
    history = stage_history(project_id, "code", db)
    revision = next((item for item in history if item.version == version), None)
    if revision is None:
        raise HTTPException(404, "Code revision not found")
    archive = BytesIO()
    with ZipFile(archive, "w", compression=ZIP_DEFLATED) as output:
        for file in revision.content.files:
            output.writestr(file.path, file.content)
    return Response(archive.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition":f'attachment; filename="project-code-v{version}.zip"'})


@router.post("/{stage}/generate")
def generation_gate(project_id: UUID, stage: Stage, db: Session = Depends(get_session)):
    require_ready(stage_views(db, project_id), stage)
    if stage == "selection":
        raise HTTPException(428, "Create and confirm a technology selection execution plan first")
    raise HTTPException(501, "AI generation is not enabled in Phase 3.0")
