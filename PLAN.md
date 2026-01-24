# TransactGuard — Implementation Plan

## Task 1: Setup, DB Schema & Core Database Module
**Depends on:** None
**Description:** Create the Python project structure, install dependencies via pyproject.toml, initialize the SQLite schema with Oracle-compatible DDL, and implement `db.py` (connection management, `init_db()`, migrations). Also create the `transactguard/__init__.py` and `schema/init.sql`.
**Deliverables:**
- `pyproject.toml` (with runtime + dev deps, entry-point scripts)
- `transactguard/__init__.py`
- `transactguard/db.py`
- `schema/init.sql` (accounts, transactions, merchants, anomaly_events, job_log tables)

---

## Task 2: SFTP Watcher + ETL Pipeline
**Depends on:** Task 1
**Description:** Implement `watcher.py` to poll an SFTP drop zone using paramiko, validate CSV schema, and enqueue files via `job_log` for idempotent processing. Implement `etl.py` to load queued CSVs into the normalized SQLite schema with type coercion, deduplication by composite natural key, and referential integrity checks.
**Deliverables:**
- `transactguard/watcher.py` (SFTP poller, `--once`/`--drop-dir` CLI args, `main()`)
- `transactguard/etl.py` (ingest, validate, load pipeline, `main()`)

---

## Task 3: Statistical Baseline Builder + Anomaly Detection Engine
**Depends on:** Task 2
**Description:** Implement `baselines.py` to compute per-account rolling mean, stddev, and frequency via SQL aggregation and store results consumed at detection time. Implement `detection.py` as a pluggable rule engine applying velocity checks, z-score amount deviation against 90-day baselines, and geographic impossibility detection; writes scored findings to `anomaly_events`.
**Deliverables:**
- `transactguard/baselines.py` (nightly SQL-driven baseline computation, `main()`)
- `transactguard/detection.py` (rule engine: velocity, z-score, geo-impossibility, `main()`)

---

## Task 4: Audit Report CLI
**Depends on:** Task 3
**Description:** Implement `report.py` to generate CSV (UTF-8 BOM, Excel-compatible) and JSON reports of anomaly events for a given date range. Support optional POST to a webhook URL via `requests`. Expose as `tg-report` CLI with `--start`, `--end`, `--format`, `--out`, and `--webhook` arguments.
**Deliverables:**
- `transactguard/report.py` (CSV/JSON generation, webhook POST, `main()`)

---

## Task 5: Tests, Docker & CI
**Depends on:** Tasks 1–4
**Description:** Write pytest suites for ETL, detection, and report modules. Create `Dockerfile` and `docker-compose.yml` (transactguard service + atmoz/sftp on port 2222). Add GitHub Actions workflow running lint (ruff, mypy) and tests on push/PR.
**Deliverables:**
- `tests/test_etl.py`
- `tests/test_detection.py`
- `tests/test_report.py`
- `Dockerfile`
- `docker-compose.yml`
- `.github/workflows/ci.yml`
