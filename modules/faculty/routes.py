"""Complete Faculty portal Blueprint for CampusDock.

Provides real upload pipeline with SHA-256 duplicate detection, PyMuPDF text
extraction, metadata editing, document version control (v1.0 -> v2.0 -> v3.0),
version history viewer, and subject-wise Chart.js analytics.
"""

from __future__ import annotations

from flask import Blueprint, abort, current_app, flash, g, redirect, render_template, request, url_for

from modules.analytics.service import get_faculty_analytics
from modules.audit import log_event
from modules.auth.decorators import role_required
from modules.db import execute, query_all, query_one
from modules.notes.service import (
    DuplicateDocumentError,
    NoteValidationError,
    add_new_note_version,
    create_new_note_with_version,
    format_bytes,
    get_note_versions,
    get_note_with_details,
    validate_and_prepare_file,
)
from modules.storage.base import StorageBackendError

faculty_bp = Blueprint("faculty", __name__)


def _load_academic_options() -> tuple[list[dict], list[dict], list[dict]]:
    departments = query_all("SELECT id, code, name FROM departments WHERE is_active = 1 ORDER BY code")
    semesters = query_all("SELECT id, semester_number, label FROM semesters ORDER BY semester_number")
    subjects = query_all(
        "SELECT id, code, name, department_id, semester_id FROM subjects WHERE is_active = 1 ORDER BY code"
    )
    return departments, semesters, subjects


def _get_owned_note(note_id: int) -> dict:
    note = get_note_with_details(note_id)
    if not note or not note["is_active"]:
        abort(404)
    if note["uploaded_by"] != g.current_user["id"]:
        log_event(
            "UNAUTHORIZED_ACCESS",
            actor_user_id=g.current_user["id"],
            actor_role="faculty",
            entity_type="note",
            entity_id=note_id,
            details=f"Faculty attempted to modify note #{note_id} owned by another user",
        )
        abort(403)
    return note


@faculty_bp.route("/dashboard")
@role_required("faculty")
def dashboard():
    """Faculty overview with live KPIs, recent uploads, and subject-wise chart."""
    uid = g.current_user["id"]
    analytics = get_faculty_analytics(uid)
    recent_notes = query_all(
        """
        SELECT n.*, sub.code AS subject_code, d.code AS department_code, s.label AS semester_label
        FROM notes n
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN departments d ON d.id = n.department_id
        JOIN semesters s ON s.id = n.semester_id
        WHERE n.uploaded_by = %s AND n.is_active = 1
        ORDER BY n.updated_at DESC
        LIMIT 6
        """,
        (uid,),
    )
    return render_template("faculty/dashboard.html", analytics=analytics, recent_notes=recent_notes)


@faculty_bp.route("/upload", methods=["GET", "POST"])
@role_required("faculty")
def upload_note():
    """Upload PDF/PPT/PPTX/DOCX with SHA-256 deduplication and PyMuPDF extraction."""
    departments, semesters, subjects = _load_academic_options()
    form_data = {"title": "", "description": "", "department_id": "", "semester_id": "", "subject_id": "", "tags": ""}

    if request.method == "POST":
        form_data = {
            "title": request.form.get("title", "").strip(),
            "description": request.form.get("description", "").strip(),
            "department_id": request.form.get("department_id", "").strip(),
            "semester_id": request.form.get("semester_id", "").strip(),
            "subject_id": request.form.get("subject_id", "").strip(),
            "tags": request.form.get("tags", "").strip(),
        }

        if len(form_data["title"]) < 3 or len(form_data["title"]) > 200:
            flash("Document title must be between 3 and 200 characters.", "danger")
            return render_template("faculty/upload.html", departments=departments, semesters=semesters, subjects=subjects, form_data=form_data), 400

        if not (form_data["department_id"].isdigit() and form_data["semester_id"].isdigit() and form_data["subject_id"].isdigit()):
            flash("Please select a valid department, semester, and subject.", "danger")
            return render_template("faculty/upload.html", departments=departments, semesters=semesters, subjects=subjects, form_data=form_data), 400

        dept_id = int(form_data["department_id"])
        sem_id = int(form_data["semester_id"])
        sub_id = int(form_data["subject_id"])

        subject_row = query_one(
            "SELECT id FROM subjects WHERE id = %s AND department_id = %s AND semester_id = %s AND is_active = 1",
            (sub_id, dept_id, sem_id),
        )
        if not subject_row:
            flash("Selected subject does not match the chosen department and semester.", "danger")
            return render_template("faculty/upload.html", departments=departments, semesters=semesters, subjects=subjects, form_data=form_data), 400

        try:
            prepared = validate_and_prepare_file(
                request.files.get("document"),
                current_app.config["ALLOWED_EXTENSIONS"],
                current_app.config["MAX_CONTENT_LENGTH"],
            )
            result = create_new_note_with_version(
                title=form_data["title"],
                description=form_data["description"],
                tags=form_data["tags"],
                department_id=dept_id,
                semester_id=sem_id,
                subject_id=sub_id,
                uploader_id=g.current_user["id"],
                prepared=prepared,
            )
        except DuplicateDocumentError as exc:
            log_event(
                "UPLOAD_DUPLICATE_BLOCKED",
                actor_user_id=g.current_user["id"],
                actor_role="faculty",
                entity_type="note",
                entity_id=exc.existing["note_id"],
                details=f"Blocked duplicate upload matching '{exc.existing['title']}' (v{exc.existing['version_number']})",
            )
            flash(
                f"{exc} Existing record: '{exc.existing['title']}' (v{exc.existing['version_number']}, {exc.existing['original_filename']}).",
                "warning",
            )
            return render_template("faculty/upload.html", departments=departments, semesters=semesters, subjects=subjects, form_data=form_data), 409
        except (NoteValidationError, StorageBackendError) as exc:
            flash(str(exc), "danger")
            return render_template("faculty/upload.html", departments=departments, semesters=semesters, subjects=subjects, form_data=form_data), 400

        log_event(
            "NOTE_UPLOAD",
            actor_user_id=g.current_user["id"],
            actor_role="faculty",
            entity_type="note",
            entity_id=result["note_id"],
            details=(
                f"Uploaded '{form_data['title']}' v1.0 "
                f"(backend={result['storage_backend']}, sha256={result['sha256_hash'][:12]}..., "
                f"extracted_chars={result['extracted_chars']})"
            ),
        )
        flash(
            f"Uploaded '{form_data['title']}' (v1.0) to {result['storage_backend'].upper()} storage! "
            "It is now pending Admin verification.",
            "success",
        )
        return redirect(url_for("faculty.manage_notes"))

    return render_template(
        "faculty/upload.html",
        departments=departments,
        semesters=semesters,
        subjects=subjects,
        form_data=form_data,
    )


@faculty_bp.route("/notes")
@role_required("faculty")
def manage_notes():
    uid = g.current_user["id"]
    rows = query_all(
        """
        SELECT n.*, d.code AS department_code, s.label AS semester_label,
               sub.code AS subject_code, sub.name AS subject_name,
               nv.original_filename, nv.file_extension, nv.file_size_bytes,
               nv.storage_backend, nv.page_count
        FROM notes n
        JOIN departments d ON d.id = n.department_id
        JOIN semesters s ON s.id = n.semester_id
        JOIN subjects sub ON sub.id = n.subject_id
        LEFT JOIN note_versions nv ON nv.id = n.current_version_id
        WHERE n.uploaded_by = %s AND n.is_active = 1
        ORDER BY n.updated_at DESC
        """,
        (uid,),
    )
    for r in rows:
        r["size_human"] = format_bytes(r.get("file_size_bytes"))
    return render_template("faculty/manage_notes.html", notes=rows)


@faculty_bp.route("/notes/<int:note_id>/edit", methods=["GET", "POST"])
@role_required("faculty")
def edit_note(note_id: int):
    note = _get_owned_note(note_id)
    departments, semesters, subjects = _load_academic_options()

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        tags = request.form.get("tags", "").strip()
        dept_raw = request.form.get("department_id", "").strip()
        sem_raw = request.form.get("semester_id", "").strip()
        sub_raw = request.form.get("subject_id", "").strip()

        if len(title) < 3 or not (dept_raw.isdigit() and sem_raw.isdigit() and sub_raw.isdigit()):
            flash("Please provide a valid title, department, semester, and subject.", "danger")
            return render_template("faculty/edit_note.html", note=note, departments=departments, semesters=semesters, subjects=subjects), 400

        subject_row = query_one(
            "SELECT id FROM subjects WHERE id = %s AND department_id = %s AND semester_id = %s AND is_active = 1",
            (int(sub_raw), int(dept_raw), int(sem_raw)),
        )
        if not subject_row:
            flash("Selected subject does not match the chosen department and semester.", "danger")
            return render_template("faculty/edit_note.html", note=note, departments=departments, semesters=semesters, subjects=subjects), 400

        execute(
            """
            UPDATE notes
            SET title=%s, description=%s, tags=%s, department_id=%s, semester_id=%s, subject_id=%s
            WHERE id=%s
            """,
            (title, description or None, tags or None, int(dept_raw), int(sem_raw), int(sub_raw), note_id),
        )
        log_event(
            "NOTE_EDIT",
            actor_user_id=g.current_user["id"],
            actor_role="faculty",
            entity_type="note",
            entity_id=note_id,
            details=f"Updated metadata for '{title}'",
        )
        flash("Document metadata updated successfully.", "success")
        return redirect(url_for("faculty.manage_notes"))

    return render_template("faculty/edit_note.html", note=note, departments=departments, semesters=semesters, subjects=subjects)


@faculty_bp.route("/notes/<int:note_id>/new-version", methods=["GET", "POST"])
@role_required("faculty")
def upload_new_version(note_id: int):
    note = _get_owned_note(note_id)
    if request.method == "POST":
        change_summary = request.form.get("change_summary", "").strip()[:255]
        try:
            prepared = validate_and_prepare_file(
                request.files.get("document"),
                current_app.config["ALLOWED_EXTENSIONS"],
                current_app.config["MAX_CONTENT_LENGTH"],
            )
            res = add_new_note_version(
                note=note,
                uploader_id=g.current_user["id"],
                prepared=prepared,
                change_summary=change_summary,
            )
        except DuplicateDocumentError as exc:
            log_event(
                "UPLOAD_DUPLICATE_BLOCKED",
                actor_user_id=g.current_user["id"],
                actor_role="faculty",
                entity_type="note",
                entity_id=exc.existing["note_id"],
                details=f"Blocked duplicate revision matching '{exc.existing['title']}'",
            )
            flash(str(exc), "warning")
            return render_template("faculty/new_version.html", note=note), 409
        except (NoteValidationError, StorageBackendError) as exc:
            flash(str(exc), "danger")
            return render_template("faculty/new_version.html", note=note), 400

        log_event(
            "NOTE_NEW_VERSION",
            actor_user_id=g.current_user["id"],
            actor_role="faculty",
            entity_type="note",
            entity_id=note_id,
            details=f"Uploaded v{res['version_number']} for '{note['title']}'",
        )
        flash(
            f"Published version v{res['version_number']}! Previous versions are preserved. Re-queued for Admin approval.",
            "success",
        )
        return redirect(url_for("faculty.version_history", note_id=note_id))

    return render_template("faculty/new_version.html", note=note)


@faculty_bp.route("/notes/<int:note_id>/versions")
@role_required("faculty")
def version_history(note_id: int):
    note = _get_owned_note(note_id)
    versions = get_note_versions(note_id)
    for v in versions:
        v["size_human"] = format_bytes(v.get("file_size_bytes"))
    return render_template("faculty/versions.html", note=note, versions=versions)


@faculty_bp.route("/analytics")
@role_required("faculty")
def analytics():
    data = get_faculty_analytics(g.current_user["id"])
    return render_template("faculty/analytics.html", analytics=data)
