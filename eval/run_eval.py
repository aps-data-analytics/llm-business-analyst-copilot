"""Evaluation harness: route accuracy + result-shape + citation checks.

Run:  python eval/run_eval.py     (exit code 0 only if every case passes)
This is the regression suite you re-run after swapping the offline engine
for an LLM, changing prompts, or adding documents.
"""
from __future__ import annotations

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from copilot import BusinessAnalystCopilot, create_sample_db  # noqa: E402


def main() -> int:
    cases = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))
    with tempfile.TemporaryDirectory() as tmp:
        db = create_sample_db(Path(tmp) / "eval.db")
        copilot = BusinessAnalystCopilot(db, ROOT / "data" / "sample_docs")
        passed = 0
        for case in cases:
            ans = copilot.ask(case["question"])
            checks = [ans.route == case["route"]]
            checks += [c in ans.columns for c in case.get("must_contain", [])]
            if "max_rows" in case:
                checks.append(0 < len(ans.rows) <= case["max_rows"])
            if case["route"] in ("sql", "hybrid"):
                checks.append(bool(ans.rows) and ans.sql is not None)
            if "source" in case:
                checks.append(any(s.chunk.source == case["source"] for s in ans.sources))
            ok = all(checks)
            passed += ok
            print(f"{'PASS' if ok else 'FAIL'}  [{ans.route:11s}] {case['question']}")
        print(f"\n{passed}/{len(cases)} evaluation cases passed "
              f"({100 * passed / len(cases):.0f}%).")
        return 0 if passed == len(cases) else 1


if __name__ == "__main__":
    raise SystemExit(main())
