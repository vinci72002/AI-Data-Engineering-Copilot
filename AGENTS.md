# Repository guide

Run commands from this checkout. Read the design documents before changing workflow contracts. Phase 1 is project management. Wait for human approval before starting Phase 2.

Keep HTTP contracts in Pydantic, persistence in SQLAlchemy, and schema changes in Alembic. Keep project mutations and history writes transactional. Use real OpenAI-compatible calls for AI features and keep credentials in server environment variables.

Add tests for workflow gates and persistence. Generated SQL may only run in the isolated test database once the execution module exists. Never route generated code to the application database or a production database.
