# Phase 2.6 acceptance report

## Delivered

- The AI analysis and human review tabs share seven-module navigation, source catalog and join tables, Mermaid logical flows, target mapping and metric tables, processing rules, acceptance criteria, and risk records. The advanced view retains structured payloads and historical differences.
- The canonical prompt and Pydantic schema process one model response per analysis. The server resolves section IDs to original evidence and retains operator supplements independently. The same cost panel, budget, cache and attempt ledger govern generation and single-item reanalysis.
- Bare source columns resolve only against unambiguous metadata. Prospective target columns are no longer treated as missing source columns. The read projection recalculates metadata findings for current historical inputs and retires obsolete generated metadata questions without rewriting the stored versions.
- Reviewers can edit mappings, metrics and rules, approve a row or module, approve selected rows and link an existing clarification. Saving an answer updates related requirements and reopens approvals. The original AI finding and manual revisions remain available.
- Clarification groups use normalized question text and decision category. Their read model exposes linked requirements, evidence, fields, metrics, risk, options and answer. Technical decisions are carried forward without blocking the requirements baseline.
- A locked baseline stores seven approved modules and Markdown, linked evidence and versions, acceptance criteria, resolved answers and deferred technical questions. The workbench supports preview, export and version queries.

## Executed verification

| Check | Result |
| --- | --- |
| Default backend suite | 14 passed, 2 PostgreSQL-only skips |
| Dedicated PostgreSQL suite | 16 passed, 0 failed, 0 skipped |
| Production frontend and Docker Compose | Built and started; Alembic found no new upgrade operations |
| Chrome against User Daily Transaction Report | Seven-module navigation, source, mapping and metric views, structured editor, clarification Markdown download and current baseline preview passed |
| Chrome with isolated relationship fixture | Mermaid rendered the logical join |
| Chrome Phase 1 regression | Create, edit, history, reload, language preference and delete passed |

The current report project retains 29 historical findings. Its read projection shows 39 clarification groups, including 21 open, 19 blocking and 18 superseded. Browser verification did not change the project's three existing provider attempts. Structured editing, question propagation and baseline lock were exercised on test data. The real project was left for human review.

## Compatibility and cost

No new tables or migration were required. Existing data volumes, project and source records, AI findings, review history, prior baselines, plans and usage ledger were preserved. The metadata/question projection affects current reads only. Older findings lack structured details that were never generated. The UI exposes those gaps for human editing instead of inventing joins, formulas or mappings.

The estimate now uses approximately three UTF-8 bytes per input token and a 6,000-token nominal full-analysis output estimate, informed by the earlier successful report's 3,350 input and 5,927 output tokens. The conservative reservation remains based on bytes and the configured maximum output/attempts. Prompt and validator versions changed so older preflights and cache entries cannot authorize or supply the new output. No paid request was triggered during this delivery.

Question grouping is deterministic textual normalization, so differently worded duplicates may still need human linking. New canonical output quality is unverified against a paid model. Phase 3 is outside this release. See [design](phase2.6-design.md).

## Refinement acceptance

- Sidebar verifies exactly five workbench destinations. Project management, Dashboard and Settings use global header controls so pricing and Phase 1 remain accessible. Requirement Input and Human Review each have exactly two internal tabs. Analysis has six modules and places mapping, formulas and rules in one view. The four standalone analysis inputs are removed; prior saved values remain supplemental evidence.
- Data source annotations and enum explanations are versioned using existing source artifacts. MySQL is the only implemented adapter. Other source types can follow the same source-definition contract.
- Manual supplements use explicit human provenance. The completion endpoint checks review/version gates and automatically creates an immutable Markdown/JSON snapshot within the review flow. Old baseline APIs and snapshots remain readable.
- Dedicated PostgreSQL suite: 17 passed. Default suite: 15 passed, 2 PostgreSQL-only skips. Docker Compose production build, startup and Alembic check passed without a new migration. Chrome confirmed navigation, merged calculation table, review controls, specification preview, clarification export, history, and the project management entry.
- The old English-named User Daily Transaction Report was logically deleted, as verified via its revision history. Chrome used the active daily-report project, 用户交易日报需求 V1.0, with two sources and 17 requirements. Its existing provider-attempt count stayed at one through browser verification. The completion gate and automatic immutable snapshot were tested with isolated data.
- Existing findings still lack details that were never generated. New canonical model output has been tested using fixtures; paid provider quality has not been retested. No provider request was sent in this refinement. Phase 3 remains gated.
