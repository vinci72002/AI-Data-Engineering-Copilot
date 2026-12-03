# Database design

Phase 1 stores projects with UUID, name, description, status and timestamps. Revisions store immutable JSON snapshots numbered per project, with a unique project/version constraint. Delete is logical, retains history and excludes the project from the workbench. Writes serialize on the project row and commit state and history together.

Planned entities include source documents, requirements with source offsets, review decisions, architecture candidates, technical designs, code assets, test cases, execution runs, per-case results, LLM call metrics and workflow checkpoints. Link immutable artifact versions using typed dependency edges. After an upstream update, propagate STALE through affected dependencies and block approvals for superseded inputs.

The application schema resides in PostgreSQL. MySQL 8 houses disposable execution fixtures and the fictional demo only.

## Phase 2 implementation

`source_versions` stores project-scoped immutable document and DDL versions, original bytes, parsed content and deletion markers. `requirement_artifacts` stores append-only version streams for findings, run events, questions and baselines. The composite keys scope records to their projects and distinguish concurrent versioned updates. The project write lock serializes Phase 2 mutations. LangGraph maintains its own checkpoint tables using the PostgreSQL adapter.

Phase 2.5 adds `ai_execution_plans`, `ai_usage_events` and `ai_configuration`. Plans pin pricing and evidence versions, and reserve project budget while active. Usage events are append-only and keyed by plan, attempt and event type. Configuration records hold price versions and editable budgets.
