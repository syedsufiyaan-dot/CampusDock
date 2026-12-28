"""Intelligent academic document search service for CampusDock.

Searches across BOTH metadata (title, description, tags, filename, subject) AND
extracted full-text content stored from PDFs (PyMuPDF) / DOCX / PPTX files.
Uses strictly parameterized SQL queries to prevent SQL injection.
"""

from __future__ import annotations

import re
from typing import Any

from modules.db import query_all


def _build_snippet_parts(text: str | None, query: str, radius: int = 80) -> dict[str, str] | None:
    """Return escaped-ready `{before, match, after}` around the first hit."""
    if not text or not query:
        return None
    lower_h = text.lower()
    terms = [query.strip()] + [t for t in re.split(r"\s+", query.strip()) if len(t) >= 2]
    idx = -1
    hit_len = 0
    for term in terms:
        pos = lower_h.find(term.lower())
        if pos != -1:
            idx = pos
            hit_len = len(term)
            break
    if idx == -1:
        return None
    start = max(0, idx - radius)
    end = min(len(text), idx + hit_len + radius)
    return {
        "before": ("..." if start > 0 else "") + text[start:idx],
        "match": text[idx : idx + hit_len],
        "after": text[idx + hit_len : end] + ("..." if end < len(text) else ""),
    }


def _build_snippet(text: str | None, query: str, radius: int = 85) -> str | None:
    """Return a clean plain-text excerpt around the first matching phrase/keyword."""
    parts = _build_snippet_parts(text, query, radius=radius)
    if not parts:
        return None
    return f"{parts['before']}{parts['match']}{parts['after']}".strip()


def search_approved_notes(
    *,
    query: str = "",
    department_id: int | None = None,
    semester_id: int | None = None,
    subject_id: int | None = None,
    limit: int = 60,
) -> list[dict[str, Any]]:
    """Search approved, active documents with optional dept/sem/subject filters."""
    where = ["n.approval_status = 'approved'", "n.is_active = 1"]
    params: list[Any] = []

    if department_id:
        where.append("n.department_id = %s")
        params.append(department_id)
    if semester_id:
        where.append("n.semester_id = %s")
        params.append(semester_id)
    if subject_id:
        where.append("n.subject_id = %s")
        params.append(subject_id)

    clean_q = query.strip()
    if clean_q:
        like_pattern = f"%{clean_q}%"
        where.append(
            """(
                n.title LIKE %s
                OR COALESCE(n.description, '') LIKE %s
                OR COALESCE(n.tags, '') LIKE %s
                OR sub.name LIKE %s
                OR sub.code LIKE %s
                OR COALESCE(nv.original_filename, '') LIKE %s
                OR COALESCE(nv.extracted_text, '') LIKE %s
            )"""
        )
        params.extend([like_pattern] * 7)

    sql = f"""
        SELECT
            n.id,
            n.title,
            n.description,
            n.tags,
            n.current_version_number,
            n.approval_status,
            n.view_count,
            n.download_count,
            n.created_at,
            n.updated_at,
            d.code AS department_code,
            d.name AS department_name,
            s.label AS semester_label,
            sub.code AS subject_code,
            sub.name AS subject_name,
            u.full_name AS uploader_name,
            nv.original_filename,
            nv.file_extension,
            nv.file_size_bytes,
            nv.page_count,
            nv.storage_backend,
            nv.extracted_text
        FROM notes n
        JOIN departments d ON d.id = n.department_id
        JOIN semesters s ON s.id = n.semester_id
        JOIN subjects sub ON sub.id = n.subject_id
        JOIN users u ON u.id = n.uploaded_by
        LEFT JOIN note_versions nv ON nv.id = n.current_version_id
        WHERE {' AND '.join(where)}
        ORDER BY n.download_count DESC, n.updated_at DESC
        LIMIT %s
    """
    params.append(int(limit))
    rows = query_all(sql, tuple(params))

    for row in rows:
        extracted = row.pop("extracted_text", None) or ""
        if clean_q:
            q_low = clean_q.lower()
            meta_blob = " ".join(
                [
                    row.get("title") or "",
                    row.get("description") or "",
                    row.get("tags") or "",
                    row.get("subject_name") or "",
                    row.get("original_filename") or "",
                ]
            ).lower()
            in_meta = q_low in meta_blob
            in_pdf = q_low in extracted.lower()
            row["match_source"] = (
                "Title & Content" if (in_meta and in_pdf)
                else ("PDF Content" if in_pdf else "Title / Metadata")
            )
            row["match_snippet"] = _build_snippet(extracted, clean_q) if in_pdf else None
            row["match_parts"] = _build_snippet_parts(extracted, clean_q) if in_pdf else None
        else:
            row["match_source"] = None
            row["match_snippet"] = None
            row["match_parts"] = None

    return rows
