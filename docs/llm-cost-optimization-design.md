# LLM cost optimization design for Phase 3

Scope is design only. Use approved Phase 2 baseline IDs as the boundary for downstream generation. Keep reviewed rules, source references and version history available throughout every stage.

## Priorities and proposed changes

| Priority | Change | Design and acceptance criteria |
| --- | --- | --- |
| P0 | Metering and cost guard | Store one append-only attempt record keyed by run, node and attempt. Record provider/model, prompt and validator versions, request ID, latency, finish reason, input/output/reasoning/cache fields, estimated cost, price-table version and error category. Record absent usage separately from zero. Reconcile reservations with actual usage and mark uncertain timed-out charges for later reconciliation. |
| P0 | Token budgets and durable retry limits | Estimate input before enqueue using provider tokenizer when available or a calibrated conservative estimator. Reserve expected input plus configured max output and planned attempts atomically against request, stage and project budgets. Use cache-miss pricing for the reservation. On breach, pause with an estimate and request an explicit override scoped to the pending version and amount. Make attempts durable across worker restarts; retry transient errors within the approved budget, with bounded backoff and jitter. Avoid blind retries when the provider may already have accepted a request. |
| P0 | Context Builder and evidence | Each stage consumes a typed input assembled from a pinned baseline, target IDs, dependency revisions and necessary metadata. Prefer approved structured rules, acceptance criteria and decision provenance. Resolve exact excerpts by versioned reference only where needed. Include required joins, temporal semantics and shared constraints. Reject or request clarification on incomplete dependency scope. Test against full-context outputs for critical rules and citations. |
| P1 | Incremental generation | Define dependency edges at requirement, architecture section, design section and file granularity. Regenerate only selected units and their affected dependencies. Show the source versions and diffs, preserve approved artifacts as immutable, and invalidate only affected approvals. For single-requirement reanalysis, include the original cited section, relevant neighboring excerpts, dependency tables and linked confirmed rules/answers. |
| P1 | Application result cache | Scope cache lookup by project and authorized access. Key on normalized context digest, selected artifact versions, baseline, provider/model, generation settings, prompt/schema/validator versions and output type. Use deterministic ordering and atomic coalescing. Cache validated output only. Revalidate dependency versions and provenance on reuse, record original run and cache hit, and continue the required human review. |
| P1 | Provider context caching | DeepSeek enables prefix caching by default. Keep stable system instructions and versioned schemas first, and place stable structured context before volatile options. Keep order deterministic. Use returned cache-hit/miss counters to verify benefit. Never pad requests to pursue cache hits. Provider caching discounts matched input and still sends the request and generates output. [DeepSeek context caching](https://api-docs.deepseek.com/guides/kv_cache/) |
| P1 | Model routing | Start with Flash for bounded analysis and focused regeneration. Use stronger models for difficult cross-domain design or low-confidence findings only when evaluation shows a gain and budget allows. Version routing decisions and log selected provider/model and reason. Benchmark reasoning and non-reasoning settings on the same approved evaluation set before selecting defaults. |
| P1 | Deterministic validation | Keep schema, citations, column membership, dependency checks, artifact paths and version diffs local. Use SQLGlot and applicable static checks for generated SQL and other assets. Route deterministic failures into a targeted edit with explicit diagnostics and retry caps. |
| P2 | Usage Dashboard | Aggregate attempt records by project, agent, stage, provider, model and pricing tier. Show logical runs, real request count, retries, app cache hits, provider cache tokens, input/output tokens, estimated USD and uncertain charges separately. Show stage/project budget headroom and retention controls. |

## Illustrative Phase 3 forecast

Phase 3 has no measured calls. The planning scenario assumes one architecture, one technical design, one code generation and one targeted regeneration. Reviews and exports are local. All figures include generated reasoning in output where applicable. Rates below are illustrative public peak USD prices per million tokens for `deepseek-flash`, at $0.30 input cache miss, $0.006 input cache hit and $1.20 output. Provider plan, time tier and rates must be stored with each estimate. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/)

| Stage | Unscoped input / output | Scoped input / output | Optimization assumption |
| --- | ---: | ---: | --- |
| Architecture | 10,000 / 3,000 | 5,000 / 2,500 | Approved requirements and essential metadata |
| Technical design | 14,000 / 5,000 | 7,000 / 4,000 | Approved architecture, selected rule context |
| Code generation | 18,000 / 8,000 | 9,000 / 6,000 | File contracts and applicable design sections |
| Regeneration | 18,000 / 8,000 | 3,000 / 2,000 | One changed file or section |
| **Total** | **60,000 / 24,000** | **24,000 / 14,500** | Four requests, no retries or app-cache hits |

| Pricing scenario | Estimated peak cost |
| --- | ---: |
| Unscoped, all input misses | $0.04680 |
| Scoped, all input misses | $0.02460 |
| Scoped, 50% of input tokens hit provider cache | $0.02107 |

The scoped no-cache estimate is about 47% lower. A verified app-cache hit would eliminate the corresponding request entirely. A move to Pro, extra review-driven iterations, provider retries, or longer reasoning can materially raise the bill. Treat these as a planning model. Replace each stage estimate with observed median and high-percentile usage after benchmark runs, and compare citation validity, rule preservation and reviewer correction counts before tightening limits.

## Rollout

First land metering and hard budgets with mocked transport and forced timeout/recovery tests. Then compare scoped versus full context using pinned fake and approved reference datasets. Add cache and routing only after provenance and stale-input tests pass. Keep the full audit trail and human approval mandatory on generated artifacts. This document authorizes no Phase 3 implementation.

The Phase 2 audit observed a default-mode run with 8,192 reasoning tokens and no usable JSON. Prioritize explicit thinking-mode evaluation before adopting the forecast as a budget. Compare matched runs on usable output, requirement recall, missing-field coverage and citation accuracy, and count failed generation cost in both scenarios. [Phase 2 measurements](llm-token-audit.md)
