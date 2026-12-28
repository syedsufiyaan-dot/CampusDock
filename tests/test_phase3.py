"""Phase 3 verification suite: Auth, CSRF, Privilege Escalation, RBAC & Audit Logs.

Uses a temporary student email and cleans up its test rows from MySQL in `finally`.
Run from project root with venv active:
    python tests/test_phase3.py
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

TEST_EMAIL = "phase3_test_student@campusdock.local"
TEST_PASS = "StrongPass123"


def _csrf_token(html: str) -> str:
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert match, "CSRF token input not found in form HTML!"
    return match.group(1)


def _cleanup(app) -> None:
    with app.app_context():
        user = query_one("SELECT id FROM users WHERE email = %s", (TEST_EMAIL,))
        if user:
            execute("DELETE FROM audit_logs WHERE actor_user_id = %s", (user["id"],))
            execute("DELETE FROM users WHERE id = %s", (user["id"],))
        execute("DELETE FROM audit_logs WHERE details LIKE %s", (f"%{TEST_EMAIL}%",))
        execute(
            "DELETE FROM audit_logs WHERE entity_type = 'user' AND details LIKE %s",
            (f"%{Config.SEED_ADMIN_EMAIL}%",),
        )


def main() -> None:
    app = create_app(Config)
    _cleanup(app)

    try:
        # 1. Open Redirect guard
        with app.test_request_context("/login", base_url="http://127.0.0.1:5000"):
            assert get_safe_redirect_target("/student/dashboard") == "/student/dashboard"
            assert get_safe_redirect_target("https://evil.example/phish") is None
            assert get_safe_redirect_target("//evil.example/phish") is None
        print("[PASS] Open Redirect protection blocks external & protocol-relative URLs.")

        client = app.test_client()

        # 2. Anonymous users redirected from all protected portals
        for path in ("/admin/dashboard", "/faculty/dashboard", "/student/dashboard"):
            r = client.get(path)
            assert r.status_code == 302 and "/login" in r.headers["Location"], f"Failed anon guard: {path}"
        print("[PASS] Anonymous requests to all 3 portals redirect to /login.")

        # 3. CSRF blocks POST without token
        r_no_csrf = client.post("/login", data={"email": TEST_EMAIL, "password": TEST_PASS})
        assert r_no_csrf.status_code == 400
        print("[PASS] Missing CSRF token rejected with HTTP 400.")

        # 4. Weak password rejected on registration
        with app.app_context():
            dept_id = query_one("SELECT id FROM departments LIMIT 1")["id"]
            sem_id = query_one("SELECT id FROM semesters LIMIT 1")["id"]

        reg_page = client.get("/register")
        assert reg_page.status_code == 200
        csrf = _csrf_token(reg_page.get_data(as_text=True))

        r_weak = client.post(
            "/register",
            data={
                "csrf_token": csrf,
                "full_name": "Test Student",
                "email": TEST_EMAIL,
                "department_id": str(dept_id),
                "semester_id": str(sem_id),
                "password": "weak",
                "confirm_password": "weak",
            },
        )
        assert r_weak.status_code == 400
        print("[PASS] Weak password rejected on /register.")

        # 5. Privilege escalation attempt (`role=admin`) is ignored — created as 'student'
        csrf = _csrf_token(r_weak.get_data(as_text=True))
        r_reg = client.post(
            "/register",
            data={
                "csrf_token": csrf,
                "full_name": "Phase Three Student",
                "email": TEST_EMAIL,
                "roll_no": "TEST-003",
                "department_id": str(dept_id),
                "semester_id": str(sem_id),
                "role": "admin",  # Tampered field — MUST be ignored!
                "password": TEST_PASS,
                "confirm_password": TEST_PASS,
            },
            follow_redirects=False,
        )
        assert r_reg.status_code == 302 and "/login" in r_reg.headers["Location"]
        with app.app_context():
            created = query_one("SELECT id, role FROM users WHERE email = %s", (TEST_EMAIL,))
            assert created is not None and created["role"] == "student"
        print("[PASS] Tampered role=admin ignored; account saved strictly as 'student'.")

        # 6. Duplicate email rejected
        csrf = _csrf_token(client.get("/register").get_data(as_text=True))
        r_dup = client.post(
            "/register",
            data={
                "csrf_token": csrf,
                "full_name": "Duplicate User",
                "email": TEST_EMAIL,
                "department_id": str(dept_id),
                "semester_id": str(sem_id),
                "password": TEST_PASS,
                "confirm_password": TEST_PASS,
            },
        )
        assert r_dup.status_code == 400
        print("[PASS] Duplicate email registration rejected.")

        # 7. Wrong password login rejected (401) & logged
        csrf = _csrf_token(client.get("/login").get_data(as_text=True))
        r_bad = client.post("/login", data={"csrf_token": csrf, "email": TEST_EMAIL, "password": "WrongPassword1"})
        assert r_bad.status_code == 401
        print("[PASS] Wrong password rejected with HTTP 401.")

        # 8. Valid student login redirects to /student/dashboard
        csrf = _csrf_token(r_bad.get_data(as_text=True))
        r_ok = client.post("/login", data={"csrf_token": csrf, "email": TEST_EMAIL, "password": TEST_PASS})
        assert r_ok.status_code == 302 and r_ok.headers["Location"].endswith("/student/dashboard")
        r_sdash = client.get("/student/dashboard")
        assert r_sdash.status_code == 200
        assert "text/html" in r_sdash.content_type
        sdash_html = r_sdash.get_data(as_text=True)
        assert "Student Dashboard" in sdash_html
        assert "Phase Three Student" in sdash_html
        print("[PASS] Student login succeeded & /student/dashboard rendered HTML.")

        # 9. RBAC blocks student from /admin/dashboard and /faculty/dashboard
        assert client.get("/admin/dashboard").status_code == 403
        assert client.get("/faculty/dashboard").status_code == 403
        with app.app_context():
            unauth = query_all(
                "SELECT action FROM audit_logs WHERE action = 'UNAUTHORIZED_ACCESS' AND actor_user_id = %s",
                (created["id"],),
            )
            assert len(unauth) >= 2
        print("[PASS] Student blocked from /admin and /faculty (403) + UNAUTHORIZED_ACCESS audited.")

        # 10. Deactivating user mid-session immediately revokes access
        with app.app_context():
            execute("UPDATE users SET is_active = 0 WHERE id = %s", (created["id"],))
        r_kicked = client.get("/student/dashboard")
        assert r_kicked.status_code == 302 and "/login" in r_kicked.headers["Location"]
        with app.app_context():
            execute("UPDATE users SET is_active = 1 WHERE id = %s", (created["id"],))
        print("[PASS] Deactivated account session invalidated immediately.")

        # 11. Admin login using seeded .env credentials + strict role check
        admin_client = app.test_client()
        csrf = _csrf_token(admin_client.get("/login").get_data(as_text=True))
        r_admin = admin_client.post(
            "/login",
            data={
                "csrf_token": csrf,
                "email": Config.SEED_ADMIN_EMAIL,
                "password": Config.SEED_ADMIN_PASSWORD,
            },
        )
        assert r_admin.status_code == 302 and r_admin.headers["Location"].endswith("/admin/dashboard")
        r_adash = admin_client.get("/admin/dashboard")
        assert r_adash.status_code == 200
        assert "text/html" in r_adash.content_type
        assert "Admin Dashboard" in r_adash.get_data(as_text=True)
        assert admin_client.get("/student/dashboard").status_code == 403
        print("[PASS] Seeded Admin login works; /admin/dashboard rendered HTML; /student isolated (403).")

        # 12. CSRF-protected POST /logout
        logout_csrf = _csrf_token(admin_client.get("/admin/dashboard").get_data(as_text=True))
        assert admin_client.get("/logout").status_code == 405  # GET disallowed
        r_out = admin_client.post("/logout", data={"csrf_token": logout_csrf})
        assert r_out.status_code == 302
        assert admin_client.get("/admin/dashboard").status_code == 302
        print("[PASS] Logout is POST+CSRF only and clears session cleanly.")

        # 13. Confirm audit events were written
        with app.app_context():
            actions = {
                row["action"]
                for row in query_all("SELECT action FROM audit_logs WHERE actor_user_id = %s", (created["id"],))
            }
            for required in ("USER_REGISTER", "LOGIN_FAILED", "LOGIN_SUCCESS", "UNAUTHORIZED_ACCESS"):
                assert required in actions, f"Missing audit log action: {required}"
        print(f"[PASS] Audit logs verified: {sorted(actions)}")

        print("\nALL PHASE 3 AUTH & RBAC TESTS PASSED.")
    finally:
        _cleanup(app)


if __name__ == "__main__":
    main()
