"""Read-only SQL guardrails.

Every generated query — rule-based offline or LLM-generated online — must pass
``validate_readonly_sql`` before execution, and the DB connection itself is
opened read-only (see db.connect_readonly). Two independent layers.
"""
from __future__ import annotations

import re

MAX_LIMIT = 500
DEFAULT_LIMIT = 100

_FORBIDDEN = {
    "INSERT", "UPDATE", "DELETE", "DROP", "ALTER", "CREATE", "REPLACE",
    "TRUNCATE", "PRAGMA", "ATTACH", "DETACH", "VACUUM", "REINDEX",
    "GRANT", "REVOKE", "ANALYZE",
}
# Internal catalogues a business user never needs.
_FORBIDDEN_OBJECTS = {"SQLITE_MASTER", "SQLITE_SCHEMA", "SQLITE_SEQUENCE"}


class UnsafeSQLError(ValueError):
    """Raised when a query violates the read-only policy."""


def validate_readonly_sql(sql: str) -> str:
    """Return a sanitised single SELECT/WITH statement with a capped LIMIT.

    Raises UnsafeSQLError for writes, DDL, multiple statements, comments,
    catalogue access, or anything that is not a read query.
    """
    if not sql or not sql.strip():
        raise UnsafeSQLError("Empty SQL.")
    text = sql.strip().rstrip(";").strip()
    if ";" in text:
        raise UnsafeSQLError("Multiple SQL statements are not allowed.")
    if "--" in text or "/*" in text or "*/" in text:
        raise UnsafeSQLError("SQL comments are not allowed.")
    if "\x00" in text:
        raise UnsafeSQLError("Invalid characters in SQL.")

    # Scan keywords outside string literals so 'returned' etc. stay legal.
    scrubbed = re.sub(r"'[^']*'", "''", text)
    words = re.findall(r"[A-Za-z_][A-Za-z0-9_]*", scrubbed.upper())
    if not words or words[0] not in {"SELECT", "WITH"}:
        raise UnsafeSQLError("Only SELECT (or WITH ... SELECT) queries are allowed.")
    bad = _FORBIDDEN.intersection(words)
    if bad:
        raise UnsafeSQLError(f"Forbidden keyword(s): {', '.join(sorted(bad))}.")
    bad_obj = _FORBIDDEN_OBJECTS.intersection(words)
    if bad_obj:
        raise UnsafeSQLError(f"Access to {', '.join(sorted(bad_obj))} is not allowed.")
    if words[0] == "WITH" and "SELECT" not in words:
        raise UnsafeSQLError("WITH clause must end in a SELECT.")

    limit_match = re.search(r"\bLIMIT\s+(\d+)\s*$", text, flags=re.IGNORECASE)
    if limit_match:
        if int(limit_match.group(1)) > MAX_LIMIT:
            text = text[:limit_match.start()] + f"LIMIT {MAX_LIMIT}"
    else:
        text = f"{text} LIMIT {DEFAULT_LIMIT}"
    return text
