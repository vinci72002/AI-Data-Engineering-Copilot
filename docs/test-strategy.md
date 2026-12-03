# Test strategy

Phase 1 uses Pytest against a temporary SQLite database for fast API regression tests and optionally PostgreSQL for dialect integration. Cover CRUD, validation, status, version snapshots, deletion retention and concurrent PostgreSQL updates. Verify Alembic independently, build TypeScript and smoke-test the frontend, API and database through their running entry points.

Later test review gates, checkpoint resume, bounded retries, traceability propagation, safe SQL validation and MySQL execution. Reconcile expected rows using manually confirmed fixtures for duplicates, refunds, midnight boundaries, corrections and reruns. Test performance tiers using 10,000, 100,000 and 1,000,000 rows. Use deterministic test doubles only for automated unit tests and verify the demo separately using a real LLM.

## Phase 2 implementation

Backend tests exercise source imports, demo DDL extraction, model schema and evidence validation, retries, optimistic review conflicts, clarification gates and immutable baseline snapshots. Model calls are mocked in the automated suite. The PostgreSQL checkpoint adapter requires an independent restart check. Record actual runs and limitations in the Phase 2 acceptance report.

Phase 2.5 uses HTTP mocks to check preflight, authorization, provider thinking parameters, usage detail, truncation, cache reuse and restart behavior. PostgreSQL covers concurrent confirmation against the same budget. Real provider comparisons require explicit approval for each plan.
