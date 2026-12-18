"""Offline natural-language-to-SQL engine.

Deterministic intent parsing: no API key, no network, fully testable. This is
the fallback/demo brain. In production the same interface can be backed by an
LLM (see llm_adapter.py); its output still passes sql_guard before running.

Revenue definition (matches data/sample_docs/kpi_definitions.md):
completed orders only, quantity * unit_price * (1 - discount_pct).
"""
from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass
class GeneratedSQL:
    intent: str
    sql: str
    explanation: str


class UnsupportedQuestion(ValueError):
    pass


REVENUE = "SUM(revenue)"
COMPLETED = "status = 'completed'"


def _top_n(q: str, default: int = 5) -> int:
    m = re.search(r"\btop\s+(\d{1,2})\b", q)
    return max(1, min(50, int(m.group(1)))) if m else default


def _year_filter(q: str) -> tuple[str, str]:
    m = re.search(r"\b(202[4-9])\b", q)
    if m:
        return f" AND substr(order_date,1,4) = '{m.group(1)}'", f" in {m.group(1)}"
    return "", ""


def generate_sql(question: str) -> GeneratedSQL:
    q = " " + question.lower().strip().rstrip("?") + " "
    year_sql, year_label = _year_filter(q)
    n = _top_n(q)

    # --- Support operations -------------------------------------------------
    if "ticket" in q or "support" in q:
        if "unresolved" in q or "open" in q:
            return GeneratedSQL("open_tickets_by_priority",
                "SELECT priority, COUNT(*) AS open_tickets FROM support_tickets "
                "WHERE status IN ('Open','In Progress') GROUP BY priority "
                "ORDER BY open_tickets DESC",
                "Unresolved tickets grouped by priority.")
        if "resolution" in q or "resolve" in q:
            return GeneratedSQL("avg_resolution_hours",
                "SELECT priority, COUNT(*) AS resolved_tickets, "
                "ROUND(AVG(resolution_hours),1) AS avg_resolution_hours "
                "FROM support_tickets WHERE resolution_hours IS NOT NULL "
                "GROUP BY priority ORDER BY avg_resolution_hours DESC",
                "Average resolution time by priority (resolved/closed only).")
        return GeneratedSQL("tickets_by_category",
            "SELECT category, COUNT(*) AS tickets FROM support_tickets "
            "GROUP BY category ORDER BY tickets DESC",
            "Ticket volume by category.")

    # --- Churn / retention risk --------------------------------------------
    if "churn" in q or "at risk" in q or "inactive" in q or "not ordered" in q:
        return GeneratedSQL("churn_risk_customers",
            "SELECT c.customer_name, c.region, c.segment, "
            "MAX(o.order_date) AS last_order_date, "
            "ROUND(SUM(o.revenue),2) AS lifetime_revenue "
            "FROM order_revenue o JOIN customers c ON c.customer_id = o.customer_id "
            f"WHERE o.{COMPLETED} GROUP BY c.customer_id "
            "HAVING last_order_date < date((SELECT MAX(order_date) FROM orders), '-90 days') "
            f"ORDER BY lifetime_revenue DESC LIMIT {n}",
            "High-value customers with no completed order in the last 90 days "
            "of the dataset — a simple, explainable churn-risk proxy.")

    # --- Returns -------------------------------------------------------------
    if "return" in q:
        dim = "category" if "categor" in q else "region" if "region" in q else "product_name"
        return GeneratedSQL("return_rate",
            f"SELECT {dim}, COUNT(*) AS orders, "
            "SUM(CASE WHEN status='returned' THEN 1 ELSE 0 END) AS returned, "
            "ROUND(100.0 * SUM(CASE WHEN status='returned' THEN 1 ELSE 0 END) / COUNT(*), 2) "
            f"AS return_rate_pct FROM order_revenue WHERE status != 'cancelled'{year_sql} "
            f"GROUP BY {dim} ORDER BY return_rate_pct DESC LIMIT {max(n,10)}",
            f"Return rate by {dim.replace('_',' ')} (cancelled orders excluded).")

    # --- Discount analysis ---------------------------------------------------
    if "discount" in q:
        dim = "channel" if "channel" in q else "category" if "categor" in q else "region"
        return GeneratedSQL("discount_by_dimension",
            f"SELECT {dim}, COUNT(*) AS completed_orders, "
            "ROUND(100*AVG(discount_pct),2) AS avg_discount_pct, "
            f"ROUND({REVENUE},2) AS revenue FROM order_revenue "
            f"WHERE {COMPLETED}{year_sql} GROUP BY {dim} ORDER BY avg_discount_pct DESC",
            f"Average discount and revenue by {dim}: are discounts buying revenue?")

    # --- Top products / customers -------------------------------------------
    if "product" in q and any(w in q for w in ("top", "best", "highest", "most")):
        return GeneratedSQL("top_products",
            "SELECT product_name, category, COUNT(*) AS completed_orders, "
            f"ROUND({REVENUE},2) AS revenue FROM order_revenue "
            f"WHERE {COMPLETED}{year_sql} GROUP BY product_name, category "
            f"ORDER BY revenue DESC LIMIT {n}",
            f"Top {n} products by completed-order revenue{year_label}.")
    if "customer" in q and any(w in q for w in ("top", "best", "highest", "most", "spend")):
        return GeneratedSQL("top_customers",
            "SELECT c.customer_name, c.region, c.segment, COUNT(*) AS completed_orders, "
            "ROUND(SUM(o.revenue),2) AS revenue FROM order_revenue o "
            "JOIN customers c ON c.customer_id = o.customer_id "
            f"WHERE o.{COMPLETED}{year_sql.replace('order_date','o.order_date')} "
            f"GROUP BY c.customer_id ORDER BY revenue DESC LIMIT {n}",
            f"Top {n} customers by completed-order revenue{year_label}.")

    # --- Revenue breakdowns ---------------------------------------------------
    dims = [("region", "region"), ("categor", "category"), ("channel", "channel"),
            ("segment", "segment"), ("month", "substr(order_date,1,7) AS month"),
            ("monthly", "substr(order_date,1,7) AS month")]
    if "revenue" in q or "sales" in q:
        for key, expr in dims:
            if key in q:
                label = expr.split(" AS ")[-1]
                order = "month" if label == "month" else "revenue DESC"
                return GeneratedSQL(f"revenue_by_{label}",
                    f"SELECT {expr}, COUNT(*) AS completed_orders, "
                    f"ROUND({REVENUE},2) AS revenue FROM order_revenue "
                    f"WHERE {COMPLETED}{year_sql} GROUP BY {label} ORDER BY {order}",
                    f"Completed-order revenue by {label}{year_label}.")
        return GeneratedSQL("total_revenue",
            "SELECT COUNT(*) AS completed_orders, "
            f"ROUND({REVENUE},2) AS total_revenue, "
            "ROUND(AVG(revenue),2) AS avg_order_value FROM order_revenue "
            f"WHERE {COMPLETED}{year_sql}",
            f"Total revenue, order count and average order value{year_label}.")

    if "average order" in q or "aov" in q:
        return GeneratedSQL("avg_order_value",
            "SELECT channel, COUNT(*) AS completed_orders, "
            "ROUND(AVG(revenue),2) AS avg_order_value FROM order_revenue "
            f"WHERE {COMPLETED}{year_sql} GROUP BY channel ORDER BY avg_order_value DESC",
            "Average order value by channel.")

    if "order" in q and ("how many" in q or "count" in q or "number" in q):
        return GeneratedSQL("orders_by_status",
            f"SELECT status, COUNT(*) AS orders FROM orders WHERE 1=1{year_sql} "
            "GROUP BY status ORDER BY orders DESC",
            f"Order count by status{year_label}.")

    raise UnsupportedQuestion(
        "I could not map that to a supported analysis yet. Try revenue by "
        "region/category/channel/month, top products/customers, return rate, "
        "discount impact, churn-risk customers, or support-ticket questions — "
        "or ask about a policy/KPI definition from the business documents.")


SUPPORTED_EXAMPLES = [
    "What is total revenue in 2026?",
    "Show revenue by region",
    "Monthly revenue trend",
    "Top 5 products by revenue",
    "Top 10 customers by spend",
    "Return rate by category",
    "Average discount by channel",
    "Which high-value customers are at churn risk?",
    "How many open support tickets by priority?",
    "Average ticket resolution time by priority",
]
