from __future__ import annotations

import json
import threading
import uuid
from typing import Any

from app.store import TERMINAL, _now

psycopg: Any
dict_row: Any

try:
    import psycopg as _psycopg
    from psycopg.rows import dict_row as _dict_row

    psycopg = _psycopg
    dict_row = _dict_row
except ImportError:  # pragma: no cover - optional extra
    psycopg = None
    dict_row = None

SCHEMA = """
create table if not exists runs (
  id text primary key,
  created_at text not null,
  status text not null,
  mode text not null,
  execution text not null,
  market text not null,
  industry text not null,
  idea text,
  error text,
  report_json text,
  input_tokens integer not null default 0,
  output_tokens integer not null default 0,
  cost_usd double precision not null default 0,
  llm_calls integer not null default 0,
  latency_ms integer not null default 0,
  langsmith text not null default 'skipped'
);
create table if not exists events (
  run_id text not null,
  seq integer not null,
  created_at text not null,
  agent text not null,
  kind text not null,
  payload_json text not null,
  primary key (run_id, seq)
);
create table if not exists evidence (
  run_id text not null,
  id text not null,
  kind text not null,
  title text not null,
  url text not null,
  snippet text not null,
  source text not null,
  primary key (run_id, id)
);
"""


class PostgresStore:
    def __init__(self, url: str) -> None:
        if psycopg is None or dict_row is None:
            raise RuntimeError(
                "PostgreSQL requires psycopg. Install with: pip install 'marketmind[postgres]'"
            )
        self._lock = threading.Lock()
        self._conn = psycopg.connect(url, row_factory=dict_row)
        self._conn.autocommit = False
        with self._conn.cursor() as cur:
            cur.execute(SCHEMA)
        self._conn.commit()

    def create_run(
        self, *, mode: str, execution: str, market: str, industry: str, idea: str | None
    ) -> str:
        run_id = uuid.uuid4().hex
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """insert into runs (id, created_at, status, mode, execution, market, industry, idea)
                   values (%s, %s, 'running', %s, %s, %s, %s, %s)""",
                (run_id, _now(), mode, execution, market, industry, idea),
            )
            self._conn.commit()
        return run_id

    def add_event(self, run_id: str, kind: str, agent: str, payload: dict[str, Any]) -> int:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                "select coalesce(max(seq), 0) + 1 as n from events where run_id = %s",
                (run_id,),
            )
            row = cur.fetchone()
            seq = int(row["n"]) if row is not None else 1
            cur.execute(
                """insert into events (run_id, seq, created_at, agent, kind, payload_json)
                   values (%s, %s, %s, %s, %s, %s)""",
                (run_id, seq, _now(), agent, kind, json.dumps(payload, ensure_ascii=False)),
            )
            self._conn.commit()
        return seq

    def events_after(self, run_id: str, seq: int) -> list[dict[str, Any]]:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """select seq, agent, kind, payload_json from events
                   where run_id = %s and seq > %s order by seq""",
                (run_id, seq),
            )
            rows = cur.fetchall()
        return [
            {
                "seq": row["seq"],
                "agent": row["agent"],
                "kind": row["kind"],
                "payload": json.loads(row["payload_json"]),
            }
            for row in rows
        ]

    def add_evidence(self, run_id: str, item: dict[str, Any]) -> None:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """insert into evidence (run_id, id, kind, title, url, snippet, source)
                   values (%s, %s, %s, %s, %s, %s, %s)
                   on conflict (run_id, id) do update set
                     snippet = excluded.snippet,
                     title = excluded.title""",
                (
                    run_id,
                    item["id"],
                    item["kind"],
                    item["title"],
                    item["url"],
                    item["snippet"],
                    item["source"],
                ),
            )
            self._conn.commit()

    def list_evidence(self, run_id: str) -> list[dict[str, Any]]:
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                "select id, kind, title, url, snippet, source from evidence where run_id = %s order by id",
                (run_id,),
            )
            rows = cur.fetchall()
        return [dict(row) for row in rows]

    def finish(
        self,
        run_id: str,
        *,
        status: str,
        report: dict[str, Any],
        usage: dict[str, Any],
        langsmith: str,
        error: str | None = None,
    ) -> bool:
        with self._lock, self._conn.cursor() as cur:
            cur.execute("select status from runs where id = %s", (run_id,))
            row = cur.fetchone()
            if row is None or row["status"] in TERMINAL:
                return False
            cur.execute(
                """update runs set status = %s, report_json = %s, error = %s, input_tokens = %s,
                   output_tokens = %s, cost_usd = %s, llm_calls = %s, latency_ms = %s, langsmith = %s
                   where id = %s""",
                (
                    status,
                    json.dumps(report, ensure_ascii=False),
                    error,
                    usage.get("input_tokens", 0),
                    usage.get("output_tokens", 0),
                    usage.get("cost_usd", 0),
                    usage.get("llm_calls", 0),
                    usage.get("latency_ms", 0),
                    langsmith,
                    run_id,
                ),
            )
            self._conn.commit()
        return True

    def list_runs(self, *, limit: int = 40) -> list[dict[str, Any]]:
        bound = max(1, min(int(limit), 100))
        with self._lock, self._conn.cursor() as cur:
            cur.execute(
                """select id, created_at, status, mode, execution, market, industry, idea
                   from runs order by created_at desc, id desc limit %s""",
                (bound,),
            )
            rows = cur.fetchall()
        return [
            {
                "id": row["id"],
                "created_at": row["created_at"],
                "status": row["status"],
                "mode": row["mode"],
                "execution": row["execution"],
                "market": row["market"],
                "industry": row["industry"],
                "idea": row["idea"],
            }
            for row in rows
        ]

    def snapshot(self, run_id: str) -> dict[str, Any] | None:
        with self._lock, self._conn.cursor() as cur:
            cur.execute("select * from runs where id = %s", (run_id,))
            row = cur.fetchone()
        if row is None:
            return None
        report = json.loads(row["report_json"]) if row["report_json"] else None
        return {
            "id": row["id"],
            "status": row["status"],
            "mode": row["mode"],
            "execution": row["execution"],
            "market": row["market"],
            "industry": row["industry"],
            "idea": row["idea"],
            "error": row["error"],
            "created_at": row["created_at"],
            "report": report,
            "evidence": self.list_evidence(run_id),
            "usage": {
                "llm_calls": row["llm_calls"],
                "input_tokens": row["input_tokens"],
                "output_tokens": row["output_tokens"],
                "cost_usd": row["cost_usd"],
                "latency_ms": row["latency_ms"],
                "langsmith": row["langsmith"],
            },
        }
