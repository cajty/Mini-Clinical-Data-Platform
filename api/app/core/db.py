"""DuckDB connection, transaction, process-lock and schema helpers.

Sync only: FastAPI routes using these helpers must be ``def`` routes or run in a
threadpool. Every call owns its connection and closes it; never share a DuckDB
connection across threads.
"""

from __future__ import annotations

import fcntl
import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path

import duckdb

from app.core.errors import DatabaseUnavailableError, ValidationError

DEFAULT_MEMORY_LIMIT = "512MB"
DEFAULT_THREADS = 2

# In one process, DuckDB refuses to mix read-only and write connections with
# different configurations. API repositories and the audit writer share this
# reentrant lock so connection lifetimes never overlap across threads.
DB_ACCESS_LOCK = threading.RLock()


def _connection_config(memory_limit: str, threads: int) -> dict[str, object]:
    return {"memory_limit": memory_limit, "threads": threads}


def connect_read_only(
    db_path: Path,
    *,
    memory_limit: str = DEFAULT_MEMORY_LIMIT,
    threads: int = DEFAULT_THREADS,
    extra_config: Mapping[str, object] | None = None,
) -> duckdb.DuckDBPyConnection:
    """Open an existing database read-only; never creates a file.

    ``extra_config`` lets a caller add DuckDB settings (for example disabled
    external access) on top of the shared resource limits.
    """
    path = Path(db_path)
    if not path.is_file():
        raise DatabaseUnavailableError("database file is not available")
    config = _connection_config(memory_limit, threads)
    if extra_config:
        config.update(extra_config)
    try:
        return duckdb.connect(
            str(path),
            read_only=True,
            config=config,
        )
    except (duckdb.Error, OSError) as exc:
        raise DatabaseUnavailableError("database file could not be opened read-only") from exc


def connect_write(
    db_path: Path,
    *,
    create_parent: bool = True,
    memory_limit: str = DEFAULT_MEMORY_LIMIT,
    threads: int = DEFAULT_THREADS,
) -> duckdb.DuckDBPyConnection:
    """Open (or create) a database for writing with explicit DuckDB limits."""
    path = Path(db_path)
    try:
        if create_parent:
            path.parent.mkdir(parents=True, exist_ok=True)
        return duckdb.connect(
            str(path),
            read_only=False,
            config=_connection_config(memory_limit, threads),
        )
    except (duckdb.Error, OSError) as exc:
        raise DatabaseUnavailableError("database file could not be opened for writing") from exc


@contextmanager
def transaction(conn: duckdb.DuckDBPyConnection) -> Iterator[duckdb.DuckDBPyConnection]:
    """Yield a connection inside a transaction; commit on exit, rollback on error."""
    conn.execute("BEGIN TRANSACTION")
    try:
        yield conn
    except BaseException:
        _safe_rollback(conn)
        raise
    try:
        conn.execute("COMMIT")
    except BaseException:
        _safe_rollback(conn)
        raise


def _safe_rollback(conn: duckdb.DuckDBPyConnection) -> None:
    try:
        conn.execute("ROLLBACK")
    except duckdb.Error:
        pass


@contextmanager
def process_lock(db_path: Path) -> Iterator[None]:
    """Hold an exclusive non-blocking lock for one DB owner process."""
    path = Path(db_path)
    lock_path = path.with_name(path.name + ".lock")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        handle = lock_path.open("a+", encoding="utf-8")
    except OSError as exc:
        raise DatabaseUnavailableError("database lock could not be opened") from exc

    try:
        try:
            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise DatabaseUnavailableError(
                "database is in use; stop the API before running the pipeline"
            ) from exc
        try:
            yield
        finally:
            try:
                fcntl.flock(handle.fileno(), fcntl.LOCK_UN)
            except OSError:
                pass
    finally:
        handle.close()


def load_schema(conn: duckdb.DuckDBPyConnection, schema_dir: Path) -> list[Path]:
    """Execute every ``*.sql`` file in ``schema_dir`` in sorted name order."""
    directory = Path(schema_dir)
    if not directory.is_dir():
        raise ValidationError("schema directory not found")
    files = sorted(directory.glob("*.sql"))
    if not files:
        raise ValidationError("no schema files found")
    for path in files:
        sql = path.read_text(encoding="utf-8")
        try:
            conn.execute(sql)
        except duckdb.Error as exc:
            raise ValidationError(f"schema file failed: {path.name}") from exc
    return files
