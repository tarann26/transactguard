"""Tests for transactguard/report.py — audit report CLI module."""

import json
import os
import sqlite3
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from transactguard.db import init_db, get_connection
from transactguard.report import (
    ReportSummary,
    build_report,
    post_to_webhook,
    write_csv,
    write_json,
)


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

@pytest.fixture()
def db_path(tmp_path: Path) -> Path:
    path = tmp_path / "test.db"
    os.environ["TRANSACTGUARD_DB"] = str(path)
    init_db(path)
    yield path
    os.environ.pop("TRANSACTGUARD_DB", None)


@pytest.fixture()
def conn(db_path: Path) -> sqlite3.Connection:
    c = get_connection(db_path)
    yield c
    c.close()


def _insert_job_log(conn: sqlite3.Connection, batch_id: str, processed_ts: str, record_count: int) -> None:
    conn.execute(
        "INSERT INTO job_log (batch_id, filename, processed_ts, record_count) VALUES (?, ?, ?, ?)",
        (batch_id, f"{batch_id}.csv", processed_ts, record_count),
    )
    conn.commit()


def _insert_anomaly(conn: sqlite3.Connection, event_id: str, flagged_ts: str, rule_name: str, overridden: int = 0) -> None:
    conn.execute(
        "INSERT INTO anomaly_events (event_id, txn_id, rule_name, score, flagged_ts, overridden) VALUES (?, ?, ?, ?, ?, ?)",
        (event_id, f"txn-{event_id}", rule_name, 0.9, flagged_ts, overridden),
    )
    conn.commit()


# ---------------------------------------------------------------------------
# ReportSummary dataclass
# ---------------------------------------------------------------------------

class TestReportSummary:
    def test_defaults(self):
        s = ReportSummary(date_range_start="2026-01-01", date_range_end="2026-01-31", total_batches=0, total_records=0)
        assert s.anomalies_by_rule == {}
        assert s.override_count == 0

    def test_fields_stored(self):
        s = ReportSummary(
            date_range_start="2026-01-01",
            date_range_end="2026-01-31",
            total_batches=5,
            total_records=100,
            anomalies_by_rule={"velocity": 3},
            override_count=1,
        )
        assert s.total_batches == 5
        assert s.total_records == 100
        assert s.anomalies_by_rule == {"velocity": 3}
        assert s.override_count == 1


# ---------------------------------------------------------------------------
# build_report()
# ---------------------------------------------------------------------------

class TestBuildReport:
    def test_build_report_empty_db(self, db_path: Path):
        with patch("transactguard.report.get_connection", return_value=get_connection(db_path)):
            summary = build_report("2026-01-01", "2026-01-31")
        assert summary.total_batches == 0
        assert summary.total_records == 0
        assert summary.anomalies_by_rule == {}
        assert summary.override_count == 0

    def test_build_report_counts_batches_in_range(self, db_path: Path, conn: sqlite3.Connection):
        _insert_job_log(conn, "b1", "2026-01-05", 10)
        _insert_job_log(conn, "b2", "2026-01-10", 20)
        _insert_job_log(conn, "b3", "2026-01-20", 30)
        _insert_job_log(conn, "b4", "2025-12-31", 5)  # out of range

        with patch("transactguard.report.get_connection", return_value=get_connection(db_path)):
            summary = build_report("2026-01-01", "2026-01-31")
        assert summary.total_batches == 3

    def test_build_report_sums_records(self, db_path: Path, conn: sqlite3.Connection):
        _insert_job_log(conn, "b1", "2026-01-05", 10)
        _insert_job_log(conn, "b2", "2026-01-10", 20)
        _insert_job_log(conn, "b3", "2026-01-20", 30)

        with patch("transactguard.report.get_connection", return_value=get_connection(db_path)):
            summary = build_report("2026-01-01", "2026-01-31")
        assert summary.total_records == 60

    def test_build_report_groups_anomalies_by_rule(self, db_path: Path, conn: sqlite3.Connection):
        _insert_anomaly(conn, "e1", "2026-01-05", "velocity")
        _insert_anomaly(conn, "e2", "2026-01-10", "velocity")
        _insert_anomaly(conn, "e3", "2026-01-15", "zscore")

        with patch("transactguard.report.get_connection", return_value=get_connection(db_path)):
            summary = build_report("2026-01-01", "2026-01-31")
        assert summary.anomalies_by_rule.get("velocity") == 2
        assert summary.anomalies_by_rule.get("zscore") == 1

    def test_build_report_counts_overrides(self, db_path: Path, conn: sqlite3.Connection):
        _insert_anomaly(conn, "e1", "2026-01-05", "velocity", overridden=1)
        _insert_anomaly(conn, "e2", "2026-01-10", "zscore", overridden=1)
        _insert_anomaly(conn, "e3", "2026-01-15", "velocity", overridden=0)

        with patch("transactguard.report.get_connection", return_value=get_connection(db_path)):
            summary = build_report("2026-01-01", "2026-01-31")
        assert summary.override_count == 2

    def test_build_report_excludes_out_of_range(self, db_path: Path, conn: sqlite3.Connection):
        _insert_anomaly(conn, "e1", "2025-12-20", "velocity")  # before range
        _insert_anomaly(conn, "e2", "2026-02-01", "velocity")  # after range
        _insert_anomaly(conn, "e3", "2026-01-15", "velocity")  # in range

        with patch("transactguard.report.get_connection", return_value=get_connection(db_path)):
            summary = build_report("2026-01-01", "2026-01-31")
        assert summary.anomalies_by_rule.get("velocity") == 1

    def test_build_report_date_range_fields(self, db_path: Path):
        with patch("transactguard.report.get_connection", return_value=get_connection(db_path)):
            summary = build_report("2026-01-01", "2026-01-31")
        assert summary.date_range_start == "2026-01-01"
        assert summary.date_range_end == "2026-01-31"


# ---------------------------------------------------------------------------
# write_csv()
# ---------------------------------------------------------------------------

class TestWriteCsv:
    def _make_summary(self) -> ReportSummary:
        return ReportSummary(
            date_range_start="2026-01-01",
            date_range_end="2026-01-31",
            total_batches=5,
            total_records=150,
            anomalies_by_rule={"velocity": 3, "zscore": 1},
            override_count=2,
        )

    def test_write_csv_creates_file(self, tmp_path: Path):
        out = tmp_path / "report.csv"
        write_csv(self._make_summary(), out)
        assert out.exists()

    def test_write_csv_utf8_bom(self, tmp_path: Path):
        out = tmp_path / "report.csv"
        write_csv(self._make_summary(), out)
        raw = out.read_bytes()
        assert raw[:3] == b"\xef\xbb\xbf", "File must start with UTF-8 BOM"

    def test_write_csv_contains_expected_rows(self, tmp_path: Path):
        out = tmp_path / "report.csv"
        write_csv(self._make_summary(), out)
        content = out.read_text(encoding="utf-8-sig")
        assert "total_batches" in content or "5" in content
        assert "total_records" in content or "150" in content
        assert "velocity" in content
        assert "zscore" in content
        assert "override_count" in content or "2" in content

    def test_write_csv_deterministic_order(self, tmp_path: Path):
        out1 = tmp_path / "report1.csv"
        out2 = tmp_path / "report2.csv"
        summary = self._make_summary()
        write_csv(summary, out1)
        write_csv(summary, out2)
        assert out1.read_bytes() == out2.read_bytes()


# ---------------------------------------------------------------------------
# write_json()
# ---------------------------------------------------------------------------

class TestWriteJson:
    def _make_summary(self) -> ReportSummary:
        return ReportSummary(
            date_range_start="2026-01-01",
            date_range_end="2026-01-31",
            total_batches=3,
            total_records=90,
            anomalies_by_rule={"geo_impossibility": 2},
            override_count=1,
        )

    def test_write_json_creates_valid_json(self, tmp_path: Path):
        out = tmp_path / "report.json"
        write_json(self._make_summary(), out)
        data = json.loads(out.read_text(encoding="utf-8"))
        assert isinstance(data, dict)

    def test_write_json_contains_all_fields(self, tmp_path: Path):
        out = tmp_path / "report.json"
        write_json(self._make_summary(), out)
        data = json.loads(out.read_text(encoding="utf-8"))
        assert "date_range_start" in data
        assert "date_range_end" in data
        assert "total_batches" in data
        assert "total_records" in data
        assert "anomalies_by_rule" in data
        assert "override_count" in data

    def test_write_json_field_values(self, tmp_path: Path):
        out = tmp_path / "report.json"
        write_json(self._make_summary(), out)
        data = json.loads(out.read_text(encoding="utf-8"))
        assert data["total_batches"] == 3
        assert data["total_records"] == 90
        assert data["anomalies_by_rule"] == {"geo_impossibility": 2}
        assert data["override_count"] == 1

    def test_write_json_no_bom(self, tmp_path: Path):
        out = tmp_path / "report.json"
        write_json(self._make_summary(), out)
        raw = out.read_bytes()
        assert not raw.startswith(b"\xef\xbb\xbf"), "JSON file must NOT have BOM"


# ---------------------------------------------------------------------------
# post_to_webhook()
# ---------------------------------------------------------------------------

class TestPostToWebhook:
    def _make_summary(self) -> ReportSummary:
        return ReportSummary(
            date_range_start="2026-01-01",
            date_range_end="2026-01-31",
            total_batches=2,
            total_records=40,
            anomalies_by_rule={"velocity": 1},
            override_count=0,
        )

    def test_post_to_webhook_sends_json(self):
        summary = self._make_summary()
        mock_response = MagicMock()
        mock_response.status_code = 200

        with patch("transactguard.report.requests.post", return_value=mock_response) as mock_post:
            post_to_webhook(summary, "https://hooks.example.com/test")

        mock_post.assert_called_once()
        call_kwargs = mock_post.call_args
        # Check that JSON was passed
        sent_json = call_kwargs.kwargs.get("json") or (call_kwargs.args[1] if len(call_kwargs.args) > 1 else None)
        if sent_json is None and call_kwargs.kwargs.get("data"):
            sent_json = json.loads(call_kwargs.kwargs["data"])
        assert sent_json is not None
        # Verify key fields are in the payload
        if isinstance(sent_json, dict):
            assert "total_batches" in sent_json or "date_range_start" in sent_json

    def test_post_to_webhook_returns_status_code(self):
        summary = self._make_summary()
        mock_response = MagicMock()
        mock_response.status_code = 200

        with patch("transactguard.report.requests.post", return_value=mock_response):
            status = post_to_webhook(summary, "https://hooks.example.com/test")

        assert status == 200

    def test_post_to_webhook_no_raise_on_4xx(self):
        summary = self._make_summary()
        mock_response = MagicMock()
        mock_response.status_code = 400

        with patch("transactguard.report.requests.post", return_value=mock_response):
            status = post_to_webhook(summary, "https://hooks.example.com/test")

        assert status == 400  # returns status code, does not raise

    def test_post_to_webhook_no_raise_on_timeout(self):
        import requests as req

        summary = self._make_summary()

        with patch("transactguard.report.requests.post", side_effect=req.exceptions.Timeout):
            status = post_to_webhook(summary, "https://hooks.example.com/test")

        # Should return a sentinel (0 or similar), not raise
        assert isinstance(status, int)
        assert status != 200  # Not a success code
