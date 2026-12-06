# API design

FastAPI publishes OpenAPI at /openapi.json and Swagger UI at /docs. Project requests send JSON. Invalid input returns 422 and unknown or deleted projects return 404.

| Method | Path | Result |
| --- | --- | --- |
| GET | /api/health | Database readiness |
| GET | /api/projects | Active project records, newest update first |
| POST | /api/projects | Create a project, 201 |
| GET | /api/projects/{id} | Read a project |
| PATCH | /api/projects/{id} | Update selected fields |
| DELETE | /api/projects/{id} | Logically delete a project, 204 |
| GET | /api/projects/{id}/revisions | Snapshot history, including deleted projects |

Later add scoped endpoints for source ingestion, workflow starts and resumes, stage regeneration, review decisions, artifact exports, test runs and traceability. Mutating workflow requests will carry input revisions to guard against stale decisions.

## Phase 2

Under `/api/projects/{project_id}`, `/sources` lists active inputs and exposes text import, multipart import, version history, original downloads, metadata meaning edits and logical deletion. Source mutations use expected versions when updating existing inputs.

`/requirements/analysis` queues analysis. `/requirements/run/{id}/retry` retries a failed run. `/requirements/{kind}` and version endpoints list requirements, questions, runs and baselines. `/requirements/reviews` accepts transactional batch reviews. `/requirements/question/{id}` resolves a question and `/requirements/baselines` locks a snapshot. `/requirements/workflow/status` reports the active workflow state. `/api/llm` reports configuration readiness and `/api/llm/test` tests the server-configured provider.

Phase 2.5 governs paid LLM requests through the preflight and explicit execution confirmation routes. The direct analysis, retry and paid connection-test routes require a plan and return HTTP 428. See the [AI cost control design](ai-cost-control-design.md).


## Phase 3.0

Under `/api/projects/{project_id}/development`, GET lists the four stages and their blockers. PUT `/{stage}` saves a draft with an expected version. POST `/{stage}/confirm` records reviewer confirmation. GET `/{stage}/versions` lists immutable revisions. GET `/code/versions/{version}/archive` exports a saved ZIP. POST `/{stage}/generate` returns 409 when prerequisites are missing and 501 after the prerequisites pass in this release.
