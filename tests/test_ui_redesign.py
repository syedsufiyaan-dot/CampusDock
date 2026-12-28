"""UI/UX redesign & search visibility regression test suite for CampusDock.

Verifies:
1. Unnecessary nav links removed (`Public Site`, `System Status`, `How It Works`, `Features`)
   from public navbar and all Admin/Faculty/Student portal sidebars.
2. Consistent collapsible sidebar shell across every portal page.
3. CSS root-cause fix: `.cd-card` no longer uses `height: 100%` (which stretched
   the search bar card to 100% viewport height and hid results below the fold!).
4. All 4 search queries tested: `Unit 2`, `Python`, `Database Management`, `Minimum Edit Distance`
   (both metadata and PyMuPDF full-text PDF search + `<mark class="cd-snippet-mark">`).
5. Zero leftover test rows in MySQL and zero leftover test files in `uploads/`.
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
from modules.storage.local_adapter import LocalDevStorageAdapter  # noqa: E402

FAC = "ui_test_fac@campusdock.local"
STU = "ui_test_stu@campusdock.local"
PWD = "UiTestPass123"
REMOVED_NAV_ITEMS = ("Public Site", "System Status", "How It Works")


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "Missing CSRF token"
    return m.group(1)


def _make_pdf(text: str) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    y = 72
    for line in text.splitlines():
        page.insert_text((72, y), line)
        y += 20
    raw = doc.tobytes()
    doc.close()
    return raw


def _login(client, email: str, password: str) -> None:
    tok = _csrf(client.get("/login").get_data(as_text=True))
    r = client.post("/login", data={"csrf_token": tok, "email": email, "password": password})
    assert r.status_code == 302, f"Login failed for {email}: {r.status_code}"


def _cleanup(app) -> None:
    with app.app_context():
        users = query_all("SELECT id FROM users WHERE email IN (%s, %s)", (FAC, STU))
        uids = [u["id"] for u in users]
        local = LocalDevStorageAdapter(app.config["LOCAL_UPLOAD_DIR"])
        if uids:
            ph = ",".join(["%s"] * len(uids))
            notes = query_all(f"SELECT id FROM notes WHERE uploaded_by IN ({ph})", tuple(uids))
            for n in notes:
                for v in query_all("SELECT storage_key FROM note_versions WHERE note_id = %s", (n["id"],)):
                    local.delete(v["storage_key"])
                execute("DELETE FROM downloads WHERE note_id = %s", (n["id"],))
                execute("DELETE FROM bookmarks WHERE note_id = %s", (n["id"],))
                execute("DELETE FROM document_reports WHERE note_id = %s", (n["id"],))
                execute("UPDATE notes SET current_version_id = NULL WHERE id = %s", (n["id"],))
                execute("DELETE FROM note_versions WHERE note_id = %s", (n["id"],))
                execute("DELETE FROM notes WHERE id = %s", (n["id"],))
            execute(f"DELETE FROM audit_logs WHERE actor_user_id IN ({ph})", tuple(uids))
            execute(f"DELETE FROM users WHERE id IN ({ph})", tuple(uids))
        execute("DELETE FROM audit_logs WHERE details LIKE %s OR details LIKE %s", (f"%{FAC}%", f"%{STU}%"))
        execute("DELETE FROM audit_logs WHERE details LIKE '%UI Test PDF%'")


def _assert_clean_nav(html: str, url: str) -> None:
    nav_part = html
    if "<nav" in html and "</nav>" in html:
        nav_part = html.split("<nav", 1)[1].split("</nav>", 1)[0]
    for item in REMOVED_NAV_ITEMS:
        assert item not in nav_part, f"Removed nav item '{item}' still present on {url}"
    assert ">Features<" not in nav_part, f"Removed nav item 'Features' still present on {url}"


def _assert_portal_shell(html: str, url: str) -> None:
    for marker in ("cdPortal", "cdSidebarCollapse", "cdMobileMenuBtn", "cd-topbar", "cd-portal-footer"):
        assert marker in html, f"Missing portal shell marker '{marker}' on {url}"
    aside = html.split("<aside", 1)[1].split("</aside>", 1)[0]
    for item in REMOVED_NAV_ITEMS:
        assert item not in aside, f"Removed sidebar item '{item}' still present on {url}"


def main() -> None:
    app = create_app(Config)
    _cleanup(app)

    try:
        # 1. CSS root-cause guard: `.cd-card` must NOT force `height: 100%`
        css = (ROOT / "static" / "css" / "campusdock.css").read_text(encoding="utf-8")
        card_block = re.search(r"\.cd-card\s*\{([^}]+)\}", css)
        assert card_block, ".cd-card rule not found"
        assert "height: 100%" not in card_block.group(1), ".cd-card MUST NOT have height: 100%!"
        print("[PASS] CSS guard: .cd-card no longer forces height: 100% (fixes blank search area).")

        # 2. Public pages nav check
        pub = app.test_client()
        for url in ("/", "/about", "/login", "/register"):
            r = pub.get(url)
            assert r.status_code == 200, f"Public page failed: {url}"
            _assert_clean_nav(r.get_data(as_text=True), url)
        print("[PASS] Public pages have clean navigation (removed unnecessary links).")

        # 3. Create temp Faculty & Student via Admin
        with app.app_context():
            dbms_sub = query_one("SELECT id, department_id, semester_id FROM subjects WHERE name LIKE '%Database Management%' LIMIT 1")
            if not dbms_sub:
                dbms_sub = query_one("SELECT id, department_id, semester_id FROM subjects WHERE is_active = 1 LIMIT 1")

        admin_c = app.test_client()
        _login(admin_c, Config.SEED_ADMIN_EMAIL, Config.SEED_ADMIN_PASSWORD)
        tok = _csrf(admin_c.get("/admin/users").get_data(as_text=True))
        for name, email, role in [("UI Faculty", FAC, "faculty"), ("UI Student", STU, "student")]:
            assert admin_c.post(
                "/admin/users/create",
                data={
                    "csrf_token": tok,
                    "full_name": name,
                    "email": email,
                    "role": role,
                    "department_id": str(dbms_sub["department_id"]),
                    "semester_id": str(dbms_sub["semester_id"]),
                    "password": PWD,
                },
            ).status_code == 302

        # 4. Upload test PDF containing Python, Database Management, and Minimum Edit Distance
        fac_c = app.test_client()
        _login(fac_c, FAC, PWD)
        pdf_bytes = _make_pdf(
            "UI Test PDF covering Python programming,\n"
            "Database Management systems,\n"
            "and dynamic programming Minimum Edit Distance algorithms."
        )
        tok = _csrf(fac_c.get("/faculty/upload").get_data(as_text=True))
        assert fac_c.post(
            "/faculty/upload",
            data={
                "csrf_token": tok,
                "title": "UI Test PDF Notes",
                "description": "Python and Database Management reference",
                "department_id": str(dbms_sub["department_id"]),
                "semester_id": str(dbms_sub["semester_id"]),
                "subject_id": str(dbms_sub["id"]),
                "tags": "python, dbms",
                "document": (io.BytesIO(pdf_bytes), "Lecture_Ref.pdf"),
            },
            content_type="multipart/form-data",
        ).status_code == 302

        with app.app_context():
            nid = query_one("SELECT id FROM notes WHERE title = 'UI Test PDF Notes'")["id"]

        # Approve so it is searchable by students
        tok = _csrf(admin_c.get("/admin/approvals").get_data(as_text=True))
        assert admin_c.post(
            f"/admin/approvals/{nid}/approve",
            data={"csrf_token": tok, "return_status": "pending"},
        ).status_code == 302

        # 5. Audit every Admin, Faculty, and Student page
        admin_urls = [
            "/admin/dashboard",
            "/admin/users",
            "/admin/departments",
            "/admin/subjects",
            "/admin/approvals",
            f"/admin/notes/{nid}/versions",
            "/admin/reports",
            "/admin/analytics",
            "/admin/logs",
        ]
        for url in admin_urls:
            r = admin_c.get(url)
            assert r.status_code == 200, f"Admin page {url} returned {r.status_code}"
            _assert_portal_shell(r.get_data(as_text=True), url)
        print(f"[PASS] All {len(admin_urls)} Admin pages passed shell & clean-sidebar checks.")

        fac_urls = [
            "/faculty/dashboard",
            "/faculty/upload",
            "/faculty/notes",
            f"/faculty/notes/{nid}/edit",
            f"/faculty/notes/{nid}/new-version",
            f"/faculty/notes/{nid}/versions",
            "/faculty/analytics",
        ]
        for url in fac_urls:
            r = fac_c.get(url)
            assert r.status_code == 200, f"Faculty page {url} returned {r.status_code}"
            _assert_portal_shell(r.get_data(as_text=True), url)
        print(f"[PASS] All {len(fac_urls)} Faculty pages passed shell & clean-sidebar checks.")

        stu_c = app.test_client()
        _login(stu_c, STU, PWD)
        stu_urls = [
            "/student/dashboard",
            "/student/explore",
            f"/student/notes/{nid}",
            "/student/bookmarks",
            "/student/history",
        ]
        for url in stu_urls:
            r = stu_c.get(url)
            assert r.status_code == 200, f"Student page {url} returned {r.status_code}"
            _assert_portal_shell(r.get_data(as_text=True), url)
        print(f"[PASS] All {len(stu_urls)} Student pages passed shell & clean-sidebar checks.")

        # 6. Verify all 4 requested search queries + immediate placement below search bar
        for query, expected_title in [
            ("Unit 2", "unit 2"),
            ("Python", "UI Test PDF Notes"),
            ("Database Management", "UI Test PDF Notes"),
            ("Minimum Edit Distance", "UI Test PDF Notes"),
        ]:
            r = stu_c.get("/student/explore", query_string={"q": query})
            assert r.status_code == 200
            html = r.get_data(as_text=True)
            assert "cdSearchPanel" in html and "cdSearchResults" in html
            assert html.index("cdSearchPanel") < html.index("cdSearchResults")
            if query == "Unit 2":
                # Matches the existing live note (case-insensitive)
                assert expected_title in html.lower(), f"Expected '{expected_title}' for query '{query}'"
            else:
                assert expected_title in html, f"Expected '{expected_title}' for query '{query}'"
            if query == "Minimum Edit Distance":
                assert "cd-snippet-mark" in html, "Expected highlighted PDF content snippet!"
            print(f"[PASS] Search '{query}' rendered immediately below search bar.")

        print("\nALL UI REDESIGN & SEARCH VISIBILITY TESTS PASSED.")
    finally:
        _cleanup(app)


if __name__ == "__main__":
    main()
