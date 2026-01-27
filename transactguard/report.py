"""Audit report CLI module for TransactGuard.

Generates CSV or JSON summaries of batch activity and anomaly events
for a given date range. Optionally POSTs the report to a webhook URL.
"""

import argparse
import csv
import dataclasses
import json
import logging
from dataclasses import dataclass, field
from pathlib import Path

import requests

from transactguard.db import get_connection

logger = logging.getLogger(__name__)


@dataclass
class ReportSummary:
    date_range_start: str
    date_range_end: str
    total_batches: int
    total_records: int
    anomalies_by_rule: dict[str, int] = field(default_factory=dict)
    override_count: int = 0


def build_report(start_date: str, end_date: str) -> ReportSummary:
    """Query the DB and return a ReportSummary for the given ISO-8601 date range (inclusive)."""
    conn = get_connection()
    try:
        # Count batches and sum records within the date range
        row = conn.execute(
            """
            SELECT COUNT(*) AS batch_count, COALESCE(SUM(record_count), 0) AS record_sum
            FROM job_log
            WHERE processed_ts >= ? AND processed_ts <= ?
            """,
            (start_date, end_date),
        ).fetchone()
        total_batches = row["batch_count"]
        total_records = row["record_sum"]

        # Group anomaly events by rule_name within the date range
        anomaly_rows = conn.execute(
            """
            SELECT rule_name, COUNT(*) AS cnt
            FROM anomaly_events
            WHERE flagged_ts >= ? AND flagged_ts <= ?
            GROUP BY rule_name
            """,
            (start_date, end_date),
        ).fetchall()
        anomalies_by_rule: dict[str, int] = {r["rule_name"]: r["cnt"] for r in anomaly_rows}

        # Count overridden anomaly events within the date range
        override_row = conn.execute(
            """
            SELECT COUNT(*) AS cnt
            FROM anomaly_events
            WHERE flagged_ts >= ? AND flagged_ts <= ? AND overridden = 1
            """,
            (start_date, end_date),
        ).fetchone()
        override_count = override_row["cnt"]
    finally:
        conn.close()

    return ReportSummary(
        date_range_start=start_date,
        date_range_end=end_date,
        total_batches=total_batches,
        total_records=total_records,
        anomalies_by_rule=anomalies_by_rule,
        override_count=override_count,
    )


def write_csv(summary: ReportSummary, out_path: Path) -> None:
    """Write summary to a UTF-8 BOM CSV file at out_path.

    Each anomaly rule gets its own row. Columns: category, rule_name, value.
    """
    rows = [
        ("summary", "date_range_start", summary.date_range_start),
        ("summary", "date_range_end", summary.date_range_end),
        ("summary", "total_batches", str(summary.total_batches)),
        ("summary", "total_records", str(summary.total_records)),
        ("summary", "override_count", str(summary.override_count)),
    ]
    # Anomaly rules in sorted order for determinism
    for rule_name in sorted(summary.anomalies_by_rule.keys()):
        rows.append(("anomaly", rule_name, str(summary.anomalies_by_rule[rule_name])))

    # utf-8-sig encoding writes the UTF-8 BOM at the start of the file
    with out_path.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.writer(fh)
        writer.writerow(["category", "rule_name", "value"])
        writer.writerows(rows)


def write_json(summary: ReportSummary, out_path: Path) -> None:
    """Write summary as indented JSON to out_path (UTF-8, no BOM)."""
    data = dataclasses.asdict(summary)
    with out_path.open("w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)


def post_to_webhook(summary: ReportSummary, url: str) -> int:
    """POST JSON-serialized summary to url.

    Returns HTTP status code. Logs a warning on non-2xx; does not raise.
    On connection/timeout errors returns 0.
    """
    payload = dataclasses.asdict(summary)
    try:
        response = requests.post(url, json=payload, timeout=10)
        status = response.status_code
        if not (200 <= status < 300):
            logger.warning("Webhook POST to %s returned non-2xx status: %d", url, status)
        else:
            logger.info("Webhook POST to %s succeeded with status: %d", url, status)
        return status
    except requests.exceptions.RequestException as exc:
        logger.warning("Webhook POST to %s failed: %s", url, exc)
        return 0


def main() -> None:
    """CLI entry point: parse args, build report, write output, optionally POST."""
    parser = argparse.ArgumentParser(description="Generate a TransactGuard audit report")
    parser.add_argument("--start", required=True, help="Start date (ISO-8601, inclusive), e.g. 2026-01-01")
    parser.add_argument("--end", required=True, help="End date (ISO-8601, inclusive), e.g. 2026-01-31")
    parser.add_argument("--format", choices=["csv", "json"], default="json", dest="fmt", help="Output format")
    parser.add_argument("--out", required=True, help="Output file path")
    parser.add_argument("--webhook", default=None, help="Optional webhook URL to POST the report to")
    args = parser.parse_args()

    summary = build_report(args.start, args.end)
    out_path = Path(args.out)

    if args.fmt == "csv":
        write_csv(summary, out_path)
    else:
        write_json(summary, out_path)

    if args.webhook:
        status = post_to_webhook(summary, args.webhook)
        logger.info("Webhook responded with status %d", status)
