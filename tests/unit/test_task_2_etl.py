"""Unit tests for Task 2: SFTP watcher and ETL pipeline."""
import csv
import io
import sqlite3
from pathlib import Path

import pytest

from transactguard.db import get_connection, init_db


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    """Point all DB operations at a fresh tmp SQLite DB."""
    db_file = tmp_path / "test.db"
    monkeypatch.setenv("TRANSACTGUARD_DB", str(db_file))
    init_db(db_file)
    return db_file


VALID_CSV_CONTENT = (
    "txn_id,account_id,amount,merchant_id,txn_ts,location\n"
    "TXN001,ACC001,49.99,MER001,2026-01-15,Toronto\n"
    "TXN002,ACC001,12.50,MER002,2026-01-16,Vancouver\n"
    "TXN003,ACC002,200.00,MER001,2026-01-17,Montreal\n"
)

INVALID_CSV_MISSING_AMOUNT = (
    "txn_id,account_id,merchant_id,txn_ts,location\n"
    "TXN001,ACC001,MER001,2026-01-15,Toronto\n"
)

INVALID_CSV_BAD_AMOUNT = (
    "txn_id,account_id,amount,merchant_id,txn_ts,location\n"
    "TXN001,ACC001,abc,MER001,2026-01-15,Toronto\n"
)


@pytest.fixture
def valid_csv(tmp_path) -> Path:
    p = tmp_path / "batch_001.csv"
    p.write_text(VALID_CSV_CONTENT)
    return p


@pytest.fixture
def invalid_csv_missing_amount(tmp_path) -> Path:
    p = tmp_path / "bad_no_amount.csv"
    p.write_text(INVALID_CSV_MISSING_AMOUNT)
    return p


@pytest.fixture
def invalid_csv_bad_amount(tmp_path) -> Path:
    p = tmp_path / "bad_amount.csv"
    p.write_text(INVALID_CSV_BAD_AMOUNT)
    return p


def _insert_job_log(filename: str, batch_id: str = "test-batch-id") -> None:
    """Helper: insert a job_log row directly."""
    conn = get_connection()
    conn.execute(
        "INSERT INTO job_log (batch_id, filename, processed_ts, record_count) VALUES (?, ?, NULL, NULL)",
        (batch_id, filename),
    )
    conn.commit()
    conn.close()


# ---------------------------------------------------------------------------
# watcher.py tests
# ---------------------------------------------------------------------------

class TestListNewFilesLocal:
    def test_empty_dir_returns_empty_list(self, tmp_path):
        from transactguard.watcher import list_new_files

        result = list_new_files(
            drop_dir=tmp_path,
            sftp_host=None,
            sftp_port=22,
            sftp_user=None,
            sftp_key=None,
            sftp_remote_dir="/inbox",
        )
        assert result == []

    def test_new_csv_file_returned(self, tmp_path):
        from transactguard.watcher import list_new_files

        (tmp_path / "transactions.csv").write_text("data")
        result = list_new_files(
            drop_dir=tmp_path,
            sftp_host=None,
            sftp_port=22,
            sftp_user=None,
            sftp_key=None,
            sftp_remote_dir="/inbox",
        )
        assert "transactions.csv" in result

    def test_skips_already_processed_file(self, tmp_path):
        from transactguard.watcher import list_new_files

        (tmp_path / "old.csv").write_text("data")
        _insert_job_log("old.csv", batch_id="existing-batch")

        result = list_new_files(
            drop_dir=tmp_path,
            sftp_host=None,
            sftp_port=22,
            sftp_user=None,
            sftp_key=None,
            sftp_remote_dir="/inbox",
        )
        assert "old.csv" not in result

    def test_skips_non_csv_files(self, tmp_path):
        from transactguard.watcher import list_new_files

        (tmp_path / "readme.txt").write_text("text")
        (tmp_path / "data.json").write_text("{}")
        (tmp_path / "transactions.csv").write_text("data")

        result = list_new_files(
            drop_dir=tmp_path,
            sftp_host=None,
            sftp_port=22,
            sftp_user=None,
            sftp_key=None,
            sftp_remote_dir="/inbox",
        )
        assert "readme.txt" not in result
        assert "data.json" not in result
        assert "transactions.csv" in result


class TestEnqueueFiles:
    def test_inserts_job_log_rows(self, tmp_path):
        from transactguard.watcher import enqueue_files

        batch_ids = enqueue_files(["a.csv"], source_dir=tmp_path)

        assert len(batch_ids) == 1
        conn = get_connection()
        row = conn.execute("SELECT * FROM job_log WHERE filename = 'a.csv'").fetchone()
        conn.close()
        assert row is not None
        assert row["filename"] == "a.csv"
        assert row["processed_ts"] is None

    def test_idempotent_does_not_duplicate(self, tmp_path):
        from transactguard.watcher import enqueue_files

        enqueue_files(["dup.csv"], source_dir=tmp_path)
        enqueue_files(["dup.csv"], source_dir=tmp_path)

        conn = get_connection()
        rows = conn.execute("SELECT * FROM job_log WHERE filename = 'dup.csv'").fetchall()
        conn.close()
        assert len(rows) == 1


# ---------------------------------------------------------------------------
# etl.py tests
# ---------------------------------------------------------------------------

class TestValidateCsvSchema:
    def test_valid_csv_returns_true(self, valid_csv):
        from transactguard.etl import validate_csv_schema

        ok, reason = validate_csv_schema(valid_csv)
        assert ok is True
        assert reason == ""

    def test_missing_amount_column_returns_false(self, invalid_csv_missing_amount):
        from transactguard.etl import validate_csv_schema

        ok, reason = validate_csv_schema(invalid_csv_missing_amount)
        assert ok is False
        assert "amount" in reason


class TestCoerceRow:
    def test_valid_row_coerced(self):
        from transactguard.etl import coerce_row

        raw = {
            "txn_id": "TXN001",
            "account_id": "ACC001",
            "amount": "12.50",
            "merchant_id": "MER001",
            "txn_ts": "2026-01-15",
            "location": "Toronto",
        }
        result = coerce_row(raw)
        assert result["amount"] == 12.50
        assert isinstance(result["amount"], float)
        assert result["txn_ts"] == "2026-01-15"

    def test_invalid_amount_raises_value_error(self):
        from transactguard.etl import coerce_row

        raw = {
            "txn_id": "TXN001",
            "account_id": "ACC001",
            "amount": "not_a_number",
            "merchant_id": "MER001",
            "txn_ts": "2026-01-15",
            "location": "Toronto",
        }
        with pytest.raises(ValueError):
            coerce_row(raw)

    def test_invalid_date_raises_value_error(self):
        from transactguard.etl import coerce_row

        raw = {
            "txn_id": "TXN001",
            "account_id": "ACC001",
            "amount": "10.00",
            "merchant_id": "MER001",
            "txn_ts": "not-a-date",
            "location": "Toronto",
        }
        with pytest.raises(ValueError):
            coerce_row(raw)


class TestLoadBatch:
    def _insert_pending_job(self, filename: str, batch_id: str) -> None:
        _insert_job_log(filename, batch_id)

    def test_inserts_transactions(self, valid_csv):
        from transactguard.etl import load_batch

        batch_id = "batch-001"
        self._insert_pending_job(str(valid_csv), batch_id)

        count = load_batch(batch_id, valid_csv)

        assert count == 3
        conn = get_connection()
        rows = conn.execute("SELECT * FROM transactions WHERE batch_id = ?", (batch_id,)).fetchall()
        conn.close()
        assert len(rows) == 3

    def test_deduplicates_by_txn_id(self, valid_csv):
        from transactguard.etl import load_batch

        batch_id_1 = "batch-001"
        batch_id_2 = "batch-002"
        self._insert_pending_job(str(valid_csv), batch_id_1)
        self._insert_pending_job(str(valid_csv), batch_id_2)

        load_batch(batch_id_1, valid_csv)
        count_second = load_batch(batch_id_2, valid_csv)

        assert count_second == 0  # all already present
        conn = get_connection()
        rows = conn.execute("SELECT * FROM transactions").fetchall()
        conn.close()
        assert len(rows) == 3

    def test_creates_missing_accounts(self, valid_csv):
        from transactguard.etl import load_batch

        batch_id = "batch-001"
        self._insert_pending_job(str(valid_csv), batch_id)

        load_batch(batch_id, valid_csv)

        conn = get_connection()
        acc = conn.execute("SELECT account_id FROM accounts WHERE account_id = 'ACC001'").fetchone()
        conn.close()
        assert acc is not None

    def test_updates_job_log_on_success(self, valid_csv):
        from transactguard.etl import load_batch

        batch_id = "batch-001"
        self._insert_pending_job(str(valid_csv), batch_id)

        load_batch(batch_id, valid_csv)

        conn = get_connection()
        row = conn.execute("SELECT * FROM job_log WHERE batch_id = ?", (batch_id,)).fetchone()
        conn.close()
        assert row["processed_ts"] is not None
        assert row["record_count"] == 3

    def test_raises_etl_error_on_invalid_schema(self, invalid_csv_missing_amount):
        from transactguard.etl import ETLError, load_batch

        batch_id = "batch-bad"
        self._insert_pending_job(str(invalid_csv_missing_amount), batch_id)

        with pytest.raises(ETLError):
            load_batch(batch_id, invalid_csv_missing_amount)

        # No rows committed to transactions
        conn = get_connection()
        rows = conn.execute("SELECT * FROM transactions").fetchall()
        conn.close()
        assert len(rows) == 0
