"""Database initialization and starter seed script for CampusDock.

Usage:
    python seed.py --init-schema   # Runs database/schema.sql first, then seeds
    python seed.py                 # Seeds semesters, departments, starter subjects & admin

Why a Python script instead of raw SQL inserts for users?
Because Werkzeug generates a fresh salted password hash every time — we never
commit plain-text or hard-coded hashes into schema.sql.
"""

from __future__ import annotations

import argparse
from pathlib import Path

import mysql.connector
from werkzeug.security import generate_password_hash

from config import Config

BASE_DIR = Path(__file__).resolve().parent
SCHEMA_PATH = BASE_DIR / "database" / "schema.sql"

DEFAULT_SEMESTERS = [(i, f"Semester {i}") for i in range(1, 9)]

DEFAULT_DEPARTMENTS = [
    ("CSE", "Computer Science & Engineering", "Core CS, AI, Data & Software Engineering"),
    ("IT", "Information Technology", "Web, Cloud, Networks & Information Systems"),
    ("ECE", "Electronics & Communication", "Embedded Systems, VLSI & Signal Processing"),
    ("ME", "Mechanical Engineering", "Thermodynamics, Design & Manufacturing"),
    ("CE", "Civil Engineering", "Structures, Geotechnical & Transportation"),
    ("AIDS", "AI & Data Science", "Machine Learning, NLP & Statistical Computing"),
]

# Starter curriculum subjects (real academic structure; zero fake notes/downloads)
DEFAULT_SUBJECTS = [
    ("CS501", "Database Management Systems", "CSE", 5, "Relational modeling, SQL, indexing & transactions"),
    ("CS502", "Operating Systems", "CSE", 5, "Processes, scheduling, memory & file systems"),
    ("CS601", "Computer Networks", "CSE", 6, "OSI/TCP-IP, routing, transport & security"),
    ("CS701", "Natural Language Processing", "CSE", 7, "Edit distance, language models, parsing & transformers"),
    ("AI501", "Machine Learning", "AIDS", 5, "Supervised & unsupervised learning foundations"),
    ("IT501", "Cloud Computing", "IT", 5, "Azure/cloud architectures, storage & virtualization"),
]


def _connect(include_database: bool = True):
    params = {
        "host": Config.MYSQL_HOST,
        "port": Config.MYSQL_PORT,
        "user": Config.MYSQL_USER,
        "password": Config.MYSQL_PASSWORD,
        "charset": "utf8mb4",
        "use_unicode": True,
    }
    if include_database:
        params["database"] = Config.MYSQL_DATABASE
    return mysql.connector.connect(**params)


def init_schema() -> None:
    """Execute database/schema.sql statement by statement."""
    if not SCHEMA_PATH.exists():
        raise FileNotFoundError(f"Schema file not found: {SCHEMA_PATH}")

    raw_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    # Strip full-line SQL comments before splitting on semicolons
    cleaned_lines = [
        line for line in raw_sql.splitlines() if not line.strip().startswith("--")
    ]
    statements = [stmt.strip() for stmt in "\n".join(cleaned_lines).split(";") if stmt.strip()]

    conn = _connect(include_database=False)
    cursor = conn.cursor()
    try:
        for stmt in statements:
            cursor.execute(stmt)
        conn.commit()
        print(f"[OK] Applied schema from {SCHEMA_PATH} ({len(statements)} statements).")
    finally:
        cursor.close()
        conn.close()


def seed_data() -> None:
    """Idempotently seed semesters, departments, starter subjects, and the Admin user."""
    conn = _connect(include_database=True)
    cursor = conn.cursor(dictionary=True)
    try:
        # 1. Semesters
        for num, label in DEFAULT_SEMESTERS:
            cursor.execute(
                "INSERT IGNORE INTO semesters (semester_number, label) VALUES (%s, %s)",
                (num, label),
            )

        # 2. Departments
        for code, name, desc in DEFAULT_DEPARTMENTS:
            cursor.execute(
                "INSERT IGNORE INTO departments (code, name, description) VALUES (%s, %s, %s)",
                (code, name, desc),
            )

        # Build lookup maps for FK resolution
        cursor.execute("SELECT id, code FROM departments")
        dept_map = {row["code"]: row["id"] for row in cursor.fetchall()}

        cursor.execute("SELECT id, semester_number FROM semesters")
        sem_map = {row["semester_number"]: row["id"] for row in cursor.fetchall()}

        # 3. Starter Subjects
        for code, name, dept_code, sem_num, desc in DEFAULT_SUBJECTS:
            dept_id = dept_map.get(dept_code)
            sem_id = sem_map.get(sem_num)
            if dept_id and sem_id:
                cursor.execute(
                    """
                    INSERT IGNORE INTO subjects (code, name, department_id, semester_id, description)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (code, name, dept_id, sem_id, desc),
                )

        # 4. Initial Admin account (only inserted if email does not exist yet)
        admin_email = Config.SEED_ADMIN_EMAIL
        cursor.execute("SELECT id FROM users WHERE email = %s", (admin_email,))
        if cursor.fetchone() is None:
            pw_hash = generate_password_hash(Config.SEED_ADMIN_PASSWORD)
            cursor.execute(
                """
                INSERT INTO users (full_name, email, password_hash, role, is_active)
                VALUES (%s, %s, %s, 'admin', 1)
                """,
                (Config.SEED_ADMIN_NAME, admin_email, pw_hash),
            )
            print(f"[OK] Created initial Admin user: {admin_email}")
        else:
            print(f"[SKIP] Admin user already exists: {admin_email}")

        conn.commit()
        print("[OK] Seed completed (semesters, departments, starter subjects, admin).")
    finally:
        cursor.close()
        conn.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Initialize and seed the CampusDock MySQL database.")
    parser.add_argument(
        "--init-schema",
        action="store_true",
        help="Run database/schema.sql before seeding data.",
    )
    args = parser.parse_args()

    if args.init_schema:
        init_schema()
    seed_data()


if __name__ == "__main__":
    main()
