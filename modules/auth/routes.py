"""Authentication routes: Login, Student Registration, and CSRF-protected Logout."""

from __future__ import annotations

import re

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from mysql.connector import Error as MySQLError
from werkzeug.security import check_password_hash, generate_password_hash

from modules.audit import log_event
from modules.auth.decorators import get_safe_redirect_target, role_home_url
from modules.db import execute, query_all, query_one

auth_bp = Blueprint("auth", __name__)

EMAIL_REGEX = re.compile(r"^[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}$")


def _password_policy_error(password: str) -> str | None:
    """Enforce baseline strong password policy for new accounts."""
    if len(password) < 8:
        return "Password must be at least 8 characters long."
    if not re.search(r"[A-Z]", password):
        return "Password must include at least one uppercase letter."
    if not re.search(r"[a-z]", password):
        return "Password must include at least one lowercase letter."
    if not re.search(r"\d", password):
        return "Password must include at least one number."
    return None


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate Admin, Faculty, or Student accounts."""
    if g.get("current_user") is not None:
        user = g.current_user
        flash(
            f"You are currently signed in as {user['email']} ({user['role']}). "
            "Sign out first to switch accounts.",
            "info",
        )
        return redirect(role_home_url(user["role"]))

    next_target = request.args.get("next") or request.form.get("next") or ""
    form_email = ""

    if request.method == "POST":
        form_email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not form_email or not password:
            flash("Please enter both your email address and password.", "danger")
            return render_template("auth/login.html", email=form_email, next_target=next_target), 400

        try:
            user = query_one(
                "SELECT id, full_name, email, password_hash, role, is_active FROM users WHERE email = %s",
                (form_email,),
            )
        except MySQLError:
            flash("Database is currently unreachable. Please check MySQL status.", "danger")
            return render_template("auth/login.html", email=form_email, next_target=next_target), 503

        if user is None or not check_password_hash(user["password_hash"], password):
            log_event(
                "LOGIN_FAILED",
                actor_user_id=user["id"] if user else None,
                actor_role=user["role"] if user else None,
                entity_type="user",
                entity_id=user["id"] if user else None,
                details=f"Invalid login attempt for email: {form_email}",
            )
            flash("Invalid email address or password.", "danger")
            return render_template("auth/login.html", email=form_email, next_target=next_target), 401

        if not user["is_active"]:
            log_event(
                "LOGIN_FAILED",
                actor_user_id=user["id"],
                actor_role=user["role"],
                entity_type="user",
                entity_id=user["id"],
                details=f"Deactivated account login blocked: {form_email}",
            )
            flash("Your account has been deactivated. Contact an administrator.", "danger")
            return render_template("auth/login.html", email=form_email, next_target=next_target), 403

        # Clear any pre-existing session before assigning identity (session fixation defense)
        session.clear()
        session["user_id"] = int(user["id"])

        log_event(
            "LOGIN_SUCCESS",
            actor_user_id=user["id"],
            actor_role=user["role"],
            entity_type="user",
            entity_id=user["id"],
            details=f"{user['role'].capitalize()} signed in ({user['email']})",
        )

        flash(f"Welcome back, {user['full_name']}!", "success")
        safe_next = get_safe_redirect_target(next_target, role=user["role"])
        return redirect(safe_next or role_home_url(user["role"]))

    return render_template("auth/login.html", email=form_email, next_target=next_target)


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Public self-registration strictly for Student accounts (prevents privilege escalation)."""
    if g.get("current_user") is not None:
        user = g.current_user
        flash(
            f"You are currently signed in as {user['email']} ({user['role']}). "
            "Sign out first to switch accounts.",
            "info",
        )
        return redirect(role_home_url(user["role"]))

    try:
        departments = query_all("SELECT id, code, name FROM departments WHERE is_active = 1 ORDER BY name")
        semesters = query_all("SELECT id, semester_number, label FROM semesters ORDER BY semester_number")
    except MySQLError:
        departments, semesters = [], []
        flash("Database is currently unreachable. Registration requires MySQL.", "danger")

    form_data = {
        "full_name": "",
        "email": "",
        "department_id": "",
        "semester_id": "",
        "roll_no": "",
    }

    if request.method == "POST":
        form_data = {
            "full_name": request.form.get("full_name", "").strip(),
            "email": request.form.get("email", "").strip().lower(),
            "department_id": request.form.get("department_id", "").strip(),
            "semester_id": request.form.get("semester_id", "").strip(),
            "roll_no": request.form.get("roll_no", "").strip(),
        }
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        errors: list[str] = []
        if len(form_data["full_name"]) < 2 or len(form_data["full_name"]) > 120:
            errors.append("Full name must be between 2 and 120 characters.")
        if not EMAIL_REGEX.match(form_data["email"]) or len(form_data["email"]) > 160:
            errors.append("Please enter a valid email address.")
        pw_err = _password_policy_error(password)
        if pw_err:
            errors.append(pw_err)
        if password != confirm_password:
            errors.append("Passwords do not match.")

        valid_dept_ids = {str(d["id"]) for d in departments}
        valid_sem_ids = {str(s["id"]) for s in semesters}
        if form_data["department_id"] not in valid_dept_ids:
            errors.append("Please select a valid department.")
        if form_data["semester_id"] not in valid_sem_ids:
            errors.append("Please select a valid semester.")
        if len(form_data["roll_no"]) > 40:
            errors.append("Roll number must be 40 characters or fewer.")

        if not errors:
            try:
                existing = query_one("SELECT id FROM users WHERE email = %s", (form_data["email"],))
                if existing is not None:
                    errors.append("An account with this email address already exists.")
            except MySQLError:
                errors.append("Unable to verify email availability right now.")

        if errors:
            for err in errors:
                flash(err, "danger")
            return (
                render_template(
                    "auth/register.html",
                    departments=departments,
                    semesters=semesters,
                    form_data=form_data,
                ),
                400,
            )

        # Always assign role='student' server-side regardless of any tampered form fields
        password_hash = generate_password_hash(password)
        new_user_id = execute(
            """
            INSERT INTO users
                (full_name, email, password_hash, role, department_id, semester_id, employee_or_roll_no, is_active)
            VALUES (%s, %s, %s, 'student', %s, %s, %s, 1)
            """,
            (
                form_data["full_name"],
                form_data["email"],
                password_hash,
                int(form_data["department_id"]),
                int(form_data["semester_id"]),
                form_data["roll_no"] or None,
            ),
        )

        log_event(
            "USER_REGISTER",
            actor_user_id=new_user_id,
            actor_role="student",
            entity_type="user",
            entity_id=new_user_id,
            details=f"New student registered: {form_data['email']}",
        )

        flash("Account created successfully! Please sign in to continue.", "success")
        return redirect(url_for("auth.login"))

    return render_template(
        "auth/register.html",
        departments=departments,
        semesters=semesters,
        form_data=form_data,
    )


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """Sign out the current user (POST-only with CSRF protection)."""
    user = g.get("current_user")
    if user is not None:
        log_event(
            "LOGOUT",
            actor_user_id=user["id"],
            actor_role=user["role"],
            entity_type="user",
            entity_id=user["id"],
            details=f"{user['role'].capitalize()} signed out ({user['email']})",
        )
    session.clear()
    flash("You have been signed out safely.", "info")
    return redirect(url_for("index"))
