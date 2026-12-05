import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import psycopg
from psycopg.rows import dict_row


def is_postgres():
    return bool(os.getenv("DATABASE_URL", "").strip())


class DatabaseConnection:
    def __init__(self, connection, postgres):
        self.connection = connection
        self.postgres = postgres

    def execute(self, sql, params=()):
        if self.postgres:
            sql = sql.replace("?", "%s")
        return self.connection.execute(sql, params)

    def executescript(self, script):
        if not self.postgres:
            return self.connection.executescript(script)

        cursor = None
        for statement in script.split(";"):
            statement = statement.strip()
            if statement:
                cursor = self.connection.execute(statement)
        return cursor


@contextmanager
def get_connection():
    database_url = os.getenv("DATABASE_URL", "").strip()

    if database_url:
        if database_url.startswith("postgres://"):
            database_url = database_url.replace(
                "postgres://", "postgresql://", 1
            )

        with psycopg.connect(
            database_url,
            row_factory=dict_row,
            connect_timeout=10,
        ) as connection:
            yield DatabaseConnection(connection, postgres=True)
        return

    path = Path(os.getenv("DATABASE_PATH", "./loadproof.db"))
    path.parent.mkdir(parents=True, exist_ok=True)

    connection = sqlite3.connect(path, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        yield DatabaseConnection(connection, postgres=False)
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()
