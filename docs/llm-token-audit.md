# Phase 1 and Phase 2 LLM token and cost audit

## Current call path

Phase 1 project CRUD, history and dashboard have no LLM calls. Phase 2 uses two LLM entry points. Analysis queues asynchronous work through `POST /api/projects/{project_id}/requirements/analysis`. The settings connection test explicitly calls the provider through `POST /api/llm/test`. Reading configuration status uses zero provider requests.

| Step | Code | Token implications |
| --- | --- | --- |
| Extract and version inputs | [sources.py](../backend/app/sources.py#L48), `extract`, `parse_ddl`, `store`, `active_sources` | Local PDF/DOCX/HTML/plain text parsing and SQLGlot MySQL DDL extraction. Original bytes and raw DDL are stored locally. Each nonblank document line gets a versioned citation ID. No LLM call. |
| Build and queue context | [review.py](../backend/app/review.py#L206), `enqueue` | Snapshots all active document sections and all parsed metadata by default. Uses input versions and options to coalesce identical active submissions. |
| Run analysis | [workflow.py](../backend/app/workflow.py#L31), `graph_for`, `process_project` | One LLM node. Review interrupt, approval, clarification, baseline and checkpoint resume have no model calls. Only the state's `sections`, `tables` and `context` are forwarded. |
| Compose messages and call DeepSeek | [analysis.py](../backend/app/analysis.py#L94), `Gateway.request`, `Gateway.analyze` | Stateless OpenAI-compatible `POST /chat/completions`. System message contains `requirements-v1` plus the full Pydantic JSON Schema. User message is serialized sections, metadata and context. JSON object response format; server settings supply endpoint, model, timeout and max tokens. |
| Verify and publish | [analysis.py](../backend/app/analysis.py#L57), `verify`; [workflow.py](../backend/app/workflow.py#L51), `publish` | Pydantic schema validation, exact quote check, field membership and clarification rules run locally. PostgreSQL persists results and attempt summaries. |

## Token and retry findings

- **One normal analysis is one actual request.** The current gateway makes at most two attempts per invocation. Network transport errors and HTTP 408, 429 or 5xx retry the entire payload immediately. There is no backoff or Retry-After handling. A timeout can occur after the provider has accepted work, so a retried request can be billable even when the first attempt has no recorded usage.
- **Full reruns resend all active document text** as nonblank lines and repeat each citation ID. They also resend all parsed tables and columns, including type, flags, defaults, comments, meanings and table constraints. Raw DDL and original files are excluded, although constraint strings retain SQL syntax.
- **History is selective.** Requests have one system and one user message. They include project description, background, scale, performance and technical constraints, all latest approved business-rule strings and all latest resolved question payloads. They omit a conversational transcript and the complete historical analysis archive. Resolved question payloads include incidental fields that can be removed from the prompt. The full LangGraph state, checkpoints and run events are not sent.
- **Single requirement reanalysis narrows only the documents.** It sends the full current source document of the target as sections, the target's previous AI finding, all project metadata, current project inputs, all latest approved rules and all latest resolved answers. It can therefore cost approximately the same as full analysis for a one-document project.
- **JSON/schema/citation failures do not retry automatically inside the gateway.** Malformed provider responses and blank content stop the attempt loop. Pydantic/evidence validation occurs after it. A human can queue a fresh run or retry a failed run with its saved context. This sends the entire request again. The code discards `finish_reason`, so token truncation can appear as a generic validation error.
- **No iterative agent loop.** Graph recursion is capped at 8 and the happy path executes a single analysis node. Project locks and checkpoints suppress normal concurrent duplicate processing and reuse completed checkpoint output for the same run. A crash after provider acceptance and before checkpoint durability may replay analysis. The worker retries unexpected failures on a polling loop without a durable per-run attempt ceiling. A queued run made stale before it starts still reaches the provider before `publish` rejects the result.
- **Duplicate requests remain possible after a run is terminal.** A fresh enqueue or manual retry can incur cost even for identical content. The settings connection test also has the standard gateway retry policy and output limit. Checkpoint reuse only protects recovery of the same execution; there is no cross-run result cache.
- **Existing controls.** The gateway enforces a configured request timeout and output cap. Enqueue limits serialized context to 250,000 characters, separate from the prompt/schema and provider token count. File, page and extracted-text limits constrain ingestion. There is no per-request input token ceiling, project or stage budget, cost cap, persisted replay limit, or user-visible cost confirmation.
- **Existing usage.** Gateway attempt records include latency, status/error, prompt version and available integer totals `prompt_tokens`, `completion_tokens` and `total_tokens`. They appear in workflow run snapshots. The completed and subsequent review-pending versions of one successful run both contain the same attempts. Summing all snapshot versions would double count. Logs omit provider/model, provider request ID, reasoning/cache breakdown and price. Failed transport attempts can lack usage entirely. The connection test returns its call summaries without writing them to project history.
- **Local work already replaces multiple potential calls.** Python/SQLGlot handles parsing, schema extraction, citations, field membership, version matching and review gates. Keep exact lookup, deterministic validation and structural diff local. Reserve model calls for ambiguity detection, interpretation and generation.

## Controlled demo

Offline capture ran the actual import, enqueue and analysis path against an isolated database and mock HTTP. The fixtures were `demo/phase2-requirements.md` and `demo/mysql-schema.sql`, imported into a fresh project without prior decisions. The system message measured 2,630 UTF-8 bytes and the user message 5,705 UTF-8 bytes. The complete serialized request was 9,441 bytes with five document sections, five tables and 22 columns. The preflight estimate was 1,800–2,600 input tokens, an approximation based on the English text and JSON. Approved scope was one `deepseek-flash` request, zero network retries, and max output 8,192. No separate paid connection test was included.

### Actual DeepSeek result

| Metric | Observed |
| --- | --- |
| Model requested / returned | deepseek-flash / deepseek-flash |
| Prompt version | requirements-v1 |
| Network requests / retries | 1 / 0 |
| Input tokens | 2,455 |
| Output tokens | 8,192 |
| Reasoning tokens included in output | 8,192 |
| Cache hit / miss input tokens | 0 / 2,455 |
| Total tokens | 10,647 |
| HTTP status / finish reason | 200 / length |
| Request latency | 72,882 ms |
| Application outcome | FAILED, Invalid provider response, zero requirements published |
| Estimated peak API cost | USD 0.0105669 |

The request started December 2, 2026 at 21:18:28 in Guatemala (December 3 at 03:18:28 UTC). The audit used the existing gateway and graph with a one-shot HTTP transport in a disposable local database. The transport recorded provider usage and finish reason before the application dropped those details. The configured output limit was exhausted entirely by reasoning. There was no nonblank JSON content for validation, so the application rejected the provider response. One observation establishes this failure mode, not how often it occurs.

At the published peak Flash rates, cost is `(2,455 × 0.30 + 0 × 0.006 + 8,192 × 1.20) / 1,000,000` USD. Reasoning is already included in the 8,192 completion tokens and is charged once in the estimate. This is a list-price estimate; the account invoice was not queried. [DeepSeek pricing](https://api-docs.deepseek.com/quick_start/pricing/) · [DeepSeek Chat Completions usage fields](https://api-docs.deepseek.com/api/create-chat-completion/)

## Recommended order

1. **P0** Persist the full allowlisted usage breakdown and classify `finish_reason=length` distinctly from invalid JSON. Add per-attempt accounting, durable attempt limits and preflight budget enforcement before larger runs.
2. **P0** Benchmark explicit non-thinking Flash for bounded structured extraction under separately approved paid tests. The current gateway sends no thinking-mode parameter and accepts the provider default. Measure usable JSON, evidence quality, token use and cost before picking a default. [DeepSeek model settings](https://api-docs.deepseek.com/quick_start/pricing/)
3. **P1** Scope context by evidence and dependencies, add targeted regeneration and application result caching, then measure provider prefix-cache effectiveness and model routing.
4. **P2** Expose usage and budget headroom by project, stage, agent and model. The companion [design](llm-cost-optimization-design.md) provides model assumptions and the Phase 3 cost forecast.
