# Task 4: Audit Report CLI

## System Overview

Task 4 implements the `report.py` module and its `tg-report` CLI entry point. It queries `job_log`, `transactions`, and `anomaly_events` to produce a structured summary of activity for a given date range. Reports are emitted as either UTF-8 BOM CSV (Excel-compatible) or JSON. Optionally, the generated report payload is POSTed to a configurable webhook URL via `requests`. This module is read-only with respect to the database — it never writes records.

## Files to Implement

### transactguard/report.py

**Responsibilities:**
- Accept `--start`, `--end` (ISO-8601 dates), `--format {csv,json}`, `--out <filepath>`, and optional `--webhook <url>` arguments
- Query the DB to build a `ReportSummary` dataclass:
  - `total_batches`: count of `job_log` rows whose `processed_ts` falls within the date range
  - `total_records`: sum of `record_count` from those `job_log` rows
  - `anomalies_by_rule`: dict mapping `rule_name → count` from `anomaly_events` where `flagged_ts` is in range
  - `override_count`: count of `anomaly_events` rows where `overridden=1` and `flagged_ts` is in range
  - `date_range_start`: str (ISO-8601)
  - `date_range_end`: str (ISO-8601)
- Write CSV output with UTF-8 BOM (`utf-8-sig` encoding) for direct Excel open; column order must be deterministic
- Write JSON output with `indent=2`
- POST JSON-serialized `ReportSummary` to webhook URL if provided; log HTTP status; do not raise on non-2xx (log warning instead)
- Expose `main()` as the `tg-report` CLI entry point

**Public Interface:**
```python
from dataclasses import dataclass, field
from pathlib import Path
import requests

@dataclass
class ReportSummary:
    date_range_start: str
    date_range_end: str
    total_batches: int
    total_records: int
    anomalies_by_rule: dict[str, int] = field(default_factory=dict)
    override_count: int = 0

def build_report(start_date: str, end_date: str) -> ReportSummary:
    """
    Query the DB and return a ReportSummary for the given ISO-8601 date range (inclusive).
    start_date and end_date are strings like "2026-01-01".
    """
    ...

def write_csv(summary: ReportSummary, out_path: Path) -> None:
    """
    Write summary to a UTF-8 BOM CSV file at out_path.
    Each anomaly rule gets its own row. Columns: category, rule_name, value.
    """
    ...

def write_json(summary: ReportSummary, out_path: Path) -> None:
    """Write summary as indented JSON to out_path (UTF-8, no BOM)."""
    ...

def post_to_webhook(summary: ReportSummary, url: str) -> int:
    """
    POST JSON-serialized summary to url.
    Returns HTTP status code. Logs a warning on non-2xx; does not raise.
    """
    ...

def main() -> None:
    """CLI entry point: parse args, build report, write output, optionally POST."""
    ...
```

**Dependencies:**
- `transactguard.db.get_connection`
- `requests` (runtime dep)
- `csv`, `json`, `dataclasses`, `argparse`, `pathlib`, `datetime` (stdlib)

**Example Usage:**
```python
from transactguard.report import build_report, write_csv, write_json, post_to_webhook
from pathlib import Path

summary = build_report("2026-01-01", "2026-01-31")
write_csv(summary, Path("report.csv"))
write_json(summary, Path("report.json"))
status = post_to_webhook(summary, "https://hooks.example.com/transactguard")
print(f"Webhook responded: {status}")
```

## Dependency Contracts (Read-Only)

### From task-1: transactguard/db.py

```python
def get_connection() -> sqlite3.Connection:
    """Returns connection with row_factory=sqlite3.Row and FK enforcement."""
    ...
```

### From task-1: schema/init.sql (table shapes queried)

```sql
-- job_log: batch_id, filename, processed_ts DATE, record_count NUMBER(10)
-- anomaly_events: event_id, txn_id, rule_name VARCHAR2(50), score NUMBER(5,2),
--                 flagged_ts DATE, overridden NUMBER(1) DEFAULT 0
-- transactions: txn_id, account_id, amount, txn_ts, batch_id
```

### From task-3: anomaly_events row shape

```python
# Rows in anomaly_events have: rule_name (str), flagged_ts (str ISO-8601), overridden (int 0/1)
# Possible rule_name values: "velocity", "zscore", "geo_impossibility"
```

## Test Expectations

### Unit Tests

**build_report()**
- [ ] `test_build_report_empty_db`: With no data, returns `ReportSummary` with `total_batches=0`, `total_records=0`, `anomalies_by_rule={}`, `override_count=0`
- [ ] `test_build_report_counts_batches_in_range`: Given 3 `job_log` rows with `processed_ts` in range and 1 outside, `total_batches=3`
- [ ] `test_build_report_sums_records`: `job_log` rows with `record_count` 10, 20, 30 → `total_records=60`
- [ ] `test_build_report_groups_anomalies_by_rule`: `anomaly_events` with 2 `velocity` and 1 `zscore` rows → `anomalies_by_rule={"velocity": 2, "zscore": 1}`
- [ ] `test_build_report_counts_overrides`: 2 `overridden=1` rows in range → `override_count=2`
- [ ] `test_build_report_excludes_out_of_range`: Anomaly events outside the date range are not counted

**write_csv()**
- [ ] `test_write_csv_creates_file`: After `write_csv(summary, path)`, the file exists at `path`
- [ ] `test_write_csv_utf8_bom`: File starts with UTF-8 BOM bytes (`b"\xef\xbb\xbf"`) to ensure Excel compatibility
- [ ] `test_write_csv_contains_expected_rows`: Reading the CSV back yields rows covering `total_batches`, `total_records`, anomaly counts, and `override_count`
- [ ] `test_write_csv_deterministic_order`: Column and row order is consistent across two calls with the same summary

**write_json()**
- [ ] `test_write_json_creates_valid_json`: Output parses as valid JSON
- [ ] `test_write_json_contains_all_fields`: Parsed JSON includes `date_range_start`, `date_range_end`, `total_batches`, `total_records`, `anomalies_by_rule`, `override_count`
- [ ] `test_write_json_no_bom`: File does not start with BOM bytes

**post_to_webhook()**
- [ ] `test_post_to_webhook_sends_json`: Mock confirms `requests.post` was called with JSON body containing summary fields
- [ ] `test_post_to_webhook_returns_status_code`: Mock returns 200 → function returns `200`
- [ ] `test_post_to_webhook_no_raise_on_4xx`: Mock returns 400 → function returns `400`, does not raise
- [ ] `test_post_to_webhook_no_raise_on_timeout`: Mock raises `requests.exceptions.Timeout` → function returns `0` (or a sentinel error code), does not propagate

### Test Data Requirements

- Fixture: in-memory/tmp SQLite DB initialized with `init_db()` + `ensure_baselines_table()`
- Insert `job_log` rows with explicit `processed_ts` values (both in-range and out-of-range)
- Insert `anomaly_events` rows with `flagged_ts`, `rule_name`, and `overridden` values covering multiple rule types

### Mocking Requirements

- `requests.post` must be mocked in all `post_to_webhook` tests to avoid real HTTP calls
- Use `unittest.mock.patch("transactguard.report.requests.post")` or a `pytest-mock` `mocker.patch`
- Mock should be configurable to return different status codes or raise exceptions per test case
