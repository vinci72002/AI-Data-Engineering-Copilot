# Phase 2 acceptance

## Results

- The default backend suite passed 7 tests with two PostgreSQL-only tests skipped. The full suite with a dedicated PostgreSQL database passed 9 tests.
- Verified document imports for PDF, DOCX, Markdown, TXT, HTML and pasted text. Tested rejection paths for oversized files, empty files and PDFs with no extractable text.
- Verified five demo tables through SQLGlot and checked metadata versioning, source citations, missing-field handling, model result validation, bounded timeout retry and malicious document text handling with a deterministic HTTP mock.
- Verified source and requirement history, optimistic review conflicts, clarification gating, preservation of human rules on single-requirement reanalysis and immutable baseline snapshots.
- Built both Compose images and brought all four services up. Applied revisions `0002_sources` and `0003_requirement_artifacts` to the existing PostgreSQL volume. Alembic reported no pending schema changes.
- Used a deterministic analysis fixture with the Docker backend and its actual PostgreSQL checkpoint store. Restarted the backend while awaiting review, submitted the review and clarification resolution, locked the baseline and observed the live worker resume the existing checkpoint.
- Chrome passed the Phase 1 regression in Compose. The Phase 2 browser check imported pasted requirements and DDL, reached METADATA_READY, and showed the provider configuration error as expected.

## Real LLM and evaluation

**BLOCKED.** The running server reported `configured: false`. A provider key and model are required. No real model quality, citation accuracy, precision, recall, ambiguity coverage, human edit count, latency or token measurements were recorded. The candidate evaluation set also requires human approval.

## Limitations

- PDFs must contain extractable text. DOCX, HTML and PDF previews are primarily text; visual layouts and complex tables can lose structure.
- The loopback single-user MVP records reviewer names supplied by the operator. It has project-scoped record access, but no authenticated user identity or project authorization for a shared deployment.
- Bulk retention and external document parser isolation are outside this delivery. PostgreSQL stores uploaded bytes and historical analysis data.
- An interrupted remote model request can repeat after a worker restart. Completed checkpoint output is reused on retry after a crash before business publication.
- Full reanalysis matches findings by source document and normalized title. Changed titles may create a new item; a reviewer can reject superseded items. Single-item reanalysis uses the existing requirement ID.
- Workflow state combines persisted run events with derived review and clarification state. Per-node tracing for every derived transition remains limited.

Phase 3 should consume an approved immutable baseline ID, and remains gated on human approval.
