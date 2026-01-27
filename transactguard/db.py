import os
import sqlite3
from pathlib import Path


def get_db_path() -> Path:
    """Return path to the SQLite database file (respects TRANSACTGUARD_DB env var)."""
    env = os.environ.get("TRANSACTGUARD_DB")
    if env:
        return Path(env)
    return Path(__file__).parent.parent / "transactguard.db"


def get_connection() -> sqlite3.Connection:
    """Open (or create) the SQLite DB and return a connection with row_factory and FK enforcement."""
    conn = sqlite3.connect(str(get_db_path()))
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(db_path: Path | None = None) -> None:
    """Execute schema/init.sql to create all tables if they do not exist."""
    if db_path is None:
        db_path = get_db_path()
    sql_path = Path(__file__).parent.parent / "schema" / "init.sql"
    ddl = sql_path.read_text()
    conn = sqlite3.connect(str(db_path))
    conn.executescript(ddl)
    conn.commit()
    conn.close()
