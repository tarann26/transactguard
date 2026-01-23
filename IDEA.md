# TransactGuard

## Concept

TransactGuard is a batch transaction processing and anomaly detection pipeline built for financial institutions. It ingests raw transaction records from file-based sources (simulating SFTP drops), runs them through a multi-stage ETL pipeline into a relational database, applies configurable rule-based and statistical anomaly detection, and produces structured audit reports. The system is designed around the operational patterns common in banking environments: scheduled batch jobs, SQL-backed persistence, and defensible audit trails — not real-time streaming or a web dashboard.

## Why This Fits the Role

CIBC's internship explicitly calls out batch processing, Oracle/SQL databases, FTP/SFTP familiarity, Python proficiency, and AI as an asset. TransactGuard hits all of these directly: the core pipeline is Python automation processing fixed-interval transaction batches, persisted into a SQL schema modeled after Oracle conventions (NUMBER, VARCHAR2, DATE types via cx_Oracle-compatible DDL), ingested from a watched SFTP-simulated directory. The anomaly detection layer demonstrates applied AI/ML knowledge without overpromising a production fraud system. This mirrors the day-to-day work of a bank's technology team far more accurately than a REST API or web app would.

## Key Features

1. **SFTP-Simulated Batch Ingestion** — A watcher script polls a local directory (mirroring an SFTP drop zone) for new CSV transaction files, validates schema and encoding, and queues them for processing. Supports partial-failure recovery: already-processed files are tracked in a `job_log` table so re-runs are idempotent.

2. **Oracle-Compatible SQL Schema & ETL** — Transactions are loaded into a normalized schema (accounts, transactions, merchants) using SQLite with Oracle-compatible DDL comments and cx_Oracle-style query patterns. The ETL layer handles type coercion, deduplication via a composite natural key, and referential integrity checks before committing each batch.

3. **Multi-Rule Anomaly Detection Engine** — A pluggable Python detection engine applies layered rules: velocity checks (>N transactions in M minutes from one account), amount deviation (z-score beyond threshold vs. 90-day account baseline), and geographic impossibility (two transactions in locations implying impossible travel time). Each rule emits a scored finding written to an `anomaly_events` table.

4. **Statistical Baseline Builder** — A separate nightly job computes per-account rolling statistics (mean, stddev, transaction frequency) using pure SQL aggregations and stores them as baselines. The anomaly engine reads these baselines at runtime, keeping detection stateless and reproducible without an external ML runtime.

5. **Audit Report Generator** — A CLI command produces a structured CSV/JSON audit report for a given date range: total batches processed, records ingested, anomalies flagged by rule type, and false-positive override counts. Output format is compatible with Excel (UTF-8 BOM, proper quoting) to match finance team workflows.

## Keyword Coverage Report

### Tier 1 — Core Architecture

| Keyword | Justification |
|---|---|
| Python | Entire pipeline implemented in Python: ingestion watcher, ETL runner, detection engine, CLI report tool |
| SQL (Oracle) | Schema designed with Oracle-compatible DDL; queries use Oracle-style patterns; SQLite used as the runtime with the same logical model |
| Batch Processing | Core execution model — no real-time path; jobs are triggered on file arrival or cron schedule |
| Python Automation | Watcher script, scheduled job runner, and CLI all implemented as automatable Python entry points |
| Python for Data Analysis | Statistical baseline computation (rolling mean, stddev, z-score) done in Python/SQL without external ML libraries |

### Tier 2 — Surface Integration

| Keyword | File / Artifact |
|---|---|
| Docker | `Dockerfile` + `docker-compose.yml` for running the pipeline and a local SFTP server (atmoz/sftp) |
| FTP/SFTP | `docker-compose.yml` spins up an SFTP container; watcher script uses `paramiko` to poll it |
| Python Requests | Used in the audit report CLI to optionally POST results to a configurable webhook endpoint |
| Software Test Engineering | `tests/` directory with pytest unit tests for each detection rule and ETL transformation |
| Microsoft Excel compatibility | Audit report generator emits UTF-8 BOM CSV with proper quoting for direct Excel open |
| CI/CD | `.github/workflows/ci.yml` running lint (ruff), type-check (mypy), and pytest on push |

### Tier 3 — Documentation Only (ADRs)

| Keyword | ADR Topic |
|---|---|
| Oracle (live) | ADR-001: Why SQLite over a live Oracle XE container — developer ergonomics and zero-license overhead for a portfolio project; production path documented |
| C++ STL | ADR-002: Why Python over C++ for the ETL pipeline — rapid iteration, rich CSV/DB ecosystem; C++ STL noted as viable for high-throughput production rewrite |
| AI/ML frameworks (scikit-learn) | ADR-003: Why statistical rules over a trained classifier — explainability requirement in regulated banking; sklearn-based isolation forest documented as next evolution |
| Streaming (Kafka) | ADR-004: Why batch over event streaming — matches CIBC's stated batch processing focus; Kafka path noted for latency-sensitive future requirements |
| Firewalls / network security | ADR-005: SFTP over plain FTP — encryption in transit requirement; firewall egress rules for SFTP (port 22) vs FTP (20/21) documented |

### Not Covered

| Keyword | Reason |
|---|---|
| Microsoft Word / PowerPoint | Office authoring tools; no role in a code portfolio project |
| C++ STL (deep) | No C++ code written; documented in ADR as considered alternative |
| Security tools (SAST) | Out of scope for project size; could add Bandit scan to CI as a one-line addition |
