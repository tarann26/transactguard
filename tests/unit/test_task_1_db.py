import sqlite3
from pathlib import Path

import pytest

from transactguard.db import get_connection, get_db_path, init_db


def test_get_db_path_default(monkeypatch):
    monkeypatch.delenv("TRANSACTGUARD_DB", raising=False)
    path = get_db_path()
    assert isinstance(path, Path)
    assert path.name == "transactguard.db"


def test_get_db_path_env_override(monkeypatch):
    monkeypatch.setenv("TRANSACTGUARD_DB", "/tmp/test.db")
    path = get_db_path()
    assert path == Path("/tmp/test.db")


def test_init_db_creates_all_tables(monkeypatch, tmp_path):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("TRANSACTGUARD_DB", str(db_file))
    init_db()

    conn = sqlite3.connect(str(db_file))
    cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in cursor.fetchall()}
    conn.close()

    expected = {"accounts", "merchants", "transactions", "anomaly_events", "job_log"}
    assert expected == tables


def test_init_db_idempotent(monkeypatch, tmp_path):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("TRANSACTGUARD_DB", str(db_file))
    init_db()
    init_db()  # second call must not raise

    conn = sqlite3.connect(str(db_file))
    cursor = conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
    tables = {row[0] for row in cursor.fetchall()}
    conn.close()

    assert "accounts" in tables


def test_get_connection_row_factory(monkeypatch, tmp_path):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("TRANSACTGUARD_DB", str(db_file))
    init_db()

    conn = get_connection()
    try:
        conn.execute(
            "INSERT INTO accounts (account_id, owner_name, opened_date) VALUES (?, ?, ?)",
            ("ACC001", "Alice", "2024-01-01"),
        )
        conn.commit()
        cursor = conn.execute("SELECT * FROM accounts WHERE account_id = 'ACC001'")
        row = cursor.fetchone()
        assert row is not None
        assert row["account_id"] == "ACC001"
    finally:
        conn.close()


def test_get_connection_foreign_keys_enabled(monkeypatch, tmp_path):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("TRANSACTGUARD_DB", str(db_file))

    conn = get_connection()
    try:
        cursor = conn.execute("PRAGMA foreign_keys")
        row = cursor.fetchone()
        assert row[0] == 1
    finally:
        conn.close()


def test_foreign_key_enforcement(monkeypatch, tmp_path):
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("TRANSACTGUARD_DB", str(db_file))
    init_db()

    conn = get_connection()
    try:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO transactions (txn_id, account_id, amount, txn_ts) VALUES (?, ?, ?, ?)",
                ("TXN001", "NONEXISTENT", 100.00, "2024-01-01"),
            )
            conn.commit()
    finally:
        conn.close()
