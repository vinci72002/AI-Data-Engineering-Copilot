# Requirement analysis schema

The model-facing Pydantic schema is `Findings` in `backend/app/analysis.py`. A finding contains the source reference and exact quote, category, title, AI interpretation, source tables and columns, target fields, acceptance criteria, assumptions, clarification questions, risk, priority and evidence status. Evidence values are EXPLICIT, INFERRED, MISSING and CONFLICTING. Server-side verification marks claims about absent identifiers as MISSING and adds a question. Review status, identity, version and timestamps belong to the persisted application record.
