# AI Data Engineering Copilot

A data engineering workbench for requirements, human review, design, code and validation. Phase 1 implements persistent project management. The dashboard and project table read directly from PostgreSQL through FastAPI. Users can create, edit and delete projects, change their status, and view revision snapshots. The interface currently defaults to zh-CN. English UI resources remain in the code for future use. Generated content has one authoritative version and new AI revisions record their output language. The AI preflight accepts an optional `output_language` (`zh-CN` by default, `en-US` available for future use). A future translation cache can key derived views by artifact ID, revision and target language, leaving the original and its review status authoritative.

## Start with Docker Compose

Requirements are Docker Engine or Docker Desktop with Compose v2. From the repository root:

```sh
cp .env.example .env
docker compose up --build --wait
```

- Workbench at http://localhost:5173
- Swagger at http://localhost:8000/docs
- API readiness at http://localhost:8000/api/health

The API applies Alembic migrations at container startup. PostgreSQL persists in the named volume. MySQL 8.4 starts on a separate private network and initializes the fictional fixture schema. The Phase 1 API has no access to MySQL. The default credentials are for local development. Keep this single-user MVP on loopback and keep `.env` out of source control. Set the server-side OpenAI-compatible Base URL, model, key, timeout and token budget using the values documented in `.env.example`. A configured model must support chat completions with JSON responses.

## Run locally

Use Python 3.12, Node.js 22 and a PostgreSQL server. Set `DATABASE_URL` to a PostgreSQL SQLAlchemy URL if your server differs from the local default `postgresql+psycopg://copilot:copilot_local@localhost:5432/copilot`.

```sh
python3.12 -m venv .venv
source .venv/bin/activate
pip install -r backend/requirements-test.txt
cd backend
alembic upgrade head
uvicorn app.main:app
```

In a second terminal:

```sh
cd frontend
npm ci
npm run dev
```

The Vite server proxies `/api` to port 8000. Set `API_PROXY_TARGET` in the environment to select another local API address.

## Verify

From the repository root, with test dependencies and frontend packages installed:

```sh
(cd backend && ../.venv/bin/python -m pytest)
(cd frontend && npm run build)
```

To also verify PostgreSQL migrations and concurrent updates, set `COPILOT_TEST_POSTGRES_URL` to a dedicated, empty, disposable PostgreSQL database. Integration tests remove project rows from that database during cleanup.

## Demo and roadmap

The [fictional trading report](demo/requirements.md) and [MySQL schema](demo/mysql-schema.sql) are inputs for the Phase 2–5 workflow. For Phase 2, create a project, upload `demo/phase2-requirements.md` under Requirement Input → Business Requirements, and import `demo/mysql-schema.sql` under Data Source Definition. Check model configuration in Settings, estimate and confirm AI Analysis, review findings, resolve blocking questions and confirm the analysis as a whole in Human Review. See the [development plan](docs/development-plan.md) for the review checkpoints.

## AI execution cost controls

Open Settings and add the active provider/model's USD prices per million tokens, with a source and a conservative tier. For DeepSeek, obtain the current figures from its pricing documentation and select explicit thinking support only for supported models. Project AI Usage & Cost provides usage totals, CSV and project limits. The default project budget is USD 1.00.

In AI Analysis or a selected item under Human Review, choose **Estimate cost**, review the price and reserved amount, then choose **Confirm & Generate**. The preview is local. Confirming a plan can incur provider charges. Use the status indicator in Settings to check that credentials and model configuration have been loaded. See the [AI cost control design](docs/ai-cost-control-design.md) for APIs, limitations and the Phase 3 extension point.


## Phase 3.0 development workbench

Open Technology Selection, Technical Design, Code Generation or Test Plan Generation in the Design and Development navigation group. These pages offer manual drafts and version history. Confirm the analysis in Human Review, confirm a technology selection, and then confirm a technical design to unlock the code and test planning editors. Each draft records its confirmed analysis snapshot and upstream revision. Saving against changed inputs makes downstream artifacts require an update while preserving prior versions.

Use the code page to edit a local project file tree and export a saved revision as ZIP. The test planning page stores planned scenarios, cases, data, validation SQL text and an acceptance matrix. See the [development workbench design](docs/phase3-design.md).

## Phase 3.1 technology selection

Open **Technology Selection** after confirming the requirements. Inherited constraints appear alongside editable environment facts. Save any environment changes, then use **Estimate cost** and **Confirm & Generate** to create a structured recommendation. Review the stack and route, record decisions for blocking questions, save and confirm the revision to unlock Technical Design. Selection uses the project budget and usage ledger. Technical design, code and test plan generation remain manual at this stage.
