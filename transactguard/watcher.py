"""SFTP watcher: polls for new CSV files and enqueues them into job_log."""
import argparse
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from transactguard.db import get_connection, init_db


def _already_logged_filenames() -> set[str]:
    """Return all filenames already recorded in job_log."""
    conn = get_connection()
    try:
        cursor = conn.execute("SELECT filename FROM job_log")
        return {row["filename"] for row in cursor.fetchall()}
    finally:
        conn.close()


def list_new_files(
    drop_dir: Path | None,
    sftp_host: str | None,
    sftp_port: int,
    sftp_user: str | None,
    sftp_key: str | None,
    sftp_remote_dir: str,
) -> list[str]:
    """
    Return filenames (not full paths) of CSV files not yet in job_log.
    Uses local drop_dir if provided, otherwise connects via paramiko SFTP.
    """
    logged = _already_logged_filenames()

    if drop_dir is not None:
        all_files = [p.name for p in Path(drop_dir).iterdir() if p.suffix.lower() == ".csv"]
        return [f for f in all_files if f not in logged]

    # SFTP path via paramiko
    import paramiko  # type: ignore[import-untyped]

    ssh = paramiko.SSHClient()
    ssh.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    connect_kwargs: dict = {"hostname": sftp_host, "port": sftp_port, "username": sftp_user}
    if sftp_key:
        connect_kwargs["key_filename"] = sftp_key
    ssh.connect(**connect_kwargs)
    sftp = ssh.open_sftp()
    try:
        remote_files = [
            entry.filename
            for entry in sftp.listdir_attr(sftp_remote_dir)
            if entry.filename.lower().endswith(".csv")
        ]
        return [f for f in remote_files if f not in logged]
    finally:
        sftp.close()
        ssh.close()


def enqueue_files(filenames: list[str], source_dir: Path | str) -> list[str]:
    """
    Insert job_log rows with processed_ts=NULL for each filename not already present.
    Returns list of batch_ids created.
    """
    conn = get_connection()
    batch_ids: list[str] = []
    try:
        for filename in filenames:
            # Check idempotency
            row = conn.execute(
                "SELECT batch_id FROM job_log WHERE filename = ?", (filename,)
            ).fetchone()
            if row is not None:
                continue
            batch_id = str(uuid.uuid4())
            conn.execute(
                "INSERT INTO job_log (batch_id, filename, processed_ts, record_count) VALUES (?, ?, NULL, NULL)",
                (batch_id, filename),
            )
            batch_ids.append(batch_id)
        conn.commit()
    finally:
        conn.close()
    return batch_ids


def main() -> None:
    """CLI entry point: parses args, drives poll loop or single --once run."""
    parser = argparse.ArgumentParser(description="TransactGuard SFTP Watcher")
    parser.add_argument("--once", action="store_true", help="Poll once and exit")
    parser.add_argument("--drop-dir", type=Path, default=None, help="Local drop directory")
    parser.add_argument("--sftp-host", default=None)
    parser.add_argument("--sftp-port", type=int, default=22)
    parser.add_argument("--sftp-user", default=None)
    parser.add_argument("--sftp-key", default=None)
    parser.add_argument("--sftp-remote-dir", default="/inbox")
    parser.add_argument("--interval", type=int, default=60, help="Poll interval in seconds")
    args = parser.parse_args()

    init_db()

    def _poll() -> None:
        new_files = list_new_files(
            drop_dir=args.drop_dir,
            sftp_host=args.sftp_host,
            sftp_port=args.sftp_port,
            sftp_user=args.sftp_user,
            sftp_key=args.sftp_key,
            sftp_remote_dir=args.sftp_remote_dir,
        )
        if new_files:
            ids = enqueue_files(new_files, source_dir=args.drop_dir or args.sftp_remote_dir)
            print(f"Enqueued {len(ids)} file(s): {new_files}")
        else:
            print("No new files found.")

    if args.once:
        _poll()
        return

    while True:
        _poll()
        time.sleep(args.interval)
