from __future__ import annotations

import json
import sqlite3
import threading
import uuid
from datetime import UTC, datetime
from typing import Any


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="microseconds")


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
  cost_usd real not null default 0,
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

TERMINAL = {"complete", "partial", "failed"}


class SqliteStore:
    def __init__(self, path: str) -> None:
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("pragma busy_timeout=3000")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

    def create_run(
        self, *, mode: str, execution: str, market: str, industry: str, idea: str | None
    ) -> str:
        run_id = uuid.uuid4().hex
        with self._lock:
            self._conn.execute(
                """insert into runs (id, created_at, status, mode, execution, market, industry, idea)
                   values (?, ?, 'running', ?, ?, ?, ?, ?)""",
                (run_id, _now(), mode, execution, market, industry, idea),
            )
            self._conn.commit()
        return run_id

    def add_event(self, run_id: str, kind: str, agent: str, payload: dict[str, Any]) -> int:
        with self._lock:
            seq = self._conn.execute(
                "select coalesce(max(seq), 0) + 1 from events where run_id = ?",
                (run_id,),
            ).fetchone()[0]
            self._conn.execute(
                """insert into events (run_id, seq, created_at, agent, kind, payload_json)
                   values (?, ?, ?, ?, ?, ?)""",
                (run_id, seq, _now(), agent, kind, json.dumps(payload, ensure_ascii=False)),
            )
            self._conn.commit()
        return int(seq)

    def events_after(self, run_id: str, seq: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """select seq, agent, kind, payload_json from events
                   where run_id = ? and seq > ? order by seq""",
                (run_id, seq),
            ).fetchall()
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
        with self._lock:
            self._conn.execute(
                """insert into evidence (run_id, id, kind, title, url, snippet, source)
                   values (?, ?, ?, ?, ?, ?, ?)
                   on conflict(run_id, id) do update set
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
        with self._lock:
            rows = self._conn.execute(
                "select id, kind, title, url, snippet, source from evidence where run_id = ? order by rowid",
                (run_id,),
            ).fetchall()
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
        with self._lock:
            row = self._conn.execute("select status from runs where id = ?", (run_id,)).fetchone()
            if row is None or row["status"] in TERMINAL:
                return False
            self._conn.execute(
                """update runs set status = ?, report_json = ?, error = ?, input_tokens = ?,
                   output_tokens = ?, cost_usd = ?, llm_calls = ?, latency_ms = ?, langsmith = ?
                   where id = ?""",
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
        with self._lock:
            rows = self._conn.execute(
                """select id, created_at, status, mode, execution, market, industry, idea
                   from runs order by created_at desc, rowid desc limit ?""",
                (bound,),
            ).fetchall()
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
        with self._lock:
            row = self._conn.execute("select * from runs where id = ?", (run_id,)).fetchone()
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


Store = SqliteStore


def open_store(*, db_path: str, database_url: str = ""):
    url = (database_url or "").strip()
    if url:
        from app.store_postgres import PostgresStore

        return PostgresStore(url)
    return SqliteStore(db_path)
