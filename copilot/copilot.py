"""Copilot orchestration: route -> retrieve and/or query -> cited answer."""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import llm_adapter
from .db import connect_readonly
from .nl2sql import UnsupportedQuestion, generate_sql
from .retrieval import DocumentIndex, Retrieved
from .sql_guard import UnsafeSQLError, validate_readonly_sql

DOC_HINTS = ("policy", "define", "definition", "kpi", "sla", "playbook",
             "guideline", "rule", "process", "why", "meaning", "target",
             "refund window", "discount approval", "escalation")
DATA_HINTS = ("revenue", "sales", "top", "return rate", "discount",
              "customer", "product", "ticket", "order", "churn", "region",
              "channel", "month", "average")


@dataclass
class Answer:
    question: str
    route: str                       # "sql" | "docs" | "hybrid" | "unsupported"
    explanation: str = ""
    sql: str | None = None
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    sources: list[Retrieved] = field(default_factory=list)
    insight: str = ""


def _insight(rows: list[tuple], columns: list[str]) -> str:
    """One-line, numbers-only takeaway a business user can act on."""
    if not rows:
        return "No matching records — check the filters or time period."
    if len(rows) == 1:
        pairs = ", ".join(f"{c} = {v}" for c, v in zip(columns, rows[0]))
        return f"Result: {pairs}."
    numeric = [i for i, c in enumerate(columns)
               if all(isinstance(r[i], (int, float)) for r in rows)]
    if numeric:
        i = numeric[-1]
        total = sum(r[i] for r in rows)
        top = max(rows, key=lambda r: r[i])
        if "pct" in columns[i] or "rate" in columns[i]:
            return (f"{top[0]} is highest at {columns[i]} = {top[i]} — "
                    "compare against the policy threshold before acting.")
        if total:
            return (f"{top[0]} leads with {columns[i]} = {top[i]:,} "
                    f"({100 * top[i] / total:.1f}% of the {total:,.0f} total shown).")
    return f"{len(rows)} rows returned; first row: {rows[0]}."


class BusinessAnalystCopilot:
    def __init__(self, db_path: str | Path, docs_dir: str | Path):
        self.db_path = Path(db_path)
        self.index = DocumentIndex(docs_dir)

    def ask(self, question: str) -> Answer:
        q = question.lower()
        wants_docs = any(h in q for h in DOC_HINTS)
        wants_data = any(h in q for h in DATA_HINTS)
        # Policy/SLA/definition questions mention data nouns ("discount",
        # "tickets") without asking for a metric — keep them docs-only unless
        # an explicit metric request is present (that is the hybrid case).
        metric_request = any(p in q for p in (
            "revenue by", "sales by", "return rate", "average discount",
            "how many", "top ", "trend", "total revenue", "churn risk"))
        if wants_docs and not metric_request:
            wants_data = False
        sources = self.index.search(question, top_k=3) if wants_docs else []

        if wants_docs and not wants_data:
            return Answer(question, "docs",
                          explanation="Answered from business documents (cited below).",
                          sources=sources,
                          insight=sources[0].chunk.text if sources else
                          "No relevant document found.")

        try:
            if llm_adapter.llm_enabled():
                raw_sql = llm_adapter.generate_sql_with_llm(question)
                intent, explanation = "llm_generated", "SQL proposed by LLM, guardrail-checked."
            else:
                gen = generate_sql(question)
                raw_sql, intent, explanation = gen.sql, gen.intent, gen.explanation
            safe_sql = validate_readonly_sql(raw_sql)
        except (UnsupportedQuestion, UnsafeSQLError, RuntimeError) as exc:
            if sources:
                return Answer(question, "docs", explanation=str(exc), sources=sources,
                              insight=sources[0].chunk.text)
            return Answer(question, "unsupported", explanation=str(exc))

        conn = connect_readonly(self.db_path)
        try:
            cursor = conn.execute(safe_sql)
            columns = [d[0] for d in cursor.description]
            rows = [tuple(r) for r in cursor.fetchall()]
        except sqlite3.Error as exc:
            return Answer(question, "unsupported",
                          explanation=f"Query failed safely: {exc}", sql=safe_sql)
        finally:
            conn.close()

        route = "hybrid" if sources else "sql"
        return Answer(question, route, explanation=explanation, sql=safe_sql,
                      columns=columns, rows=rows, sources=sources,
                      insight=_insight(rows, columns))

    def run_raw_sql(self, sql: str) -> Answer:
        """Power-user path: arbitrary SQL, still guardrail + read-only enforced."""
        try:
            safe_sql = validate_readonly_sql(sql)
        except UnsafeSQLError as exc:
            return Answer(sql, "unsupported", explanation=f"Blocked: {exc}")
        conn = connect_readonly(self.db_path)
        try:
            cursor = conn.execute(safe_sql)
            columns = [d[0] for d in cursor.description]
            rows = [tuple(r) for r in cursor.fetchall()]
        finally:
            conn.close()
        return Answer(sql, "sql", explanation="Raw SQL (guardrail-checked).",
                      sql=safe_sql, columns=columns, rows=rows,
                      insight=_insight(rows, columns))


def format_answer(ans: Answer) -> str:
    lines = [f"Q: {ans.question}", f"Route: {ans.route}"]
    if ans.explanation:
        lines.append(f"How: {ans.explanation}")
    if ans.sql:
        lines.append(f"SQL: {ans.sql}")
    if ans.columns:
        lines.append(" | ".join(ans.columns))
        lines.append("-+-".join("-" * len(c) for c in ans.columns))
        for row in ans.rows[:15]:
            lines.append(" | ".join(f"{v:,}" if isinstance(v, (int, float)) else str(v)
                                     for v in row))
        if len(ans.rows) > 15:
            lines.append(f"... ({len(ans.rows) - 15} more rows)")
    if ans.insight:
        lines.append(f"Insight: {ans.insight}")
    for src in ans.sources:
        lines.append(f"Source [{src.chunk.source} · {src.chunk.heading} · "
                     f"score {src.score}]: {src.chunk.text[:220]}")
    return "\n".join(lines)
