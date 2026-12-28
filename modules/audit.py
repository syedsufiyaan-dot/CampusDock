"""Audit logging helper for CampusDock.

Records security-sensitive and operational events (logins, failed logins,
registrations, unauthorized access attempts, approvals, uploads, etc.) in the
`audit_logs` MySQL table.
"""

from __future__ import annotations

from flask import has_request_context, request
from mysql.connector import Error as MySQLError

from modules.db import execute


def log_event(
    action: str,
    *,
    actor_user_id: int | None = None,
    actor_role: str | None = None,
    entity_type: str | None = None,
    entity_id: int | None = None,
    details: str | None = None,
) -> None:
    """Persist an audit log record using parameterized SQL."""
    ip_address = request.remote_addr if has_request_context() else None
    try:
        execute(
            """
            INSERT INTO audit_logs
                (actor_user_id, actor_role, action, entity_type, entity_id, details, ip_address)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
            """,
            (
                actor_user_id,
                actor_role,
                action[:80],
                entity_type[:50] if entity_type else None,
                entity_id,
                details,
                ip_address[:45] if ip_address else None,
            ),
        )
    except MySQLError:
        # Audit failures must never expose credentials or crash unrelated responses.
        pass
