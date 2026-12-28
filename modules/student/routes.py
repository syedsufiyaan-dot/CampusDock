"""Complete Student portal Blueprint for CampusDock.

Includes:
- Student dashboard (recent, popular, bookmarked, recommended dept/sem notes)
- Explore library & intelligent inside-PDF search with filters
- Document details page with Verified badge, inline PDF preview, QR code,
  bookmark toggle, download trigger, and report incorrect/outdated document flow
- Bookmarks & download history
"""

from __future__ import annotations

from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from modules.audit import log_event
from modules.auth.decorators import login_required, role_required
from modules.db import execute, query_all, query_one
from modules.notes.service import format_bytes, get_note_versions, get_note_with_details
from modules.search.service import search_approved_notes

student_bp = Blueprint("student", __name__)

REPORT_REASONS = {
    "outdated": "Outdated syllabus or content",
    "incorrect": "Incorrect information or error",
    "broken_file": "Corrupted / unreadable file",
    "wrong_subject": "Wrong department or subject",
    "other": "Other issue",
}


@student_bp.route("/dashboard")
@role_required("student")
def dashboard():
    """Student home showing live recent, popular, recommended, and bookmarked notes."""
    uid = g.current_user["id"]
    dept_id = g.current_user.get("department_id")
    sem_id = g.current_user.get("semester_id")

    counts = {
        "approved_notes": query_one(
            "SELECT COUNT(*) AS c FROM notes WHERE approval_status = 'approved' AND is_active = 1"
        )["c"],
        "bookmarks": query_one("SELECT COUNT(*) AS c FROM bookmarks WHERE user_id = %s", (uid,))["c"],
        "downloads": query_one("SELECT COUNT(*) AS c FROM downloads WHERE user_id = %s", (uid,))["c"],
    }

    recent_notes = query_all(
        """
        SELECT n.id, n.title, n.current_version_number, n.download_count, n.created_at,
               sub.code AS subject_code, d.code AS department_code, s.label AS semester_label,
               u.full_name AS uploader_name, nv.file_extension
        FROM notes n
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN departments d ON d.id = n.department_id
        JOIN semesters s ON s.id = n.semester_id
        JOIN users u ON u.id = n.uploaded_by
        LEFT JOIN note_versions nv ON nv.id = n.current_version_id
        WHERE n.approval_status = 'approved' AND n.is_active = 1
        ORDER BY n.updated_at DESC
        LIMIT 6
        """
    )

    popular_notes = query_all(
        """
        SELECT n.id, n.title, n.current_version_number, n.download_count,
               sub.code AS subject_code, d.code AS department_code
        FROM notes n
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN departments d ON d.id = n.department_id
        WHERE n.approval_status = 'approved' AND n.is_active = 1
        ORDER BY n.download_count DESC, n.view_count DESC
        LIMIT 5
        """
    )

    recommended = []
    if dept_id and sem_id:
        recommended = query_all(
            """
            SELECT n.id, n.title, n.current_version_number, n.download_count,
                   sub.code AS subject_code, sub.name AS subject_name
            FROM notes n
            JOIN subjects sub ON sub.id = n.subject_id
            WHERE n.approval_status = 'approved' AND n.is_active = 1
              AND n.department_id = %s AND n.semester_id = %s
            ORDER BY n.download_count DESC, n.updated_at DESC
            LIMIT 4
            """,
            (dept_id, sem_id),
        )

    recent_downloads = query_all(
        """
        SELECT dl.downloaded_at, n.id AS note_id, n.title, sub.code AS subject_code, nv.version_number
        FROM downloads dl
        JOIN notes n ON n.id = dl.note_id
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN note_versions nv ON nv.id = dl.version_id
        WHERE dl.user_id = %s AND n.is_active = 1
        ORDER BY dl.downloaded_at DESC
        LIMIT 5
        """,
        (uid,),
    )

    bookmarked = query_all(
        """
        SELECT n.id, n.title, sub.code AS subject_code, n.current_version_number
        FROM bookmarks b
        JOIN notes n ON n.id = b.note_id
        JOIN subjects sub ON sub.id = n.subject_id
        WHERE b.user_id = %s AND n.approval_status = 'approved' AND n.is_active = 1
        ORDER BY b.created_at DESC
        LIMIT 5
        """,
        (uid,),
    )

    return render_template(
        "student/dashboard.html",
        counts=counts,
        recent_notes=recent_notes,
        popular_notes=popular_notes,
        recommended=recommended,
        recent_downloads=recent_downloads,
        bookmarked=bookmarked,
    )


@student_bp.route("/explore")
@login_required
def explore():
    """Search and filter verified academic materials (including inside-PDF text!)."""
    q = request.args.get("q", "").strip()
    dept_raw = request.args.get("department_id", "").strip()
    sem_raw = request.args.get("semester_id", "").strip()
    sub_raw = request.args.get("subject_id", "").strip()

    dept_id = int(dept_raw) if dept_raw.isdigit() else None
    sem_id = int(sem_raw) if sem_raw.isdigit() else None
    sub_id = int(sub_raw) if sub_raw.isdigit() else None

    results = search_approved_notes(
        query=q,
        department_id=dept_id,
        semester_id=sem_id,
        subject_id=sub_id,
    )
    for r in results:
        r["size_human"] = format_bytes(r.get("file_size_bytes"))

    departments = query_all("SELECT id, code, name FROM departments WHERE is_active = 1 ORDER BY code")
    semesters = query_all("SELECT id, label FROM semesters ORDER BY semester_number")
    subjects = query_all("SELECT id, code, name, department_id, semester_id FROM subjects WHERE is_active = 1 ORDER BY code")

    bookmarked_ids = {
        row["note_id"]
        for row in query_all("SELECT note_id FROM bookmarks WHERE user_id = %s", (g.current_user["id"],))
    }

    return render_template(
        "student/explore.html",
        results=results,
        q=q,
        dept_id=dept_id,
        sem_id=sem_id,
        sub_id=sub_id,
        departments=departments,
        semesters=semesters,
        subjects=subjects,
        bookmarked_ids=bookmarked_ids,
    )


@student_bp.route("/notes/<int:note_id>")
@login_required
def note_detail(note_id: int):
    """Document details, inline PDF preview, QR code, bookmark & report page."""
    note = get_note_with_details(note_id)
    if not note or not note["is_active"]:
        abort(404)

    user = g.current_user
    # Only approved notes are visible to students (owner faculty & admin may inspect pending)
    if user["role"] == "student" and note["approval_status"] != "approved":
        log_event(
            "UNAUTHORIZED_ACCESS",
            actor_user_id=user["id"],
            actor_role="student",
            entity_type="note",
            entity_id=note_id,
            details=f"Student attempted to open unapproved note #{note_id}",
        )
        abort(403)
    if user["role"] == "faculty" and note["approval_status"] != "approved" and note["uploaded_by"] != user["id"]:
        abort(403)

    execute("UPDATE notes SET view_count = view_count + 1 WHERE id = %s", (note_id,))
    note["view_count"] = int(note["view_count"]) + 1
    note["size_human"] = format_bytes(note.get("file_size_bytes"))

    is_bookmarked = (
        query_one(
            "SELECT id FROM bookmarks WHERE user_id = %s AND note_id = %s",
            (user["id"], note_id),
        )
        is not None
    )
    versions = get_note_versions(note_id)
    for v in versions:
        v["size_human"] = format_bytes(v.get("file_size_bytes"))

    return render_template(
        "student/note_detail.html",
        note=note,
        versions=versions,
        is_bookmarked=is_bookmarked,
        report_reasons=REPORT_REASONS,
    )


@student_bp.route("/notes/<int:note_id>/bookmark", methods=["POST"])
@login_required
def toggle_bookmark(note_id: int):
    note = query_one(
        "SELECT id, title FROM notes WHERE id = %s AND approval_status = 'approved' AND is_active = 1",
        (note_id,),
    )
    if not note:
        abort(404)

    existing = query_one(
        "SELECT id FROM bookmarks WHERE user_id = %s AND note_id = %s",
        (g.current_user["id"], note_id),
    )
    if existing:
        execute("DELETE FROM bookmarks WHERE id = %s", (existing["id"],))
        flash(f"Removed '{note['title']}' from bookmarks.", "info")
    else:
        execute(
            "INSERT INTO bookmarks (user_id, note_id) VALUES (%s, %s)",
            (g.current_user["id"], note_id),
        )
        flash(f"Bookmarked '{note['title']}'.", "success")

    return redirect(request.referrer or url_for("student.note_detail", note_id=note_id))


@student_bp.route("/notes/<int:note_id>/report", methods=["POST"])
@login_required
def report_note(note_id: int):
    note = query_one(
        "SELECT id, title FROM notes WHERE id = %s AND approval_status = 'approved' AND is_active = 1",
        (note_id,),
    )
    if not note:
        abort(404)

    reason = request.form.get("reason", "").strip()
    details = request.form.get("details", "").strip()
    if reason not in REPORT_REASONS or len(details) < 5:
        flash("Please choose a reason and provide at least 5 characters of details.", "danger")
        return redirect(url_for("student.note_detail", note_id=note_id))

    report_id = execute(
        "INSERT INTO document_reports (note_id, reported_by, reason, details, status) VALUES (%s, %s, %s, %s, 'open')",
        (note_id, g.current_user["id"], reason, details),
    )
    log_event(
        "NOTE_REPORT",
        actor_user_id=g.current_user["id"],
        actor_role=g.current_user["role"],
        entity_type="document_report",
        entity_id=report_id,
        details=f"Reported '{note['title']}' ({reason})",
    )
    flash("Thank you! Your report has been sent to CampusDock administrators.", "success")
    return redirect(url_for("student.note_detail", note_id=note_id))


@student_bp.route("/bookmarks")
@role_required("student")
def bookmarks():
    rows = query_all(
        """
        SELECT n.id, n.title, n.current_version_number, n.download_count, b.created_at AS bookmarked_at,
               d.code AS department_code, s.label AS semester_label,
               sub.code AS subject_code, sub.name AS subject_name,
               u.full_name AS uploader_name, nv.file_extension
        FROM bookmarks b
        JOIN notes n ON n.id = b.note_id
        JOIN departments d ON d.id = n.department_id
        JOIN semesters s ON s.id = n.semester_id
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN users u ON u.id = n.uploaded_by
        LEFT JOIN note_versions nv ON nv.id = n.current_version_id
        WHERE b.user_id = %s AND n.approval_status = 'approved' AND n.is_active = 1
        ORDER BY b.created_at DESC
        """,
        (g.current_user["id"],),
    )
    return render_template("student/bookmarks.html", bookmarks=rows)


@student_bp.route("/history")
@role_required("student")
def history():
    rows = query_all(
        """
        SELECT dl.downloaded_at, n.id AS note_id, n.title, sub.code AS subject_code,
               d.code AS department_code, nv.version_number, nv.original_filename, nv.file_size_bytes
        FROM downloads dl
        JOIN notes n ON n.id = dl.note_id
        JOIN note_versions nv ON nv.id = dl.version_id
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN departments d ON d.id = n.department_id
        WHERE dl.user_id = %s
        ORDER BY dl.downloaded_at DESC
        LIMIT 100
        """,
        (g.current_user["id"],),
    )
    for r in rows:
        r["size_human"] = format_bytes(r.get("file_size_bytes"))
    return render_template("student/history.html", history=rows)
