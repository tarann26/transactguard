"""Statistical baseline builder for per-account transaction statistics."""
from __future__ import annotations

import statistics
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from transactguard.db import get_connection


@dataclass
class AccountBaseline:
    account_id: str
    mean_amount: float
    stddev_amount: float
    txn_frequency: float  # avg transactions per day over lookback window
    computed_date: str    # ISO-8601 date string


def ensure_baselines_table() -> None:
    """Create account_baselines table if it does not exist."""
    conn = get_connection()
    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS account_baselines (
                account_id    TEXT PRIMARY KEY,
                mean_amount   REAL NOT NULL,
                stddev_amount REAL NOT NULL,
                txn_frequency REAL NOT NULL,
                computed_date TEXT NOT NULL
            )
        """)
        conn.commit()
    finally:
        conn.close()


def compute_baselines(lookback_days: int = 90) -> list[AccountBaseline]:
    """
    Aggregate transactions over the past lookback_days, compute per-account stats,
    upsert into account_baselines, and return the computed baselines.
    """
    ensure_baselines_table()
    conn = get_connection()
    try:
        cutoff_dt = datetime.utcnow() - timedelta(days=lookback_days)
        cutoff = cutoff_dt.strftime("%Y-%m-%d %H:%M:%S")

        rows = conn.execute(
            """
            SELECT account_id, amount, txn_ts
            FROM transactions
            WHERE txn_ts >= ?
            ORDER BY account_id, txn_ts
            """,
            (cutoff,),
        ).fetchall()

        if not rows:
            return []

        # Group by account
        account_data: dict[str, list[tuple[float, str]]] = {}
        for row in rows:
            acc = row["account_id"]
            if acc not in account_data:
                account_data[acc] = []
            account_data[acc].append((float(row["amount"]), row["txn_ts"]))

        today = date.today().isoformat()
        baselines: list[AccountBaseline] = []

        for account_id, entries in account_data.items():
            amounts = [e[0] for e in entries]
            mean_amount = sum(amounts) / len(amounts)
            stddev_amount = statistics.stdev(amounts) if len(amounts) > 1 else 0.0

            # txn_frequency: transactions per day over the date range in the window
            distinct_days: set[str] = set()
            for _, ts in entries:
                day = ts[:10]  # YYYY-MM-DD
                distinct_days.add(day)

            num_days = len(distinct_days) if distinct_days else 1
            txn_frequency = len(amounts) / num_days

            b = AccountBaseline(
                account_id=account_id,
                mean_amount=mean_amount,
                stddev_amount=stddev_amount,
                txn_frequency=txn_frequency,
                computed_date=today,
            )
            baselines.append(b)

            conn.execute(
                """
                INSERT INTO account_baselines
                    (account_id, mean_amount, stddev_amount, txn_frequency, computed_date)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(account_id) DO UPDATE SET
                    mean_amount   = excluded.mean_amount,
                    stddev_amount = excluded.stddev_amount,
                    txn_frequency = excluded.txn_frequency,
                    computed_date = excluded.computed_date
                """,
                (account_id, mean_amount, stddev_amount, txn_frequency, today),
            )

        conn.commit()
        return baselines
    finally:
        conn.close()


def get_baseline(account_id: str) -> AccountBaseline | None:
    """Retrieve the stored baseline for a single account, or None if not computed."""
    conn = get_connection()
    try:
        # Check if table exists first
        tbl = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='account_baselines'"
        ).fetchone()
        if tbl is None:
            return None

        row = conn.execute(
            "SELECT * FROM account_baselines WHERE account_id = ?",
            (account_id,),
        ).fetchone()
        if row is None:
            return None
        return AccountBaseline(
            account_id=row["account_id"],
            mean_amount=float(row["mean_amount"]),
            stddev_amount=float(row["stddev_amount"]),
            txn_frequency=float(row["txn_frequency"]),
            computed_date=row["computed_date"],
        )
    finally:
        conn.close()


def main() -> None:
    """CLI entry point: runs compute_baselines() and prints a summary."""
    import argparse

    parser = argparse.ArgumentParser(description="Compute account baselines")
    parser.add_argument("--lookback-days", type=int, default=90, help="Lookback window in days")
    args = parser.parse_args()

    baselines = compute_baselines(lookback_days=args.lookback_days)
    print(f"Computed {len(baselines)} account baselines")
    for b in baselines:
        print(
            f"  {b.account_id}: mean={b.mean_amount:.2f} stddev={b.stddev_amount:.2f} "
            f"freq={b.txn_frequency:.2f}/day date={b.computed_date}"
        )
