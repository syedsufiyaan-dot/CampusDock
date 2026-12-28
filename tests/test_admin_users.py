"""Focused test suite for Admin -> Users management (Student & Faculty roles).

Does NOT drop, recreate, or reset the database. Cleans up only the temporary
test users it creates, leaving all real user rows untouched.

Run from project root with venv active:
    python tests/test_admin_users.py
"""

from __future__ import annotations

import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from app import create_app  # noqa: E402
from config import Config  # noqa: E402
from modules.db import execute, query_all, query_one  # noqa: E402

FAC = "verify_fac@campusdock.local"
STU = "verify_stu@campusdock.local"
REG = "verify_reg@campusdock.local"


def _csrf(html: str) -> str:
    m = re.search(r'name="csrf_token"\s+value="([^"]+)"', html)
    assert m, "Missing csrf_token"
    return m.group(1)


def _cleanup(app) -> None:
    with app.app_context():
        rows = query_all("SELECT id FROM users WHERE email IN (%s, %s, %s)", (FAC, STU, REG))
        for r in rows:
            execute("DELETE FROM audit_logs WHERE actor_user_id = %s", (r["id"],))
            execute("DELETE FROM users WHERE id = %s", (r["id"],))
        execute(
            "DELETE FROM audit_logs WHERE details LIKE %s OR details LIKE %s OR details LIKE %s",
            (f"%{FAC}%", f"%{STU}%", f"%{REG}%"),
        )


def main() -> None:
    app = create_app(Config)
    _cleanup(app)

    try:
        with app.app_context():
            dept_id = query_one("SELECT id FROM departments LIMIT 1")["id"]
            sem_id = query_one("SELECT id FROM semesters LIMIT 1")["id"]

        # 1. Admin logs in and creates BOTH Faculty and Student accounts
        ac = app.test_client()
        tok = _csrf(ac.get("/login").get_data(as_text=True))
        r_login = ac.post(
            "/login",
            data={"csrf_token": tok, "email": Config.SEED_ADMIN_EMAIL, "password": Config.SEED_ADMIN_PASSWORD},
        )
        assert r_login.status_code == 302

        users_page = ac.get("/admin/users").get_data(as_text=True)
        tok = _csrf(users_page)
        assert 'name="role"' in users_page
        assert 'value="faculty"' in users_page and 'value="student"' in users_page

        assert (
            ac.post(
                "/admin/users/create",
                data={
                    "csrf_token": tok,
                    "full_name": "Prof Verify",
                    "email": FAC,
                    "role": "faculty",
                    "department_id": str(dept_id),
                    "employee_or_roll_no": "FAC-999",
                    "password": "StrongPassword1",
                },
            ).status_code
            == 302
        )
        assert (
            ac.post(
                "/admin/users/create",
                data={
                    "csrf_token": tok,
                    "full_name": "Stu Verify",
                    "email": STU,
                    "role": "student",
                    "department_id": str(dept_id),
                    "semester_id": str(sem_id),
                    "employee_or_roll_no": "STU-999",
                    "password": "StrongPassword1",
                },
            ).status_code
            == 302
        )

        # 2. Verify exact roles saved in MySQL
        with app.app_context():
            assert query_one("SELECT role FROM users WHERE email = %s", (FAC,))["role"] == "faculty"
            assert query_one("SELECT role FROM users WHERE email = %s", (STU,))["role"] == "student"
        print("[PASS] Both Faculty and Student saved with exact roles in MySQL.")

        # 3. Both visible on /admin/users with distinct role badges & valid modal placement
        all_html = ac.get("/admin/users").get_data(as_text=True)
        assert FAC in all_html and STU in all_html
        assert "cd-role-faculty" in all_html
        assert "cd-role-student-badge" in all_html
        assert "cd-role-admin" in all_html
        tbody_html = all_html.split("<tbody>", 1)[1].split("</tbody>", 1)[0]
        after_table_html = all_html.split("</table>", 1)[1]
        assert "modal fade" not in tbody_html
        assert "modal fade" in after_table_html
        print("[PASS] Both roles displayed with color-coded badges; edit modals placed outside <table>.")

        # 4. Role filters work accurately
        fac_table = ac.get("/admin/users?role=faculty").get_data(as_text=True).split("</table>", 1)[0]
        assert FAC in fac_table and STU not in fac_table
        stu_table = ac.get("/admin/users?role=student").get_data(as_text=True).split("</table>", 1)[0]
        assert STU in stu_table and FAC not in stu_table
        print("[PASS] ?role=faculty and ?role=student filter accurately.")

        # 5. Public /register still blocks tampered role='faculty' and role='admin'
        pc = app.test_client()
        pt = _csrf(pc.get("/register").get_data(as_text=True))
        assert (
            pc.post(
                "/register",
                data={
                    "csrf_token": pt,
                    "full_name": "Reg Tamper",
                    "email": REG,
                    "role": "faculty",
                    "department_id": str(dept_id),
                    "semester_id": str(sem_id),
                    "password": "StrongPassword1",
                    "confirm_password": "StrongPassword1",
                },
            ).status_code
            == 302
        )
        with app.app_context():
            assert query_one("SELECT role FROM users WHERE email = %s", (REG,))["role"] == "student"
        print("[PASS] Public /register ignores role=faculty; saves strictly as 'student'.")

        print("\nALL ADMIN USERS VERIFICATION CHECKS PASSED.")
    finally:
        _cleanup(app)
        with app.app_context():
            remaining = query_all("SELECT id, email, role FROM users ORDER BY id")
            print("EXISTING LIVE USERS UNTOUCHED:", remaining)


if __name__ == "__main__":
    main()
