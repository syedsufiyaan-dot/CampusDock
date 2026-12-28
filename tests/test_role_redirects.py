"""Verification suite for role-based login redirects & Admin route access.

Tests all three roles (Admin, Faculty, Student) WITHOUT resetting the database,
deleting existing users, or changing existing passwords. Never prints secrets.
"""

from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from config import Config  # noqa: E402
from modules.auth.decorators import get_safe_redirect_target  # noqa: E402
from modules.db import execute, query_all, query_one  # noqa: E402
from werkzeug.security import generate_password_hash  # noqa: E402

TMP_FAC = "redirect_fac@campusdock.local"
TMP_STU = "redirect_stu@campusdock.local"
TMP_PASS = "RedirectCheck123"


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "Missing csrf_token"
    return m.group(1)


def _cleanup(app) -> None:
    with app.app_context():
        rows = query_all("SELECT id FROM users WHERE email IN (%s, %s)", (TMP_FAC, TMP_STU))
        for r in rows:
            execute("DELETE FROM audit_logs WHERE actor_user_id = %s", (r["id"],))
            execute("DELETE FROM users WHERE id = %s", (r["id"],))
        execute(
            "DELETE FROM audit_logs WHERE details LIKE %s OR details LIKE %s",
            (f"%{TMP_FAC}%", f"%{TMP_STU}%"),
        )


def main() -> None:
    app = create_app(Config)
    _cleanup(app)

    try:
        # 1. Verify safe_next blocks open redirects AND cross-role portal redirects
        with app.test_request_context("/login", base_url="http://127.0.0.1:5000"):
            assert get_safe_redirect_target("https://evil.example", role="admin") is None
            assert get_safe_redirect_target("//evil.example", role="admin") is None
            assert get_safe_redirect_target("/admin/users", role="admin") == "/admin/users"
            assert get_safe_redirect_target("/admin/users", role="student") is None
            assert get_safe_redirect_target("/admin/users", role="faculty") is None
            assert get_safe_redirect_target("/faculty/upload", role="faculty") == "/faculty/upload"
            assert get_safe_redirect_target("/faculty/upload", role="student") is None
            assert get_safe_redirect_target("/student/dashboard", role="admin") is None
            assert get_safe_redirect_target("/student/dashboard", role="student") == "/student/dashboard"
            assert get_safe_redirect_target("/student/explore", role="admin") == "/student/explore"
        print("[PASS] Role-aware safe_next blocks open redirects and cross-role 403 bounces.")

        # 2. Verify live Admin account exists with role='admin' & active=1
        with app.app_context():
            adm = query_one("SELECT id, role, is_active FROM users WHERE email = %s", (Config.SEED_ADMIN_EMAIL,))
            assert adm is not None and adm["role"] == "admin" and adm["is_active"] == 1
            dept_id = query_one("SELECT id FROM departments LIMIT 1")["id"]
            sem_id = query_one("SELECT id FROM semesters LIMIT 1")["id"]
            execute(
                """
                INSERT INTO users (full_name, email, password_hash, role, department_id, semester_id, is_active)
                VALUES (%s, %s, %s, 'faculty', %s, NULL, 1)
                """,
                ("Redirect Faculty", TMP_FAC, generate_password_hash(TMP_PASS), dept_id),
            )
            execute(
                """
                INSERT INTO users (full_name, email, password_hash, role, department_id, semester_id, is_active)
                VALUES (%s, %s, %s, 'student', %s, %s, 1)
                """,
                ("Redirect Student", TMP_STU, generate_password_hash(TMP_PASS), dept_id, sem_id),
            )
        print("[PASS] Seeded Admin role='admin' confirmed; temp Faculty & Student created.")

        # 3. Admin login -> /admin/dashboard AND /admin/users HTTP 200
        ac = app.test_client()
        tok = _csrf(ac.get("/login?next=/student/dashboard").get_data(as_text=True))
        r_adm = ac.post(
            "/login",
            data={
                "csrf_token": tok,
                "email": Config.SEED_ADMIN_EMAIL,
                "password": Config.SEED_ADMIN_PASSWORD,
                "next": "/student/dashboard",  # Incompatible next -> should redirect to /admin/dashboard!
            },
        )
        assert r_adm.status_code == 302 and r_adm.headers["Location"].endswith("/admin/dashboard")
        assert ac.get("/admin/dashboard").status_code == 200
        assert ac.get("/admin/users").status_code == 200
        print("[PASS] Admin login redirects to /admin/dashboard and accesses /admin/users (200).")

        # Admin already logged in visiting /login -> redirected back to /admin/dashboard with info message
        r_re = ac.get("/login", follow_redirects=False)
        assert r_re.status_code == 302 and r_re.headers["Location"].endswith("/admin/dashboard")
        print("[PASS] Already-signed-in Admin hitting /login redirects to /admin/dashboard.")

        # 4. Faculty login -> /faculty/dashboard HTTP 200; /admin/users blocked (403)
        fc = app.test_client()
        tok = _csrf(fc.get("/login?next=/admin/users").get_data(as_text=True))
        r_fac = fc.post(
            "/login",
            data={"csrf_token": tok, "email": TMP_FAC, "password": TMP_PASS, "next": "/admin/users"},
        )
        assert r_fac.status_code == 302 and r_fac.headers["Location"].endswith("/faculty/dashboard")
        assert fc.get("/faculty/dashboard").status_code == 200
        r_f403 = fc.get("/admin/users")
        assert r_f403.status_code == 403
        assert "Sign Out &amp; Switch Account" in r_f403.get_data(as_text=True)
        print("[PASS] Faculty login redirects to /faculty/dashboard; /admin/users returns 403 with switch UX.")

        # 5. Student login -> /student/dashboard HTTP 200; /admin/users blocked (403)
        sc = app.test_client()
        tok = _csrf(sc.get("/login?next=/admin/users").get_data(as_text=True))
        r_stu = sc.post(
            "/login",
            data={"csrf_token": tok, "email": TMP_STU, "password": TMP_PASS, "next": "/admin/users"},
        )
        assert r_stu.status_code == 302 and r_stu.headers["Location"].endswith("/student/dashboard")
        assert sc.get("/student/dashboard").status_code == 200
        assert sc.get("/admin/users").status_code == 403
        print("[PASS] Student login redirects to /student/dashboard; /admin/users returns 403.")

        # 6. After logout, switching from Student -> Admin works cleanly in SAME client!
        out_tok = _csrf(sc.get("/student/dashboard").get_data(as_text=True))
        assert sc.post("/logout", data={"csrf_token": out_tok}).status_code == 302
        tok = _csrf(sc.get("/login").get_data(as_text=True))
        r_sw = sc.post(
            "/login",
            data={"csrf_token": tok, "email": Config.SEED_ADMIN_EMAIL, "password": Config.SEED_ADMIN_PASSWORD},
        )
        assert r_sw.status_code == 302 and r_sw.headers["Location"].endswith("/admin/dashboard")
        assert sc.get("/admin/users").status_code == 200
        print("[PASS] Logout + re-login switches cleanly from Student session to Admin (/admin/users 200).")

        print("\nALL ROLE REDIRECT & ADMIN ACCESS TESTS PASSED.")
    finally:
        _cleanup(app)


if __name__ == "__main__":
    main()
