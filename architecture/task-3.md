# Task 3: Statistical Baseline Builder + Anomaly Detection Engine

## System Overview

Task 3 implements the analytical core of TransactGuard. The baseline builder (`baselines.py`) runs as a nightly batch job, computing per-account rolling statistics (mean, stddev, transaction frequency) from the `transactions` table over a configurable lookback window and persisting them in an `account_baselines` table. The detection engine (`detection.py`) reads those baselines at runtime and applies three pluggable rules — velocity check, z-score amount deviation, and geographic impossibility — to each unscreened transaction, writing scored findings into `anomaly_events`. Both modules are stateless with respect to external services: all state lives in SQLite.

## Files to Implement

### transactguard/baselines.py

**Responsibilities:**
- Add an `account_baselines` table (via `ALTER TABLE` / `CREATE TABLE IF NOT EXISTS`) to store per-account statistics
- Run SQL aggregations over `transactions` for a configurable lookback window (default 90 days) to compute `mean_amount`, `stddev_amount`, `txn_frequency` (transactions per day) per `account_id`
- Upsert results into `account_baselines`, replacing stale rows
- Expose `compute_baselines(lookback_days: int = 90)` as the programmatic API and `main()` as the `tg-baseline` CLI entry point

**Public Interface:**
```python
from dataclasses import dataclass
from datetime import date

@dataclass
class AccountBaseline:
    account_id: str
    mean_amount: float
    stddev_amount: float
    txn_frequency: float   # avg transactions per day over lookback window
    computed_date: str     # ISO-8601 date string

def ensure_baselines_table() -> None:
    """Create account_baselines table if it does not exist."""
    ...

def compute_baselines(lookback_days: int = 90) -> list[AccountBaseline]:
    """
    Aggregate transactions over the past lookback_days, compute per-account stats,
    upsert into account_baselines, and return the computed baselines.
    """
    ...

def get_baseline(account_id: str) -> AccountBaseline | None:
    """Retrieve the stored baseline for a single account, or None if not computed."""
    ...

def main() -> None:
    """CLI entry point: runs compute_baselines() and prints a summary."""
    ...
```

**Dependencies:**
- `transactguard.db.get_connection`
- `statistics` (stdlib, for stddev fallback when SQLite lacks `stdev`)
- `datetime`, `dataclasses`, `argparse` (stdlib)

**Example Usage:**
```python
from transactguard.baselines import compute_baselines, get_baseline

baselines = compute_baselines(lookback_days=90)
print(f"Computed {len(baselines)} account baselines")

b = get_baseline("ACC001")
if b:
    print(f"ACC001 mean_amount={b.mean_amount:.2f}, stddev={b.stddev_amount:.2f}")
```

---

### transactguard/detection.py

**Responsibilities:**
- Define an abstract `AnomalyRule` base with `check(txn: dict, conn: Connection) -> AnomalyFinding | None`
- Implement three concrete rules:
  - `VelocityRule`: flags if the same `account_id` has > N transactions in the past M minutes (configurable, defaults N=5, M=10)
  - `ZScoreRule`: flags if `abs(txn.amount - baseline.mean_amount) / baseline.stddev_amount > threshold` (default 3.0); skips if no baseline or stddev=0
  - `GeoImpossibilityRule`: flags if the same `account_id` has a prior transaction in a different `location` within the past K minutes, where travel would be physically impossible (simplified: any two distinct locations within 30 minutes triggers a flag)
- Query `transactions` for rows without a corresponding `anomaly_events` entry (or a configurable "since" timestamp) to avoid re-scanning
- Write each `AnomalyFinding` as a row in `anomaly_events`
- Expose `run_detection()` as the programmatic API and `main()` as the `tg-detect` CLI entry point

**Public Interface:**
```python
from __future__ import annotations
from abc import ABC, abstractmethod
from dataclasses import dataclass
import sqlite3

@dataclass
class AnomalyFinding:
    txn_id: str
    rule_name: str
    score: float           # 0.0–10.0 severity scale

class AnomalyRule(ABC):
    @abstractmethod
    def check(self, txn: dict, conn: sqlite3.Connection) -> AnomalyFinding | None:
        """Return an AnomalyFinding if the rule fires, else None."""
        ...

class VelocityRule(AnomalyRule):
    def __init__(self, max_txns: int = 5, window_minutes: int = 10) -> None: ...
    def check(self, txn: dict, conn: sqlite3.Connection) -> AnomalyFinding | None: ...

class ZScoreRule(AnomalyRule):
    def __init__(self, threshold: float = 3.0) -> None: ...
    def check(self, txn: dict, conn: sqlite3.Connection) -> AnomalyFinding | None: ...

class GeoImpossibilityRule(AnomalyRule):
    def __init__(self, window_minutes: int = 30) -> None: ...
    def check(self, txn: dict, conn: sqlite3.Connection) -> AnomalyFinding | None: ...

def run_detection(rules: list[AnomalyRule] | None = None) -> list[AnomalyFinding]:
    """
    Run all rules against unscreened transactions.
    Persists findings to anomaly_events.
    Returns list of all AnomalyFindings generated.
    """
    ...

def main() -> None:
    """CLI entry point: runs run_detection() with default rule set and prints summary."""
    ...
```

**Dependencies:**
- `transactguard.db.get_connection`
- `transactguard.baselines.get_baseline` (read-only)
- `sqlite3`, `uuid`, `datetime`, `abc`, `dataclasses` (stdlib)

**Example Usage:**
```python
from transactguard.detection import VelocityRule, ZScoreRule, run_detection

findings = run_detection(rules=[VelocityRule(max_txns=3, window_minutes=5), ZScoreRule(threshold=2.5)])
print(f"{len(findings)} anomalies detected")
for f in findings:
    print(f"  {f.rule_name}: txn={f.txn_id} score={f.score}")
```

## Dependency Contracts (Read-Only)

### From task-1: transactguard/db.py

```python
def get_connection() -> sqlite3.Connection:
    """Returns connection with row_factory=sqlite3.Row and FK enforcement."""
    ...
```

### From task-1: schema/init.sql (table shapes used)

```sql
-- transactions: txn_id, account_id, amount, txn_ts, location, batch_id
-- anomaly_events: event_id VARCHAR2(36) PK, txn_id, rule_name VARCHAR2(50),
--                 score NUMBER(5,2), flagged_ts DATE, overridden NUMBER(1) DEFAULT 0
```

### From task-2: ETL-loaded data shape

```python
# Rows from transactions table have these accessible keys (sqlite3.Row):
# txn_id: str, account_id: str, amount: float, merchant_id: str,
# txn_ts: str (ISO-8601 datetime), location: str, batch_id: str
```

## Test Expectations

### Unit Tests

**baselines.py**
- [ ] `test_ensure_baselines_table_creates_table`: After calling `ensure_baselines_table()`, `sqlite_master` contains `account_baselines`
- [ ] `test_compute_baselines_empty_db`: With no transactions, `compute_baselines()` returns `[]`
- [ ] `test_compute_baselines_single_account`: Given 5 transactions for `ACC001` with known amounts, `compute_baselines()` returns one `AccountBaseline` with correct `mean_amount` (within 0.01)
- [ ] `test_compute_baselines_stddev`: Given amounts `[10.0, 20.0, 30.0]`, returned `stddev_amount` matches `statistics.stdev([10.0, 20.0, 30.0])` within 0.01
- [ ] `test_compute_baselines_frequency`: Given 6 transactions spread over 3 distinct days in the lookback window, `txn_frequency` ≈ 2.0 (±0.1)
- [ ] `test_get_baseline_returns_none_when_missing`: `get_baseline("NONEXISTENT")` returns `None`
- [ ] `test_get_baseline_returns_stored_value`: After `compute_baselines()`, `get_baseline("ACC001")` returns the expected `AccountBaseline`
- [ ] `test_compute_baselines_upserts_stale`: Running `compute_baselines()` twice updates `computed_date` to today

**detection.py**
- [ ] `test_velocity_rule_no_flag_below_threshold`: 3 transactions in 5 minutes with `max_txns=5` → `check()` returns `None`
- [ ] `test_velocity_rule_flags_above_threshold`: 6 transactions in 5 minutes with `max_txns=5, window_minutes=10` → `check()` returns `AnomalyFinding` with `rule_name="velocity"`
- [ ] `test_zscore_rule_no_flag_within_threshold`: Amount within 2.9 stddevs of baseline → returns `None`
- [ ] `test_zscore_rule_flags_outlier`: Amount 5 stddevs above baseline mean → returns `AnomalyFinding` with `rule_name="zscore"` and `score > 5.0`
- [ ] `test_zscore_rule_skips_missing_baseline`: No baseline for account → returns `None` (does not raise)
- [ ] `test_zscore_rule_skips_zero_stddev`: Baseline with `stddev_amount=0` → returns `None` (avoids division by zero)
- [ ] `test_geo_rule_flags_impossible_travel`: Two transactions for same account in different locations within 10 minutes → `check()` returns `AnomalyFinding` with `rule_name="geo_impossibility"`
- [ ] `test_geo_rule_no_flag_same_location`: Same location twice in 5 minutes → returns `None`
- [ ] `test_run_detection_persists_findings`: After `run_detection()`, `anomaly_events` table contains rows for flagged transactions
- [ ] `test_run_detection_no_duplicate_events`: Running `run_detection()` twice does not create duplicate `anomaly_events` rows for the same transactions

### Test Data Requirements

- Fixture: pre-populated `transactions` table with controlled timestamps and amounts (use `monkeypatch` + `tmp_path` DB)
- For velocity tests: insert 6 transactions for the same `account_id` within a 5-minute window
- For z-score tests: insert an `account_baselines` row with known `mean_amount=100.0`, `stddev_amount=10.0`, then create a transaction with `amount=150.0` (5 stddevs above)
- For geo tests: insert two transactions for same account with locations `"Toronto"` and `"Vancouver"` within 10 minutes

### Mocking Requirements

- No external service calls — all data lives in SQLite; use tmp DB
- `datetime.date.today()` may need to be patched in baseline frequency tests to produce deterministic `computed_date`
- No need to mock `get_connection` — use the tmp DB env var pattern
