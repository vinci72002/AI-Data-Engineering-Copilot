# AI Data Engineering Copilot

A data engineering workbench for requirements, human review, design, code and validation. Phase 1 implements persistent project management. The dashboard and project table read directly from PostgreSQL through FastAPI. Users can create, edit and delete projects, change their status, and view revision snapshots. English is the default interface and the language preference is stored in the browser.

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

The [fictional trading report](demo/requirements.md) and [MySQL schema](demo/mysql-schema.sql) are inputs for the Phase 2–5 workflow. For Phase 2, create a project, upload `demo/phase2-requirements.md` under Requirements, and import `demo/mysql-schema.sql` under Database Metadata. Check model configuration in Settings, estimate and confirm AI Analysis, review findings, resolve blocking questions and lock a requirement baseline. Architecture, code generation, SQL execution and downstream traceability are planned. See the [development plan](docs/development-plan.md) for the review checkpoints.

## AI execution cost controls

Open Settings and add the active provider/model's USD prices per million tokens, with a source and a conservative tier. For DeepSeek, obtain the current figures from its pricing documentation and select explicit thinking support only for supported models. Project AI Usage & Cost provides usage totals, CSV and project limits. The default project budget is USD 1.00.

In Requirements → AI Analysis or a selected item under Human Review, choose **Estimate cost**, review the price and reserved amount, then choose **Confirm & Generate**. The preview is local. Confirming a plan can incur provider charges. Use the status indicator in Settings to check that credentials and model configuration have been loaded. See the [AI cost control design](docs/ai-cost-control-design.md) for APIs, limitations and the Phase 3 extension point.
