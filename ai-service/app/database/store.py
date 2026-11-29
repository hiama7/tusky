"""Stored analyses and the log of what was spent. The only tables this service writes."""

from __future__ import annotations

from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

_COLUMNS = (
    "id, kind, subject_id, status, input_hash, prompt_version, body, model_version, llm_provider, llm_model, "
    "data_as_of, generated_at, approved_at, approved_by"
)


def save(conn: psycopg.Connection, kind: str, subject_id: int, result: dict, model_version: str | None) -> dict:
    usage = result.get("usage") or {}
    return conn.execute(
        f"""insert into ai_analyses (kind, subject_id, status, input_hash, prompt_version, body, model_version,
                                     llm_provider, llm_model, data_as_of, generated_at)
            values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) returning {_COLUMNS}""",
        (kind, subject_id, result["status"], result["input_hash"], result["prompt_version"], Jsonb(result), model_version,
         usage.get("provider"), usage.get("model"), result["data_as_of"], result["generated_at"]),
    ).fetchone()


def find(conn, kind: str, subject_id: int, input_hash: str, statuses: list[str]) -> dict | None:
    """An earlier result for exactly these inputs, newest first."""
    return conn.execute(
        f"""select {_COLUMNS} from ai_analyses
             where kind = %s and subject_id = %s and input_hash = %s and status = any(%s)
             order by generated_at desc, id desc limit 1""",
        (kind, subject_id, input_hash, statuses),
    ).fetchone()


def latest(conn, kind: str, subject_id: int) -> dict | None:
    return conn.execute(
        f"select {_COLUMNS} from ai_analyses where kind = %s and subject_id = %s order by generated_at desc, id desc limit 1",
        (kind, subject_id),
    ).fetchone()


def approved(conn, kind: str, subject_id: int) -> dict | None:
    return conn.execute(
        f"""select {_COLUMNS} from ai_analyses where kind = %s and subject_id = %s and approved_at is not null
             order by approved_at desc, id desc limit 1""",
        (kind, subject_id),
    ).fetchone()


def approve(conn, analysis_id: int, approved_by: str) -> dict | None:
    """Only a text that passed the checks can be approved; it replaces the subject's earlier one."""
    row = conn.execute("select kind, subject_id from ai_analyses where id = %s and status = 'ok'", (analysis_id,)).fetchone()
    if not row:
        return None
    withdraw(conn, row["kind"], row["subject_id"])
    return conn.execute(
        f"update ai_analyses set approved_at = now(), approved_by = %s where id = %s returning {_COLUMNS}",
        (approved_by, analysis_id),
    ).fetchone()


def withdraw(conn, kind: str, subject_id: int) -> int:
    return conn.execute(
        "update ai_analyses set approved_at = null, approved_by = null where kind = %s and subject_id = %s and approved_at is not null",
        (kind, subject_id),
    ).rowcount


def log(conn, kind: str, subject_id: int, status: str, duration_ms: int, *, usage: dict | None = None, error: str | None = None) -> None:
    usage = usage or {}
    conn.execute(
        """insert into ai_analysis_logs (kind, subject_id, status, attempts, input_tokens, output_tokens, duration_ms,
                                         llm_provider, llm_model, error)
           values (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (kind, subject_id, status, usage.get("attempts", 0), usage.get("input_tokens"), usage.get("output_tokens"),
         duration_ms, usage.get("provider"), usage.get("model"), error),
    )


def generated_since(conn, since: datetime) -> int:
    """Requests since then that reached, or tried to reach, the model."""
    return conn.execute(
        "select count(*) as n from ai_analysis_logs where created_at >= %s and (attempts > 0 or status = 'error')", (since,)
    ).fetchone()["n"]


def usage_summary(conn, since: datetime) -> dict:
    totals = conn.execute(
        """select status, count(*) as requests, coalesce(sum(input_tokens), 0) as input_tokens,
                  coalesce(sum(output_tokens), 0) as output_tokens
             from ai_analysis_logs where created_at >= %s group by status order by status""",
        (since,),
    ).fetchall()
    errors = conn.execute(
        """select kind, subject_id, error, created_at from ai_analysis_logs
            where status = 'error' and created_at >= %s order by created_at desc limit 5""",
        (since,),
    ).fetchall()
    return {"since": since, "by_status": totals, "recent_errors": errors}
