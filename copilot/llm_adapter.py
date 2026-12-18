"""Optional Gemini mode via LangChain Google GenAI.

The project runs fully offline by default. Gemini is enabled only when
``COPILOT_LLM=gemini`` is set in the process environment or in a local,
git-ignored ``.env`` file beside this project. The separate project key is
read from ``GEMINI_API_KEY`` and is never printed or stored by this code.
The default model is the free-tier-friendly ``gemini-3.5-flash-lite``.
Whether usage is actually free depends on the Google AI Studio project's
tier, quota, and billing configuration; this code does not enable billing
or fall back to a paid model/provider.

Install the optional integration with::

    python -m pip install langchain-google-genai

The LLM only *proposes* SQL. The deterministic guardrail in
``sql_guard.validate_readonly_sql`` and the read-only database connection
still decide what actually executes: LLM for language, code for safety.
"""
from __future__ import annotations

import inspect
import os
import re
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_MODEL = "gemini-3.5-flash-lite"
_GEMINI_MODES = {"gemini", "langchain-gemini", "langchain"}
_ENV_KEYS = {"COPILOT_LLM", "COPILOT_MODEL", "GEMINI_API_KEY"}

SCHEMA_PROMPT = """You are a business analyst assistant. Given the schema below,
write ONE SQLite SELECT query that answers the question.
Rules: SELECT only; no comments; always add LIMIT <= 500; return SQL only,
no markdown fences. For revenue questions use the order_revenue view and its
precomputed revenue column: SUM(revenue) WHERE status='completed'. Do NOT
recalculate revenue from quantity, unit_price, or discount_pct when using
order_revenue; unit_price exists only in products, not in order_revenue.

Schema:
customers(customer_id, customer_name, region, segment, signup_date)
products(product_id, product_name, category, unit_price)
orders(order_id, customer_id, product_id, order_date, channel, quantity, discount_pct, status)
support_tickets(ticket_id, customer_id, created_date, category, priority, status, resolution_hours)
order_revenue(order_id, customer_id, product_id, order_date, channel, quantity,
              discount_pct, status, region, segment, product_name, category, revenue)
"""


def _local_env_paths() -> list[Path]:
    """Return .env candidates in priority order, without duplicates."""
    candidates = [Path.cwd() / ".env", PROJECT_ROOT / ".env"]
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in candidates:
        resolved = path.resolve()
        if resolved not in seen:
            seen.add(resolved)
            unique.append(path)
    return unique


def load_local_env(path: str | Path | None = None) -> list[str]:
    """Load supported settings from a local .env file.

    Existing process-environment values always win, so a shell can force
    offline mode with ``COPILOT_LLM=offline`` even when .env enables Gemini.
    Only this project's three settings are imported. Returns setting names,
    never values.
    """
    paths = [Path(path)] if path is not None else _local_env_paths()
    loaded: list[str] = []
    for env_path in paths:
        if not env_path.is_file():
            continue
        for raw_line in env_path.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            if line.startswith("export "):
                line = line[7:].lstrip()
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if key not in _ENV_KEYS or key in os.environ:
                continue
            if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
                value = value[1:-1]
            os.environ[key] = value
            loaded.append(key)
        break
    return loaded


def llm_enabled() -> bool:
    load_local_env()
    return os.environ.get("COPILOT_LLM", "offline").strip().lower() in _GEMINI_MODES


def configured_model() -> str:
    load_local_env()
    return os.environ.get("COPILOT_MODEL", "").strip() or DEFAULT_MODEL


def _response_text(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        parts: list[str] = []
        for item in content:
            if isinstance(item, str):
                parts.append(item)
            elif isinstance(item, dict) and isinstance(item.get("text"), str):
                parts.append(item["text"])
        return "\n".join(parts)
    return str(content)


def _clean_sql(text: str) -> str:
    cleaned = text.strip()
    fenced = re.fullmatch(r"```(?:sql)?\s*(.*?)\s*```", cleaned,
                          flags=re.IGNORECASE | re.DOTALL)
    if fenced:
        cleaned = fenced.group(1).strip()
    return cleaned.strip("`").strip()


def generate_sql_with_llm(question: str) -> str:
    """Generate SQL with Gemini via LangChain; raise a clear setup error."""
    if not llm_enabled():
        raise RuntimeError(
            "Gemini mode is off. Set COPILOT_LLM=gemini in the environment "
            "or local .env, or use the offline engine (default).")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key or api_key == "replace-with-your-separate-gemini-api-key":
        raise RuntimeError(
            "GEMINI_API_KEY is not configured. Put the separate project key "
            "in the local .env file or process environment; do not commit it.")
    try:
        from langchain_google_genai import ChatGoogleGenerativeAI  # type: ignore
    except ImportError as exc:
        raise RuntimeError(
            "Install the optional Gemini integration first: "
            "python -m pip install langchain-google-genai"
        ) from exc

    kwargs: dict[str, object] = {
        "model": configured_model(),
        "max_retries": 2,
    }
    # Current langchain-google-genai uses api_key; older releases used
    # google_api_key. Inspect instead of guessing or catching broad errors.
    parameters = inspect.signature(ChatGoogleGenerativeAI).parameters
    if "api_key" in parameters:
        kwargs["api_key"] = api_key
    elif "google_api_key" in parameters:
        kwargs["google_api_key"] = api_key
    else:
        # Let the integration discover the already-configured environment key.
        os.environ.setdefault("GOOGLE_API_KEY", api_key)

    model = ChatGoogleGenerativeAI(**kwargs)
    reply = model.invoke(SCHEMA_PROMPT + f"\nQuestion: {question}\nSQL:")
    return _clean_sql(_response_text(reply.content))
