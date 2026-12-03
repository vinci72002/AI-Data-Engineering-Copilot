# Phase 2 design

Phase 1 project status tracks project management. Phase 2 workflow state is independent of it. The Phase 1 description field is free-form project context. Requirements are imported as separate project-scoped sources.

The Phase 1 roadmap described checkpoints by run ID. Phase 2 requires a stable thread per project and separate analysis run IDs. The application PostgreSQL database stores versioned evidence. The isolated MySQL instance remains a fixture database. DDL ingestion parses source text without executing it.
