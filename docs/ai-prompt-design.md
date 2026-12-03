# Requirement-analysis prompt

The versioned system prompt in `backend/app/analysis.py` defines the analyst's scope and asks for exact source evidence. Source sections, DDL metadata and project context enter a separate JSON user message. The model receives no tools. The gateway validates the result with Pydantic, checks source quotations and verifies reported database identifiers against the supplied metadata.
