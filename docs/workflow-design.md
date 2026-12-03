# Phase 2 workflow

The workflow status endpoint reports imported documents, ready metadata, queue or analysis state, reviewer and clarification gates, approval and locked baseline. A project keeps one stable workflow and LangGraph thread. Each analysis submission gets a separate run ID. Duplicate submissions with matching inputs and options share the active run.

The API commits queued runs before responding with HTTP 202. An in-process worker polls the PostgreSQL ledger and uses a session-scoped advisory lock per project. LangGraph saves analysis output before interrupting for human review. The worker publishes findings, questions and run events in one application database transaction after checking the pinned source versions again. On restart, the worker reuses saved output for a running job if a matching checkpoint exists. A crash during the remote model request can repeat the provider call. Publication is guarded by the project transaction.

Review updates require expected versions. The approved baseline snapshots requirements, inputs and answers. Once committed, the worker resumes the matching LangGraph interrupt with its baseline ID. A failed analysis can be retried as a new run linked to the failed attempt. Transport retries are limited to two calls per attempt. Checkpoint tables are bootstrapped by the LangGraph PostgreSQL adapter.
