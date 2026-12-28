"""Core academic document services: validation, SHA-256 deduplication,
PyMuPDF text extraction, version control, storage orchestration, and QR codes.
"""

from __future__ import annotations

import hashlib
import io
import re
import uuid
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import PurePath
from typing import Any

import pymupdf
import qrcode
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from modules.db import execute, query_all, query_one
from modules.storage.base import StorageBackendError
from modules.storage.factory import get_storage_service

DUPLICATE_MESSAGE = "Duplicate Document Detected! This document already exists in CampusDock."

MIME_MAP = {
    "pdf": "application/pdf",
    "ppt": "application/vnd.ms-powerpoint",
    "pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
}

MAX_EXTRACTED_TEXT_CHARS = 500_000  # Keep MySQL index fast & safe for huge PDFs


class NoteValidationError(ValueError):
    """Raised when uploaded file or document metadata fails validation."""


class DuplicateDocumentError(ValueError):
    """Raised when SHA-256 matches an existing stored document version."""

    def __init__(self, existing: dict[str, Any]) -> None:
        super().__init__(DUPLICATE_MESSAGE)
        self.existing = existing


@dataclass
class PreparedFile:
    original_filename: str
    stored_filename: str
    extension: str
    mime_type: str
    raw_bytes: bytes
    size_bytes: int
    sha256_hash: str
    page_count: int | None
    extracted_text: str


def compute_sha256(data: bytes) -> str:
    """Return lowercase 64-char SHA-256 hex digest of raw file bytes."""
    return hashlib.sha256(data).hexdigest()


def _validate_file_signature(ext: str, header: bytes) -> bool:
    """Basic magic-byte check to prevent disguised executable uploads."""
    if ext == "pdf":
        return header.startswith(b"%PDF")
    if ext in {"docx", "pptx"}:
        return header.startswith(b"PK\x03\x04") or header.startswith(b"PK\x05\x06")
    if ext == "ppt":
        return header.startswith(b"\xD0\xCF\x11\xE0\xA1\xB1\x1A\xE1")
    return False


def _extract_pdf_text(data: bytes) -> tuple[int, str]:
    """Extract page count and clean searchable text from PDF bytes using PyMuPDF."""
    doc = pymupdf.open(stream=data, filetype="pdf")
    try:
        chunks: list[str] = []
        total_chars = 0
        for page in doc:
            text = page.get_text("text") or ""
            if text:
                chunks.append(text)
                total_chars += len(text)
                if total_chars >= MAX_EXTRACTED_TEXT_CHARS:
                    break
        combined = re.sub(r"\s+", " ", " ".join(chunks)).strip()
        return len(doc), combined[:MAX_EXTRACTED_TEXT_CHARS]
    finally:
        doc.close()


def _extract_office_xml_text(data: bytes, ext: str) -> tuple[int | None, str]:
    """Bonus text extraction for DOCX/PPTX (ZIP XML) using Python's stdlib."""
    texts: list[str] = []
    slide_count = 0
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = sorted(zf.namelist())
            for name in names:
                if ext == "docx" and name == "word/document.xml":
                    root = ET.fromstring(zf.read(name))
                    texts.extend(t.text for t in root.iter() if t.tag.endswith("}t") and t.text)
                elif ext == "pptx" and name.startswith("ppt/slides/slide") and name.endswith(".xml"):
                    slide_count += 1
                    root = ET.fromstring(zf.read(name))
                    texts.extend(t.text for t in root.iter() if t.tag.endswith("}t") and t.text)
    except (zipfile.BadZipFile, ET.ParseError, KeyError):
        return None, ""

    combined = re.sub(r"\s+", " ", " ".join(texts)).strip()
    pages = slide_count if (ext == "pptx" and slide_count > 0) else None
    return pages, combined[:MAX_EXTRACTED_TEXT_CHARS]


def validate_and_prepare_file(
    file_storage: FileStorage | None,
    allowed_extensions: set[str],
    max_bytes: int,
) -> PreparedFile:
    """Validate uploaded file, compute SHA-256, and extract searchable text."""
    if file_storage is None or not file_storage.filename:
        raise NoteValidationError("Please choose a document file to upload.")

    safe_orig = secure_filename(file_storage.filename)
    if not safe_orig:
        raise NoteValidationError("Invalid filename. Please rename the file and try again.")

    ext = PurePath(safe_orig).suffix.lower().lstrip(".")
    if ext not in allowed_extensions:
        allowed_list = ", ".join(sorted(e.upper() for e in allowed_extensions))
        raise NoteValidationError(f"Unsupported file type. Allowed formats: {allowed_list}.")

    raw_bytes = file_storage.read()
    size_bytes = len(raw_bytes)
    if size_bytes == 0:
        raise NoteValidationError("The selected file is empty.")
    if size_bytes > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise NoteValidationError(f"File exceeds the maximum allowed size of {max_mb} MB.")

    if not _validate_file_signature(ext, raw_bytes[:16]):
        raise NoteValidationError(
            f"File contents do not match a valid .{ext.upper()} document."
        )

    sha256_hash = compute_sha256(raw_bytes)
    stored_filename = f"{uuid.uuid4().hex}.{ext}"

    page_count: int | None = None
    extracted_text = ""
    if ext == "pdf":
        try:
            page_count, extracted_text = _extract_pdf_text(raw_bytes)
        except Exception as exc:
            raise NoteValidationError(f"Could not read PDF file: {exc}") from exc
    elif ext in {"docx", "pptx"}:
        page_count, extracted_text = _extract_office_xml_text(raw_bytes, ext)

    return PreparedFile(
        original_filename=safe_orig,
        stored_filename=stored_filename,
        extension=ext,
        mime_type=MIME_MAP[ext],
        raw_bytes=raw_bytes,
        size_bytes=size_bytes,
        sha256_hash=sha256_hash,
        page_count=page_count,
        extracted_text=extracted_text,
    )


def find_duplicate_by_hash(sha256_hash: str) -> dict[str, Any] | None:
    """Return existing note/version details if this SHA-256 hash already exists."""
    return query_one(
        """
        SELECT
            nv.id AS version_id,
            nv.note_id,
            nv.version_number,
            nv.original_filename,
            n.title,
            n.approval_status
        FROM note_versions nv
        JOIN notes n ON n.id = nv.note_id
        WHERE nv.sha256_hash = %s
        """,
        (sha256_hash,),
    )


def create_new_note_with_version(
    *,
    title: str,
    description: str,
    tags: str,
    department_id: int,
    semester_id: int,
    subject_id: int,
    uploader_id: int,
    prepared: PreparedFile,
) -> dict[str, Any]:
    """Check duplicate hash, store file via active adapter, and persist note + v1.0."""
    existing = find_duplicate_by_hash(prepared.sha256_hash)
    if existing is not None:
        raise DuplicateDocumentError(existing)

    storage = get_storage_service()
    storage_key = f"dept_{department_id}/sem_{semester_id}/{prepared.stored_filename}"

    storage.save(storage_key, io.BytesIO(prepared.raw_bytes), prepared.mime_type)

    try:
        note_id = execute(
            """
            INSERT INTO notes (
                title, description, tags, department_id, semester_id, subject_id,
                uploaded_by, current_version_number, approval_status, is_active
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, '1.0', 'pending', 1)
            """,
            (title, description or None, tags or None, department_id, semester_id, subject_id, uploader_id),
        )
        version_id = execute(
            """
            INSERT INTO note_versions (
                note_id, version_number, version_seq, original_filename, stored_filename,
                file_extension, mime_type, file_size_bytes, sha256_hash,
                storage_backend, storage_key, page_count, extracted_text,
                change_summary, uploaded_by
            )
            VALUES (%s, '1.0', 1, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                note_id,
                prepared.original_filename,
                prepared.stored_filename,
                prepared.extension,
                prepared.mime_type,
                prepared.size_bytes,
                prepared.sha256_hash,
                storage.backend_name,
                storage_key,
                prepared.page_count,
                prepared.extracted_text or None,
                "Initial upload",
                uploader_id,
            ),
        )
        execute(
            "UPDATE notes SET current_version_id = %s WHERE id = %s",
            (version_id, note_id),
        )
    except Exception:
        # Avoid orphaned blobs/files if database insert fails
        try:
            storage.delete(storage_key)
        except StorageBackendError:
            pass
        raise

    return {
        "note_id": note_id,
        "version_id": version_id,
        "version_number": "1.0",
        "storage_backend": storage.backend_name,
        "storage_key": storage_key,
        "sha256_hash": prepared.sha256_hash,
        "page_count": prepared.page_count,
        "extracted_chars": len(prepared.extracted_text),
    }


def add_new_note_version(
    *,
    note: dict[str, Any],
    uploader_id: int,
    prepared: PreparedFile,
    change_summary: str,
) -> dict[str, Any]:
    """Preserve prior versions, store a new revision (v2.0, v3.0...), and queue for re-approval."""
    existing = find_duplicate_by_hash(prepared.sha256_hash)
    if existing is not None:
        raise DuplicateDocumentError(existing)

    latest = query_one(
        "SELECT COALESCE(MAX(version_seq), 0) AS max_seq FROM note_versions WHERE note_id = %s",
        (note["id"],),
    )
    next_seq = int(latest["max_seq"]) + 1
    next_ver_label = f"{next_seq}.0"

    storage = get_storage_service()
    storage_key = f"dept_{note['department_id']}/sem_{note['semester_id']}/{prepared.stored_filename}"

    storage.save(storage_key, io.BytesIO(prepared.raw_bytes), prepared.mime_type)

    try:
        version_id = execute(
            """
            INSERT INTO note_versions (
                note_id, version_number, version_seq, original_filename, stored_filename,
                file_extension, mime_type, file_size_bytes, sha256_hash,
                storage_backend, storage_key, page_count, extracted_text,
                change_summary, uploaded_by
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                note["id"],
                next_ver_label,
                next_seq,
                prepared.original_filename,
                prepared.stored_filename,
                prepared.extension,
                prepared.mime_type,
                prepared.size_bytes,
                prepared.sha256_hash,
                storage.backend_name,
                storage_key,
                prepared.page_count,
                prepared.extracted_text or None,
                change_summary or f"Updated to v{next_ver_label}",
                uploader_id,
            ),
        )
        # Re-queue updated notes for admin verification so unreviewed edits don't bypass approval
        execute(
            """
            UPDATE notes
            SET current_version_id = %s,
                current_version_number = %s,
                approval_status = 'pending',
                reviewed_by = NULL,
                reviewed_at = NULL,
                rejection_reason = NULL
            WHERE id = %s
            """,
            (version_id, next_ver_label, note["id"]),
        )
    except Exception:
        try:
            storage.delete(storage_key)
        except StorageBackendError:
            pass
        raise

    return {
        "note_id": note["id"],
        "version_id": version_id,
        "version_number": next_ver_label,
        "storage_backend": storage.backend_name,
        "sha256_hash": prepared.sha256_hash,
    }


def get_note_with_details(note_id: int) -> dict[str, Any] | None:
    """Fetch complete note metadata joined with current version, dept, semester, subject, and faculty."""
    return query_one(
        """
        SELECT
            n.*,
            d.code AS department_code,
            d.name AS department_name,
            s.semester_number,
            s.label AS semester_label,
            sub.code AS subject_code,
            sub.name AS subject_name,
            u.full_name AS uploader_name,
            u.email AS uploader_email,
            rev.full_name AS reviewer_name,
            nv.id AS version_id,
            nv.version_number,
            nv.original_filename,
            nv.file_extension,
            nv.mime_type,
            nv.file_size_bytes,
            nv.sha256_hash,
            nv.storage_backend,
            nv.storage_key,
            nv.page_count,
            nv.change_summary,
            nv.created_at AS version_created_at
        FROM notes n
        JOIN departments d ON d.id = n.department_id
        JOIN semesters s ON s.id = n.semester_id
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN users u ON u.id = n.uploaded_by
        LEFT JOIN users rev ON rev.id = n.reviewed_by
        LEFT JOIN note_versions nv ON nv.id = n.current_version_id
        WHERE n.id = %s
        """,
        (note_id,),
    )


def get_note_versions(note_id: int) -> list[dict[str, Any]]:
    """Return full version history for a document (newest first)."""
    return query_all(
        """
        SELECT
            nv.*,
            u.full_name AS uploader_name,
            u.email AS uploader_email
        FROM note_versions nv
        JOIN users u ON u.id = nv.uploaded_by
        WHERE nv.note_id = %s
        ORDER BY nv.version_seq DESC
        """,
        (note_id,),
    )


def format_bytes(num_bytes: int | None) -> str:
    """Convert byte counts into human-readable MB / KB strings."""
    size = float(num_bytes or 0)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.1f} {unit}" if unit != "B" else f"{int(size)} B"
        size /= 1024
    return f"{size:.1f} GB"


def generate_qr_png(target_url: str) -> bytes:
    """Generate a high-contrast PNG QR code pointing to a protected document URL."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=8,
        border=3,
    )
    qr.add_data(target_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0B1730", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()
