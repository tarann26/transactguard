import os
import sqlite3
from pathlib import Path

_DEFAULT_DB_NAME = "transactguard.db"
_PROJECT_ROOT = Path(__file__).parent.parent
_SCHEMA_PATH = _PROJECT_ROOT / "schema" / "init.sql"


def get_db_path() -> Path:
    """Return path to the SQLite database file (respects TRANSACTGUARD_DB env var)."""
    env_val = os.environ.get("TRANSACTGUARD_DB")
    if env_val:
        return Path(env_val)
    return _PROJECT_ROOT / _DEFAULT_DB_NAME


def get_connection(db_path: Path | None = None) -> sqlite3.Connection:
    """Open (or create) the SQLite DB and return a connection with row_factory and FK enforcement."""
    path = db_path if db_path is not None else get_db_path()
    conn = sqlite3.connect(str(path))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path | None = None) -> None:
    """Execute schema/init.sql to create all tables if they do not exist."""
    sql = _SCHEMA_PATH.read_text()
    conn = get_connection(db_path)
    try:
        conn.executescript(sql)
        conn.commit()
    finally:
        conn.close()
