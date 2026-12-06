# Phase 2.6 requirement workbench design

The existing analyzer sends one governed request and publishes flat findings into versioned requirement artifacts. The existing verifier compares bare fields to qualified names and compares proposed target fields to source metadata. Questions are currently linked to one finding and baseline snapshots are unstructured.

Phase 2.6 adds a typed canonical module and typed details to these same artifacts. One model response still carries all modules. Section IDs are the evidence contract for new responses; the service fills original text from the pinned section. Historical findings are projected into modules at read time and their original snapshots remain intact. Structured edits use the existing project lock and expected artifact versions. Supplementary input is pinned from the approved run, separate from original evidence. Source verification resolves qualified names exactly and unqualified names only when unambiguous; target columns are declared outputs.

Clarifications are grouped by normalized text and decision category, with multiple requirement IDs. Answering a group appends question and affected requirement versions atomically and reopens prior approvals. Technical decisions remain visible and do not block the requirements baseline. The baseline stores a self-contained seven-module specification using pinned approved versions. Review, graph rendering, deduplication, preview and export run locally without an LLM. Preserve the existing tables, execution plans, ledger and Docker volume.

## Refinement

The sidebar contains five workbench destinations. Project management, the dashboard and settings remain available in the global header. Input groups business documents and source definitions. Review groups the requirement editor and clarifications. Completion reuses the existing immutable snapshot transaction after checking review versions and unresolved blockers. Existing snapshots remain readable.

Canonical reads map legacy mapping and metrics into the calculation module without rewriting historical rows. Component IDs are scoped to the requirement and stable across ordinary edits. Common rules and dependency references remain structured for downstream use. Operator constraints from historical requests remain evidence. All browsing, reviews and export operate locally.

## Decision-centered review

The default review tab prioritizes outstanding decisions. Existing requirement and question versions remain authoritative; the five human-readable review states are a projection. A governed targeted analysis can record a proposal on its workflow run without changing the active requirement. Applying it requires an explicit operator action, the still-current requirement version, and current source evidence. The overall confirmation path reuses immutable review snapshots and checks current evidence, blockers and target dependencies. A downstream readiness endpoint returns the confirmed version referring to current inputs; later agents remain outside this change.

Target table review lives in AI Analysis. Reviewers can open a field from its review status or confirm a table and all its fields together. Table confirmation validates sources and dependencies before recording a new version. Overall confirmation can approve the current analysis without individual reviews. It validates target mappings and stores confirmed table and field statuses in the immutable snapshot. The workflow reports confirmation only while the snapshot qualifies as the current development input. Editing the analysis requires a new overall confirmation and preserves prior snapshots.
