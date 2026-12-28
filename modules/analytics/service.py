"""Real-time analytics aggregation queries powering Chart.js dashboards.

Every metric is queried directly from MySQL — never fake or hard-coded data.
"""

from __future__ import annotations

from typing import Any

from modules.db import query_all, query_one


def get_admin_analytics() -> dict[str, Any]:
    """Return real Admin KPIs and Chart.js datasets."""
    summary = {
        "students": query_one("SELECT COUNT(*) AS c FROM users WHERE role = 'student'")["c"],
        "faculty": query_one("SELECT COUNT(*) AS c FROM users WHERE role = 'faculty'")["c"],
        "documents": query_one("SELECT COUNT(*) AS c FROM notes WHERE is_active = 1")["c"],
        "approved": query_one(
            "SELECT COUNT(*) AS c FROM notes WHERE approval_status = 'approved' AND is_active = 1"
        )["c"],
        "pending": query_one(
            "SELECT COUNT(*) AS c FROM notes WHERE approval_status = 'pending' AND is_active = 1"
        )["c"],
        "open_reports": query_one(
            "SELECT COUNT(*) AS c FROM document_reports WHERE status = 'open'"
        )["c"],
        "downloads": query_one("SELECT COUNT(*) AS c FROM downloads")["c"],
        "storage_bytes": int(
            query_one("SELECT COALESCE(SUM(file_size_bytes), 0) AS b FROM note_versions")["b"]
        ),
        "version_count": query_one("SELECT COUNT(*) AS c FROM note_versions")["c"],
    }

    dept_uploads = [
        {"label": r["label"], "value": int(r["value"])}
        for r in query_all(
            """
            SELECT d.code AS label, COUNT(n.id) AS value
            FROM departments d
            LEFT JOIN notes n ON n.department_id = d.id AND n.is_active = 1
            WHERE d.is_active = 1
            GROUP BY d.id, d.code
            ORDER BY value DESC, d.code ASC
            """
        )
    ]

    subject_downloads = [
        {"label": r["label"], "full_name": r["full_name"], "value": int(r["value"])}
        for r in query_all(
            """
            SELECT sub.code AS label, sub.name AS full_name, COALESCE(SUM(n.download_count), 0) AS value
            FROM subjects sub
            LEFT JOIN notes n ON n.subject_id = sub.id AND n.is_active = 1
            WHERE sub.is_active = 1
            GROUP BY sub.id, sub.code, sub.name
            HAVING value > 0 OR COUNT(n.id) > 0
            ORDER BY value DESC, sub.code ASC
            LIMIT 8
            """
        )
    ]

    popular_notes = [
        {
            "id": int(r["id"]),
            "title": r["title"],
            "subject_code": r["subject_code"],
            "download_count": int(r["download_count"]),
            "view_count": int(r["view_count"]),
        }
        for r in query_all(
            """
            SELECT n.id, n.title, sub.code AS subject_code, n.download_count, n.view_count
            FROM notes n
            JOIN subjects sub ON sub.id = n.subject_id
            WHERE n.is_active = 1
            ORDER BY n.download_count DESC, n.view_count DESC
            LIMIT 6
            """
        )
    ]

    monthly_uploads = [
        {"month_key": r["month_key"], "value": int(r["value"])}
        for r in query_all(
            """
            SELECT DATE_FORMAT(created_at, '%Y-%m') AS month_key, COUNT(*) AS value
            FROM note_versions
            GROUP BY month_key
            ORDER BY month_key ASC
            LIMIT 12
            """
        )
    ]

    storage_by_backend = [
        {"label": r["label"], "files": int(r["files"]), "bytes": int(r["bytes"])}
        for r in query_all(
            """
            SELECT storage_backend AS label,
                   COUNT(*) AS files,
                   COALESCE(SUM(file_size_bytes), 0) AS bytes
            FROM note_versions
            GROUP BY storage_backend
            """
        )
    ]

    return {
        "summary": summary,
        "dept_uploads": dept_uploads,
        "subject_downloads": subject_downloads,
        "popular_notes": popular_notes,
        "monthly_uploads": monthly_uploads,
        "storage_by_backend": storage_by_backend,
    }


def get_faculty_analytics(faculty_user_id: int) -> dict[str, Any]:
    """Return real upload and download statistics for one faculty member."""
    summary = {
        "total_notes": query_one(
            "SELECT COUNT(*) AS c FROM notes WHERE uploaded_by = %s AND is_active = 1",
            (faculty_user_id,),
        )["c"],
        "approved": query_one(
            "SELECT COUNT(*) AS c FROM notes WHERE uploaded_by = %s AND approval_status = 'approved' AND is_active = 1",
            (faculty_user_id,),
        )["c"],
        "pending": query_one(
            "SELECT COUNT(*) AS c FROM notes WHERE uploaded_by = %s AND approval_status = 'pending' AND is_active = 1",
            (faculty_user_id,),
        )["c"],
        "rejected": query_one(
            "SELECT COUNT(*) AS c FROM notes WHERE uploaded_by = %s AND approval_status = 'rejected' AND is_active = 1",
            (faculty_user_id,),
        )["c"],
        "downloads": int(
            query_one(
                "SELECT COALESCE(SUM(download_count), 0) AS c FROM notes WHERE uploaded_by = %s AND is_active = 1",
                (faculty_user_id,),
            )["c"]
        ),
        "versions": query_one(
            "SELECT COUNT(*) AS c FROM note_versions WHERE uploaded_by = %s",
            (faculty_user_id,),
        )["c"],
    }

    subject_stats = [
        {
            "label": r["label"],
            "full_name": r["full_name"],
            "uploads": int(r["uploads"]),
            "downloads": int(r["downloads"]),
        }
        for r in query_all(
            """
            SELECT sub.code AS label,
                   sub.name AS full_name,
                   COUNT(n.id) AS uploads,
                   COALESCE(SUM(n.download_count), 0) AS downloads
            FROM notes n
            JOIN subjects sub ON sub.id = n.subject_id
            WHERE n.uploaded_by = %s AND n.is_active = 1
            GROUP BY sub.id, sub.code, sub.name
            ORDER BY uploads DESC, downloads DESC
            """,
            (faculty_user_id,),
        )
    ]

    monthly_uploads = [
        {"month_key": r["month_key"], "value": int(r["value"])}
        for r in query_all(
            """
            SELECT DATE_FORMAT(created_at, '%Y-%m') AS month_key, COUNT(*) AS value
            FROM note_versions
            WHERE uploaded_by = %s
            GROUP BY month_key
            ORDER BY month_key ASC
            LIMIT 12
            """,
            (faculty_user_id,),
        )
    ]

    return {
        "summary": summary,
        "subject_stats": subject_stats,
        "monthly_uploads": monthly_uploads,
    }
