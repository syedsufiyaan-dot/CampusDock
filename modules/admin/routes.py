"""Complete Admin portal Blueprint for CampusDock.

Provides real database-backed management for:
- Overview KPIs & Chart.js summary + recent activities
- User accounts (create, edit, activate/deactivate)
- Departments & Semesters & Subjects
- Document approval workflow (Approve / Reject with reason / Remove)
- Student document reports (Resolve / Dismiss)
- Smart Academic Analytics (Chart.js)
- Audit Logs
"""

from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, request, url_for
from mysql.connector import Error as MySQLError
from werkzeug.security import generate_password_hash

from modules.analytics.service import get_admin_analytics
from modules.audit import log_event
from modules.auth.decorators import role_required
from modules.db import execute, query_all, query_one
from modules.notes.service import format_bytes, get_note_versions, get_note_with_details

admin_bp = Blueprint("admin", __name__)
EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


@admin_bp.route("/dashboard")
@role_required("admin")
def dashboard():
    """Admin overview with real KPIs, mini analytics charts, and recent activity."""
    analytics = get_admin_analytics()
    recent_logs = query_all(
        """
        SELECT al.*, u.full_name AS actor_name, u.email AS actor_email
        FROM audit_logs al
        LEFT JOIN users u ON u.id = al.actor_user_id
        ORDER BY al.created_at DESC
        LIMIT 8
        """
    )
    pending_preview = query_all(
        """
        SELECT n.id, n.title, n.current_version_number, n.created_at,
               sub.code AS subject_code, d.code AS department_code,
               u.full_name AS uploader_name
        FROM notes n
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN departments d ON d.id = n.department_id
        JOIN users u ON u.id = n.uploaded_by
        WHERE n.approval_status = 'pending' AND n.is_active = 1
        ORDER BY n.created_at ASC
        LIMIT 5
        """
    )
    return render_template(
        "admin/dashboard.html",
        analytics=analytics,
        storage_human=format_bytes(analytics["summary"]["storage_bytes"]),
        recent_logs=recent_logs,
        pending_preview=pending_preview,
    )


# ------------------------------------------------------------------
# User Management
# ------------------------------------------------------------------
@admin_bp.route("/users")
@role_required("admin")
def users():
    role_filter = request.args.get("role", "").strip().lower()
    search_q = request.args.get("q", "").strip()

    where = ["1=1"]
    params: list = []
    if role_filter in {"admin", "faculty", "student"}:
        where.append("u.role = %s")
        params.append(role_filter)
    if search_q:
        like = f"%{search_q}%"
        where.append("(u.full_name LIKE %s OR u.email LIKE %s OR COALESCE(u.employee_or_roll_no, '') LIKE %s)")
        params.extend([like, like, like])

    user_list = query_all(
        f"""
        SELECT u.*, d.code AS department_code, d.name AS department_name, s.label AS semester_label
        FROM users u
        LEFT JOIN departments d ON d.id = u.department_id
        LEFT JOIN semesters s ON s.id = u.semester_id
        WHERE {' AND '.join(where)}
        ORDER BY u.created_at DESC
        """,
        tuple(params),
    )
    count_rows = query_all("SELECT role, COUNT(*) AS c FROM users GROUP BY role")
    role_counts = {"admin": 0, "faculty": 0, "student": 0}
    for row in count_rows:
        if row["role"] in role_counts:
            role_counts[row["role"]] = int(row["c"])
    role_counts["all"] = sum(role_counts.values())

    departments = query_all("SELECT id, code, name FROM departments WHERE is_active = 1 ORDER BY name")
    semesters = query_all("SELECT id, label FROM semesters ORDER BY semester_number")
    return render_template(
        "admin/users.html",
        users=user_list,
        departments=departments,
        semesters=semesters,
        role_filter=role_filter,
        role_counts=role_counts,
        search_q=search_q,
    )


@admin_bp.route("/users/create", methods=["POST"])
@role_required("admin")
def create_user():
    full_name = request.form.get("full_name", "").strip()
    email = request.form.get("email", "").strip().lower()
    role = request.form.get("role", "faculty").strip().lower()
    password = request.form.get("password", "")
    dept_raw = request.form.get("department_id", "").strip()
    sem_raw = request.form.get("semester_id", "").strip()
    emp_no = request.form.get("employee_or_roll_no", "").strip()

    if len(full_name) < 2 or not EMAIL_REGEX.match(email) or role not in {"admin", "faculty", "student"}:
        flash("Please provide a valid name, email, and role.", "danger")
        return redirect(url_for("admin.users"))
    if len(password) < 8:
        flash("Password must be at least 8 characters long.", "danger")
        return redirect(url_for("admin.users"))

    if query_one("SELECT id FROM users WHERE email = %s", (email,)):
        flash("A user with that email already exists.", "danger")
        return redirect(url_for("admin.users"))

    dept_id = int(dept_raw) if dept_raw.isdigit() else None
    sem_id = int(sem_raw) if sem_raw.isdigit() else None
    new_id = execute(
        """
        INSERT INTO users
            (full_name, email, password_hash, role, department_id, semester_id, employee_or_roll_no, is_active)
        VALUES (%s, %s, %s, %s, %s, %s, %s, 1)
        """,
        (full_name, email, generate_password_hash(password), role, dept_id, sem_id, emp_no or None),
    )
    log_event(
        "ADMIN_USER_CREATE",
        actor_user_id=g.current_user["id"],
        actor_role="admin",
        entity_type="user",
        entity_id=new_id,
        details=f"Created {role} account: {email}",
    )
    flash(f"Created {role} account for {full_name}.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/edit", methods=["POST"])
@role_required("admin")
def edit_user(user_id: int):
    target = query_one("SELECT * FROM users WHERE id = %s", (user_id,))
    if not target:
        flash("User not found.", "danger")
        return redirect(url_for("admin.users"))

    full_name = request.form.get("full_name", "").strip()
    role = request.form.get("role", target["role"]).strip().lower()
    dept_raw = request.form.get("department_id", "").strip()
    sem_raw = request.form.get("semester_id", "").strip()
    emp_no = request.form.get("employee_or_roll_no", "").strip()
    new_password = request.form.get("new_password", "").strip()

    if len(full_name) < 2 or role not in {"admin", "faculty", "student"}:
        flash("Invalid name or role value.", "danger")
        return redirect(url_for("admin.users"))
    if user_id == g.current_user["id"] and role != "admin":
        flash("You cannot remove your own admin role.", "warning")
        return redirect(url_for("admin.users"))

    dept_id = int(dept_raw) if dept_raw.isdigit() else None
    sem_id = int(sem_raw) if sem_raw.isdigit() else None

    if new_password:
        if len(new_password) < 8:
            flash("New password must be at least 8 characters long.", "danger")
            return redirect(url_for("admin.users"))
        execute(
            """
            UPDATE users
            SET full_name=%s, role=%s, department_id=%s, semester_id=%s,
                employee_or_roll_no=%s, password_hash=%s
            WHERE id=%s
            """,
            (full_name, role, dept_id, sem_id, emp_no or None, generate_password_hash(new_password), user_id),
        )
    else:
        execute(
            """
            UPDATE users
            SET full_name=%s, role=%s, department_id=%s, semester_id=%s, employee_or_roll_no=%s
            WHERE id=%s
            """,
            (full_name, role, dept_id, sem_id, emp_no or None, user_id),
        )

    log_event(
        "ADMIN_USER_EDIT",
        actor_user_id=g.current_user["id"],
        actor_role="admin",
        entity_type="user",
        entity_id=user_id,
        details=f"Updated user {target['email']} (role={role})",
    )
    flash(f"Updated account for {full_name}.", "success")
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/toggle-status", methods=["POST"])
@role_required("admin")
def toggle_user_status(user_id: int):
    if user_id == g.current_user["id"]:
        flash("You cannot deactivate your own admin account.", "warning")
        return redirect(url_for("admin.users"))

    target = query_one("SELECT id, email, is_active FROM users WHERE id = %s", (user_id,))
    if not target:
        flash("User not found.", "danger")
        return redirect(url_for("admin.users"))

    new_state = 0 if target["is_active"] else 1
    execute("UPDATE users SET is_active = %s WHERE id = %s", (new_state, user_id))
    action = "ADMIN_USER_ACTIVATE" if new_state else "ADMIN_USER_DEACTIVATE"
    log_event(
        action,
        actor_user_id=g.current_user["id"],
        actor_role="admin",
        entity_type="user",
        entity_id=user_id,
        details=f"{'Activated' if new_state else 'Deactivated'} {target['email']}",
    )
    flash(
        f"Account {target['email']} {'activated' if new_state else 'deactivated'}.",
        "success" if new_state else "warning",
    )
    return redirect(url_for("admin.users"))


# ------------------------------------------------------------------
# Departments & Semesters Management
# ------------------------------------------------------------------
@admin_bp.route("/departments")
@role_required("admin")
def departments():
    dept_list = query_all(
        """
        SELECT d.*,
               (SELECT COUNT(*) FROM subjects s WHERE s.department_id = d.id) AS subject_count,
               (SELECT COUNT(*) FROM notes n WHERE n.department_id = d.id AND n.is_active = 1) AS note_count
        FROM departments d
        ORDER BY d.code ASC
        """
    )
    sem_list = query_all(
        """
        SELECT s.*,
               (SELECT COUNT(*) FROM subjects sub WHERE sub.semester_id = s.id) AS subject_count,
               (SELECT COUNT(*) FROM notes n WHERE n.semester_id = s.id AND n.is_active = 1) AS note_count
        FROM semesters s
        ORDER BY s.semester_number ASC
        """
    )
    return render_template("admin/departments.html", departments=dept_list, semesters=sem_list)


@admin_bp.route("/departments/create", methods=["POST"])
@role_required("admin")
def create_department():
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()

    if not code or len(code) > 16 or len(name) < 2:
        flash("Please enter a valid department code (max 16 chars) and name.", "danger")
        return redirect(url_for("admin.departments"))

    try:
        dept_id = execute(
            "INSERT INTO departments (code, name, description, is_active) VALUES (%s, %s, %s, 1)",
            (code, name, description or None),
        )
        log_event(
            "DEPT_CREATE",
            actor_user_id=g.current_user["id"],
            actor_role="admin",
            entity_type="department",
            entity_id=dept_id,
            details=f"Added department {code} — {name}",
        )
        flash(f"Department {code} added.", "success")
    except MySQLError:
        flash("A department with that code or name already exists.", "danger")
    return redirect(url_for("admin.departments"))


@admin_bp.route("/departments/<int:dept_id>/edit", methods=["POST"])
@role_required("admin")
def edit_department(dept_id: int):
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    description = request.form.get("description", "").strip()
    is_active = 1 if request.form.get("is_active") == "1" else 0

    if not code or len(name) < 2:
        flash("Invalid department details.", "danger")
        return redirect(url_for("admin.departments"))

    try:
        execute(
            "UPDATE departments SET code=%s, name=%s, description=%s, is_active=%s WHERE id=%s",
            (code, name, description or None, is_active, dept_id),
        )
        log_event(
            "DEPT_EDIT",
            actor_user_id=g.current_user["id"],
            actor_role="admin",
            entity_type="department",
            entity_id=dept_id,
            details=f"Updated department {code} (active={bool(is_active)})",
        )
        flash(f"Updated department {code}.", "success")
    except MySQLError:
        flash("Could not update department (duplicate code or name).", "danger")
    return redirect(url_for("admin.departments"))


# ------------------------------------------------------------------
# Subjects Management
# ------------------------------------------------------------------
@admin_bp.route("/subjects")
@role_required("admin")
def subjects():
    dept_filter = request.args.get("department_id", "").strip()
    where = ["1=1"]
    params: list = []
    if dept_filter.isdigit():
        where.append("sub.department_id = %s")
        params.append(int(dept_filter))

    subject_list = query_all(
        f"""
        SELECT sub.*, d.code AS department_code, d.name AS department_name, s.label AS semester_label,
               (SELECT COUNT(*) FROM notes n WHERE n.subject_id = sub.id AND n.is_active = 1) AS note_count
        FROM subjects sub
        JOIN departments d ON d.id = sub.department_id
        JOIN semesters s ON s.id = sub.semester_id
        WHERE {' AND '.join(where)}
        ORDER BY d.code, s.semester_number, sub.code
        """,
        tuple(params),
    )
    departments = query_all("SELECT id, code, name FROM departments ORDER BY code")
    semesters = query_all("SELECT id, label FROM semesters ORDER BY semester_number")
    return render_template(
        "admin/subjects.html",
        subjects=subject_list,
        departments=departments,
        semesters=semesters,
        dept_filter=dept_filter,
    )


@admin_bp.route("/subjects/create", methods=["POST"])
@role_required("admin")
def create_subject():
    code = request.form.get("code", "").strip().upper()
    name = request.form.get("name", "").strip()
    dept_raw = request.form.get("department_id", "").strip()
    sem_raw = request.form.get("semester_id", "").strip()
    description = request.form.get("description", "").strip()

    if not code or len(name) < 2 or not dept_raw.isdigit() or not sem_raw.isdigit():
        flash("Please complete all required subject fields.", "danger")
        return redirect(url_for("admin.subjects"))

    try:
        sub_id = execute(
            """
            INSERT INTO subjects (code, name, department_id, semester_id, description, is_active)
            VALUES (%s, %s, %s, %s, %s, 1)
            """,
            (code, name, int(dept_raw), int(sem_raw), description or None),
        )
        log_event(
            "SUBJECT_CREATE",
            actor_user_id=g.current_user["id"],
            actor_role="admin",
            entity_type="subject",
            entity_id=sub_id,
            details=f"Added subject {code} — {name}",
        )
        flash(f"Subject {code} added.", "success")
    except MySQLError:
        flash("A subject with that code or department/semester name already exists.", "danger")
    return redirect(url_for("admin.subjects"))


@admin_bp.route("/subjects/<int:subject_id>/toggle-status", methods=["POST"])
@role_required("admin")
def toggle_subject_status(subject_id: int):
    target = query_one("SELECT id, code, is_active FROM subjects WHERE id = %s", (subject_id,))
    if not target:
        flash("Subject not found.", "danger")
        return redirect(url_for("admin.subjects"))
    new_state = 0 if target["is_active"] else 1
    execute("UPDATE subjects SET is_active = %s WHERE id = %s", (new_state, subject_id))
    log_event(
        "SUBJECT_TOGGLE",
        actor_user_id=g.current_user["id"],
        actor_role="admin",
        entity_type="subject",
        entity_id=subject_id,
        details=f"Set subject {target['code']} active={bool(new_state)}",
    )
    flash(f"Subject {target['code']} {'enabled' if new_state else 'disabled'}.", "success")
    return redirect(url_for("admin.subjects"))


# ------------------------------------------------------------------
# Document Approvals & Removal
# ------------------------------------------------------------------
@admin_bp.route("/approvals")
@role_required("admin")
def approvals():
    status_filter = request.args.get("status", "pending").strip().lower()
    where = ["n.is_active = 1"]
    params: list = []
    if status_filter in {"pending", "approved", "rejected"}:
        where.append("n.approval_status = %s")
        params.append(status_filter)

    docs = query_all(
        f"""
        SELECT n.*, d.code AS department_code, s.label AS semester_label,
               sub.code AS subject_code, sub.name AS subject_name,
               u.full_name AS uploader_name, u.email AS uploader_email,
               nv.original_filename, nv.file_extension, nv.file_size_bytes,
               nv.storage_backend, nv.sha256_hash, nv.page_count
        FROM notes n
        JOIN departments d ON d.id = n.department_id
        JOIN semesters s ON s.id = n.semester_id
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN users u ON u.id = n.uploaded_by
        LEFT JOIN note_versions nv ON nv.id = n.current_version_id
        WHERE {' AND '.join(where)}
        ORDER BY n.updated_at DESC
        """,
        tuple(params),
    )
    for d in docs:
        d["size_human"] = format_bytes(d.get("file_size_bytes"))
    return render_template("admin/approvals.html", docs=docs, status_filter=status_filter)


@admin_bp.route("/approvals/<int:note_id>/approve", methods=["POST"])
@role_required("admin")
def approve_note(note_id: int):
    note = get_note_with_details(note_id)
    if not note:
        flash("Document not found.", "danger")
        return redirect(url_for("admin.approvals"))

    execute(
        """
        UPDATE notes
        SET approval_status = 'approved',
            reviewed_by = %s,
            reviewed_at = NOW(),
            rejection_reason = NULL
        WHERE id = %s
        """,
        (g.current_user["id"], note_id),
    )
    log_event(
        "NOTE_APPROVE",
        actor_user_id=g.current_user["id"],
        actor_role="admin",
        entity_type="note",
        entity_id=note_id,
        details=f"Approved '{note['title']}' v{note['current_version_number']}",
    )
    flash(f"Approved '{note['title']}' — now visible with a Verified badge.", "success")
    return redirect(url_for("admin.approvals", status=request.form.get("return_status", "pending")))


@admin_bp.route("/approvals/<int:note_id>/reject", methods=["POST"])
@role_required("admin")
def reject_note(note_id: int):
    note = get_note_with_details(note_id)
    if not note:
        flash("Document not found.", "danger")
        return redirect(url_for("admin.approvals"))

    reason = request.form.get("rejection_reason", "").strip()
    if len(reason) < 5:
        flash("Please provide a short rejection reason (at least 5 characters).", "danger")
        return redirect(url_for("admin.approvals", status="pending"))

    execute(
        """
        UPDATE notes
        SET approval_status = 'rejected',
            reviewed_by = %s,
            reviewed_at = NOW(),
            rejection_reason = %s
        WHERE id = %s
        """,
        (g.current_user["id"], reason, note_id),
    )
    log_event(
        "NOTE_REJECT",
        actor_user_id=g.current_user["id"],
        actor_role="admin",
        entity_type="note",
        entity_id=note_id,
        details=f"Rejected '{note['title']}': {reason}",
    )
    flash(f"Rejected '{note['title']}'.", "warning")
    return redirect(url_for("admin.approvals", status=request.form.get("return_status", "pending")))


@admin_bp.route("/approvals/<int:note_id>/remove", methods=["POST"])
@role_required("admin")
def remove_note(note_id: int):
    note = get_note_with_details(note_id)
    if not note:
        flash("Document not found.", "danger")
        return redirect(url_for("admin.approvals"))

    execute("UPDATE notes SET is_active = 0 WHERE id = %s", (note_id,))
    log_event(
        "NOTE_REMOVE",
        actor_user_id=g.current_user["id"],
        actor_role="admin",
        entity_type="note",
        entity_id=note_id,
        details=f"Removed inappropriate/archived note '{note['title']}'",
    )
    flash(f"Removed '{note['title']}' from CampusDock.", "warning")
    return redirect(url_for("admin.approvals", status=request.form.get("return_status", "approved")))


@admin_bp.route("/notes/<int:note_id>/versions")
@role_required("admin")
def note_versions(note_id: int):
    note = get_note_with_details(note_id)
    if not note:
        flash("Document not found.", "danger")
        return redirect(url_for("admin.approvals"))
    versions = get_note_versions(note_id)
    for v in versions:
        v["size_human"] = format_bytes(v.get("file_size_bytes"))
    return render_template("admin/note_versions.html", note=note, versions=versions)


# ------------------------------------------------------------------
# Student Document Reports
# ------------------------------------------------------------------
@admin_bp.route("/reports")
@role_required("admin")
def reports():
    status_filter = request.args.get("status", "open").strip().lower()
    where = ["1=1"]
    params: list = []
    if status_filter in {"open", "resolved", "dismissed"}:
        where.append("r.status = %s")
        params.append(status_filter)

    report_list = query_all(
        f"""
        SELECT r.*, n.title AS note_title, n.current_version_number,
               u.full_name AS reporter_name, u.email AS reporter_email,
               res.full_name AS resolver_name
        FROM document_reports r
        JOIN notes n ON n.id = r.note_id
        JOIN users u ON u.id = r.reported_by
        LEFT JOIN users res ON res.id = r.resolved_by
        WHERE {' AND '.join(where)}
        ORDER BY r.created_at DESC
        """,
        tuple(params),
    )
    return render_template("admin/reports.html", reports=report_list, status_filter=status_filter)


@admin_bp.route("/reports/<int:report_id>/update", methods=["POST"])
@role_required("admin")
def update_report(report_id: int):
    new_status = request.form.get("status", "").strip().lower()
    admin_note = request.form.get("admin_note", "").strip()
    if new_status not in {"resolved", "dismissed"}:
        flash("Invalid report status.", "danger")
        return redirect(url_for("admin.reports"))

    execute(
        """
        UPDATE document_reports
        SET status=%s, resolved_by=%s, resolved_at=NOW(), admin_note=%s
        WHERE id=%s
        """,
        (new_status, g.current_user["id"], admin_note or None, report_id),
    )
    log_event(
        "REPORT_UPDATE",
        actor_user_id=g.current_user["id"],
        actor_role="admin",
        entity_type="document_report",
        entity_id=report_id,
        details=f"Marked report #{report_id} as {new_status}",
    )
    flash(f"Report #{report_id} marked as {new_status}.", "success")
    return redirect(url_for("admin.reports"))


# ------------------------------------------------------------------
# Smart Academic Analytics & Audit Logs
# ------------------------------------------------------------------
@admin_bp.route("/analytics")
@role_required("admin")
def analytics():
    data = get_admin_analytics()
    return render_template(
        "admin/analytics.html",
        analytics=data,
        storage_human=format_bytes(data["summary"]["storage_bytes"]),
    )


@admin_bp.route("/logs")
@role_required("admin")
def logs():
    action_filter = request.args.get("action", "").strip().upper()
    where = ["1=1"]
    params: list = []
    if action_filter:
        where.append("al.action = %s")
        params.append(action_filter)

    log_rows = query_all(
        f"""
        SELECT al.*, u.full_name AS actor_name, u.email AS actor_email
        FROM audit_logs al
        LEFT JOIN users u ON u.id = al.actor_user_id
        WHERE {' AND '.join(where)}
        ORDER BY al.created_at DESC
        LIMIT 200
        """,
        tuple(params),
    )
    distinct_actions = [
        r["action"] for r in query_all("SELECT DISTINCT action FROM audit_logs ORDER BY action ASC")
    ]
    return render_template(
        "admin/logs.html",
        logs=log_rows,
        actions=distinct_actions,
        action_filter=action_filter,
    )
