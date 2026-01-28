# TransactGuard

A Python-powered batch transaction processing and anomaly detection pipeline for financial institutions. TransactGuard ingests raw transaction records from file-based sources, runs them through a multi-stage ETL pipeline, applies configurable rule-based and statistical anomaly detection, and produces structured audit reports—designed around the operational patterns of banking environments: scheduled batch jobs, SQL-backed persistence, and defensible audit trails.

## Why TransactGuard

Financial institutions process millions of transactions daily, but detecting fraud and compliance violations in batch systems requires a different architecture than real-time streaming. TransactGuard demonstrates:

- **Batch processing expertise**: scheduled jobs triggered on file arrival or cron schedule
- **SQL and schema design**: Oracle-compatible DDL patterns applied to SQLite, covering accounts, transactions, merchants, and anomaly events
- **Data pipeline reliability**: idempotent re-runs, deduplication via natural keys, referential integrity checks, and full audit trails
- **Rule-based anomaly detection**: velocity checks, statistical baselines, and geographic impossibility rules—explainable and defensible in regulated environments
- **Production-ready patterns**: CLI tooling, structured error handling, testable architecture, and containerized deployment

## Tech Stack

| Component | Technology | Why |
|-----------|-----------|-----|
| **Language** | Python 3.12 | Rich stdlib (csv, sqlite3, statistics); rapid iteration; strong data ecosystem |
| **Database** | SQLite | Zero-license dev experience; Oracle-compatible DDL patterns; full-featured ACID compliance |
| **SFTP/File Ingestion** | Paramiko | Industry-standard SSH/SFTP library; secure, production-ready file transfer |
| **Testing** | pytest | Fast, expressive test framework; simple assertion syntax; excellent fixture support |
| **Linting/Type-Checking** | ruff + mypy | Rust-based linter for speed; strict static type checking for reliability |
| **Containerization** | Docker + docker-compose | Reproduce environment exactly; local SFTP server (atmoz/sftp) for integration testing |
| **CI/CD** | GitHub Actions | Zero-config matrix testing; native GitHub integration |

## Features

### 1. Batch Ingestion Watcher
Polls a local directory or SFTP drop zone for new CSV transaction files. Validates schema and encoding, then queues files for processing. Already-processed files are tracked in a `job_log` table, ensuring re-runs are fully idempotent—critical for batch systems where partial failures must be recoverable.

```bash
tg-watch --once --drop-dir ./data/inbox
```

### 2. Oracle-Compatible ETL Pipeline
Loads transactions into a normalized schema (accounts, transactions, merchants) using SQLite with Oracle-style DDL patterns. Handles type coercion (amounts as Decimal, dates as ISO), deduplication via composite natural keys, and referential integrity checks before committing each batch.

```bash
tg-etl
```

### 3. Multi-Rule Anomaly Detection Engine
A pluggable detection engine applies layered rules:
- **Velocity Rule**: Flags >N transactions in M minutes from one account
- **Z-Score Rule**: Detects amount deviations beyond threshold vs. 90-day baseline
- **Geographic Impossibility**: Flags two transactions in locations implying impossible travel time

Each rule emits a scored finding written to the `anomaly_events` table with the rule name, score, and timestamp.

```bash
tg-detect
```

### 4. Statistical Baseline Builder
A separate nightly job computes per-account rolling statistics (mean, stddev, transaction frequency) using pure SQL aggregations. Baselines are stored in the database and consumed at detection time, keeping the anomaly engine stateless and reproducible.

```bash
tg-baseline
```

### 5. Audit Report Generator
Produces structured CSV/JSON reports for a given date range:
- Total batches processed
- Records ingested
- Anomalies flagged by rule type
- False-positive override counts

Output is UTF-8 BOM encoded and properly quoted for direct Excel import. Reports can optionally be POSTed to a webhook endpoint.

```bash
tg-report --start 2026-01-01 --end 2026-01-31 --format csv --out report.csv
tg-report --start 2026-01-01 --end 2026-01-31 --format json --webhook https://example.com/audit
```

## Quick Start

### Local Setup (No Docker)

1. **Clone and install**
   ```bash
   pip install -e ".[dev]"
   ```

2. **Initialize the database**
   ```bash
   python -c "from transactguard.db import init_db; init_db()"
   ```

3. **Create sample data directory**
   ```bash
   mkdir -p data/inbox
   ```

4. **Run the pipeline**
   ```bash
   # Watch for new files (--once: single run instead of continuous polling)
   tg-watch --once --drop-dir ./data/inbox
   
   # Run ETL on queued files
   tg-etl
   
   # Build baselines (required before anomaly detection)
   tg-baseline
   
   # Run anomaly detection
   tg-detect
   
   # Generate audit report
   tg-report --start 2026-01-01 --end 2026-01-31 --format csv --out report.csv
   ```

### Docker Setup

1. **Build and run**
   ```bash
   docker-compose up --build
   ```

2. **Access the SFTP server**
   - Host: `localhost:2222`
   - User: `transactguard`
   - Password: `transactguard`

3. **Place CSV files in the drop zone**
   ```bash
   cp sample_transactions.csv data/sftp-drop/
   ```
   The watcher polls every 60 seconds automatically.

### Running Tests

```bash
# Run all tests with verbose output
pytest tests/ -v

# Run specific test file
pytest tests/unit/test_task_2_etl.py -v

# Run with coverage
pytest tests/ --cov=transactguard
```

### Linting and Type-Checking

```bash
# Format and check code
ruff check transactguard/ --fix

# Type-check with mypy
mypy transactguard/
```

## Project Structure

```
transactguard/
├── transactguard/                  # Main package
│   ├── __init__.py
│   ├── db.py                       # DB connection, schema init
│   ├── watcher.py                  # SFTP/local file poller
│   ├── etl.py                      # ETL pipeline (validate, coerce, load)
│   ├── detection.py                # Anomaly detection engine + rules
│   ├── baselines.py                # Statistical baseline builder
│   └── report.py                   # Audit report CLI + webhook posting
├── tests/
│   ├── __init__.py
│   └── unit/
│       ├── test_task_1_db.py       # DB schema and init tests
│       ├── test_task_2_etl.py      # ETL validation, coercion, loading
│       ├── test_task_3_detection.py # Anomaly rules and detection engine
│       └── test_task_4_report.py   # Report building and formatting
├── schema/
│   └── init.sql                    # Oracle-compatible DDL
├── Dockerfile                      # Single-stage container for pipeline
├── docker-compose.yml              # Local SFTP server + pipeline
├── pyproject.toml                  # Python project metadata and dependencies
├── .github/
│   └── workflows/
│       └── ci.yml                  # GitHub Actions CI/CD pipeline
└── README.md
```

## Database Schema

The system uses an Oracle-compatible schema (running on SQLite):

```sql
-- Accounts
CREATE TABLE accounts (
    account_id VARCHAR2(20) PRIMARY KEY,
    owner_name VARCHAR2(100),
    opened_date DATE
);

-- Transactions
CREATE TABLE transactions (
    txn_id VARCHAR2(36) PRIMARY KEY,
    account_id VARCHAR2(20) REFERENCES accounts(account_id),
    amount NUMBER(15,2),
    merchant_id VARCHAR2(20),
    txn_ts DATE,
    location VARCHAR2(100),
    batch_id VARCHAR2(36)
);

-- Baseline statistics for anomaly detection
CREATE TABLE baselines (
    account_id VARCHAR2(20) PRIMARY KEY REFERENCES accounts(account_id),
    mean_amount NUMBER(15,2),
    stddev_amount NUMBER(15,2),
    frequency NUMBER(10),
    computed_ts DATE
);

-- Detected anomalies
CREATE TABLE anomaly_events (
    event_id VARCHAR2(36) PRIMARY KEY,
    txn_id VARCHAR2(36) REFERENCES transactions(txn_id),
    rule_name VARCHAR2(50),
    score NUMBER(5,2),
    flagged_ts DATE,
    overridden NUMBER(1) DEFAULT 0
);

-- Processing history
CREATE TABLE job_log (
    batch_id VARCHAR2(36) PRIMARY KEY,
    filename VARCHAR2(255),
    processed_ts DATE,
    record_count NUMBER(10)
);
```

## Configuration

All configuration is driven by environment variables and CLI flags:

### Environment Variables

| Variable | Purpose | Default |
|----------|---------|---------|
| `TRANSACTGUARD_DB` | SQLite database path | `./transactguard.db` |
| `TRANSACTGUARD_SFTP_HOST` | SFTP server hostname | (required if using SFTP) |
| `TRANSACTGUARD_SFTP_PORT` | SFTP server port | `22` |
| `TRANSACTGUARD_SFTP_USER` | SFTP username | (required if using SFTP) |
| `TRANSACTGUARD_SFTP_KEY` | Path to SSH private key | (optional; uses password auth if missing) |

### CLI Flags

All commands support `--help`:
```bash
tg-watch --help
tg-etl --help
tg-baseline --help
tg-detect --help
tg-report --help
```

## Troubleshooting

### Common Setup Issues

#### Dependency Version Conflicts

**Problem**: `ERROR: pip's dependency resolver does not currently take into account all the packages that are installed`

**Solution**: Upgrade pip and setuptools, then reinstall:
```bash
pip install --upgrade pip setuptools
pip install -e ".[dev]"
```

**Why**: Older pip versions have incomplete dependency resolution. Python 3.12+ projects may require newer pip.

---

#### Python Version Mismatch

**Problem**: `python: 'encoding' codec can't decode byte 0x...` or `SyntaxError: invalid syntax`

**Solution**: Verify Python version is 3.12+:
```bash
python --version
# If using multiple Python versions, use:
python3.12 -m pip install -e ".[dev]"
python3.12 -m pytest tests/
```

**Why**: TransactGuard requires Python 3.12+ for syntax features (e.g., `X | None` union syntax). Earlier versions will fail silently on imports.

---

#### Environment Variable Not Read

**Problem**: Database file created in wrong location or SFTP connection fails

**Solution**: Check environment variables are exported in your shell:
```bash
export TRANSACTGUARD_DB=/var/lib/transactguard/db.sqlite
export TRANSACTGUARD_SFTP_HOST=sftp.example.com
export TRANSACTGUARD_SFTP_USER=batch_user

# Verify they're set:
echo $TRANSACTGUARD_DB
```

**Why**: Many shells (especially in CI/CD) don't inherit `.env` files automatically. Always explicitly export or use a tool like `python-dotenv`.

---

#### SQLite "Database is Locked"

**Problem**: `sqlite3.OperationalError: database is locked`

**Solution**: Ensure only one process accesses the database at a time:
```bash
# Check for lingering processes
lsof | grep transactguard.db

# If found, kill them:
kill -9 <PID>

# Then run again
tg-etl
```

**Alternatively**: Use a different database path per environment:
```bash
export TRANSACTGUARD_DB=/tmp/transactguard_test.db
pytest tests/
```

**Why**: SQLite uses file-level locking, not client-server concurrency. Multiple processes writing simultaneously will deadlock. Each test should use its own database.

---

#### CSV File Not Detected

**Problem**: `tg-watch --once` completes but no files are queued

**Solution**: Verify the drop directory exists and contains .csv files:
```bash
ls -la data/inbox/
# Should show your CSV files

# Check job_log to see what's already been processed:
sqlite3 transactguard.db "SELECT filename FROM job_log;"
```

**Why**: The watcher tracks processed files in `job_log`. If a filename was previously processed, it won't be re-imported. Delete the row to retry.

---

#### "No such table: transactions"

**Problem**: `sqlite3.OperationalError: no such table: transactions`

**Solution**: Initialize the schema:
```bash
python -c "from transactguard.db import init_db; init_db()"

# Verify tables were created:
sqlite3 transactguard.db ".tables"
```

**Why**: The schema must be initialized once before any pipeline runs. This is a one-time setup step.

---

#### Docker Port Conflict

**Problem**: `docker-compose up` fails with "port 2222 is already in use"

**Solution**: Change the SFTP port in `docker-compose.yml`:
```yaml
services:
  sftp:
    ports:
      - "2223:22"  # Use 2223 instead of 2222
```

Then reconnect with:
```bash
tg-watch --sftp-host localhost --sftp-port 2223 --sftp-user transactguard --sftp-remote-dir /
```

**Why**: Port 2222 may be in use by another service. Common on macOS with other SSH services.

---

#### "TypeError: 'NoneType' object is not subscriptable" in Detection

**Problem**: Anomaly detection crashes when checking baselines

**Solution**: Ensure baselines have been computed:
```bash
tg-baseline  # Run first
tg-detect    # Then run detection
```

**Why**: Detection rules compare transactions against baseline statistics. If baselines are empty, the engine fails. Always run `tg-baseline` after initial data load and on a nightly schedule in production.

---

#### SFTP Connection Timeout

**Problem**: `socket.timeout: _ssl.c:913: The handshake operation timed out`

**Solution**: Increase connection timeout and verify network:
```bash
# Check SFTP server is running
docker-compose logs sftp | tail -20

# Test connectivity
ssh -p 2222 transactguard@localhost

# If it hangs, verify Docker networking:
docker-compose ps
```

**Why**: SFTP key exchange can be slow on underpowered machines. Docker containers may not be reachable on Windows/macOS without explicit port exposure.

---

#### Webhook POST Returns 4xx Error

**Problem**: `tg-report --webhook https://...` returns HTTP 403/401

**Solution**: Verify webhook endpoint accepts POST and authentication:
```bash
# Test the endpoint manually:
curl -X POST -H "Content-Type: application/json" \
  -d '{"test": true}' \
  https://example.com/audit

# Add authentication headers if required:
# (modify transactguard/report.py post_to_webhook function to pass headers)
```

**Why**: The report tool POSTs raw JSON without auth headers. If your endpoint requires Bearer tokens or API keys, you'll need to extend the code or use a proxy.

---

### Platform-Specific Issues

#### macOS: Paramiko SSH Agent Issues

**Problem**: `WARNING: Unhandled exception in logging background thread`

**Solution**: Disable SSH agent in Paramiko by passing explicit key file:
```bash
export TRANSACTGUARD_SFTP_KEY=~/.ssh/id_rsa
tg-watch --once
```

**Why**: Paramiko's SSH agent integration can be flaky on macOS. Always use explicit key files for stable SFTP connections.

---

#### Windows: Path Separator Mismatch

**Problem**: `FileNotFoundError: [Errno 2] No such file or directory: 'transactguard\\db.py'`

**Solution**: Use `pathlib.Path` throughout (already done in the code). If you hit this in custom scripts:
```python
from pathlib import Path

# ✓ Correct (cross-platform)
db_path = Path("transactguard.db")

# ✗ Wrong (Windows-specific)
db_path = "transactguard\\db.py"
```

**Why**: Windows uses backslash (`\`) for paths, Unix uses forward slash (`/`). `pathlib.Path` handles both automatically.

---

#### Linux: Permission Denied on Drop Directory

**Problem**: `PermissionError: [Errno 13] Permission denied: '/data/inbox'`

**Solution**: Ensure the process has write access:
```bash
chmod 755 data/inbox
# If running in Docker, verify volume mounts:
docker-compose exec transactguard ls -la /data/inbox
```

**Why**: Docker containers run as specific users (often `root`). Permissions may be restricted if volumes are mounted without proper ownership.

---

### Performance and Scaling

#### Large CSV Files (1GB+)

**Problem**: Memory usage grows unbounded while processing large files

**Solution**: Batch the CSV reading:
```python
# In transactguard/etl.py, already implemented:
# - Reads CSV in chunks via DictReader (streaming, not all-in-memory)
# - Commits in batches to avoid large transaction overhead
```

No action needed—the pipeline already streams CSV rows.

---

#### Slow Baseline Computation

**Problem**: `tg-baseline` takes >1 minute on large transaction tables

**Solution**: Index the transactions table:
```bash
sqlite3 transactguard.db "
CREATE INDEX IF NOT EXISTS idx_txn_account_ts 
ON transactions(account_id, txn_ts);
"
```

**Why**: The baseline job groups by `account_id` and filters by date. An index speeds this up 10–100x.

---

## Contributing & Architecture Decisions

TransactGuard's design is documented in the following Architecture Decision Records (ADRs) in the `/docs` directory:

- **ADR-001**: Why SQLite over live Oracle XE (zero-license overhead for portfolio projects; production path documented)
- **ADR-002**: Why Python over C++ (rapid iteration; rich CSV/DB ecosystem)
- **ADR-003**: Why statistical rules over ML classifiers (explainability required in regulated banking)
- **ADR-004**: Why batch over event streaming (matches stated batch processing focus; Kafka path noted)
- **ADR-005**: SFTP over plain FTP (encryption in transit requirement)

## Development

### Running Tests with Coverage

```bash
pytest tests/ --cov=transactguard --cov-report=html
# Opens htmlcov/index.html in browser for detailed coverage
```

### Type-Checking in Strict Mode

```bash
mypy transactguard/
# or with daemon for faster incremental checks:
dmypy run -- transactguard/
```

### Using Docker for Reproducible Builds

```bash
docker build -t transactguard:latest .
docker run --rm transactguard:latest pytest tests/
```

## License

This project is open source and available under the MIT License.

## Authors

Built as a portfolio project demonstrating:
- Batch processing expertise for financial systems
- Python automation and data pipelines
- Rule-based anomaly detection and statistical analysis
- SQL database design and operations
- Testing, linting, and CI/CD practices
