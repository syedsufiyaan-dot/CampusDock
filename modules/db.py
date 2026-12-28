"""MySQL database helper module for CampusDock.

Uses `mysql-connector-python` with parameterized queries (%s placeholders)
everywhere to prevent SQL injection attacks.
"""

from __future__ import annotations

from typing import Any, Sequence

import mysql.connector
from flask import current_app, g
from mysql.connector import Error as MySQLError


def _connection_params(include_database: bool = True) -> dict[str, Any]:
    """Build MySQL connection parameters from the active Flask config."""
    cfg = current_app.config
    params: dict[str, Any] = {
        "host": cfg["MYSQL_HOST"],
        "port": cfg["MYSQL_PORT"],
        "user": cfg["MYSQL_USER"],
        "password": cfg["MYSQL_PASSWORD"],
        "charset": "utf8mb4",
        "use_unicode": True,
        "autocommit": False,
        "connection_timeout": 5,
    }
    if include_database:
        params["database"] = cfg["MYSQL_DATABASE"]
    return params


def get_db():
    """Return a per-request MySQL connection, creating one if needed."""
    conn = g.get("db_conn")
    if conn is None or not conn.is_connected():
        conn = mysql.connector.connect(**_connection_params(include_database=True))
        g.db_conn = conn
    return conn


def close_db(exception: BaseException | None = None) -> None:
    """Close the per-request MySQL connection at the end of a request."""
    conn = g.pop("db_conn", None)
    if conn is not None:
        try:
            if conn.is_connected():
                conn.close()
        except MySQLError:
            pass


def query_all(sql: str, params: Sequence[Any] = ()) -> list[dict[str, Any]]:
    """Run a parameterized SELECT query and return all rows as dictionaries."""
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(sql, tuple(params))
        return cursor.fetchall()
    finally:
        cursor.close()


def query_one(sql: str, params: Sequence[Any] = ()) -> dict[str, Any] | None:
    """Run a parameterized SELECT query and return the first row (or None)."""
    conn = get_db()
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute(sql, tuple(params))
        return cursor.fetchone()
    finally:
        cursor.close()


def execute(sql: str, params: Sequence[Any] = ()) -> int:
    """Run a parameterized INSERT/UPDATE/DELETE query, commit, and return lastrowid."""
    conn = get_db()
    cursor = conn.cursor()
    try:
        cursor.execute(sql, tuple(params))
        conn.commit()
        return cursor.lastrowid
    except Exception:
        conn.rollback()
        raise
    finally:
        cursor.close()


def check_db_health() -> dict[str, Any]:
    """Check whether MySQL is reachable and returns real table count (never fakes status)."""
    db_name = current_app.config["MYSQL_DATABASE"]
    conn = None
    try:
        conn = mysql.connector.connect(**_connection_params(include_database=True))
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM information_schema.tables WHERE table_schema = %s",
            (db_name,),
        )
        table_count = int(cursor.fetchone()[0])
        cursor.close()
        return {
            "ok": True,
            "database": db_name,
            "table_count": table_count,
            "message": f"Connected to MySQL database '{db_name}' ({table_count} tables found).",
        }
    except MySQLError as exc:
        return {
            "ok": False,
            "database": db_name,
            "table_count": 0,
            "message": f"MySQL not reachable: {exc.msg}",
        }
    finally:
        if conn is not None:
            try:
                if conn.is_connected():
                    conn.close()
            except MySQLError:
                pass


def get_public_stats() -> dict[str, Any]:
    """Return real public repository counts from MySQL (never returns fake stats)."""
    db_name = current_app.config["MYSQL_DATABASE"]
    conn = None
    try:
        conn = mysql.connector.connect(**_connection_params(include_database=True))
        cursor = conn.cursor()
        cursor.execute(
            "SELECT COUNT(*) FROM notes WHERE approval_status = 'approved' AND is_active = 1"
        )
        approved_notes = int(cursor.fetchone()[0])

        cursor.execute("SELECT COUNT(*) FROM users WHERE is_active = 1")
        active_users = int(cursor.fetchone()[0])

        cursor.execute("SELECT COUNT(*) FROM departments WHERE is_active = 1")
        departments = int(cursor.fetchone()[0])

        cursor.execute("SELECT COUNT(*) FROM downloads")
        downloads = int(cursor.fetchone()[0])

        cursor.close()
        return {
            "connected": True,
            "database": db_name,
            "approved_notes": approved_notes,
            "active_users": active_users,
            "departments": departments,
            "downloads": downloads,
        }
    except MySQLError:
        return {
            "connected": False,
            "database": db_name,
            "approved_notes": None,
            "active_users": None,
            "departments": None,
            "downloads": None,
        }
    finally:
        if conn is not None:
            try:
                if conn.is_connected():
                    conn.close()
            except MySQLError:
                pass
