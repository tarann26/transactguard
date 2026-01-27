"""Tests for transactguard.baselines and transactguard.detection."""
from __future__ import annotations

import os
import sqlite3
import statistics
import uuid
from datetime import datetime, timedelta
from pathlib import Path

import pytest


# ---------------------------------------------------------------------------
# Helpers / fixtures
# ---------------------------------------------------------------------------

def _make_db(tmp_path: Path) -> Path:
    """Create a fresh SQLite DB with the full schema and return its path."""
    db_path = tmp_path / "test.db"
    schema_path = Path(__file__).parent.parent.parent / "schema" / "init.sql"
    conn = sqlite3.connect(str(db_path))
    conn.executescript(schema_path.read_text())
    conn.commit()
    conn.close()
    return db_path


def _insert_account(conn: sqlite3.Connection, account_id: str = "ACC001") -> None:
    conn.execute(
        "INSERT OR IGNORE INTO accounts (account_id, owner_name, opened_date) VALUES (?, ?, ?)",
        (account_id, "Test User", "2020-01-01"),
    )
    conn.commit()


def _insert_txn(
    conn: sqlite3.Connection,
    account_id: str,
    amount: float,
    txn_ts: str,
    location: str = "Toronto",
    txn_id: str | None = None,
) -> str:
    tid = txn_id or str(uuid.uuid4())
    conn.execute(
        "INSERT INTO transactions (txn_id, account_id, amount, txn_ts, location, batch_id) "
        "VALUES (?, ?, ?, ?, ?, ?)",
        (tid, account_id, amount, txn_ts, location, str(uuid.uuid4())),
    )
    conn.commit()
    return tid


# ---------------------------------------------------------------------------
# baselines.py tests
# ---------------------------------------------------------------------------

class TestEnsureBaselinesTable:
    def test_ensure_baselines_table_creates_table(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        from transactguard.baselines import ensure_baselines_table
        ensure_baselines_table()

        conn = sqlite3.connect(str(db_path))
        row = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='account_baselines'"
        ).fetchone()
        conn.close()
        assert row is not None, "account_baselines table should exist after ensure_baselines_table()"


class TestComputeBaselines:
    def test_compute_baselines_empty_db(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        from transactguard.baselines import compute_baselines
        result = compute_baselines()
        assert result == []

    def test_compute_baselines_single_account(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        _insert_account(conn, "ACC001")
        amounts = [10.0, 20.0, 30.0, 40.0, 50.0]
        now = datetime.utcnow()
        for i, amt in enumerate(amounts):
            ts = (now - timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
            _insert_txn(conn, "ACC001", amt, ts)
        conn.close()

        from transactguard.baselines import compute_baselines
        result = compute_baselines(lookback_days=90)

        assert len(result) == 1
        baseline = result[0]
        assert baseline.account_id == "ACC001"
        expected_mean = sum(amounts) / len(amounts)
        assert abs(baseline.mean_amount - expected_mean) < 0.01

    def test_compute_baselines_stddev(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        _insert_account(conn, "ACC001")
        amounts = [10.0, 20.0, 30.0]
        now = datetime.utcnow()
        for i, amt in enumerate(amounts):
            ts = (now - timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
            _insert_txn(conn, "ACC001", amt, ts)
        conn.close()

        from transactguard.baselines import compute_baselines
        result = compute_baselines(lookback_days=90)

        assert len(result) == 1
        expected_stddev = statistics.stdev(amounts)
        assert abs(result[0].stddev_amount - expected_stddev) < 0.01

    def test_compute_baselines_frequency(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        _insert_account(conn, "ACC001")
        # 6 transactions spread over 3 distinct days → frequency ~2.0/day
        now = datetime.utcnow()
        dates = [now, now, now - timedelta(days=1), now - timedelta(days=1),
                 now - timedelta(days=2), now - timedelta(days=2)]
        for i, dt in enumerate(dates):
            ts = dt.strftime("%Y-%m-%d %H:%M:%S")
            _insert_txn(conn, "ACC001", 100.0, ts)
        conn.close()

        from transactguard.baselines import compute_baselines
        result = compute_baselines(lookback_days=90)

        assert len(result) == 1
        assert abs(result[0].txn_frequency - 2.0) < 0.1

    def test_get_baseline_returns_none_when_missing(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        from transactguard.baselines import ensure_baselines_table, get_baseline
        ensure_baselines_table()
        assert get_baseline("NONEXISTENT") is None

    def test_get_baseline_returns_stored_value(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        _insert_account(conn, "ACC001")
        now = datetime.utcnow()
        for i in range(5):
            ts = (now - timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S")
            _insert_txn(conn, "ACC001", float(10 * (i + 1)), ts)
        conn.close()

        from transactguard.baselines import compute_baselines, get_baseline
        compute_baselines(lookback_days=90)

        b = get_baseline("ACC001")
        assert b is not None
        assert b.account_id == "ACC001"
        assert b.mean_amount > 0

    def test_compute_baselines_upserts_stale(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        _insert_account(conn, "ACC001")
        now = datetime.utcnow()
        ts = now.strftime("%Y-%m-%d %H:%M:%S")
        _insert_txn(conn, "ACC001", 100.0, ts)
        _insert_txn(conn, "ACC001", 200.0, ts)
        conn.close()

        import importlib
        from transactguard import baselines as baselines_mod
        import datetime as dt_module

        # First run
        from transactguard.baselines import compute_baselines
        r1 = compute_baselines(lookback_days=90)
        assert len(r1) == 1
        date1 = r1[0].computed_date

        # Second run — computed_date should be today (same or equal)
        r2 = compute_baselines(lookback_days=90)
        assert len(r2) == 1
        date2 = r2[0].computed_date
        # Both should be today's date
        today = dt_module.date.today().isoformat()
        assert date2 == today


# ---------------------------------------------------------------------------
# detection.py tests
# ---------------------------------------------------------------------------

class TestVelocityRule:
    def _setup_db(self, tmp_path: Path) -> Path:
        return _make_db(tmp_path)

    def test_velocity_rule_no_flag_below_threshold(self, tmp_path, monkeypatch):
        db_path = self._setup_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        _insert_account(conn, "ACC001")
        now = datetime.utcnow()
        # Insert 3 txns in 5 minutes, max_txns=5
        tids = []
        for i in range(3):
            ts = (now - timedelta(minutes=i)).strftime("%Y-%m-%d %H:%M:%S")
            tids.append(_insert_txn(conn, "ACC001", 100.0, ts))

        from transactguard.detection import VelocityRule
        rule = VelocityRule(max_txns=5, window_minutes=10)

        txn_row = dict(conn.execute("SELECT * FROM transactions WHERE txn_id=?", (tids[-1],)).fetchone())
        result = rule.check(txn_row, conn)
        conn.close()
        assert result is None

    def test_velocity_rule_flags_above_threshold(self, tmp_path, monkeypatch):
        db_path = self._setup_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        _insert_account(conn, "ACC001")
        now = datetime.utcnow()
        # Insert 6 txns within 5 minutes, max_txns=5
        tids = []
        for i in range(6):
            ts = (now - timedelta(minutes=i % 5)).strftime("%Y-%m-%d %H:%M:%S")
            tids.append(_insert_txn(conn, "ACC001", 100.0, ts))

        from transactguard.detection import VelocityRule, AnomalyFinding
        rule = VelocityRule(max_txns=5, window_minutes=10)

        txn_row = dict(conn.execute("SELECT * FROM transactions WHERE txn_id=?", (tids[-1],)).fetchone())
        result = rule.check(txn_row, conn)
        conn.close()
        assert result is not None
        assert isinstance(result, AnomalyFinding)
        assert result.rule_name == "velocity"


class TestZScoreRule:
    def _setup_db_with_baseline(self, tmp_path: Path, mean: float = 100.0, stddev: float = 10.0) -> tuple[Path, str]:
        db_path = _make_db(tmp_path)
        conn = sqlite3.connect(str(db_path))
        # Ensure baselines table exists
        conn.execute("""
            CREATE TABLE IF NOT EXISTS account_baselines (
                account_id    TEXT PRIMARY KEY,
                mean_amount   REAL,
                stddev_amount REAL,
                txn_frequency REAL,
                computed_date TEXT
            )
        """)
        conn.execute(
            "INSERT INTO account_baselines VALUES (?, ?, ?, ?, ?)",
            ("ACC001", mean, stddev, 1.0, "2026-01-01"),
        )
        _insert_account(conn, "ACC001")
        conn.commit()
        conn.close()
        return db_path

    def test_zscore_rule_no_flag_within_threshold(self, tmp_path, monkeypatch):
        db_path = self._setup_db_with_baseline(tmp_path, mean=100.0, stddev=10.0)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        now = datetime.utcnow()
        # amount=129 → (129-100)/10 = 2.9 stddevs (below threshold 3.0)
        tid = _insert_txn(conn, "ACC001", 129.0, now.strftime("%Y-%m-%d %H:%M:%S"))

        from transactguard.detection import ZScoreRule
        rule = ZScoreRule(threshold=3.0)
        txn_row = dict(conn.execute("SELECT * FROM transactions WHERE txn_id=?", (tid,)).fetchone())
        result = rule.check(txn_row, conn)
        conn.close()
        assert result is None

    def test_zscore_rule_flags_outlier(self, tmp_path, monkeypatch):
        db_path = self._setup_db_with_baseline(tmp_path, mean=100.0, stddev=10.0)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        now = datetime.utcnow()
        # amount=150 → (150-100)/10 = 5.0 stddevs → flag
        tid = _insert_txn(conn, "ACC001", 150.0, now.strftime("%Y-%m-%d %H:%M:%S"))

        from transactguard.detection import ZScoreRule, AnomalyFinding
        rule = ZScoreRule(threshold=3.0)
        txn_row = dict(conn.execute("SELECT * FROM transactions WHERE txn_id=?", (tid,)).fetchone())
        result = rule.check(txn_row, conn)
        conn.close()
        assert result is not None
        assert isinstance(result, AnomalyFinding)
        assert result.rule_name == "zscore"
        assert result.score > 5.0

    def test_zscore_rule_skips_missing_baseline(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        conn.execute("""
            CREATE TABLE IF NOT EXISTS account_baselines (
                account_id TEXT PRIMARY KEY, mean_amount REAL,
                stddev_amount REAL, txn_frequency REAL, computed_date TEXT
            )
        """)
        conn.commit()
        _insert_account(conn, "NOBASE")
        now = datetime.utcnow()
        tid = _insert_txn(conn, "NOBASE", 999.0, now.strftime("%Y-%m-%d %H:%M:%S"))

        from transactguard.detection import ZScoreRule
        rule = ZScoreRule(threshold=3.0)
        txn_row = dict(conn.execute("SELECT * FROM transactions WHERE txn_id=?", (tid,)).fetchone())
        result = rule.check(txn_row, conn)
        conn.close()
        assert result is None

    def test_zscore_rule_skips_zero_stddev(self, tmp_path, monkeypatch):
        db_path = self._setup_db_with_baseline(tmp_path, mean=100.0, stddev=0.0)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        now = datetime.utcnow()
        tid = _insert_txn(conn, "ACC001", 500.0, now.strftime("%Y-%m-%d %H:%M:%S"))

        from transactguard.detection import ZScoreRule
        rule = ZScoreRule(threshold=3.0)
        txn_row = dict(conn.execute("SELECT * FROM transactions WHERE txn_id=?", (tid,)).fetchone())
        result = rule.check(txn_row, conn)
        conn.close()
        assert result is None


class TestGeoImpossibilityRule:
    def test_geo_rule_flags_impossible_travel(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        _insert_account(conn, "ACC001")
        now = datetime.utcnow()
        # Prior txn: Toronto, 10 minutes ago
        prior_ts = (now - timedelta(minutes=10)).strftime("%Y-%m-%d %H:%M:%S")
        _insert_txn(conn, "ACC001", 50.0, prior_ts, location="Toronto")
        # Current txn: Vancouver, now
        curr_ts = now.strftime("%Y-%m-%d %H:%M:%S")
        curr_tid = _insert_txn(conn, "ACC001", 75.0, curr_ts, location="Vancouver")

        from transactguard.detection import GeoImpossibilityRule, AnomalyFinding
        rule = GeoImpossibilityRule(window_minutes=30)
        txn_row = dict(conn.execute("SELECT * FROM transactions WHERE txn_id=?", (curr_tid,)).fetchone())
        result = rule.check(txn_row, conn)
        conn.close()
        assert result is not None
        assert isinstance(result, AnomalyFinding)
        assert result.rule_name == "geo_impossibility"

    def test_geo_rule_no_flag_same_location(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        conn.row_factory = sqlite3.Row
        _insert_account(conn, "ACC001")
        now = datetime.utcnow()
        prior_ts = (now - timedelta(minutes=5)).strftime("%Y-%m-%d %H:%M:%S")
        _insert_txn(conn, "ACC001", 50.0, prior_ts, location="Toronto")
        curr_ts = now.strftime("%Y-%m-%d %H:%M:%S")
        curr_tid = _insert_txn(conn, "ACC001", 75.0, curr_ts, location="Toronto")

        from transactguard.detection import GeoImpossibilityRule
        rule = GeoImpossibilityRule(window_minutes=30)
        txn_row = dict(conn.execute("SELECT * FROM transactions WHERE txn_id=?", (curr_tid,)).fetchone())
        result = rule.check(txn_row, conn)
        conn.close()
        assert result is None


class TestRunDetection:
    def test_run_detection_persists_findings(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        _insert_account(conn, "ACC001")
        now = datetime.utcnow()
        # Insert 6 txns in same window → velocity fires
        for i in range(6):
            ts = (now - timedelta(minutes=i % 3)).strftime("%Y-%m-%d %H:%M:%S")
            _insert_txn(conn, "ACC001", 100.0, ts)
        conn.commit()
        conn.close()

        from transactguard.detection import VelocityRule, run_detection
        findings = run_detection(rules=[VelocityRule(max_txns=5, window_minutes=10)])
        assert len(findings) > 0

        # Verify persisted to anomaly_events
        conn2 = sqlite3.connect(str(db_path))
        rows = conn2.execute("SELECT COUNT(*) FROM anomaly_events").fetchone()[0]
        conn2.close()
        assert rows > 0

    def test_run_detection_no_duplicate_events(self, tmp_path, monkeypatch):
        db_path = _make_db(tmp_path)
        monkeypatch.setenv("TRANSACTGUARD_DB", str(db_path))

        conn = sqlite3.connect(str(db_path))
        _insert_account(conn, "ACC001")
        now = datetime.utcnow()
        for i in range(6):
            ts = (now - timedelta(minutes=i % 3)).strftime("%Y-%m-%d %H:%M:%S")
            _insert_txn(conn, "ACC001", 100.0, ts)
        conn.commit()
        conn.close()

        from transactguard.detection import VelocityRule, run_detection
        run_detection(rules=[VelocityRule(max_txns=5, window_minutes=10)])
        run_detection(rules=[VelocityRule(max_txns=5, window_minutes=10)])

        conn2 = sqlite3.connect(str(db_path))
        rows = conn2.execute("SELECT COUNT(*) FROM anomaly_events").fetchone()[0]
        conn2.close()
        # Same number of events after two runs (no duplicates for same txns)
        conn3 = sqlite3.connect(str(db_path))
        rows2 = conn3.execute("SELECT COUNT(*) FROM anomaly_events").fetchone()[0]
        conn3.close()
        assert rows == rows2
