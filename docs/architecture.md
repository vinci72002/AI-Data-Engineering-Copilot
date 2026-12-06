# Architecture

React, TypeScript, Vite and Ant Design provide the workbench. FastAPI exposes JSON endpoints and OpenAPI. SQLAlchemy and Alembic manage PostgreSQL. Compose hosts the frontend, API, PostgreSQL and a separate MySQL 8 fixture database.

Phase 1 uses one API process and explicit database transactions. In Phase 2, a LangGraph workflow keyed by project run ID persists checkpoints in PostgreSQL. Separate Pydantic outputs and prompts govern each stage. Human interrupts capture decisions and revisions. Bound retries and graph depth. Record latency, token counts, stage errors and prompt versions. Use real OpenAI-compatible endpoints configured on the server.

Later use Monaco for code and Mermaid for diagrams. Isolate generated SQL in fresh disposable schemas using restricted credentials, a statement allowlist, timeouts and container limits. Keep arbitrary Python and orchestration assets export-only until an isolated runtime exists.

## Phase 2 implementation

The API process hosts an analysis worker backed by a durable PostgreSQL run ledger. It holds a project-specific advisory lock during execution and uses a separate PostgreSQL connection for LangGraph checkpoints. Model output is schema-checked and cross-checked against versioned document excerpts and DDL metadata before publication. The worker receives no model-defined tools.


## Phase 3.0 development foundation

The development routes reuse project locking and the append-only requirement artifact store for manual downstream drafts and confirmations. Each revision pins the confirmed analysis and, where required, a confirmed upstream development revision. The API computes stale status as dependencies change. See the [development workbench design](phase3-design.md).
