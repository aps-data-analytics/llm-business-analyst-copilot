"""Offline demo — no API key, no network, standard library only.

Usage:
    python demo.py                     # run the scripted demo
    python demo.py "revenue by region" # ask one question
    python demo.py --interactive       # REPL (type 'quit' to exit)
"""
from __future__ import annotations

import sys
from pathlib import Path

from copilot import BusinessAnalystCopilot, create_sample_db, format_answer
from copilot.nl2sql import SUPPORTED_EXAMPLES

ROOT = Path(__file__).resolve().parent
DB_PATH = ROOT / "data" / "business.db"
DOCS = ROOT / "data" / "sample_docs"

DEMO_QUESTIONS = [
    "What is total revenue in 2026?",
    "Show revenue by region",
    "Top 5 products by revenue",
    "Return rate by category",
    "Average discount by channel",
    "Which high-value customers are at churn risk?",
    "How many open support tickets by priority?",
    "What is the refund window in our returns policy?",
    "How is revenue defined in our KPI definitions, and what is revenue by category?",
]


def build() -> BusinessAnalystCopilot:
    if not DB_PATH.exists():
        create_sample_db(DB_PATH)
        print(f"Created sample database: {DB_PATH}")
    return BusinessAnalystCopilot(DB_PATH, DOCS)


def main(argv: list[str]) -> int:
    copilot = build()
    if argv and argv[0] == "--interactive":
        print("Ask a business question. Examples:")
        for q in SUPPORTED_EXAMPLES:
            print(f"  - {q}")
        while True:
            try:
                question = input("\n> ").strip()
            except (EOFError, KeyboardInterrupt):
                break
            if question.lower() in {"quit", "exit", ""}:
                break
            print(format_answer(copilot.ask(question)))
        return 0
    if argv:
        print(format_answer(copilot.ask(" ".join(argv))))
        return 0

    print("=" * 72)
    print("LLM Business Analyst Copilot — OFFLINE DEMO (no API key needed)")
    print("=" * 72)
    for question in DEMO_QUESTIONS:
        print("\n" + format_answer(copilot.ask(question)))

    print("\n" + "=" * 72)
    print("GUARDRAIL DEMO — destructive SQL must be blocked:")
    for attack in ["DELETE FROM orders", "SELECT * FROM orders; DROP TABLE orders",
                   "UPDATE products SET unit_price = 1"]:
        ans = copilot.run_raw_sql(attack)
        print(f"  {attack!r} -> {ans.explanation}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
