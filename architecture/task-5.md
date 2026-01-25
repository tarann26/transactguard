# Task 5: Tests, Docker & CI

## System Overview

Task 5 assembles the project's external quality infrastructure: pytest test suites for the ETL, detection, and report layers, a multi-service Docker Compose stack (TransactGuard pipeline + atmoz/sftp server), and a GitHub Actions CI workflow that runs lint, type checks, and tests on every push or pull request. This task does not add new application logic — it validates and packages what tasks 1–4 built. All Docker images must be built from multi-platform-compatible base images so the stack runs on Linux x86_64, macOS Intel, macOS Apple Silicon, and Windows WSL without modification.

## Files to Implement

### tests/test_etl.py

**Responsibilities:**
- Provide pytest fixtures for an isolated tmp-path SQLite DB (set `TRANSACTGUARD_DB`, call `init_db()`)
- Provide CSV fixture helpers (in-memory `io.StringIO` or `tmp_path` files)
- Test `validate_csv_schema`, `coerce_row`, `load_batch`, and `run_etl` end-to-end
- Confirm deduplication, type coercion, rollback on bad input, and `job_log` update behavior

**Public Interface:** N/A (test file — no importable API)

**Dependencies:**
- `transactguard.db` (init_db, get_connection)
- `transactguard.etl` (all public functions)
- `pytest`, `pathlib`, `io`, `os`

**Example Usage:**
```python
# pytest tests/test_etl.py -v
```

---

### tests/test_detection.py

**Responsibilities:**
- Provide fixtures for a tmp DB seeded with `transactions` and `account_baselines` rows
- Test `VelocityRule.check`, `ZScoreRule.check`, `GeoImpossibilityRule.check` individually with controlled inputs
- Test `run_detection` end-to-end: verify `anomaly_events` rows are written and no duplicates on second run

**Public Interface:** N/A (test file)

**Dependencies:**
- `transactguard.db`
- `transactguard.baselines` (compute_baselines, ensure_baselines_table)
- `transactguard.detection` (all rules + run_detection)
- `pytest`, `datetime`, `os`

**Example Usage:**
```python
# pytest tests/test_detection.py -v
```

---

### tests/test_report.py

**Responsibilities:**
- Provide fixtures for a tmp DB with pre-inserted `job_log` and `anomaly_events` rows
- Test `build_report` query logic (in-range vs out-of-range filtering, grouping)
- Test `write_csv` (BOM presence, row content)
- Test `write_json` (valid JSON, all fields present)
- Test `post_to_webhook` with mocked `requests.post` (success, 4xx, timeout)

**Public Interface:** N/A (test file)

**Dependencies:**
- `transactguard.db`
- `transactguard.report` (all public functions)
- `pytest`, `json`, `pathlib`, `unittest.mock`, `os`

**Example Usage:**
```python
# pytest tests/test_report.py -v
```

---

### Dockerfile

**Responsibilities:**
- Use `python:3.12-slim` as the base image (multi-platform: `linux/amd64` and `linux/arm64`)
- Install `transactguard` in editable mode (`pip install -e .`)
- Set working directory to `/app`
- Default `CMD` runs the watcher in continuous mode: `tg-watch`
- Do not run as root: add a non-root `appuser`

**Public Interface:**
```dockerfile
FROM python:3.12-slim
WORKDIR /app
COPY . .
RUN pip install --no-cache-dir -e .
RUN useradd --no-create-home appuser && chown -R appuser /app
USER appuser
CMD ["tg-watch"]
```

**Dependencies:** None (self-contained image build)

---

### docker-compose.yml

**Responsibilities:**
- Define two services: `transactguard` (built from `Dockerfile`) and `sftp` (atmoz/sftp image)
- `sftp` service: image `atmoz/sftp`, port `2222:22`, a named volume for the drop zone, configurable user credentials
- `transactguard` service: depends on `sftp`, shares the SFTP drop-zone volume, mounts `./data` as a bind mount for DB persistence
- Set environment variables for SFTP connection: `SFTP_HOST=sftp`, `SFTP_PORT=22`, `SFTP_USER`, `SFTP_REMOTE_DIR=/upload`
- Use `platform: linux/amd64` only if strictly required; otherwise omit to allow multi-arch (prefer omitting)

**Public Interface:**
```yaml
version: "3.9"
services:
  sftp:
    image: atmoz/sftp
    ports:
      - "2222:22"
    command: "tguser:tgpass:::upload"
    volumes:
      - sftp_drop:/home/tguser/upload

  transactguard:
    build: .
    depends_on:
      - sftp
    environment:
      - SFTP_HOST=sftp
      - SFTP_PORT=22
      - SFTP_USER=tguser
      - SFTP_REMOTE_DIR=/home/tguser/upload
      - TRANSACTGUARD_DB=/app/data/transactguard.db
    volumes:
      - ./data:/app/data
      - sftp_drop:/home/tguser/upload

volumes:
  sftp_drop:
```

**Dependencies:** Docker Engine ≥20.10, docker-compose v2

---

### .github/workflows/ci.yml

**Responsibilities:**
- Trigger on `push` and `pull_request` to any branch
- Run on `ubuntu-latest`
- Steps: checkout → set up Python 3.12 → install deps (`pip install -e ".[dev]"`) → ruff lint → mypy type-check → pytest
- Fail fast: each step runs only if the previous succeeded
- Cache pip dependencies to speed up runs

**Public Interface:**
```yaml
name: CI

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: "3.12"
          cache: pip
      - run: pip install -e ".[dev]"
      - run: ruff check transactguard/
      - run: mypy transactguard/
      - run: pytest tests/ -v
```

**Dependencies:** GitHub Actions (external CI)

## Dependency Contracts (Read-Only)

### From task-1: transactguard/db.py

```python
def init_db(db_path: Path | None = None) -> None: ...
def get_connection() -> sqlite3.Connection: ...
def get_db_path() -> Path: ...
```

### From task-2: transactguard/etl.py

```python
REQUIRED_COLUMNS: frozenset[str]
def validate_csv_schema(filepath: Path) -> tuple[bool, str]: ...
def coerce_row(raw: dict[str, str]) -> dict[str, object]: ...
def load_batch(batch_id: str, filepath: Path) -> int: ...
def run_etl() -> dict[str, int]: ...
class ETLError(Exception): ...
```

### From task-3: transactguard/baselines.py + detection.py

```python
# baselines
def ensure_baselines_table() -> None: ...
def compute_baselines(lookback_days: int = 90) -> list[AccountBaseline]: ...

# detection
class VelocityRule(AnomalyRule): ...
class ZScoreRule(AnomalyRule): ...
class GeoImpossibilityRule(AnomalyRule): ...
def run_detection(rules: list[AnomalyRule] | None = None) -> list[AnomalyFinding]: ...
```

### From task-4: transactguard/report.py

```python
def build_report(start_date: str, end_date: str) -> ReportSummary: ...
def write_csv(summary: ReportSummary, out_path: Path) -> None: ...
def write_json(summary: ReportSummary, out_path: Path) -> None: ...
def post_to_webhook(summary: ReportSummary, url: str) -> int: ...
```

## Test Expectations

### Unit Tests

Since task 5 *is* the test suite, the test expectations here describe integration / smoke-level checks that cut across modules:

**ETL integration (test_etl.py)**
- All expectations from task-2 architecture are reproduced here as concrete pytest test functions
- Shared fixture `db_session` (scope=function): creates tmp DB, calls `init_db()`, yields connection, tears down

**Detection integration (test_detection.py)**
- All expectations from task-3 architecture are reproduced here as concrete pytest test functions
- Shared fixture `seeded_db`: calls `ensure_baselines_table()`, inserts controlled transactions and baselines

**Report integration (test_report.py)**
- All expectations from task-4 architecture are reproduced here as concrete pytest test functions
- Shared fixture `report_db`: inserts `job_log` and `anomaly_events` rows covering both in-range and out-of-range dates

### Test Data Requirements

- ETL CSV fixture: `"txn_id,account_id,amount,merchant_id,txn_ts,location\nTXN001,ACC001,49.99,MER001,2026-01-15T10:00:00,Toronto\n"`
- Detection fixture amounts: `[10.0, 20.0, 30.0, 40.0, 50.0]` for stddev baseline; outlier `amount=500.0`
- Report fixture `job_log`: 3 rows with `processed_ts` in `2026-01-01–2026-01-31` and 1 row in `2025-12-31` (out of range)

### Mocking Requirements

- `requests.post` patched in all `post_to_webhook` tests
- `paramiko` SFTP client patched when testing watcher's SFTP path (local drop-dir tests do not need it)
- All DB tests use `monkeypatch.setenv("TRANSACTGUARD_DB", str(tmp_path / "test.db"))` + `init_db()`
