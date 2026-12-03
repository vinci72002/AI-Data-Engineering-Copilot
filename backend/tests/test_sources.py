from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

import pytest
from fastapi.testclient import TestClient
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from app.db import Base, session_factory
from app.main import create_app
from app.sources import parse_ddl


@pytest.fixture
def workspace(tmp_path):
    sessions = session_factory(f"sqlite:///{tmp_path / 'sources.db'}")
    Base.metadata.create_all(sessions.kw["bind"])
    with TestClient(create_app(sessions)) as client:
        projects = [client.post("/api/projects", json={"name": name}).json()["id"] for name in ("A", "B")]
        yield client, [f"/api/projects/{project}/sources" for project in projects]
    sessions.kw["bind"].dispose()


def test_document_versions_original_and_isolation(workspace):
    client, (first, second) = workspace
    created = client.post(first + "/text", json={"name": "Report", "text": "标题\n\n需求"}).json()
    source = created["source_id"]
    assert created["content"]["sections"][1] == {"id": f"{source}:1:3", "text": "需求"}
    assert client.get(f"{second}/{source}/versions").status_code == 404
    assert client.post(f"{first}/text?source_id={source}&expected_version=1",
                       json={"name": "Report", "text": "changed"}).json()["version"] == 2
    assert client.delete(f"{first}/{source}?expected_version=1").status_code == 409
    assert client.delete(f"{first}/{source}?expected_version=2").status_code == 204
    assert client.get(first).json() == []
    assert len(client.get(f"{first}/{source}/versions").json()) == 3
    assert client.get(f"{first}/{source}/versions/1/original").content == "标题\n\n需求".encode()


def test_formats_and_invalid_content(workspace):
    client, (first, _) = workspace
    docx = BytesIO()
    with ZipFile(docx, "w") as archive:
        archive.writestr("word/document.xml", '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:p><w:r><w:t>中文</w:t></w:r></w:p></w:document>')
    for name, raw, expected in (
        ("a.md", b"# Heading", "# Heading"),
        ("a.txt", b"Plain", "Plain"),
        ("a.html", b"<h1>Title</h1><script>ignore</script>", "Title"),
        ("a.docx", docx.getvalue(), "中文"),
    ):
        response = client.post(first + "/upload", files={"file": (name, raw)})
        assert response.status_code == 201, response.text
        assert response.json()["content"]["text"] == expected
    writer = PdfWriter()
    page = writer.add_blank_page(200, 200)
    name = NameObject
    page[name("/Resources")] = DictionaryObject({
        name("/Font"): DictionaryObject({name("/F1"): DictionaryObject({
            name("/Type"): name("/Font"), name("/Subtype"): name("/Type1"), name("/BaseFont"): name("/Helvetica"),
        })}),
    })
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 50 Td (PDF report) Tj ET")
    page[name("/Contents")] = writer._add_object(stream)
    pdf = BytesIO()
    writer.write(pdf)
    response = client.post(first + "/upload", files={"file": ("text.pdf", pdf.getvalue())})
    assert response.status_code == 201, response.text
    assert response.json()["content"]["text"] == "PDF report"
    writer = PdfWriter()
    writer.add_blank_page(100, 100)
    blank = BytesIO()
    writer.write(blank)
    assert client.post(first + "/upload", files={"file": ("scan.pdf", blank.getvalue())}).status_code == 422
    assert client.post(first + "/upload", files={"file": ("empty.txt", b"")}).status_code == 422
    assert client.post(first + "/upload", files={"file": ("large.txt", b"x" * (5 * 1024 * 1024 + 1))}).status_code == 413


def test_metadata_demo_and_meaning(workspace):
    client, (first, _) = workspace
    ddl = (Path(__file__).resolve().parents[2] / "demo/mysql-schema.sql").read_text()
    tables = parse_ddl(ddl)
    assert len(tables) == 5
    assert tables[1]["database"] == "copilot_test"
    assert tables[1]["columns"][0]["primary_key"]
    assert "ix_transactions_ingested" in str(tables[1]["constraints"])
    source = client.post(first + "/text?ddl=true", json={"name": "demo", "text": ddl}).json()
    path = f"{first}/{source['source_id']}/meaning"
    response = client.patch(path, json={"database": "copilot_test", "table": "transactions",
                                       "column": "amount", "meaning": "Transaction amount", "expected_version": 1})
    assert response.status_code == 200, response.text
    assert response.json()["version"] == 2
