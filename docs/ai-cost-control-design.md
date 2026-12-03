# AI cost control design

Phase 2.5 exposes `AIExecutionCostPanel` for full and single-requirement analysis. It requests a server-generated plan, shows the estimate and reservation, then requests execution only after operator confirmation. Execution progress and results come from the plan API. Project reporting reads independent attempt records. The global LLM status check reads configuration only. The legacy paid connection test, direct analysis and retry routes return HTTP 428.

## REST lifecycle

- `POST /api/ai/projects/{id}/preflight` reconstructs the actual prompt, measures context, resolves model capabilities and effective pricing, and saves an expiring plan. It calls no model.
- `POST /api/ai/projects/{id}/plans/{plan}/execute` accepts `{"confirmed":true}`. It takes a project lock, checks expiration, context, model settings, price version and budget, links a run and reserves funds in the same transaction. Repeating the confirmation returns the same run.
- `GET /api/ai/projects/{id}/plans/{plan}` exposes progress and settled measurements. `GET /api/ai/projects/{id}/usage` supplies dashboard rows. No authentication is provided by the local single-user MVP. Keep the service bound to loopback.
- `GET/POST /api/ai/pricing` lists and adds price versions with source, effective time, tier and currency. USD is the supported currency. Configure conservative rates appropriate to the account and expected operating hours. Saving a new effective version invalidates pending plans.
- Budget settings use `GET/PUT /api/ai/budget/default` and `GET/PUT /api/ai/projects/{id}/budget`. See [budget management](ai-budget-management.md).

## Provider and worker controls

The OpenAI-compatible gateway adds DeepSeek's explicit thinking field only when the configured DeepSeek host and the registered model capability allow it. Other compatible providers can use provider defaults. The UI recommends disabled as a benchmark candidate for extraction. It does not infer which mode gives better requirement quality.

The worker records an attempt start before calling the provider. It records a separate immutable completion event with observed HTTP status, error, request identity, latency, usage and finish reason. A crash with an unmatched start is treated as an uncertain charge and prevents automatic replay. Standalone retries are capped by the persisted start count. Connection failures and 429 responses are eligible for bounded retry with exponential jitter. Ambiguous timeouts and upstream 5xx responses are not automatically replayed. Truncation is classified independently. Invalid JSON and evidence failures do not retry. The workflow settles the plan and publishes validated findings in the same application transaction.

Application caching is project scoped. The execution key incorporates actual rendered messages, evidence versions, endpoint/provider, model, thinking mode, output cap, and prompt/schema/validator versions. The cache reuses validated results from successful plans. Review publication still uses the normal requirement versioning path. At confirmation, changes to cache availability require re-estimation to keep the shown reservation accurate. Pricing changes invalidate the confirmation but do not invalidate validated content.

## Phase 3 extension

Register each future operation with its own context assembler, prompt/schema/validator versions and output-estimation policy. Reuse the plan/confirm/settle contract, gateway controls, append-only attempt events and shared React panel. Add per-operation publication and cache validation once the corresponding business module is approved. Persist published artifacts with the approved baseline and source provenance. Phase 2.5 registers the two requirement-analysis variants only.
