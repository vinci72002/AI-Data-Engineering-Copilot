# Phase 3.0 development workbench

Four project-scoped pages consume the version returned by the Phase 2.6 development-input gate. Technology selection feeds technical design. A confirmed technical design feeds code and test planning independently. Drafts and confirmations reuse the existing append-only artifact table and serialize on the project lock. A new revision pins the input snapshot and exact upstream revision. Current state is derived from those pins. Superseded work is readable in history and remains exportable.

The development API offers status, manual drafts, explicit confirmation, revision history and code ZIP export. Generation first checks the same dependencies and is unavailable in Phase 3.0. Future model tasks must use the existing preflight, budget reservation, gateway, workflow checkpoint and usage ledger. No model task, code execution or SQL execution is introduced here.

## Phase 3.0 acceptance

- The dedicated PostgreSQL test run passed 26 tests with zero failures or skips. Coverage includes the Phase 2.6 decision and proposal workflow, existing budget and checkpoint tests, and the new development dependency and revision regression. The development API unit test uses temporary SQLite; the Chrome acceptance exercised the live Compose application backed by PostgreSQL.
- Docker Compose build and startup completed with all four services running. Alembic reported no new upgrade operations. The existing PostgreSQL volume and schema were reused.
- Chrome verified grouped navigation, all four development pages, prerequisite notices, technology and design confirmation, draft code and test-plan saves, ZIP export and preservation of the code version after upstream changes.
- Chrome regression verified the existing Phase 2.6 decision page and editor as well as project create, edit, history, delete and language persistence. Provider attempt counts were unchanged.
- Generation remains unavailable in this release. The code editor is a plain-text editor, and test-plan SQL is stored as text. Stage-specific generation, advanced editing, SQL execution and Phase 3.1 acceptance remain future work.

## Technology selection draft preparation

The technology selection page can prefill an editable draft from the current confirmed analysis snapshot. It includes confirmed technical constraints, source objects, named target tables and keys, processing and scheduling rules, metric definitions, human answers and deferred decisions. Human answers and earlier analysis rules are displayed with their origins so the operator can reconcile them before implementation. Preparing a draft makes no provider request and writes no revision. Saving pins the confirmed snapshot and rejects stale input. Technology selection still requires explicit confirmation before downstream design.

## Phase 3.1 governed technology selection

The current confirmed requirement snapshot and saved environment feed one dedicated `technology-selection-v2` prompt. Its compact input includes structured constraints, named target tables, relevant metric filters and rule references, resolved and deferred decisions, and pinned source metadata without raw DDL or samples. The typed output includes nine selection dimensions, a high-level route, alternatives and technical issues. Evidence references are checked against the input and displayed by source label. Model output cannot set environment facts or human resolutions.

The existing preflight endpoint accepts `operation: "selection"`, an optional expected `selection_version`, and `language: "en" | "zh"`. The plan pins the confirmed requirement snapshot and the selection revision. Confirmation reserves the existing stage/project budget. The existing worker uses a separate selection checkpoint thread, validates the response locally and publishes an editable draft together with the run history and usage settlement. Cache entries identify the snapshot, environment, prompt, schema, model and execution settings. An older plan cannot publish over an edited draft. This work needs no Alembic migration.

Saved environment changes invalidate the current selection when an earlier recommendation needs review, and downstream artifacts become stale. The selection confirmation endpoint checks for a viable recommendation, a route and unresolved blocking decisions. The confirmed artifact holds structured decisions for future design while preserving Phase 3.0 text and historical revisions.

### Phase 3.1 acceptance

- The full backend suite passed 29 tests against an isolated PostgreSQL fixture database, with no skipped tests. The selection regression uses a mock provider and covers the budget and snapshot gates, usage settlement, blocking decisions, version history and downstream invalidation.
- The frontend type check, Docker image build and Compose startup passed. Chrome opened the existing transaction report project and verified inherited requirements, editable selection UI and live preflight. It also verified the save and confirmation interaction with a simulated blocking decision. The project usage ledger showed no additional provider attempts.


## Technology selection page refinement

The selection workspace presents a three-section document with a linked confirmed requirement snapshot. Five rows summarize the technology stack, with separate recommendation and rationale. Legacy nine-dimension revisions are grouped when displayed, and their individual choices remain editable in a drawer. The route is rendered locally as a vertical flow. The confirmation footer offers a compact resolution drawer when blocking decisions remain. Recommendation summaries and alternatives remain stored with their evidence in versioned records.

New generation uses `technology-selection-v4` and a five-dimension output schema. It adds a recommendation summary, route labels and pending states. Existing revisions remain readable without migration. The existing preflight, ledger, confirmation gates and downstream version checks still apply.

### Technology selection prompt v5

The prompt now asks the model to classify workload, check end-to-end component compatibility, identify benchmark checks, and carry open decisions through dependent route steps. Output dimensions, schema, context, evidence validation and versioned artifacts retain their existing contracts.

The same confirmed transaction-report snapshot and saved environment produced 3,053 versus 2,475 prompt bytes for v4 and v5. The existing preflight input heuristic estimated 3,902 versus 3,709 tokens including schema and context. These figures are offline estimates. Output token use and provider behavior were not measured. Current fields guide design but do not encode connector configuration, runtime versions, or benchmark results for direct code generation.

### Inline technology selection review

Technology choices can be edited across dimensions and saved together. Candidates come from saved recommendations, alternatives and environment values. Choice state follows edits and supporting rationale remains readable on demand. Technology or environment changes record affected dimensions in the existing revision payload and flag related route steps. The footer offers a governed reassessment or a single manual compatibility, route and risk review. Confirmation checks unresolved blockers and verifies route references against the selection and confirmed targets. This structural check complements engineering review of real component compatibility.
