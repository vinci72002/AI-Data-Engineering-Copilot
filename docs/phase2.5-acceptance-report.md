# Phase 2.5 acceptance report

## Delivered

- Full requirement analysis and single-item re-analysis now use the shared cost panel. It offers model, thinking, context scope, output cap and maximum attempts before confirmation, and displays terminal usage and validation status.
- Settings includes Model Pricing and Default Budget. Projects can set a budget at creation and edit the limits from AI Usage & Cost. The usage page reports filters, daily token and cost figures, module cost and CSV export.
- The API exposes preflight, confirm/execute, plan status, pricing, budget and usage. Legacy spend endpoints return HTTP 428.
- Alembic revision `0004_ai_governance` adds plans, append-only attempt events and configuration. Existing Compose volumes are retained.
- Structured-output truncation, unknown usage, uncertain provider charges, idempotent confirmation, persistent attempt caps and validated result caching are covered by the backend implementation.

## Executed verification

- Default backend suite yielded 12 passes and two PostgreSQL-only skips.
- The dedicated PostgreSQL suite passed 14 tests with no failures or skips. It exercised concurrent plan confirmation against the same project limit and LangGraph checkpoint reconnection. The two competing confirmations returned one success and one budget block.
- The mock-provider suite verified no preflight network access, explicit confirmation, expired and changed plans, model thinking payloads, truncation, reasoning billing, unknown usage, durable attempt cap and crash uncertainty, cache reuse and project isolation. Usage came from attempt records rather than accumulated checkpoint versions.
- The Compose production frontend was built, all four services started, and Alembic reported no pending schema changes after applying the migration. Chrome smoke tests exercised Settings, the project budget, the real preflight route, the usage dashboard and Phase 1 project CRUD. No browser test authorized paid execution.

## Real DeepSeek comparison awaiting authorization

Both estimates were generated offline by the actual preflight endpoint using the fictional Phase 2 demo and parsed five-table DDL in an isolated database. No network provider call was made. The DeepSeek Flash public peak prices previously recorded in the audit were supplied as a temporary planning rate card. A live preflight must pin an effective rate and receive confirmation from the operator before execution.

| Plan | Thinking | Estimated input / output | Max output | Attempts | Estimated USD | Reserved USD |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| A | Disabled | 2,106 / 1,800 | 8,192 | 1 | 0.0027918 | 0.012357 |
| B | Enabled | 2,106 / 1,800 | 8,192 | 1 | 0.0027918 | 0.012357 |

The token estimator does not predict reasoning length, which is why these planning values are identical. Compare JSON/schema validity, exact citations, requirement recall, missing fields and critical ambiguity coverage alongside observed usage and cost. Application cache keys separate thinking modes. The prior audit's authorized payment applied to a previous run only.

## Boundaries and integration

The byte-based estimate is heuristic and confidence is displayed in the panel. Hidden provider overhead and reasoning can make measured values diverge. Actual invoiced amounts cannot be derived when the provider omits relevant fields. An uncertain charge is held conservatively pending manual invoice reconciliation. The single-user loopback instance has no separate authenticated administrator. The local usage chart and average cost are execution-oriented; item-level artifact allocation and scheduled invoice reconciliation are future work.

Phase 3 should add operation-specific prompt, context and publishing adapters around the shared preflight/execute, gateway, ledger and UI contracts. Future business modules remain outside this release. See [AI cost control design](ai-cost-control-design.md), [token estimation](token-estimation-design.md) and [budget management](ai-budget-management.md).
