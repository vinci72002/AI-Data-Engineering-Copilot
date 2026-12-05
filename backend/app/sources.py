from datetime import datetime, timezone
from io import BytesIO
from pathlib import PurePath
from uuid import UUID, uuid4
from zipfile import ZipFile

import sqlglot
from bs4 import BeautifulSoup
from defusedxml.ElementTree import fromstring
from fastapi import APIRouter, Depends, HTTPException, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, field_validator
from pypdf import PdfReader
from sqlalchemy import select
from sqlalchemy.orm import Session, defer
from sqlglot import exp

from .models import SourceVersion
from .projects import find_project, get_session
from .schemas import utc_timestamp

router = APIRouter(prefix="/api/projects/{project_id}/sources", tags=["Phase 2 Sources"])
MAX_BYTES = 5 * 1024 * 1024
MAX_TEXT = 250_000
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


class Paste(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=MAX_TEXT)


class SourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    source_id: UUID
    version: int
    name: str
    kind: str
    deleted: bool
    size: int
    content: dict
    created_at: datetime

    _utc = field_validator("created_at")(utc_timestamp)


def extract(extension: str, raw: bytes) -> str:
    if extension == ".pdf":
        reader = PdfReader(BytesIO(raw))
        if len(reader.pages) > 100:
            raise ValueError("PDF page limit is 100")
        pages = []
        for page in reader.pages:
            pages.append(page.extract_text() or "")
        return "\n\n".join(pages)
    if extension == ".docx":
        with ZipFile(BytesIO(raw)) as archive:
            entry = archive.getinfo("word/document.xml")
            if entry.file_size > MAX_BYTES:
                raise ValueError("DOCX content exceeds parsing limit")
            root = fromstring(archive.read(entry))
        return "\n\n".join("".join(node.text or "" for node in paragraph.iter(WORD + "t"))
                           for paragraph in root.iter(WORD + "p"))
    text = raw.decode("utf-8-sig")
    if extension == ".html":
        soup = BeautifulSoup(text, "html.parser")
        for element in soup(["script", "style", "template"]):
            element.decompose()
        return soup.get_text("\n", strip=True)
    return text


def parse_ddl(text: str) -> list[dict]:
    tables = []
    database = None
    for statement in sqlglot.parse(text, read="mysql"):
        if isinstance(statement, exp.Use):
            database = statement.this.name
            continue
        if not isinstance(statement, exp.Create) or statement.kind != "TABLE":
            continue
        schema = statement.this
        if not isinstance(schema, exp.Schema):
            continue
        columns = []
        constraints = []
        for item in schema.expressions:
            if not isinstance(item, exp.ColumnDef):
                constraints.append(item.sql(dialect="mysql"))
                continue
            attributes = {type(constraint.kind).__name__: constraint.kind for constraint in item.constraints}
            default = attributes.get("DefaultColumnConstraint")
            comment = attributes.get("CommentColumnConstraint")
            primary = "PrimaryKeyColumnConstraint" in attributes
            columns.append({"name": item.name, "type": item.kind.sql(dialect="mysql"),
                            "nullable": not primary and "NotNullColumnConstraint" not in attributes,
                            "primary_key": primary, "unique": "UniqueColumnConstraint" in attributes,
                            "default": default.this.sql(dialect="mysql") if default else None,
                            "comment": comment.this.name if comment else None, "meaning": ""})
        for item in schema.find_all(exp.PrimaryKey):
            for column in columns:
                if any(field.name == column["name"] for field in item.expressions):
                    column.update(primary_key=True, nullable=False)
        properties = statement.args.get("properties")
        comment = properties.find(exp.SchemaCommentProperty) if properties else None
        tables.append({"database": schema.this.db or database, "name": schema.this.name, "columns": columns,
                       "constraints": constraints, "comment": comment.this.name if comment else None})
    if not tables:
        raise ValueError("DDL must define at least one table")
    return tables


def store(db, project_id, name, extension, raw, source_id=None, expected=None):
    if not raw:
        raise HTTPException(422, "Empty input")
    if len(raw) > MAX_BYTES:
        raise HTTPException(413, "Maximum upload size is 5 MiB")
    try:
        parsed = extract(extension, raw).strip()
        if not parsed:
            raise ValueError("No extractable text. Scanned PDFs require OCR before upload.")
        if len(parsed) > MAX_TEXT:
            raise ValueError("Extracted text exceeds 250,000 characters")
        content = {"text": parsed}
        if extension == ".sql":
            content["tables"] = parse_ddl(parsed)
    except ValueError as error:
        detail = str(error) if type(error) is ValueError else "Unable to decode input as UTF-8"
        raise HTTPException(422, detail) from None
    except Exception:
        raise HTTPException(422, "Unable to parse source file") from None
    with db.begin():
        find_project(db, project_id, lock=True)
        previous = current(db, project_id, source_id) if source_id else None
        if previous and previous.version != expected:
            raise HTTPException(409, "Source version changed")
        kind = "METADATA" if extension == ".sql" else "DOCUMENT"
        if previous and (previous.kind != kind or previous.deleted):
            raise HTTPException(409, "Cannot replace this source")
        version = previous.version + 1 if previous else 1
        source_id = source_id or uuid4()
        if kind == "DOCUMENT":
            content["sections"] = [{"id": f"{source_id}:{version}:{index}", "text": line}
                                   for index, line in enumerate(parsed.splitlines(), 1) if line.strip()]
        record = SourceVersion(project_id=project_id, source_id=source_id, version=version,
                               name=name, kind=kind, size=len(raw), content=content, original=raw,
                               created_at=datetime.now(timezone.utc), deleted=False)
        db.add(record)
    return record


def source_query(project_id):
    return select(SourceVersion).where(SourceVersion.project_id == project_id).options(defer(SourceVersion.original))


def current(db, project_id, source_id):
    record = db.scalar(source_query(project_id).where(SourceVersion.source_id == source_id)
                       .order_by(SourceVersion.version.desc()).limit(1))
    if record is None:
        raise HTTPException(404, "Source not found")
    return record


def active_sources(db, project_id):
    latest = {}
    for record in db.scalars(source_query(project_id).order_by(SourceVersion.version.desc())):
        latest.setdefault(record.source_id, record)
    return [record for record in latest.values() if not record.deleted]


@router.get("", response_model=list[SourceRead])
def list_sources(project_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id)
    return active_sources(db, project_id)


@router.post("/text", response_model=SourceRead, status_code=201)
def paste_source(project_id: UUID, payload: Paste, ddl: bool = False, source_id: UUID | None = None,
                 expected_version: int | None = None, db: Session = Depends(get_session)):
    return store(db, project_id, payload.name, ".sql" if ddl else ".txt", payload.text.encode(),
                 source_id, expected_version)


@router.post("/upload", response_model=SourceRead, status_code=201)
def upload_source(project_id: UUID, file: UploadFile, source_id: UUID | None = None,
                  expected_version: int | None = None, db: Session = Depends(get_session)):
    name = PurePath((file.filename or "").replace("\\", "/")).name
    extension = PurePath(name).suffix.lower()
    if extension not in {".pdf", ".docx", ".md", ".txt", ".html", ".sql"} or len(name) > 200:
        raise HTTPException(415, "Unsupported file name or format")
    return store(db, project_id, name, extension, file.file.read(MAX_BYTES + 1), source_id, expected_version)


@router.get("/{source_id}/versions", response_model=list[SourceRead])
def source_history(project_id: UUID, source_id: UUID, db: Session = Depends(get_session)):
    find_project(db, project_id)
    current(db, project_id, source_id)
    return db.scalars(source_query(project_id).where(SourceVersion.source_id == source_id)
                      .order_by(SourceVersion.version.desc())).all()


@router.get("/{source_id}/versions/{version}/original")
def download_source(project_id: UUID, source_id: UUID, version: int, db: Session = Depends(get_session)):
    find_project(db, project_id)
    record = db.get(SourceVersion, (project_id, source_id, version))
    if record is None or record.deleted:
        raise HTTPException(404, "Source version not found")
    return Response(record.original, media_type="application/octet-stream",
                    headers={"Content-Disposition": "attachment", "X-Content-Type-Options": "nosniff"})


@router.delete("/{source_id}", status_code=204)
def delete_source(project_id: UUID, source_id: UUID, expected_version: int, db: Session = Depends(get_session)):
    with db.begin():
        find_project(db, project_id, lock=True)
        record = current(db, project_id, source_id)
        if record.deleted or record.version != expected_version:
            raise HTTPException(409, "Source version changed")
        db.add(SourceVersion(project_id=project_id, source_id=source_id, version=record.version + 1,
                             name=record.name, kind=record.kind, size=0, content={}, original=b"",
                             created_at=datetime.now(timezone.utc), deleted=True))


class ColumnMeaning(BaseModel):
    database: str | None = None
    table: str | None = None
    column: str | None = None
    meaning: str = Field(default="", max_length=4000)
    enum_values: list[str] = Field(default_factory=list, max_length=150)
    relationships: str = Field(default="", max_length=8000)
    change_characteristics: str = Field(default="", max_length=8000)
    sample: str = Field(default="", max_length=15000)
    expected_version: int = Field(ge=1)


@router.patch("/{source_id}/meaning", response_model=SourceRead)
def edit_meaning(project_id: UUID, source_id: UUID, payload: ColumnMeaning,
                 db: Session = Depends(get_session)):
    from copy import deepcopy

    with db.begin():
        find_project(db, project_id, lock=True)
        source = current(db, project_id, source_id)
        if source.deleted or source.kind != "METADATA":
            raise HTTPException(404, "Active metadata source not found")
        if source.version != payload.expected_version:
            raise HTTPException(409, "Source version changed")
        content = deepcopy(source.content)
        if payload.table is None and payload.column is None:
            content.update(source_type="MYSQL", relationships=payload.relationships,
                           change_characteristics=payload.change_characteristics, fictional_sample=payload.sample)
        else:
            matches = [column for table in content["tables"]
                       if table["name"] == payload.table and table["database"] == payload.database
                       for column in table["columns"] if column["name"] == payload.column]
            if len(matches) != 1:
                raise HTTPException(422, "Expected one matching metadata column")
            matches[0]["meaning"] = payload.meaning
            if "enum_values" in payload.model_fields_set:
                matches[0]["enum_values"] = payload.enum_values
        updated = SourceVersion(project_id=project_id, source_id=source_id, version=source.version + 1,
                                name=source.name, kind=source.kind, size=source.size, content=content,
                                original=source.original, created_at=datetime.now(timezone.utc), deleted=False)
        db.add(updated)
    return updated
