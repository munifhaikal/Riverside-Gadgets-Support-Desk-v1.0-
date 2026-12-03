"""PostgreSQL connection helper, schema application, and database provisioning."""

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from backend import storage  # noqa: F401 - ensures root .env is loaded

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
ACTIVE_SCHEMA = os.environ.get("DB_SCHEMA", "public").strip() or "public"


def _db_settings() -> dict[str, str]:
    host = os.environ.get("DB_HOST", "127.0.0.1").strip()
    port = os.environ.get("DB_PORT", "5432").strip()
    dbname = os.environ.get("DB_NAME", "").strip()
    user = os.environ.get("DB_USER", "").strip()
    password = os.environ.get("DB_PASSWORD", "")
    missing = [
        k
        for k, v in (
            ("DB_HOST", host),
            ("DB_PORT", port),
            ("DB_NAME", dbname),
            ("DB_USER", user),
            ("DB_PASSWORD", password),
        )
        if not v
    ]
    if missing:
        raise RuntimeError(f"Set {', '.join(missing)} in .env to connect to PostgreSQL.")
    return {
        "host": host,
        "port": port,
        "dbname": dbname,
        "user": user,
        "password": password,
    }


@contextmanager
def connect(autocommit: bool = False) -> Iterator[psycopg.Connection]:
    """Open a PostgreSQL connection with dict_row factory and transaction handling."""
    cfg = _db_settings()
    conn = psycopg.connect(
        host=cfg["host"],
        port=int(cfg["port"]),
        dbname=cfg["dbname"],
        user=cfg["user"],
        password=cfg["password"],
        autocommit=autocommit,
        row_factory=dict_row,
    )
    try:
        if ACTIVE_SCHEMA and ACTIVE_SCHEMA != "public":
            conn.execute(
                sql.SQL("SET search_path TO {}, public").format(
                    sql.Identifier(ACTIVE_SCHEMA)
                )
            )
        yield conn
        if not autocommit:
            conn.commit()
    except Exception:
        if not autocommit:
            conn.rollback()
        raise
    finally:
        conn.close()


def apply_schema() -> None:
    """Create all tables and indexes from backend/schema.sql inside ACTIVE_SCHEMA."""
    ddl = SCHEMA_PATH.read_text(encoding="utf-8")
    with connect(autocommit=True) as conn:
        if ACTIVE_SCHEMA and ACTIVE_SCHEMA != "public":
            conn.execute(
                sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(
                    sql.Identifier(ACTIVE_SCHEMA)
                )
            )
            conn.execute(
                sql.SQL("SET search_path TO {}, public").format(
                    sql.Identifier(ACTIVE_SCHEMA)
                )
            )
        conn.execute(ddl)


def ensure_database(admin_user: str | None = None, admin_password: str | None = None) -> None:
    """Ensure DB_USER and DB_NAME exist on the local PostgreSQL server, then apply schema."""
    cfg = _db_settings()
    su_user = (admin_user or cfg["user"]).strip()
    su_pw = cfg["password"] if admin_password is None else admin_password

    with psycopg.connect(
        host=cfg["host"],
        port=int(cfg["port"]),
        dbname="postgres",
        user=su_user,
        password=su_pw,
        autocommit=True,
        row_factory=dict_row,
    ) as admin_conn:
        app_user = cfg["user"]
        app_db = cfg["dbname"]

        if app_user != "postgres":
            role_exists = admin_conn.execute(
                "SELECT 1 FROM pg_roles WHERE rolname = %s", (app_user,)
            ).fetchone()
            if not role_exists:
                admin_conn.execute(
                    sql.SQL("CREATE ROLE {} WITH LOGIN PASSWORD {}").format(
                        sql.Identifier(app_user), sql.Literal(cfg["password"])
                    )
                )

        db_exists = admin_conn.execute(
            "SELECT 1 FROM pg_database WHERE datname = %s", (app_db,)
        ).fetchone()
        if not db_exists:
            admin_conn.execute(
                sql.SQL("CREATE DATABASE {} OWNER {}").format(
                    sql.Identifier(app_db), sql.Identifier(app_user)
                )
            )

    apply_schema()
