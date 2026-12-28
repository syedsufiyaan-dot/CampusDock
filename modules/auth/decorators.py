"""Authentication & Role-Based Access Control (RBAC) helpers and decorators."""

from __future__ import annotations

from functools import wraps
from urllib.parse import urljoin, urlparse

from flask import abort, flash, g, redirect, request, session, url_for
from mysql.connector import Error as MySQLError

from modules.audit import log_event
from modules.db import query_one

ROLE_HOME_ENDPOINTS = {
    "admin": "admin.dashboard",
    "faculty": "faculty.dashboard",
    "student": "student.dashboard",
}


STUDENT_ONLY_PREFIXES = ("/student/dashboard", "/student/bookmarks", "/student/history")


def get_safe_redirect_target(target: str | None, *, role: str | None = None) -> str | None:
    """Allow redirects only to relative same-host paths authorized for `role`."""
    if not target:
        return None
    target = target.strip()
    if not target.startswith("/") or target.startswith("//"):
        return None
    ref_url = urlparse(request.host_url)
    test_url = urlparse(urljoin(request.host_url, target))
    if test_url.scheme not in {"http", "https"} or ref_url.netloc != test_url.netloc:
        return None

    # Prevent bouncing a newly logged-in user straight into a 403 for another role's portal
    path = test_url.path
    if role is not None:
        if path.startswith("/admin") and role != "admin":
            return None
        if path.startswith("/faculty") and role != "faculty":
            return None
        if any(path == p or path.startswith(p + "/") for p in STUDENT_ONLY_PREFIXES) and role != "student":
            return None

    return target


def role_home_url(role: str) -> str:
    """Return the landing dashboard URL for a given authenticated user role."""
    endpoint = ROLE_HOME_ENDPOINTS.get(role)
    if endpoint:
        return url_for(endpoint)
    return url_for("index")


def load_current_user() -> None:
    """Reload the active logged-in user from MySQL into `g.current_user`.

    Registered via `app.before_request`, so this function MUST always return None;
    returning a dict in Flask short-circuits the request and sends it as JSON!
    """
    user_id = session.get("user_id")
    if not user_id:
        g.current_user = None
        return None

    try:
        user = query_one(
            """
            SELECT
                u.id,
                u.full_name,
                u.email,
                u.role,
                u.department_id,
                u.semester_id,
                u.employee_or_roll_no,
                u.is_active,
                u.created_at,
                d.code AS department_code,
                d.name AS department_name,
                s.semester_number,
                s.label AS semester_label
            FROM users u
            LEFT JOIN departments d ON d.id = u.department_id
            LEFT JOIN semesters s ON s.id = u.semester_id
            WHERE u.id = %s
            """,
            (user_id,),
        )
    except MySQLError:
        g.current_user = None
        return None

    # Immediately invalidate session if user was deleted or deactivated by Admin
    if not user or not user["is_active"]:
        session.clear()
        g.current_user = None
        return None

    g.current_user = user
    return None


def login_required(view):
    """Require an authenticated, active user session."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("current_user") is None:
            flash("Please sign in to access that page.", "warning")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapped


def role_required(*allowed_roles: str):
    """Require an authenticated user whose role is in `allowed_roles`."""

    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = g.get("current_user")
            if user is None:
                flash("Please sign in to access that page.", "warning")
                return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
            if user["role"] not in allowed_roles:
                log_event(
                    "UNAUTHORIZED_ACCESS",
                    actor_user_id=user["id"],
                    actor_role=user["role"],
                    entity_type="route",
                    details=(
                        f"Blocked {user['role']} access to {request.path} "
                        f"(allowed: {', '.join(allowed_roles)})"
                    ),
                )
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator
