from datetime import datetime, timezone
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from .models import AIConfiguration, Project, ProjectRevision
from .schemas import ProjectCreateRequest, ProjectPatch, ProjectRead, RevisionRead

router = APIRouter(prefix="/api/projects", tags=["Projects"])


def get_session(request: Request):
    with request.app.state.sessions() as session:
        yield session


def find_project(db: Session, project_id: UUID, *, lock: bool = False, include_deleted: bool = False):
    query = select(Project).where(Project.id == project_id)
    if not include_deleted:
        query = query.where(Project.deleted_at.is_(None))
    if lock:
        query = query.with_for_update()
    project = db.scalar(query)
    if project is None:
        raise HTTPException(404, "Project not found")
    return project


def record_revision(db: Session, project: Project, operation: str):
    db.flush()
    db.add(ProjectRevision(
        project_id=project.id,
        version=project.version,
        operation=operation,
        snapshot=ProjectRead.model_validate(project).model_dump(mode="json"),
        created_at=project.updated_at,
    ))


@router.get("", response_model=list[ProjectRead])
def list_projects(db: Session = Depends(get_session)):
    return db.scalars(select(Project).where(Project.deleted_at.is_(None))
                      .order_by(Project.updated_at.desc(), Project.id)).all()


@router.post("", response_model=ProjectRead, status_code=201)
def create_project(payload: ProjectCreateRequest, db: Session = Depends(get_session)):
    now = datetime.now(timezone.utc)
    project = Project(id=uuid4(), version=1, created_at=now, updated_at=now, **payload.model_dump(mode="json", exclude={"ai_budget"}))
    with db.begin():
        db.add(project)
        record_revision(db, project, "CREATE")
        if payload.ai_budget is not None:
            configured = db.get(AIConfiguration, "default_budget")
            budget = {**(configured.payload if configured else {}), "project": str(payload.ai_budget)}
            db.add(AIConfiguration(key=f"budget:{project.id}", payload=budget))
    return project


@router.get("/{project_id}", response_model=ProjectRead)
def read_project(project_id: UUID, db: Session = Depends(get_session)):
    return find_project(db, project_id)


@router.patch("/{project_id}", response_model=ProjectRead)
def update_project(project_id: UUID, payload: ProjectPatch, db: Session = Depends(get_session)):
    with db.begin():
        project = find_project(db, project_id, lock=True)
        changes = {key: value for key, value in payload.model_dump(mode="json", exclude_unset=True).items()
                   if getattr(project, key) != value}
        if changes:
            for key, value in changes.items():
                setattr(project, key, value)
            project.version += 1
            project.updated_at = datetime.now(timezone.utc)
            record_revision(db, project, "UPDATE")
    return project


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: UUID, db: Session = Depends(get_session)):
    with db.begin():
        project = find_project(db, project_id, lock=True)
        project.deleted_at = project.updated_at = datetime.now(timezone.utc)
        project.version += 1
        record_revision(db, project, "DELETE")
    return Response(status_code=204)


@router.get("/{project_id}/revisions", response_model=list[RevisionRead])
def list_revisions(project_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id, include_deleted=True)
    return db.scalars(select(ProjectRevision).where(ProjectRevision.project_id == project_id)
                      .order_by(ProjectRevision.version.desc())).all()
