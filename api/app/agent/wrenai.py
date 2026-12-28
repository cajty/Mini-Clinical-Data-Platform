"""Optional WrenAI SQL-generation client.

WrenAI only proposes SQL. The returned statement is always passed through the
local sql_guard, read-only runner, k-anonymity check, and audit before any row
or count reaches the agent.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from dataclasses import dataclass, field

WRENAI_TIMEOUT_SECONDS = 30
MAX_QUESTION_CHARS = 2000


class WrenAIError(RuntimeError):
    """Safe WrenAI failure message; provider response bodies are never exposed."""


@dataclass(frozen=True)
class WrenAIClient:
    """Client for the WrenAI Cloud generate_sql endpoint."""

    url: str
    project_id: int
    api_key: str = field(default="", repr=False)

    def generate_sql(self, question: str) -> str:
        """Return DuckDB-dialect SQL proposed by WrenAI; never executes SQL."""
        text = (question or "").strip()
        if not text or len(text) > MAX_QUESTION_CHARS:
            raise WrenAIError("question must be 1-2000 characters")
        body = self._post(
            {"projectId": self.project_id, "question": text, "returnSqlDialect": True}
        )
        sql = _extract_sql(body)
        if sql is None:
            raise WrenAIError("WrenAI did not return DuckDB SQL")
        return _clean_sql(sql)

    def _post(self, payload: dict[str, object]) -> object:
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        request = urllib.request.Request(
            self.url,
            data=json.dumps(payload).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=WRENAI_TIMEOUT_SECONDS) as response:
                raw = response.read()
        except urllib.error.HTTPError as exc:
            raise WrenAIError("WrenAI request was rejected") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise WrenAIError("WrenAI is unavailable") from exc
        try:
            return json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WrenAIError("WrenAI returned an invalid response") from exc


def _extract_sql(body: object) -> str | None:
    if not isinstance(body, dict):
        return None
    for key in ("dialectSql", "sql"):
        value = body.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _clean_sql(sql: str) -> str:
    text = sql.strip()
    if not text.startswith("```"):
        return text
    lines = text.splitlines()
    if len(lines) < 3 or lines[-1].strip() != "```":
        return text
    language = lines[0].strip().lower()
    if language not in {"```", "```sql", "```duckdb"}:
        return text
    return "\n".join(lines[1:-1]).strip()
