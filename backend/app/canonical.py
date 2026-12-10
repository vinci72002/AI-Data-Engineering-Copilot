"""Canonical requirement content shared by analysis, reviews and baselines."""

import re
import unicodedata
from uuid import NAMESPACE_URL, uuid5
from typing import Literal

from sqlglot import exp, parse_one
from sqlglot.errors import ParseError

from pydantic import BaseModel, ConfigDict, Field

Module = Literal["overview", "sources", "calculation", "mapping", "metrics", "processing", "quality", "risks"]
MODULES = ("overview", "sources", "calculation", "processing", "quality", "risks")
TITLES = ("Business Overview", "Data Sources & Relationships", "Target Data & Calculation Rules", "Data Processing & Scheduling", "Data Quality & Acceptance",
          "Risks & Clarifications")


class Mapping(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = ""
    target: str
    meaning: str = ""
    review_status: Literal["PENDING_REVIEW", "APPROVED"] = "PENDING_REVIEW"
    ai_suggestion: bool = False
    source_type: Literal["DIRECT", "LOOKUP", "DERIVED", "AGGREGATE", "SYSTEM", "UNKNOWN"] = "UNKNOWN"
    formula: str = ""
    filters: str = ""
    time_basis: str = ""
    rule_ids: list[str] = Field(default_factory=list)
    dependency_ids: list[str] = Field(default_factory=list)
    sources: list[str] = Field(default_factory=list)
    transformation: str = ""
    data_type: str = ""


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = ""
    target_field: str = ""
    dependency_ids: list[str] = Field(default_factory=list)
    rule_ids: list[str] = Field(default_factory=list)
    name: str
    formula: str = ""
    filters: str = ""
    time_basis: str = ""


class Relationship(BaseModel):
    model_config = ConfigDict(extra="forbid")

    source: str
    target: str
    condition: str = ""


class BusinessSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(default="", max_length=200)
    background: str = Field(default="", max_length=4000)
    goal: str = Field(default="", max_length=4000)
    flow: list[str] = Field(default_factory=list, max_length=8)
    deliverables: str = Field(default="", max_length=4000)


class TargetTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = ""
    name: str = ""
    dataset: str = ""
    description: str = ""
    grain: str = ""
    unique_key: list[str] = Field(default_factory=list)
    mappings: list[Mapping] = Field(default_factory=list, max_length=100)
    rules: dict[str, str] = Field(default_factory=dict)
    dependencies: list[str] = Field(default_factory=list, max_length=100)
    review_status: Literal["PENDING_REVIEW", "APPROVED"] = "PENDING_REVIEW"
    ai_suggestion: bool = False


class AcceptanceItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = ""
    category: Literal["QUALITY", "FUNCTIONAL", "PERFORMANCE", "RELIABILITY"] = "QUALITY"
    subject: str = Field(default="", max_length=500)
    criterion: str = Field(min_length=1, max_length=4000)
    verification: str = Field(default="", max_length=4000)
    source_reference: str = ""
    source_text: str = ""
    origin: Literal["EXPLICIT", "AI_SUGGESTION", "HUMAN_SUPPLEMENT"] = "EXPLICIT"
    review_status: Literal["PENDING_REVIEW", "APPROVED", "NEEDS_CLARIFICATION", "REJECTED"] = "PENDING_REVIEW"


class Detail(BaseModel):
    model_config = ConfigDict(extra="forbid")

    quality_checks: list[AcceptanceItem] | None = Field(default=None, max_length=100)
    business_summary: BusinessSummary | None = None
    overview: dict[Literal["objective", "scope", "scale", "performance", "environment", "processing_mode", "freshness", "security", "reliability",
                           "retention", "monitoring", "cost"], str] = Field(default_factory=dict)
    processing: dict[Literal["full", "incremental", "deduplication", "idempotency", "backfill", "late_data", "schedule", "timezone", "recovery"], str] = Field(default_factory=dict)
    common_rules: dict[str, str] = Field(default_factory=dict)
    target_tables: list[TargetTable] = Field(default_factory=list, max_length=50)
    target_dataset: str = ""
    dataset_description: str = ""
    target_table: str = ""
    grain: str = ""
    unique_key: list[str] = Field(default_factory=list)
    mappings: list[Mapping] = Field(default_factory=list, max_length=100)
    metrics: list[Metric] = Field(default_factory=list, max_length=100)
    relationships: list[Relationship] = Field(default_factory=list, max_length=100)
    decision_type: Literal["BUSINESS", "DATA", "TECHNICAL"] = "BUSINESS"
    impact: str = ""
    suggested_options: list[str] = Field(default_factory=list, max_length=20)
    recommendation: str = ""


TECHNICAL = re.compile(r"事务|回滚|物理架构|索引设计|transactionality|rollback|physical architecture", re.I)


def module_for(payload):
    if payload.get("module"):
        return "calculation" if payload["module"] in {"mapping", "metrics"} else payload["module"]
    title = payload.get("title", "")
    if payload.get("category") == "RISK":
        return "risks"
    for pattern, module in (
        (r"验收|对账|质量|acceptance|quality|reconcil", "quality"),
        (r"回刷|重跑|幂等|调度|增量|重算|scheduling|dedup|incremental|backfill", "processing"),
        (r"指标|过滤|口径|精度|metric|rule|filter|trading day", "metrics"),
        (r"字段清单|粒度|维度|mapping|grain|output field|vip_level", "mapping"),
        (r"源表|数据源|join|source table", "sources"),
    ):
        if re.search(pattern, title, re.I):
            return "calculation" if module in {"mapping", "metrics"} else module
    return "overview"


def decision_type(payload):
    detail = payload.get("detail") or {}
    if detail.get("decision_type"):
        return detail["decision_type"]
    return "TECHNICAL" if TECHNICAL.search(payload.get("title", "")) else "BUSINESS"


def normalize_relationships(relationships, tables):
    aliases = {}
    for table in tables:
        name = table["name"]
        qualified = f"{table['database']}.{name}" if table.get("database") else name
        for alias in {name, qualified}:
            aliases.setdefault(alias.casefold(), set()).add(qualified)
            for column in table["columns"]:
                aliases.setdefault(f"{alias}.{column['name']}".casefold(), set()).add(qualified)

    def endpoint(raw):
        matches = aliases.get(raw.strip().replace("`", "").casefold(), set())
        return next(iter(matches)) if len(matches) == 1 else raw

    result = {}
    for edge in relationships:
        source, target = endpoint(edge["source"]), endpoint(edge["target"])
        # Keep separate conditions, and do not infer equivalence from names alone.
        key = source, target, edge["condition"].strip()
        result.setdefault(key, {**edge, "source": source, "target": target})
    return list(result.values())


def declared_relationships(tables):
    catalog = {(table.get("database"), table["name"]): table for table in tables}
    edges = []
    for (database, name), table in catalog.items():
        for constraint in table.get("constraints", []):
            if not re.search(r"\bFOREIGN\s+KEY\b", constraint, re.I):
                continue
            try:
                declaration = parse_one(f"CREATE TABLE source_placeholder ({constraint})", read="mysql")
            except ParseError:
                continue
            for key in declaration.find_all(exp.ForeignKey):
                reference = key.args.get("reference")
                schema = reference.this if reference else None
                if not isinstance(schema, exp.Schema) or not isinstance(schema.this, exp.Table):
                    continue
                target = schema.this
                target_db = target.db or database
                target_table = catalog.get((target_db, target.name))
                if target_table is None or not key.expressions or len(key.expressions) != len(schema.expressions):
                    continue
                left = {column["name"] for column in table["columns"]}
                right = {column["name"] for column in target_table["columns"]}
                if not all(a.name in left and b.name in right for a, b in zip(key.expressions, schema.expressions)):
                    continue
                source_name = f"{database}.{name}" if database else name
                target_name = f"{target_db}.{target.name}" if target_db else target.name
                left_prefix, right_prefix = (name, target.name) if database == target_db else (source_name, target_name)
                condition = " AND ".join(f"{left_prefix}.{a.name} = {right_prefix}.{b.name}"
                                         for a, b in zip(key.expressions, schema.expressions))
                edges.append({"source": source_name, "target": target_name, "condition": condition, "origin": "DDL"})
    return edges


def source_issues(payload, tables):
    aliases = {}
    columns = {}
    for table in tables:
        name = table["name"].casefold()
        database = table.get("database")
        qualified = f"{database.casefold()}.{name}" if database else name
        aliases.setdefault(name, set()).add(qualified)
        aliases.setdefault(qualified, set()).add(qualified)
        columns[qualified] = {column["name"].casefold() for column in table["columns"]}
    sources = payload.get("source_tables", [])
    detail = payload.get("detail") or {}
    relationships = [name for relationship in normalize_relationships(detail.get("relationships", []), tables)
                     for name in (relationship["source"], relationship["target"])]
    missing = [name for name in sources + relationships if name.casefold() not in aliases]
    fields = payload.get("source_columns", []) + [
        name for item in detail.get("mappings", []) + [mapping for table in detail.get("target_tables", [])
                                                 for mapping in table["mappings"]]
        for name in item["sources"]]
    declared = set().union(*(aliases.get(name.casefold(), set()) for name in sources))
    ambiguous = []
    for name in dict.fromkeys(fields):
        parts = name.casefold().strip().rsplit(".", 1)
        candidates = (aliases.get(parts[0], set()) if len(parts) == 2
                      else declared if sources else columns.keys())
        matches = [owner for owner in candidates if parts[-1] in columns[owner]]
        if len(matches) > 1:
            ambiguous.append(name)
        elif not matches:
            missing.append(name)
    return list(dict.fromkeys(missing)), ambiguous


def question_key(text):
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", text).casefold())


def component_id(requirement_id, kind, key):
    return str(uuid5(NAMESPACE_URL, f"requirement:{requirement_id}:{kind}:{key}"))


def table_errors(tables, available, rules):
    names = {table["name"].strip().casefold() for table in available if table["name"].strip()}
    ids = {table["id"] for table in available if table.get("id")}
    issues = []
    table_names = set()
    for table in tables:
        name = table["name"].strip().casefold()
        label = table["name"] or table.get("id") or "Target table"
        if name and name in table_names:
            issues.append(f"{label}: duplicate target table")
        table_names.add(name)
        fields = set()
        for field in table["mappings"]:
            target = field["target"].strip().casefold()
            if not target or target in fields:
                issues.append(f"{label}: blank or duplicate target field ({field['target']})")
            fields.add(target)
            for reference in field.get("rule_ids", []):
                if reference not in table.get("rules", {}) and reference not in rules:
                    issues.append(f"{label}: unknown rule {reference}")
        for dependency in table.get("dependencies", []):
            if not dependency.strip() or dependency.casefold() == name or dependency == table.get("id") or (
                    dependency.casefold() not in names and dependency not in ids):
                issues.append(f"{label}: invalid target dependency {dependency}")
    by_ref = {key: table for table in available for key in (table["name"].casefold(), table.get("id"))
              if key}
    visiting = set()
    visited = set()

    def has_cycle(table):
        marker = id(table)
        if marker in visiting:
            return True
        if marker in visited:
            return False
        visiting.add(marker)
        cycle = any(has_cycle(by_ref[dependency.casefold()] if dependency.casefold() in by_ref else by_ref[dependency])
                    for dependency in table.get("dependencies", [])
                    if dependency.casefold() in by_ref or dependency in by_ref)
        visiting.remove(marker)
        visited.add(marker)
        return cycle

    if any(has_cycle(table) for table in tables):
        issues.append("Target table dependencies contain a cycle")
    return issues


def target_tables(payload, requirement_id):
    detail = payload.get("detail") or {}
    tables = detail.get("target_tables") or []
    legacy = not tables and not payload.get("target_tables_edited")
    found = detail.get("mappings") or [{"target": name, "sources": [], "transformation": "", "data_type": ""}
                                      for name in payload.get("target_fields", [])]
    if legacy and module_for(payload) == "calculation" and (found or detail.get("metrics") or detail.get("target_table")):
        fields = [dict(item) for item in found]
        for metric in detail.get("metrics", []):
            target = metric.get("target_field") or metric["name"]
            field = next((item for item in fields if item["target"] == target), None)
            if field is None:
                field = {"target": target, "sources": [], "transformation": "", "data_type": ""}
                fields.append(field)
            for key in ("formula", "filters", "time_basis", "rule_ids", "dependency_ids"):
                if not field.get(key) and metric.get(key):
                    field[key] = metric[key]
        status = "APPROVED" if payload.get("review_status") == "APPROVED" else "PENDING_REVIEW"
        tables = [{"name": detail.get("target_table", ""), "dataset": detail.get("target_dataset", ""),
                   "description": detail.get("dataset_description", ""), "grain": detail.get("grain", ""),
                   "unique_key": detail.get("unique_key", []), "review_status": status,
                   "mappings": [{**field, "review_status": status} for field in fields]}]
    result = []
    for table in tables:
        table_id = table.get("id") or component_id(requirement_id, "table", table["name"].casefold())
        result.append({**table, "id": table_id, "mappings": [
            {**field, "id": field.get("id") or component_id(table_id, "field", field["target"].casefold())}
            for field in table["mappings"]]})
    return result


def project_components(payload, requirement_id):
    detail = dict(payload.get("detail") or {})
    detail["target_tables"] = target_tables(payload, requirement_id)
    for key, identity in (("mappings", "target"), ("metrics", "name")):
        detail[key] = [{**row, "id": row.get("id") or component_id(requirement_id, key, row[identity].casefold())}
                       for row in detail.get(key, [])]
    checks = detail.get("quality_checks")
    if checks is None:
        checks = [{"criterion": value, "category": "QUALITY", "subject": "", "verification": "",
                   "source_reference": payload.get("source_reference", ""),
                   "source_text": payload.get("source_text", ""),
                   "origin": "HUMAN_SUPPLEMENT" if payload.get("origin") == "HUMAN_SUPPLEMENT" else
                   "EXPLICIT" if payload.get("evidence_status") == "EXPLICIT" else "AI_SUGGESTION",
                   "review_status": payload.get("review_status", "PENDING_REVIEW")}
                  for value in dict.fromkeys(payload.get("acceptance_criteria", [])) if value.strip()]
    checks = [{**item, "id": item.get("id") or component_id(requirement_id, "acceptance", item["criterion"])}
              for item in checks]
    return {**payload, "module": module_for(payload), "detail": detail, "acceptance_items": checks}


def specification(requirements):
    grouped = {module: [] for module in MODULES}
    for row in requirements:
        payload = project_components(row["payload"], row["artifact_id"])
        grouped[module_for(payload)].append({**row, "payload": payload})
    return grouped


def specification_markdown(project, grouped, questions):
    lines = [f"# {project} — Data Engineering Requirement Specification", ""]
    for module, title in zip(MODULES, TITLES):
        lines.extend([f"## {title}", ""])
        for row in grouped.get(module, []):
            p = row["payload"]
            detail = p.get("detail") or {}
            lines.extend([f"### {p['title']}", f"- Requirement: `{row['artifact_id']}` v{row['version']}",
                          f"- Status: {p['review_status']}",
                          f"- Rule: {p.get('business_rule') or p['ai_interpretation']}",
                          f"- {'Human supplement' if p.get('origin') == 'HUMAN_SUPPLEMENT' else 'Original evidence'}: `{p['source_reference']}` — {p['source_text']}"])
            for label, key in (("Source tables", "source_tables"), ("Source fields", "source_columns"),
                               ("Output fields", "target_fields")):
                if p.get(key):
                    lines.append(f"- {label}: {', '.join(p[key])}")
            if p.get("analysis_run_id"):
                lines.append(f"- Analysis run: `{p['analysis_run_id']}`")
            if p.get("reviewer"):
                lines.append(f"- Reviewer: {p['reviewer']}")
            if p.get("human_interpretation"):
                lines.append(f"- Human interpretation: {p['human_interpretation']}")
            for label, value in p.get("supplements", {}).items():
                if value:
                    lines.append(f"- Operator-supplied {label}: {value}")
            for label in ("target_dataset", "target_table", "grain", "unique_key", "dataset_description"):
                if detail.get(label):
                    value = detail[label]
                    lines.append(f"- {label}: {', '.join(value) if isinstance(value, list) else value}")
            for item in detail.get("relationships", []):
                lines.append(f"- Relationship: {item['source']} → {item['target']} · {item['condition']}")
            for table in detail.get("target_tables", []):
                lines.append(f"- Target table `{table['id']}`: {table['name']} · {table.get('grain', '')}")
                if table.get("dependencies"):
                    lines.append(f"  - Target dependencies: {', '.join(table['dependencies'])}")
                for rule_id, rule_text in table.get("rules", {}).items():
                    lines.append(f"  - Rule `{rule_id}`: {rule_text}")
                for item in table["mappings"]:
                    lines.append(f"  - `{item['id']}` {item['target']}: {item.get('formula') or item.get('transformation') or ', '.join(item['sources'])}")
            for item in detail.get("mappings", []):
                lines.append(f"- Mapping `{item['id']}`: {', '.join(item['sources'])} → {item['target']} ({item['data_type']}) · {item['transformation']}")
                for name in ("meaning", "source_type", "formula", "filters", "time_basis", "rule_ids", "dependency_ids"):
                    if item.get(name):
                        value = item[name]
                        lines.append(f"  - {name}: {', '.join(value) if isinstance(value, list) else value}")
            summary = detail.get("business_summary") or {}
            for key in ("name", "background", "goal", "deliverables"):
                if summary.get(key):
                    lines.append(f"- Business {key}: {summary[key]}")
            if summary.get("flow"):
                lines.append(f"- Business flow: {' → '.join(summary['flow'])}")
            for key, value in detail.get("processing", {}).items():
                lines.append(f"- {key}: {value}")
            for item in detail.get("metrics", []):
                lines.append(f"- Metric: {item['name']} = {item['formula']} · filter: {item['filters']} · time: {item['time_basis']}")
            for rule_id, rule in detail.get("common_rules", {}).items():
                lines.append(f"- Common rule `{rule_id}`: {rule}")
            for item in p.get("acceptance_items", []):
                lines.append(f"- Acceptance `{item['id']}`: {item['criterion']}")
                for key in ("category", "subject", "verification", "origin", "review_status", "source_reference", "source_text"):
                    if item.get(key):
                        lines.append(f"  - {key}: {item[key]}")
            lines.append("")
    lines.append("## Clarification decisions")
    for question in questions:
        p = question["payload"]
        outcome = p.get("answer") or ("Deferred to technical design" if p.get("decision_type") == "TECHNICAL" else p["resolution_status"])
        linked = ", ".join(p.get("requirement_ids", []))
        lines.append(f"- `{question['artifact_id']}` v{question['version']} · {p['question']} — {outcome}")
        if linked:
            lines.append(f"  - Related requirements: {linked}")
    return "\n".join(lines) + "\n"
