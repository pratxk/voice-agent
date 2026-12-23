"""SQLite mock backend. `seed()` rebuilds the DB from domains/*/seed.sql."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from core import config


def connect(path: Path | None = None) -> sqlite3.Connection:
    conn = sqlite3.connect(path or config.DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


@contextmanager
def tx(path: Path | None = None):
    """One transaction: commit on success, rollback on any error."""
    conn = connect(path)
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def seed(path: Path | None = None) -> Path:
    path = Path(path or config.DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.unlink(missing_ok=True)
    conn = connect(path)
    for sql in sorted((config.ROOT / "domains").glob("*/seed.sql")):
        conn.executescript(sql.read_text())
    conn.commit()
    conn.close()
    return path


def rows(conn: sqlite3.Connection, sql: str, *args) -> list[dict]:
    return [dict(r) for r in conn.execute(sql, args).fetchall()]


def row(conn: sqlite3.Connection, sql: str, *args) -> dict | None:
    r = conn.execute(sql, args).fetchone()
    return dict(r) if r else None


if __name__ == "__main__":
    print(f"seeded {seed()}")
