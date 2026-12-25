"""One small way to run the app's queries on a local SQLite file or an online Postgres database.

Queries are written once, with ``?`` for values. SQLite needs no setup; Postgres is for hosts that
lose their files, and needs the ``postgres`` extra.
"""

import sqlite3
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from threading import Lock
from typing import Any


class Duplicate(ValueError):
    """The database already has a row with this value."""


class SqliteFile:
    def __init__(
        self,
        path: Path,
        tables: str,
        upgrade: Callable[[sqlite3.Connection], None] | None = None,
    ) -> None:
        self.path = path
        self._tables = tables
        self._upgrade = upgrade

    def read(self, query: str, *values: Any) -> list[Any]:
        # Looking for something creates no file.
        return self.write(query, *values) if self.path.is_file() else []

    def write(self, query: str, *values: Any) -> list[Any]:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(self.path, isolation_level=None)) as database:
            database.row_factory = sqlite3.Row
            if self._upgrade:
                self._upgrade(database)
            database.executescript(self._tables)
            try:
                return database.execute(query, values).fetchall()
            except sqlite3.IntegrityError as exc:
                raise Duplicate(str(exc)) from exc

    def close(self) -> None:
        """Nothing stays open between queries."""


class Postgres:
    def __init__(self, url: str, tables: str) -> None:
        self._url = url
        self._tables = tables
        self._pool: Any = None
        self._lock = Lock()

    def _connections(self) -> Any:
        with self._lock:
            if self._pool is None:
                from psycopg.rows import dict_row
                from psycopg_pool import ConnectionPool

                pool = ConnectionPool(
                    self._url,
                    min_size=0,
                    max_size=4,
                    max_idle=60,
                    timeout=20,
                    # Free databases sleep and drop connections, so each one is tried first.
                    check=ConnectionPool.check_connection,
                    kwargs={
                        "autocommit": True,
                        "row_factory": dict_row,
                        "prepare_threshold": None,  # Shared connection poolers do not keep them.
                    },
                    open=True,
                )
                try:
                    with pool.connection() as database:
                        database.execute(self._tables)
                except BaseException:
                    pool.close()
                    raise
                self._pool = pool
            return self._pool

    def write(self, query: str, *values: Any) -> list[Any]:
        from psycopg.errors import UniqueViolation

        with self._connections().connection() as database:
            try:
                cursor = database.execute(query.replace("?", "%s"), values)
            except UniqueViolation as exc:
                raise Duplicate("That value is already used.") from exc
            return cursor.fetchall() if cursor.description else []

    read = write

    def close(self) -> None:
        with self._lock:
            if self._pool is not None:
                self._pool.close()
                self._pool = None


Database = SqliteFile | Postgres
