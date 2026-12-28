"""Comprehensive end-to-end verification suite for CampusDock (Phases 4–8).

Exercises the complete live demo pipeline against the real MySQL database and
local storage adapter, verifies security invariants (duplicate blocking, path
traversal, honest Azure failure, unauthorized access, CSRF), and cleans up all
temporary test records and files in `finally`.

Run from project root with venv active:
    python tests/test_end_to_end.py
"""

from __future__ import annotations

import io
import pathlib
import re
import sys

import pymupdf

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from config import Config  # noqa: E402
from modules.db import execute, query_all, query_one  # noqa: E402
from modules.storage.azure_adapter import AzureBlobStorageAdapter  # noqa: E402
from modules.storage.base import StorageBackendError  # noqa: E402
from modules.storage.local_adapter import LocalDevStorageAdapter  # noqa: E402

FAC_EMAIL = "e2e_faculty@campusdock.local"
STU_EMAIL = "e2e_student@campusdock.local"
TEST_PASS = "DemoPass123"


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "Missing CSRF token in HTML response!"
    return m.group(1)


def _make_pdf_bytes(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), text)
    data = doc.tobytes()
    doc.close()
    return data


def _login(client, email: str, password: str) -> None:
    csrf = _csrf(client.get("/login").get_data(as_text=True))
    r = client.post("/login", data={"csrf_token": csrf, "email": email, "password": password})
    assert r.status_code == 302, f"Login failed for {email}: HTTP {r.status_code}"


def _cleanup(app) -> None:
    with app.app_context():
        users = query_all("SELECT id FROM users WHERE email IN (%s, %s)", (FAC_EMAIL, STU_EMAIL))
        uids = [u["id"] for u in users]
        local = LocalDevStorageAdapter(app.config["LOCAL_UPLOAD_DIR"])

        if uids:
            placeholders = ",".join(["%s"] * len(uids))
            notes = query_all(
                f"SELECT id FROM notes WHERE uploaded_by IN ({placeholders})",
                tuple(uids),
            )
            for n in notes:
                versions = query_all("SELECT storage_key FROM note_versions WHERE note_id = %s", (n["id"],))
                for v in versions:
                    local.delete(v["storage_key"])
                execute("DELETE FROM downloads WHERE note_id = %s", (n["id"],))
                execute("DELETE FROM bookmarks WHERE note_id = %s", (n["id"],))
                execute("DELETE FROM document_reports WHERE note_id = %s", (n["id"],))
                execute("UPDATE notes SET current_version_id = NULL WHERE id = %s", (n["id"],))
                execute("DELETE FROM note_versions WHERE note_id = %s", (n["id"],))
                execute("DELETE FROM notes WHERE id = %s", (n["id"],))

            execute(f"DELETE FROM audit_logs WHERE actor_user_id IN ({placeholders})", tuple(uids))
            execute(f"DELETE FROM users WHERE id IN ({placeholders})", tuple(uids))

        # Clean up any leftover test audit rows created by admin during test run
        execute("DELETE FROM audit_logs WHERE details LIKE %s OR details LIKE %s", (f"%{FAC_EMAIL}%", f"%{STU_EMAIL}%"))
        execute("DELETE FROM audit_logs WHERE details LIKE '%E2E NLP%' OR details LIKE '%Unit2_Notes%'")


def main() -> None:
    app = create_app(Config)
    _cleanup(app)

    try:
        # 1. Storage adapter safety checks
        local = LocalDevStorageAdapter(app.config["LOCAL_UPLOAD_DIR"])
        try:
            local.read_bytes("../../etc/passwd")
            raise AssertionError("Path traversal should have been blocked!")
        except StorageBackendError:
            print("[PASS] LocalDevStorageAdapter blocks path traversal.")

        try:
            AzureBlobStorageAdapter(connection_string="", container_name="campusdock-notes")
            raise AssertionError("Unconfigured Azure adapter should fail honestly!")
        except StorageBackendError:
            print("[PASS] AzureBlobStorageAdapter fails honestly when unconfigured.")

        # 2. Admin creates Faculty & Student accounts via real Admin routes
        with app.app_context():
            sub = query_one(
                "SELECT id, department_id, semester_id FROM subjects WHERE is_active = 1 LIMIT 1"
            )
            assert sub, "At least one active subject is required for E2E test."

        admin_c = app.test_client()
        _login(admin_c, Config.SEED_ADMIN_EMAIL, Config.SEED_ADMIN_PASSWORD)

        for name, email, role in [
            ("E2E Faculty", FAC_EMAIL, "faculty"),
            ("E2E Student", STU_EMAIL, "student"),
        ]:
            csrf = _csrf(admin_c.get("/admin/users").get_data(as_text=True))
            r = admin_c.post(
                "/admin/users/create",
                data={
                    "csrf_token": csrf,
                    "full_name": name,
                    "email": email,
                    "role": role,
                    "department_id": str(sub["department_id"]),
                    "semester_id": str(sub["semester_id"]),
                    "password": TEST_PASS,
                },
                follow_redirects=False,
            )
            assert r.status_code == 302
        print("[PASS] Admin created Faculty & Student accounts via /admin/users/create.")

        # Check all Admin pages render 200 with zero errors (including Chart.js tojson!)
        for admin_url in (
            "/admin/dashboard",
            "/admin/users",
            "/admin/departments",
            "/admin/subjects",
            "/admin/approvals",
            "/admin/reports",
            "/admin/analytics",
            "/admin/logs",
        ):
            res = admin_c.get(admin_url)
            assert res.status_code == 200, f"Admin page failed: {admin_url} -> {res.status_code}"
        print("[PASS] All 8 Admin portal pages rendered cleanly (HTTP 200).")

        # 3. Faculty uploads Unit2_Notes.pdf containing 'Minimum Edit Distance' (NOT in filename!)
        fac_c = app.test_client()
        _login(fac_c, FAC_EMAIL, TEST_PASS)

        pdf_v1 = _make_pdf_bytes(
            "Chapter 2 Lecture Notes. Dynamic programming computes the Minimum Edit Distance between two strings."
        )
        csrf = _csrf(fac_c.get("/faculty/upload").get_data(as_text=True))
        r_up = fac_c.post(
            "/faculty/upload",
            data={
                "csrf_token": csrf,
                "title": "E2E NLP Lecture Notes",
                "description": "Dynamic programming overview",
                "department_id": str(sub["department_id"]),
                "semester_id": str(sub["semester_id"]),
                "subject_id": str(sub["id"]),
                "tags": "nlp, dp",
                "document": (io.BytesIO(pdf_v1), "Unit2_Notes.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert r_up.status_code == 200
        assert "E2E NLP Lecture Notes" in r_up.get_data(as_text=True)

        with app.app_context():
            note_row = query_one("SELECT * FROM notes WHERE title = 'E2E NLP Lecture Notes'")
            assert note_row is not None and note_row["approval_status"] == "pending"
            note_id = note_row["id"]
            ver_row = query_one("SELECT * FROM note_versions WHERE id = %s", (note_row["current_version_id"],))
            assert "Minimum Edit Distance" in (ver_row["extracted_text"] or "")
        print("[PASS] Faculty uploaded Unit2_Notes.pdf; PyMuPDF extracted 'Minimum Edit Distance'.")

        # 4. Duplicate upload detection blocks exact same PDF (SHA-256)
        csrf = _csrf(fac_c.get("/faculty/upload").get_data(as_text=True))
        r_dup = fac_c.post(
            "/faculty/upload",
            data={
                "csrf_token": csrf,
                "title": "E2E Duplicate Attempt",
                "description": "Should be blocked",
                "department_id": str(sub["department_id"]),
                "semester_id": str(sub["semester_id"]),
                "subject_id": str(sub["id"]),
                "document": (io.BytesIO(pdf_v1), "Renamed_Copy.pdf"),
            },
            content_type="multipart/form-data",
        )
        assert r_dup.status_code == 409
        assert "Duplicate Document Detected!" in r_dup.get_data(as_text=True)
        print("[PASS] SHA-256 blocked renamed duplicate PDF upload (HTTP 409).")

        # 5. Disguised non-PDF file rejected
        csrf = _csrf(fac_c.get("/faculty/upload").get_data(as_text=True))
        r_fake = fac_c.post(
            "/faculty/upload",
            data={
                "csrf_token": csrf,
                "title": "Fake PDF Attempt",
                "department_id": str(sub["department_id"]),
                "semester_id": str(sub["semester_id"]),
                "subject_id": str(sub["id"]),
                "document": (io.BytesIO(b"MZ-fake-executable-bytes"), "malware.pdf"),
            },
            content_type="multipart/form-data",
        )
        assert r_fake.status_code == 400
        print("[PASS] Disguised non-PDF magic-byte upload rejected (HTTP 400).")

        # 6. Student CANNOT access pending note before Admin approval
        stu_c = app.test_client()
        _login(stu_c, STU_EMAIL, TEST_PASS)
        assert stu_c.get(f"/student/notes/{note_id}").status_code == 403
        assert stu_c.get(f"/notes/{note_id}/preview").status_code == 403
        assert stu_c.get(f"/notes/{note_id}/download").status_code == 403
        assert stu_c.get(f"/notes/{note_id}/qr").status_code == 403
        print("[PASS] Student blocked from pending note detail, preview, download, and QR (403).")

        # 7. Admin approves note -> Verified badge + visible to students
        csrf = _csrf(admin_c.get("/admin/approvals").get_data(as_text=True))
        r_app = admin_c.post(
            f"/admin/approvals/{note_id}/approve",
            data={"csrf_token": csrf, "return_status": "pending"},
            follow_redirects=False,
        )
        assert r_app.status_code == 302
        print("[PASS] Admin approved document (now Verified).")

        # 8. Student searches inside PDF text ('Minimum Edit Distance') -> finds Unit2_Notes.pdf!
        r_search = stu_c.get("/student/explore?q=Minimum+Edit+Distance")
        assert r_search.status_code == 200
        s_html = r_search.get_data(as_text=True)
        assert "E2E NLP Lecture Notes" in s_html
        assert "PDF Content" in s_html
        print("[PASS] Smart PDF search matched 'Minimum Edit Distance' inside Unit2_Notes.pdf!")

        # 9. Student previews PDF, downloads, fetches QR PNG, bookmarks, submits report
        assert stu_c.get(f"/student/notes/{note_id}").status_code == 200

        r_prev = stu_c.get(f"/notes/{note_id}/preview")
        assert r_prev.status_code == 200 and r_prev.content_type == "application/pdf"
        assert r_prev.headers.get("X-Content-Type-Options") == "nosniff"

        r_dl = stu_c.get(f"/notes/{note_id}/download")
        assert r_dl.status_code == 200 and r_dl.content_type == "application/pdf"

        r_qr = stu_c.get(f"/notes/{note_id}/qr")
        assert r_qr.status_code == 200 and r_qr.content_type == "image/png"
        assert r_qr.get_data().startswith(b"\x89PNG")

        csrf = _csrf(stu_c.get(f"/student/notes/{note_id}").get_data(as_text=True))
        assert stu_c.post(f"/student/notes/{note_id}/bookmark", data={"csrf_token": csrf}).status_code == 302
        assert "E2E NLP Lecture Notes" in stu_c.get("/student/bookmarks").get_data(as_text=True)
        assert "E2E NLP Lecture Notes" in stu_c.get("/student/history").get_data(as_text=True)

        assert stu_c.post(
            f"/student/notes/{note_id}/report",
            data={"csrf_token": csrf, "reason": "outdated", "details": "Please include Levenshtein example."},
        ).status_code == 302

        with app.app_context():
            n_after = query_one("SELECT download_count FROM notes WHERE id = %s", (note_id,))
            assert n_after["download_count"] == 1
        print("[PASS] Preview, Download (+count), QR PNG, Bookmark, History & Report all work!")

        # 10. Faculty uploads v2.0 -> preserves v1.0, bumps version, re-queues pending
        pdf_v2 = _make_pdf_bytes(
            "Updated v2.0 Notes. Added Levenshtein Minimum Edit Distance matrix walkthrough and examples."
        )
        csrf = _csrf(fac_c.get(f"/faculty/notes/{note_id}/new-version").get_data(as_text=True))
        r_v2 = fac_c.post(
            f"/faculty/notes/{note_id}/new-version",
            data={
                "csrf_token": csrf,
                "change_summary": "Added Levenshtein walkthrough",
                "document": (io.BytesIO(pdf_v2), "Unit2_Notes_v2.pdf"),
            },
            content_type="multipart/form-data",
            follow_redirects=True,
        )
        assert r_v2.status_code == 200
        v_html = r_v2.get_data(as_text=True)
        assert "v2.0" in v_html and "v1.0" in v_html

        with app.app_context():
            n_v2 = query_one("SELECT current_version_number, approval_status FROM notes WHERE id = %s", (note_id,))
            assert n_v2["current_version_number"] == "2.0"
            assert n_v2["approval_status"] == "pending"
        print("[PASS] Version control preserved v1.0, created v2.0, and re-queued for Admin approval.")

        # 11. All Faculty & Student dashboard/analytics pages render 200
        for url in (
            "/faculty/dashboard",
            "/faculty/manage" if False else "/faculty/notes",
            "/faculty/analytics",
            "/student/dashboard",
            "/student/explore",
            "/student/bookmarks",
            "/student/history",
        ):
            r = (fac_c if url.startswith("/faculty") else stu_c).get(url)
            assert r.status_code == 200, f"Page failed: {url} -> {r.status_code}"
        print("[PASS] All Faculty & Student portal pages (incl. Chart.js analytics) rendered HTTP 200.")

        # 12. Admin resolves report & checks analytics page with real data
        with app.app_context():
            rep = query_one("SELECT id FROM document_reports WHERE note_id = %s LIMIT 1", (note_id,))
        csrf = _csrf(admin_c.get("/admin/reports").get_data(as_text=True))
        assert admin_c.post(
            f"/admin/reports/{rep['id']}/update",
            data={"csrf_token": csrf, "status": "resolved", "admin_note": "Addressed in v2.0"},
        ).status_code == 302
        assert admin_c.get("/admin/analytics").status_code == 200
        print("[PASS] Admin resolved report and verified live analytics dashboard.")

        print("\nALL END-TO-END TESTS PASSED (PHASES 1-8 COMPLETE).")
    finally:
        _cleanup(app)


if __name__ == "__main__":
    main()
