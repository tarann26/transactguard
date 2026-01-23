# TransactGuard — Technical Specification

## Tech Stack

| Layer | Choice |
|---|---|
| Language | Python 3.12 |
| Database | SQLite (Oracle-compatible DDL/query patterns) |
| SFTP | paramiko (client), atmoz/sftp Docker image (server) |
| Testing | pytest |
| Linting | ruff, mypy |
| Containerization | Docker + docker-compose |
| CI | GitHub Actions |

**Key libraries:** `paramiko`, `sqlite3` (stdlib), `csv`, `statistics`, `argparse`, `requests`

---

## Features

1. **Batch Ingestion Watcher** — polls SFTP drop zone for new CSV transaction files; validates schema; tracks processed files in `job_log` table for idempotent re-runs.
2. **ETL Pipeline** — loads transactions into normalized SQLite schema (accounts, transactions, merchants) with type coercion, deduplication via composite natural key, and referential integrity checks.
3. **Anomaly Detection Engine** — pluggable rule engine applying velocity checks, z-score amount deviation against 90-day baselines, and geographic impossibility detection; writes scored findings to `anomaly_events`.
4. **Statistical Baseline Builder** — nightly SQL-driven job computing per-account rolling mean, stddev, and frequency; stored as baselines consumed at detection time.
5. **Audit Report CLI** — generates CSV/JSON reports (UTF-8 BOM, Excel-compatible) for a date range; optionally POSTs results to a webhook via `requests`.

---

## File / Folder Structure

```
transactguard/
├── transactguard/
│   ├── __init__.py
│   ├── watcher.py          # SFTP poller + file queue
│   ├── etl.py              # ETL pipeline (ingest, validate, load)
│   ├── detection.py        # Anomaly detection engine + rules
│   ├── baselines.py        # Nightly baseline computation job
│   ├── report.py           # Audit report CLI
│   └── db.py               # DB connection, schema creation, migrations
├── tests/
│   ├── test_etl.py
│   ├── test_detection.py
│   └── test_report.py
├── schema/
│   └── init.sql            # Oracle-compatible DDL (accounts, transactions, merchants, anomaly_events, job_log)
├── docs/
│   └── decisions/
│       ├── ADR-001-sqlite-over-oracle.md
│       ├── ADR-002-python-over-cpp.md
│       ├── ADR-003-rules-over-ml.md
│       ├── ADR-004-batch-over-streaming.md
│       └── ADR-005-sftp-over-ftp.md
├── Dockerfile
├── docker-compose.yml
├── .github/
│   └── workflows/
│       └── ci.yml
├── pyproject.toml
└── README.md
```

**Source file count:** 6 (watcher, etl, detection, baselines, report, db) — within ML/AI limit of 6–10.

---

## Dependencies

```toml
# pyproject.toml
[project]
name = "transactguard"
requires-python = ">=3.12"
dependencies = [
    "paramiko>=3.4",
    "requests>=2.31",
]

[project.optional-dependencies]
dev = [
    "pytest>=8.0",
    "ruff>=0.4",
    "mypy>=1.10",
]

[project.scripts]
tg-watch   = "transactguard.watcher:main"
tg-etl     = "transactguard.etl:main"
tg-detect  = "transactguard.detection:main"
tg-baseline = "transactguard.baselines:main"
tg-report  = "transactguard.report:main"
```

---

## How to Run

### Local (no Docker)

```bash
pip install -e ".[dev]"

# Initialize DB schema
python -c "from transactguard.db import init_db; init_db()"

# Drop a CSV into the watch directory and run the watcher once
tg-watch --once --drop-dir ./data/inbox

# Run ETL on queued files
tg-etl

# Build baselines (run after initial data load)
tg-baseline

# Run anomaly detection
tg-detect

# Generate audit report
tg-report --start 2026-01-01 --end 2026-01-31 --format csv --out report.csv
```

### Docker

```bash
docker-compose up --build
# Services: transactguard pipeline + atmoz/sftp server on port 2222
# Place CSV files in ./data/sftp-drop/ — watcher polls every 60s
```

### Tests & Lint

```bash
pytest tests/
ruff check transactguard/
mypy transactguard/
```

---

## Schema Overview

```sql
-- Oracle-compatible DDL style (SQLite runtime)
CREATE TABLE accounts (
    account_id   VARCHAR2(20) PRIMARY KEY,
    owner_name   VARCHAR2(100),
    opened_date  DATE
);

CREATE TABLE transactions (
    txn_id       VARCHAR2(36) PRIMARY KEY,
    account_id   VARCHAR2(20) REFERENCES accounts(account_id),
    amount       NUMBER(15,2),
    merchant_id  VARCHAR2(20),
    txn_ts       DATE,
    location     VARCHAR2(100),
    batch_id     VARCHAR2(36)
);

CREATE TABLE anomaly_events (
    event_id     VARCHAR2(36) PRIMARY KEY,
    txn_id       VARCHAR2(36),
    rule_name    VARCHAR2(50),
    score        NUMBER(5,2),
    flagged_ts   DATE,
    overridden   NUMBER(1) DEFAULT 0
);

CREATE TABLE job_log (
    batch_id     VARCHAR2(36) PRIMARY KEY,
    filename     VARCHAR2(255),
    processed_ts DATE,
    record_count NUMBER(10)
);
```
