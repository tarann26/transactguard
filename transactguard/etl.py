"""ETL pipeline: validates CSVs and loads them into the SQLite database."""
import csv
from datetime import datetime
from pathlib import Path

from transactguard.db import get_connection

REQUIRED_COLUMNS: frozenset[str] = frozenset(
    {"txn_id", "account_id", "amount", "merchant_id", "txn_ts", "location"}
)


class ETLError(Exception):
    """Raised on unrecoverable ETL failures (e.g., missing required columns)."""


def validate_csv_schema(filepath: Path) -> tuple[bool, str]:
    """
    Open CSV and check all REQUIRED_COLUMNS are present in the header.
    Returns (True, "") on success or (False, reason) on failure.
    """
    with open(filepath, newline="") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            return False, "CSV file is empty or has no header"
        header = set(reader.fieldnames)
        missing = REQUIRED_COLUMNS - header
        if missing:
            return False, f"Missing required columns: {', '.join(sorted(missing))}"
    return True, ""


def coerce_row(raw: dict[str, str]) -> dict[str, object]:
    """
    Convert raw CSV string dict to typed dict.
    Raises ValueError if amount cannot be cast to float or txn_ts is not parseable.
    """
    result: dict[str, object] = dict(raw)

    # Coerce amount
    try:
        result["amount"] = float(raw["amount"])
    except (ValueError, KeyError) as exc:
        raise ValueError(f"Invalid amount value: {raw.get('amount')!r}") from exc

    # Coerce txn_ts — accept YYYY-MM-DD or ISO-8601 datetime strings
    raw_ts = raw.get("txn_ts", "")
    parsed_ts: datetime | None = None
    for fmt in ("%Y-%m-%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            parsed_ts = datetime.strptime(raw_ts, fmt)
            break
        except ValueError:
            continue
    if parsed_ts is None:
        raise ValueError(f"Invalid txn_ts value: {raw_ts!r}")
    result["txn_ts"] = parsed_ts.strftime("%Y-%m-%d")

    return result


def load_batch(batch_id: str, filepath: Path) -> int:
    """
    Load a single CSV file into accounts/merchants/transactions.
    Returns number of rows successfully inserted (skipping duplicates).
    Updates job_log on completion.
    Raises ETLError on fatal schema mismatch.
    """
    ok, reason = validate_csv_schema(filepath)
    if not ok:
        raise ETLError(f"Schema validation failed for {filepath}: {reason}")

    conn = get_connection()
    inserted = 0
    try:
        with open(filepath, newline="") as fh:
            reader = csv.DictReader(fh)
            for raw in reader:
                row = coerce_row(raw)

                account_id = str(row["account_id"])
                merchant_id = str(row["merchant_id"])

                # Upsert account if missing
                conn.execute(
                    "INSERT OR IGNORE INTO accounts (account_id, owner_name, opened_date) VALUES (?, '', '')",
                    (account_id,),
                )

                # Upsert merchant if missing
                conn.execute(
                    "INSERT OR IGNORE INTO merchants (merchant_id, name, category) VALUES (?, '', '')",
                    (merchant_id,),
                )

                # Insert transaction, skip duplicates
                existing = conn.execute(
                    "SELECT txn_id FROM transactions WHERE txn_id = ?", (str(row["txn_id"]),)
                ).fetchone()
                if existing is not None:
                    continue

                conn.execute(
                    """INSERT INTO transactions (txn_id, account_id, amount, merchant_id, txn_ts, location, batch_id)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (
                        str(row["txn_id"]),
                        account_id,
                        row["amount"],
                        merchant_id,
                        str(row["txn_ts"]),
                        str(row["location"]),
                        batch_id,
                    ),
                )
                inserted += 1

        # Update job_log
        conn.execute(
            "UPDATE job_log SET processed_ts = ?, record_count = ? WHERE batch_id = ?",
            (datetime.utcnow().strftime("%Y-%m-%d %H:%M:%S"), inserted, batch_id),
        )
        conn.commit()
    except ETLError:
        conn.rollback()
        raise
    except Exception as exc:
        conn.rollback()
        raise ETLError(f"Unexpected error loading batch {batch_id}: {exc}") from exc
    finally:
        conn.close()

    return inserted


def run_etl() -> dict[str, int]:
    """
    Process all pending job_log entries.
    Returns dict mapping batch_id -> records_loaded.
    """
    conn = get_connection()
    pending = conn.execute(
        "SELECT batch_id, filename FROM job_log WHERE processed_ts IS NULL"
    ).fetchall()
    conn.close()

    results: dict[str, int] = {}
    for row in pending:
        batch_id = row["batch_id"]
        filepath = Path(row["filename"])
        try:
            count = load_batch(batch_id, filepath)
            results[batch_id] = count
        except ETLError as exc:
            print(f"ETL error for batch {batch_id}: {exc}")
            results[batch_id] = 0
    return results


def main() -> None:
    """CLI entry point: calls run_etl() and prints summary."""
    results = run_etl()
    total = sum(results.values())
    print(f"ETL complete: {len(results)} batch(es), {total} total records loaded.")
    for batch_id, count in results.items():
        print(f"  {batch_id}: {count} records")
