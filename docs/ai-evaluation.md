# AI evaluation

The independent fictional reference set lives in `demo/phase2-evaluation.json`. Use the referenced requirement document and fixed DDL as model input. Keep this reference set out of the prompt. Have a reviewer match distinct findings to the listed requirement assertions and expected questions.

Record extraction precision as matched findings divided by findings returned, and recall as covered reference requirements divided by reference requirements. Count verified exact source excerpts, correct missing-field observations and distinct expected ambiguities found. Record the number of human edits and capture latency and token usage from the analysis run history. Product decisions in the example remain open until explicitly resolved.

The reference assertions await human approval. Model-dependent metrics are unmeasured until the scenario runs with configured provider credentials.
