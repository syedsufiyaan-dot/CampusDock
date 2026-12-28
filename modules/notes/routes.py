"""Protected shared routes for document preview, download, version download, and QR code.

Every route checks authentication AND role/ownership authorization on the server
before serving a single byte or generating a short-lived Azure SAS URL.
"""

from __future__ import annotations

import io

from flask import Blueprint, Response, abort, flash, g, redirect, send_file, url_for

from modules.audit import log_event
from modules.auth.decorators import login_required
from modules.db import execute, query_one
from modules.notes.service import generate_qr_png, get_note_with_details
from modules.storage.base import StorageBackendError
from modules.storage.factory import get_storage_service

notes_bp = Blueprint("notes", __name__)


def _can_view_note(user: dict, note: dict) -> bool:
    """Enforce server-side visibility rules for documents."""
    role = user["role"]
    if role == "admin":
        return True
    if role == "faculty" and note["uploaded_by"] == user["id"]:
        return True
    return bool(note["is_active"]) and note["approval_status"] == "approved"


def _serve_version(note: dict, version: dict, *, inline: bool, record_download: bool):
    """Stream file securely (or redirect to short-lived SAS URL for Azure Blob Storage)."""
    try:
        storage = get_storage_service(version["storage_backend"])
    except StorageBackendError as exc:
        flash(str(exc), "danger")
        return redirect(url_for("student.note_detail", note_id=note["id"]))

    version_id = version.get("version_id", version["id"])
    if record_download:
        execute(
            "INSERT INTO downloads (note_id, version_id, user_id) VALUES (%s, %s, %s)",
            (note["id"], version_id, g.current_user["id"]),
        )
        execute("UPDATE notes SET download_count = download_count + 1 WHERE id = %s", (note["id"],))
        log_event(
            "NOTE_DOWNLOAD",
            actor_user_id=g.current_user["id"],
            actor_role=g.current_user["role"],
            entity_type="note",
            entity_id=note["id"],
            details=f"Downloaded '{note['title']}' v{version['version_number']}",
        )

    signed_url = storage.get_download_url(
        version["storage_key"], version["original_filename"], inline=inline
    )
    if signed_url:
        return redirect(signed_url)

    try:
        data = storage.read_bytes(version["storage_key"])
    except StorageBackendError:
        abort(404)

    resp = send_file(
        io.BytesIO(data),
        mimetype=version["mime_type"],
        as_attachment=not inline,
        download_name=version["original_filename"],
    )
    resp.headers["X-Content-Type-Options"] = "nosniff"
    return resp


@notes_bp.route("/<int:note_id>/preview")
@login_required
def preview(note_id: int):
    """Inline preview route (primarily for PDF viewer iframe)."""
    note = get_note_with_details(note_id)
    if not note or not note.get("version_id"):
        abort(404)
    if not _can_view_note(g.current_user, note):
        log_event(
            "UNAUTHORIZED_ACCESS",
            actor_user_id=g.current_user["id"],
            actor_role=g.current_user["role"],
            entity_type="note",
            entity_id=note_id,
            details=f"Blocked preview of unapproved/unauthorized note #{note_id}",
        )
        abort(403)
    return _serve_version(note, note, inline=True, record_download=False)


@notes_bp.route("/<int:note_id>/download")
@login_required
def download(note_id: int):
    """Protected download of the latest version of a note."""
    note = get_note_with_details(note_id)
    if not note or not note.get("version_id"):
        abort(404)
    if not _can_view_note(g.current_user, note):
        log_event(
            "UNAUTHORIZED_ACCESS",
            actor_user_id=g.current_user["id"],
            actor_role=g.current_user["role"],
            entity_type="note",
            entity_id=note_id,
            details=f"Blocked download of unapproved/unauthorized note #{note_id}",
        )
        abort(403)
    return _serve_version(note, note, inline=False, record_download=True)


@notes_bp.route("/<int:note_id>/versions/<int:version_id>/download")
@login_required
def download_version(note_id: int, version_id: int):
    """Protected download of a specific historical version (faculty owner or admin only; approved latest for students)."""
    note = get_note_with_details(note_id)
    if not note:
        abort(404)
    if not _can_view_note(g.current_user, note):
        abort(403)

    version = query_one(
        "SELECT * FROM note_versions WHERE id = %s AND note_id = %s",
        (version_id, note_id),
    )
    if not version:
        abort(404)

    # Students only download the current approved version; owners/admins may inspect older revisions
    if g.current_user["role"] == "student" and version["id"] != note["current_version_id"]:
        abort(403)

    return _serve_version(note, version, inline=False, record_download=True)


@notes_bp.route("/<int:note_id>/qr")
@login_required
def qr_code(note_id: int):
    """Generate a QR code PNG pointing to the protected document page (approved notes only)."""
    note = get_note_with_details(note_id)
    if not note:
        abort(404)
    if note["approval_status"] != "approved" or not note["is_active"]:
        abort(403)
    target_url = url_for("student.note_detail", note_id=note_id, _external=True)
    png_bytes = generate_qr_png(target_url)
    return Response(png_bytes, mimetype="image/png")
