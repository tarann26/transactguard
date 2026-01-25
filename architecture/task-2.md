# Task 2: SFTP Watcher + ETL Pipeline

## System Overview

Task 2 implements the data ingestion layer: a watcher that polls a simulated SFTP drop zone for new CSV transaction files and an ETL pipeline that validates, deduplicates, and loads those files into the SQLite schema. The watcher uses `paramiko` to connect to an SFTP server (or falls back to a local drop directory with `--drop-dir`) and records each processed batch in `job_log` for idempotent re-runs. The ETL module reads queued filenames from `job_log`, parses each CSV, enforces schema and referential integrity, and commits rows into `accounts`, `merchants`, and `transactions`.

## Files to Implement

### transactguard/watcher.py

**Responsibilities:**
- Connect to an SFTP server via `paramiko` (host/port/user/key configurable via CLI or env vars)
- Alternatively poll a local directory when `--drop-dir` is provided (skips paramiko)
- List new CSV files not already recorded in `job_log.filename`
- Insert a `job_log` row (with `processed_ts = NULL`) to claim each new file before processing, ensuring idempotency on crashes
- Support `--once` flag to poll once and exit (for cron/test use) vs. continuous loop (default interval 60 s)
- Expose `main()` as the `tg-watch` CLI entry point

**Public Interface:**
```python
import argparse
from pathlib import Path

def list_new_files(
    drop_dir: Path | None,
    sftp_host: str | None,
    sftp_port: int,
    sftp_user: str | None,
    sftp_key: str | None,
    sftp_remote_dir: str,
) -> list[str]:
    """
    Return filenames (not full paths) of CSV files not yet in job_log.
    Uses local drop_dir if provided, otherwise connects via paramiko SFTP.
    """
    ...

def enqueue_files(filenames: list[str], source_dir: Path | str) -> list[str]:
    """
    Insert job_log rows with processed_ts=NULL for each filename not already present.
    Returns list of batch_ids created.
    """
    ...

def main() -> None:
    """CLI entry point: parses args, drives poll loop or single --once run."""
    ...
```

**Dependencies:**
- `transactguard.db.get_connection`
- `paramiko` (runtime dep)
- `sqlite3`, `uuid`, `datetime`, `time`, `argparse`, `pathlib` (stdlib)

**Example Usage:**
```python
# Local drop-dir mode (no SFTP needed):
# tg-watch --once --drop-dir ./data/inbox

# Programmatic:
from transactguard.watcher import list_new_files, enqueue_files
from pathlib import Path

new = list_new_files(drop_dir=Path("./data/inbox"), sftp_host=None, ...)
batch_ids = enqueue_files(new, source_dir=Path("./data/inbox"))
```

---

### transactguard/etl.py

**Responsibilities:**
- Query `job_log` for rows where `processed_ts IS NULL` (files claimed by watcher but not yet loaded)
- For each queued file: open the CSV, validate required columns (`txn_id`, `account_id`, `amount`, `merchant_id`, `txn_ts`, `location`)
- Coerce types: `amount` → `float`, `txn_ts` → ISO-8601 string; reject rows with invalid types
- Upsert `accounts` and `merchants` rows if missing (referential integrity pre-population)
- Deduplicate `transactions` by `txn_id` (composite natural key — skip if already present)
- Commit batch atomically; update `job_log.processed_ts` and `job_log.record_count` on success; roll back on error
- Expose `main()` as the `tg-etl` CLI entry point

**Public Interface:**
```python
import csv
from pathlib import Path

REQUIRED_COLUMNS: frozenset[str]  # {"txn_id", "account_id", "amount", "merchant_id", "txn_ts", "location"}

def validate_csv_schema(filepath: Path) -> tuple[bool, str]:
    """
    Open CSV and check all REQUIRED_COLUMNS are present in the header.
    Returns (True, "") on success or (False, reason) on failure.
    """
    ...

def coerce_row(raw: dict[str, str]) -> dict[str, object]:
    """
    Convert raw CSV string dict to typed dict.
    Raises ValueError if amount cannot be cast to float or txn_ts is not parseable.
    """
    ...

def load_batch(batch_id: str, filepath: Path) -> int:
    """
    Load a single CSV file into accounts/merchants/transactions.
    Returns number of rows successfully inserted (skipping duplicates).
    Updates job_log on completion.
    Raises ETLError on fatal schema mismatch.
    """
    ...

def run_etl() -> dict[str, int]:
    """
    Process all pending job_log entries.
    Returns dict mapping batch_id -> records_loaded.
    """
    ...

def main() -> None:
    """CLI entry point: calls run_etl() and prints summary."""
    ...

class ETLError(Exception):
    """Raised on unrecoverable ETL failures (e.g., missing required columns)."""
    ...
```

**Dependencies:**
- `transactguard.db.get_connection`
- `csv`, `uuid`, `datetime`, `pathlib`, `sqlite3` (stdlib)

**Example Usage:**
```python
from transactguard.etl import load_batch, validate_csv_schema
from pathlib import Path

ok, reason = validate_csv_schema(Path("data/inbox/batch_001.csv"))
if ok:
    count = load_batch("batch-uuid-123", Path("data/inbox/batch_001.csv"))
    print(f"Loaded {count} records")
```

## Dependency Contracts (Read-Only)

### From task-1: transactguard/db.py

```python
def get_connection() -> sqlite3.Connection:
    """Returns open connection with row_factory=sqlite3.Row and FK enforcement enabled."""
    ...

def get_db_path() -> Path:
    """Returns resolved path to the SQLite DB file."""
    ...
```

### From task-1: schema/init.sql (table shapes)

```sql
-- accounts: account_id VARCHAR2(20) PK, owner_name VARCHAR2(100), opened_date DATE
-- merchants: merchant_id VARCHAR2(20) PK, name VARCHAR2(100), category VARCHAR2(50)
-- transactions: txn_id VARCHAR2(36) PK, account_id FK, amount NUMBER(15,2),
--               merchant_id FK, txn_ts DATE, location VARCHAR2(100), batch_id VARCHAR2(36)
-- job_log: batch_id VARCHAR2(36) PK, filename VARCHAR2(255),
--          processed_ts DATE (NULL = pending), record_count NUMBER(10)
```

## Test Expectations

### Unit Tests

**watcher.py**
- [ ] `test_list_new_files_local_empty_dir`: Empty drop-dir returns `[]`
- [ ] `test_list_new_files_local_new_csv`: Drop-dir with one `.csv` file not in `job_log` returns `["file.csv"]`
- [ ] `test_list_new_files_skips_already_processed`: File already in `job_log` is excluded from returned list
- [ ] `test_list_new_files_skips_non_csv`: Non-`.csv` files in the drop-dir are ignored
- [ ] `test_enqueue_files_inserts_job_log_rows`: After `enqueue_files(["a.csv"], dir)`, `job_log` contains a row with `filename="a.csv"` and `processed_ts IS NULL`
- [ ] `test_enqueue_files_idempotent`: Calling `enqueue_files` twice with the same file does not create duplicate `job_log` rows

**etl.py**
- [ ] `test_validate_csv_schema_valid`: CSV with all required columns returns `(True, "")`
- [ ] `test_validate_csv_schema_missing_column`: CSV missing `amount` returns `(False, reason_str)` where `reason_str` mentions `"amount"`
- [ ] `test_coerce_row_valid`: Raw dict with `amount="12.50"`, valid `txn_ts` returns typed dict with `amount=12.50` (float)
- [ ] `test_coerce_row_invalid_amount`: `amount="not_a_number"` raises `ValueError`
- [ ] `test_coerce_row_invalid_date`: Unparseable `txn_ts` raises `ValueError`
- [ ] `test_load_batch_inserts_transactions`: After `load_batch(batch_id, valid_csv)`, `transactions` table contains the expected rows
- [ ] `test_load_batch_deduplicates_by_txn_id`: Calling `load_batch` twice with the same file inserts rows only once
- [ ] `test_load_batch_creates_missing_accounts`: Accounts referenced in CSV but not pre-existing in `accounts` table are auto-inserted
- [ ] `test_load_batch_updates_job_log`: After successful `load_batch`, `job_log` row has non-NULL `processed_ts` and correct `record_count`
- [ ] `test_load_batch_rolls_back_on_invalid_csv`: If CSV has wrong schema, `ETLError` is raised and no partial rows are committed to `transactions`

### Test Data Requirements

- Fixture: valid CSV in-memory string with columns `txn_id,account_id,amount,merchant_id,txn_ts,location` and 3 sample rows
- Fixture: invalid CSV missing the `amount` column
- Fixture: CSV with one row having `amount="abc"` (invalid type)
- Sample row: `txn_id=TXN001,account_id=ACC001,amount=49.99,merchant_id=MER001,txn_ts=2026-01-15,location=Toronto`

### Mocking Requirements

- `paramiko.SSHClient` / `paramiko.SFTPClient` must be mocked for watcher SFTP tests; local drop-dir tests do NOT need paramiko mocked
- All tests should use a tmp SQLite DB via `monkeypatch.setenv("TRANSACTGUARD_DB", str(tmp_path / "test.db"))` + call `init_db()` in fixture
