# Task 1: Setup, DB Schema & Core Database Module

## System Overview

Task 1 establishes the entire project foundation: Python packaging config, the SQLite database module, and the Oracle-compatible DDL schema. All other tasks import `transactguard.db` to obtain connections and rely on the tables created by `init_db()`. This task has no upstream Python dependencies — it is the root of the dependency graph and must be completed before any other task begins.

## Files to Implement

### pyproject.toml

**Responsibilities:**
- Declare package metadata and required Python version (>=3.12)
- List runtime dependencies: `paramiko>=3.4`, `requests>=2.31`
- List dev dependencies: `pytest>=8.0`, `ruff>=0.4`, `mypy>=1.10`
- Register CLI entry-point scripts: `tg-watch`, `tg-etl`, `tg-detect`, `tg-baseline`, `tg-report`

**Public Interface:**
```toml
[project]
name = "transactguard"
version = "0.1.0"
requires-python = ">=3.12"
dependencies = ["paramiko>=3.4", "requests>=2.31"]

[project.optional-dependencies]
dev = ["pytest>=8.0", "ruff>=0.4", "mypy>=1.10"]

[project.scripts]
tg-watch    = "transactguard.watcher:main"
tg-etl      = "transactguard.etl:main"
tg-detect   = "transactguard.detection:main"
tg-baseline = "transactguard.baselines:main"
tg-report   = "transactguard.report:main"
```

**Dependencies:** None

---

### transactguard/__init__.py

**Responsibilities:**
- Mark `transactguard` as a Python package
- Optionally expose package version constant

**Public Interface:**
```python
__version__: str = "0.1.0"
```

**Dependencies:** None

---

### schema/init.sql

**Responsibilities:**
- Define all five Oracle-compatible DDL tables: `accounts`, `transactions`, `merchants`, `anomaly_events`, `job_log`
- Use Oracle type names (`VARCHAR2`, `NUMBER`, `DATE`) as column type tokens so DDL comments reflect real Oracle conventions (SQLite ignores the specific type names but stores them as declared)
- Include `IF NOT EXISTS` guards for idempotent re-runs

**Public Interface:**
```sql
CREATE TABLE IF NOT EXISTS accounts (
    account_id   VARCHAR2(20) PRIMARY KEY,
    owner_name   VARCHAR2(100),
    opened_date  DATE
);

CREATE TABLE IF NOT EXISTS merchants (
    merchant_id  VARCHAR2(20) PRIMARY KEY,
    name         VARCHAR2(100),
    category     VARCHAR2(50)
);

CREATE TABLE IF NOT EXISTS transactions (
    txn_id       VARCHAR2(36) PRIMARY KEY,
    account_id   VARCHAR2(20) REFERENCES accounts(account_id),
    amount       NUMBER(15,2),
    merchant_id  VARCHAR2(20) REFERENCES merchants(merchant_id),
    txn_ts       DATE,
    location     VARCHAR2(100),
    batch_id     VARCHAR2(36)
);

CREATE TABLE IF NOT EXISTS anomaly_events (
    event_id     VARCHAR2(36) PRIMARY KEY,
    txn_id       VARCHAR2(36),
    rule_name    VARCHAR2(50),
    score        NUMBER(5,2),
    flagged_ts   DATE,
    overridden   NUMBER(1) DEFAULT 0
);

CREATE TABLE IF NOT EXISTS job_log (
    batch_id     VARCHAR2(36) PRIMARY KEY,
    filename     VARCHAR2(255),
    processed_ts DATE,
    record_count NUMBER(10)
);
```

**Dependencies:** None

---

### transactguard/db.py

**Responsibilities:**
- Provide a single function `get_connection()` that returns a `sqlite3.Connection` configured with `row_factory = sqlite3.Row` and foreign-key enforcement (`PRAGMA foreign_keys = ON`)
- Provide `init_db()` that reads `schema/init.sql` and executes all CREATE TABLE statements against the live DB
- Allow the DB path to be overridden by the `TRANSACTGUARD_DB` environment variable (default: `transactguard.db` in the project root)
- Provide `get_db_path()` helper for testability

**Public Interface:**
```python
import sqlite3
from pathlib import Path

def get_db_path() -> Path:
    """Return path to the SQLite database file (respects TRANSACTGUARD_DB env var)."""
    ...

def get_connection() -> sqlite3.Connection:
    """Open (or create) the SQLite DB and return a connection with row_factory and FK enforcement."""
    ...

def init_db(db_path: Path | None = None) -> None:
    """Execute schema/init.sql to create all tables if they do not exist."""
    ...
```

**Dependencies:**
- `sqlite3` (stdlib)
- `os` (stdlib, for env var)
- `pathlib.Path` (stdlib)

**Example Usage:**
```python
from transactguard.db import get_connection, init_db

# One-time setup
init_db()

# Every other module uses this pattern
conn = get_connection()
cursor = conn.cursor()
cursor.execute("SELECT * FROM accounts WHERE account_id = ?", ("ACC001",))
row = cursor.fetchone()
conn.close()
```

## Dependency Contracts (Read-Only)

None — this task has no upstream task dependencies.

## Test Expectations

### Unit Tests

- [ ] `test_get_db_path_default`: When `TRANSACTGUARD_DB` env var is not set, `get_db_path()` returns a `Path` whose name is `"transactguard.db"`
- [ ] `test_get_db_path_env_override`: When `TRANSACTGUARD_DB=/tmp/test.db`, `get_db_path()` returns `Path("/tmp/test.db")`
- [ ] `test_init_db_creates_all_tables`: After calling `init_db()` on a fresh in-memory-or-tmp DB, querying `sqlite_master` for `type='table'` returns all five table names: `accounts`, `merchants`, `transactions`, `anomaly_events`, `job_log`
- [ ] `test_init_db_idempotent`: Calling `init_db()` twice on the same DB does not raise an error and tables still exist
- [ ] `test_get_connection_row_factory`: A row fetched via `get_connection()` supports dict-style column access (e.g., `row["account_id"]`)
- [ ] `test_get_connection_foreign_keys_enabled`: `PRAGMA foreign_keys` returns `1` on a connection from `get_connection()`
- [ ] `test_foreign_key_enforcement`: Inserting a transaction with a non-existent `account_id` raises `sqlite3.IntegrityError`

### Test Data Requirements

- Use a temporary file path (via `tmp_path` pytest fixture) or `":memory:"` as the DB path by setting `TRANSACTGUARD_DB` env var in each test
- No external fixtures needed — all tests operate on an empty schema

### Mocking Requirements

- No external calls to mock — `db.py` is pure stdlib
- Use `monkeypatch.setenv("TRANSACTGUARD_DB", str(tmp_path / "test.db"))` to isolate the DB path per test
