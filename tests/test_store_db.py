import pytest
from app import store_postgres
from app.store import SqliteStore, open_store


def test_open_store_uses_sqlite_by_default():
    store = open_store(db_path=":memory:")
    assert isinstance(store, SqliteStore)
    run_id = store.create_run(
        mode="idea",
        execution="demo",
        market="UAE",
        industry="test",
        idea="x",
    )
    assert store.snapshot(run_id) is not None


def test_postgres_store_requires_psycopg(monkeypatch):
    monkeypatch.setattr(store_postgres, "psycopg", None)
    monkeypatch.setattr(store_postgres, "dict_row", None)
    with pytest.raises(RuntimeError, match="psycopg"):
        store_postgres.PostgresStore("postgresql://u:p@localhost:5432/marketmind")
