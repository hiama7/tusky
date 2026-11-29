"""Small connection pools. The one used for facts is read-only in every session.

Read-only is set by the session, which stops that code from writing. Stored analyses use
a second, writing pool (`read_only=False`) that only `store.py` is given. For a real
deployment, create a database role with SELECT on the ML tables and writes on the two
`ai_` tables only.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool, PoolTimeout

SESSION = "-c default_transaction_read_only=on -c statement_timeout=15000 -c timezone=UTC"
WRITING_SESSION = "-c statement_timeout=15000 -c timezone=UTC"


class DatabaseUnavailable(RuntimeError):
    """No database is configured or it cannot be reached. The message holds no address."""


class Database:
    def __init__(self, url: str | None, *, max_size: int = 4, wait_seconds: float = 5, read_only: bool = True):
        self._session = SESSION if read_only else WRITING_SESSION
        self._url = url
        self._max_size = max_size
        self._wait = wait_seconds
        self._pool: ConnectionPool | None = None
        self._lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return bool(self._url)

    def _open(self) -> ConnectionPool:
        if not self._url:
            raise DatabaseUnavailable("no PostgreSQL address is configured")
        with self._lock:
            if self._pool is None:
                self._pool = ConnectionPool(
                    self._url,
                    min_size=1,
                    max_size=self._max_size,
                    timeout=self._wait,
                    kwargs={"options": self._session, "row_factory": dict_row, "connect_timeout": 5},
                    check=ConnectionPool.check_connection,
                    open=True,
                )
        return self._pool

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection]:
        try:
            with self._open().connection() as conn:
                yield conn
        except (PoolTimeout, psycopg.OperationalError) as err:
            raise DatabaseUnavailable("the database cannot be reached") from err

    def reachable(self) -> bool:
        try:
            with self.connection() as conn:
                conn.execute("select 1")
            return True
        except DatabaseUnavailable:
            return False

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
