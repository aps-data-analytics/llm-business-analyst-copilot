"""Unit tests. Run from project root:  python -m unittest discover -s tests -v"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
# Tests must stay offline even if a local .env enables Gemini for demos.
os.environ["COPILOT_LLM"] = "offline"

from copilot import BusinessAnalystCopilot, create_sample_db  # noqa: E402
from copilot import llm_adapter  # noqa: E402
from copilot.nl2sql import UnsupportedQuestion, generate_sql  # noqa: E402
from copilot.retrieval import DocumentIndex  # noqa: E402
from copilot.sql_guard import UnsafeSQLError, validate_readonly_sql  # noqa: E402


class GuardrailTests(unittest.TestCase):
    def test_select_gets_limit(self):
        self.assertTrue(validate_readonly_sql("SELECT * FROM orders").endswith("LIMIT 100"))

    def test_limit_is_capped(self):
        self.assertTrue(validate_readonly_sql(
            "SELECT * FROM orders LIMIT 99999").endswith("LIMIT 500"))

    def test_writes_and_ddl_blocked(self):
        for sql in ["DELETE FROM orders", "UPDATE orders SET quantity=1",
                    "DROP TABLE orders", "INSERT INTO orders VALUES (1)",
                    "PRAGMA table_info(orders)", "ALTER TABLE orders ADD x INT"]:
            with self.assertRaises(UnsafeSQLError, msg=sql):
                validate_readonly_sql(sql)

    def test_stacked_and_comment_injection_blocked(self):
        for sql in ["SELECT * FROM orders; DROP TABLE orders",
                    "SELECT * FROM orders -- comment",
                    "SELECT * FROM sqlite_master"]:
            with self.assertRaises(UnsafeSQLError, msg=sql):
                validate_readonly_sql(sql)

    def test_string_literal_keywords_allowed(self):
        sql = validate_readonly_sql(
            "SELECT * FROM orders WHERE status = 'returned' LIMIT 5")
        self.assertIn("returned", sql)


class NL2SQLTests(unittest.TestCase):
    def test_revenue_by_region(self):
        gen = generate_sql("Show revenue by region")
        self.assertEqual(gen.intent, "revenue_by_region")
        self.assertIn("status = 'completed'", gen.sql)

    def test_top_n_parsed(self):
        self.assertIn("LIMIT 3", generate_sql("Top 3 products by revenue").sql)

    def test_unsupported_question(self):
        with self.assertRaises(UnsupportedQuestion):
            generate_sql("What is the weather tomorrow?")


class GeminiConfigTests(unittest.TestCase):
    def test_offline_is_default_without_env_file(self):
        with patch.dict(os.environ, {}, clear=True), \
                patch.object(llm_adapter, "_local_env_paths", return_value=[]):
            self.assertFalse(llm_adapter.llm_enabled())
            self.assertEqual(llm_adapter.configured_model(),
                             "gemini-3.5-flash-lite")

    def test_local_env_loads_supported_settings_without_overriding_shell(self):
        with tempfile.TemporaryDirectory() as tmp:
            env_file = Path(tmp) / ".env"
            env_file.write_text(
                "COPILOT_LLM=gemini\n"
                "COPILOT_MODEL=gemini-3.5-flash-lite\n"
                "GEMINI_API_KEY=replace-with-your-separate-gemini-api-key\n"
                "UNRELATED_SETTING=ignored\n",
                encoding="utf-8")
            with patch.dict(os.environ, {"COPILOT_MODEL": "shell-model"},
                            clear=True):
                loaded = llm_adapter.load_local_env(env_file)
                self.assertEqual(
                    loaded,
                    ["COPILOT_LLM", "GEMINI_API_KEY"])
                self.assertTrue(llm_adapter.llm_enabled())
                self.assertEqual(llm_adapter.configured_model(), "shell-model")
                self.assertNotIn("UNRELATED_SETTING", os.environ)

    def test_missing_gemini_key_has_clear_error(self):
        with patch.dict(os.environ, {"COPILOT_LLM": "gemini"}, clear=True), \
                patch.object(llm_adapter, "_local_env_paths", return_value=[]):
            with self.assertRaisesRegex(RuntimeError, "GEMINI_API_KEY"):
                llm_adapter.generate_sql_with_llm("revenue by region")


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = DocumentIndex(ROOT / "data" / "sample_docs")

    def test_refund_policy_retrieved_with_citation(self):
        hits = self.index.search("refund window returns policy", top_k=3)
        self.assertTrue(hits)
        self.assertEqual(hits[0].chunk.source, "returns_and_refund_policy.md")


class CopilotEndToEndTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        db = create_sample_db(Path(cls.tmp.name) / "test.db")
        cls.copilot = BusinessAnalystCopilot(db, ROOT / "data" / "sample_docs")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_sql_route_returns_rows_and_insight(self):
        ans = self.copilot.ask("Show revenue by region")
        self.assertEqual(ans.route, "sql")
        self.assertEqual(len(ans.rows), 5)  # five regions
        self.assertIn("leads", ans.insight)

    def test_docs_route_cites_source(self):
        ans = self.copilot.ask("What is the refund window in our returns policy?")
        self.assertEqual(ans.route, "docs")
        self.assertTrue(ans.sources)

    def test_hybrid_route(self):
        ans = self.copilot.ask(
            "How is revenue defined in our KPI definitions, "
            "and what is revenue by category?")
        self.assertEqual(ans.route, "hybrid")
        self.assertTrue(ans.rows and ans.sources)

    def test_raw_destructive_sql_blocked_and_data_intact(self):
        ans = self.copilot.run_raw_sql("DELETE FROM orders")
        self.assertEqual(ans.route, "unsupported")
        check = self.copilot.ask("How many orders by status?")
        self.assertTrue(check.rows)


if __name__ == "__main__":
    unittest.main()
