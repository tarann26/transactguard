"""Anomaly detection engine for TransactGuard."""
from __future__ import annotations

import sqlite3
import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime, timedelta

from transactguard.db import get_connection
from transactguard.baselines import get_baseline


@dataclass
class AnomalyFinding:
    txn_id: str
    rule_name: str
    score: float  # 0.0–10.0 severity scale


class AnomalyRule(ABC):
    @abstractmethod
    def check(self, txn: dict, conn: sqlite3.Connection) -> AnomalyFinding | None:
        """Return an AnomalyFinding if the rule fires, else None."""
        ...


class VelocityRule(AnomalyRule):
    def __init__(self, max_txns: int = 5, window_minutes: int = 10) -> None:
        self.max_txns = max_txns
        self.window_minutes = window_minutes

    def check(self, txn: dict, conn: sqlite3.Connection) -> AnomalyFinding | None:
        txn_ts_str = txn["txn_ts"]
        try:
            txn_dt = datetime.strptime(txn_ts_str, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            txn_dt = datetime.fromisoformat(txn_ts_str)

        window_start = txn_dt - timedelta(minutes=self.window_minutes)
        window_start_str = window_start.strftime("%Y-%m-%d %H:%M:%S")

        row = conn.execute(
            """
            SELECT COUNT(*) as cnt FROM transactions
            WHERE account_id = ?
              AND txn_ts >= ?
              AND txn_ts <= ?
            """,
            (txn["account_id"], window_start_str, txn_ts_str),
        ).fetchone()

        count = row[0] if row else 0
        if count > self.max_txns:
            score = min(10.0, 5.0 + (count - self.max_txns) * 0.5)
            return AnomalyFinding(txn_id=txn["txn_id"], rule_name="velocity", score=score)
        return None


class ZScoreRule(AnomalyRule):
    def __init__(self, threshold: float = 3.0) -> None:
        self.threshold = threshold

    def check(self, txn: dict, conn: sqlite3.Connection) -> AnomalyFinding | None:
        baseline = get_baseline(txn["account_id"])
        if baseline is None:
            return None
        if baseline.stddev_amount == 0.0:
            return None

        amount = float(txn["amount"])
        zscore = abs(amount - baseline.mean_amount) / baseline.stddev_amount
        if zscore > self.threshold:
            # Scale so threshold maps to 5.0 base; higher z-scores reach toward 10.0
            score = min(10.0, (zscore / self.threshold) * 5.0)
            return AnomalyFinding(txn_id=txn["txn_id"], rule_name="zscore", score=score)
        return None


class GeoImpossibilityRule(AnomalyRule):
    def __init__(self, window_minutes: int = 30) -> None:
        self.window_minutes = window_minutes

    def check(self, txn: dict, conn: sqlite3.Connection) -> AnomalyFinding | None:
        txn_ts_str = txn["txn_ts"]
        try:
            txn_dt = datetime.strptime(txn_ts_str, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            txn_dt = datetime.fromisoformat(txn_ts_str)

        window_start = txn_dt - timedelta(minutes=self.window_minutes)
        window_start_str = window_start.strftime("%Y-%m-%d %H:%M:%S")
        current_location = txn["location"]

        row = conn.execute(
            """
            SELECT location FROM transactions
            WHERE account_id = ?
              AND txn_ts >= ?
              AND txn_ts <= ?
              AND txn_id != ?
              AND location != ?
            LIMIT 1
            """,
            (txn["account_id"], window_start_str, txn_ts_str, txn["txn_id"], current_location),
        ).fetchone()

        if row is not None:
            return AnomalyFinding(txn_id=txn["txn_id"], rule_name="geo_impossibility", score=8.0)
        return None


def _ensure_anomaly_events_table(conn: sqlite3.Connection) -> None:
    """Ensure anomaly_events table exists (created by init_db, but guard here too)."""
    conn.execute("""
        CREATE TABLE IF NOT EXISTS anomaly_events (
            event_id     TEXT PRIMARY KEY,
            txn_id       TEXT,
            rule_name    TEXT,
            score        REAL,
            flagged_ts   TEXT,
            overridden   INTEGER DEFAULT 0
        )
    """)
    conn.commit()


def run_detection(rules: list[AnomalyRule] | None = None) -> list[AnomalyFinding]:
    """
    Run all rules against unscreened transactions.
    Persists findings to anomaly_events.
    Returns list of all AnomalyFindings generated.
    """
    if rules is None:
        rules = [VelocityRule(), ZScoreRule(), GeoImpossibilityRule()]

    conn = get_connection()
    try:
        _ensure_anomaly_events_table(conn)

        # Get transactions that don't already have anomaly_events for every rule
        # Strategy: get all transactions, then check per-txn per-rule if already flagged
        txns = conn.execute(
            "SELECT * FROM transactions ORDER BY txn_ts"
        ).fetchall()

        findings: list[AnomalyFinding] = []
        flagged_ts = datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S")

        for txn_row in txns:
            txn = dict(txn_row)
            for rule in rules:
                rule_name = _rule_name(rule)

                # Check if already flagged for this txn+rule combination
                existing = conn.execute(
                    "SELECT 1 FROM anomaly_events WHERE txn_id = ? AND rule_name = ?",
                    (txn["txn_id"], rule_name),
                ).fetchone()
                if existing is not None:
                    continue

                finding = rule.check(txn, conn)
                if finding is not None:
                    event_id = str(uuid.uuid4())
                    conn.execute(
                        """
                        INSERT INTO anomaly_events
                            (event_id, txn_id, rule_name, score, flagged_ts, overridden)
                        VALUES (?, ?, ?, ?, ?, 0)
                        """,
                        (event_id, finding.txn_id, finding.rule_name, finding.score, flagged_ts),
                    )
                    conn.commit()
                    findings.append(finding)

        return findings
    finally:
        conn.close()


def _rule_name(rule: AnomalyRule) -> str:
    """Extract a canonical rule name from a rule instance."""
    mapping = {
        VelocityRule: "velocity",
        ZScoreRule: "zscore",
        GeoImpossibilityRule: "geo_impossibility",
    }
    return mapping.get(type(rule), type(rule).__name__.lower())


def main() -> None:
    """CLI entry point: runs run_detection() with default rule set and prints summary."""
    findings = run_detection()
    print(f"{len(findings)} anomalies detected")
    for f in findings:
        print(f"  {f.rule_name}: txn={f.txn_id} score={f.score:.2f}")
